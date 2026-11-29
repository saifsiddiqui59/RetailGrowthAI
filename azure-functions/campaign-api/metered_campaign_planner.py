"""Cost-gated transport for the existing campaign planner contract.

No model, credential, or budget is provisioned by this module. The operator
must enable the dedicated planner flag, configure reviewed rates and cap,
and retain the existing per-shop budget RPC authorization. Every potentially
billable campaign request has one durable reservation keyed by campaign ID.
"""
from __future__ import annotations

import json
from decimal import Decimal
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ai_agents.feature2_llm import _positive_rate
from ai_agents.providers import FoundryUnavailable
from feature2_ai_budget_store import Feature2BudgetStore


FLAG = "RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER"
RATE_KEYS = ("RETAIL_FEATURE2_INPUT_USD_PER_MILLION",
             "RETAIL_FEATURE2_OUTPUT_USD_PER_MILLION",
             "RETAIL_FEATURE2_MAX_CALL_USD")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post_once(url, headers, body):
    with build_opener(NoRedirect()).open(Request(url, data=body, headers=headers,
                                                method="POST"), timeout=45) as result:
        raw = result.read(250001)
        if result.status != 200 or len(raw) > 250000:
            raise FoundryUnavailable("Invalid bounded provider response")
        return json.loads(raw)


class MeteredCampaignTransport:
    def __init__(self, provider, admin, row, env, transport=None):
        if env.get(FLAG) != "true" or not provider.configured:
            raise ValueError("Explicit metered campaign configuration required")
        self.input_rate, self.output_rate, self.cap = (
            _positive_rate(env.get(k)) for k in RATE_KEYS)
        if self.cap > Decimal("0.05") or len(provider.api_key) < 8:
            raise ValueError("Invalid campaign provider or USD cap")
        self.url = provider._url()
        self.model = provider.deployment
        self.budget = Feature2BudgetStore(admin)
        self.row = row
        self.transport = transport or post_once
        self.attempted = False

    def __call__(self, url, headers, body):
        if self.attempted:
            raise FoundryUnavailable("No retry of a potentially billed campaign call")
        self.attempted = True
        try:
            if url != self.url or not isinstance(body, bytes) or not 1 <= len(body) <= 32000:
                raise ValueError("Unexpected campaign transport request")
            payload = json.loads(body)
            output_bound = payload["max_tokens"]
            if (payload.get("model") != self.model or type(output_bound) is not int
                    or not 1 <= output_bound <= 4000
                    or payload.get("n", 1) != 1):
                raise ValueError("Unexpected model or output limit")
            # Same conservative UTF-8 envelope bound as Feature2 writer.
            input_bound = len(body) + 256
            amount = (input_bound*self.input_rate + output_bound*self.output_rate)/1_000_000
            if amount > self.cap:
                raise ValueError("Campaign exceeds approved cost cap")
            # Database independently validates subscription, actor and approved
            # shop budget. Duplicate campaign ID cannot reserve again.
            reservation = self.budget.reserve(
                shop_id=self.row["shop_id"], actor_id=self.row["created_by"],
                operation="campaign_copy", request_id=self.row["id"],
                max_cost_usd=amount)
            response = self.transport(url, headers, body)
            usage = response["usage"]
            p, c = usage["prompt_tokens"], usage["completion_tokens"]
            if (type(p) is not int or type(c) is not int
                    or not 1 <= p <= input_bound or not 1 <= c <= output_bound
                    or usage.get("total_tokens", p+c) != p+c):
                raise ValueError("Unverified provider token accounting")
            actual = (p*self.input_rate + c*self.output_rate)/1_000_000
            if actual > amount or actual > self.cap:
                raise ValueError("Provider usage exceeds reservation")
            self.budget.settle(reservation_id=reservation, actual_cost_usd=actual)
            return response
        except Exception:
            # A missing/uncertain reservation ACK prevents network access.
            # An uncertain transport/usage/settlement leaves the full cap held.
            # Convert even network errors to a non-retryable provider exception.
            raise FoundryUnavailable("Metered campaign call denied or uncertain; no replay") from None
