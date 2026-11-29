"""Backend-only Feature2 model spend ledger facade.

No HTTP route exposes this to a browser. The caller MUST first verify the
signed JWT and shop OWNER/EDITOR role, then the SQL RPC independently checks
membership/subscription/approved cap under a serialized row lock.
"""
from decimal import Decimal, InvalidOperation, ROUND_UP
from uuid import UUID, uuid4
import json
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ai_agents.feature2_llm import _positive_rate
from ai_agents.providers import FoundryUnavailable

from tenant_store import StorageUnavailable, canonical_uuid


class Feature2BudgetStore:
    """Uses only the existing worker-only AdminStore service-role transport."""

    def __init__(self, admin):
        if admin is None or not callable(getattr(admin, "request", None)):
            raise TypeError("Trusted backend AdminStore required")
        self.admin = admin

    @staticmethod
    def _usd(amount, *, allow_zero=False):
        try:
            value = Decimal(str(amount))
            if (not value.is_finite() or value < 0
                or value > Decimal("0.05")
                or (not allow_zero and value == 0)):
                raise ValueError("USD amount outside conservative per-call cap")
            return str(value.quantize(Decimal("0.000001"), rounding=ROUND_UP))
        except (TypeError, InvalidOperation) as exc:
            raise ValueError("Invalid USD spend amount") from exc

    def reserve(self, *, shop_id: str, actor_id: str, operation: str,
                max_cost_usd: float, request_id: str | None = None,
                campaign_planner: bool = False) -> str:
        if operation not in ("prompt", "campaign_copy"):
            raise ValueError("Invalid AI operation")
        sid, uid = canonical_uuid(shop_id), canonical_uuid(actor_id)
        rid = canonical_uuid(request_id) if request_id is not None else str(uuid4())
        amt = self._usd(max_cost_usd)
        data = {"p_shop_id": sid, "p_actor_id": uid,
                "p_operation": operation, "p_upper_cost_usd": amt,
                "p_request_id": rid}
        path = "rpc/feature2_reserve_ai_budget"
        if campaign_planner:
            if operation != "campaign_copy" or request_id is None:
                raise ValueError("Explicit durable campaign identity required")
            path = "rpc/retail_credit_planner_reserve_ai_budget"
            del data["p_operation"]
        receipt = self.admin.request(path, method="POST", data=data)
        try:
            return canonical_uuid(receipt)
        except (ValueError, TypeError) as exc:
            # No automatic retry: DB could have committed even when an
            # acknowledgement is malformed or lost.
            raise StorageUnavailable("Cannot reconcile Feature2 AI budget reservation") from exc

    def settle(self, *, reservation_id: str, actual_cost_usd: float,
               credit_outcome: bool | None = None) -> None:
        receipt = canonical_uuid(reservation_id)
        amt = self._usd(actual_cost_usd, allow_zero=True)
        data = {"p_reservation_id": receipt, "p_actual_usd": amt}
        path = "rpc/feature2_settle_ai_budget"
        if credit_outcome is not None:
            if type(credit_outcome) is not bool:
                raise ValueError("Explicit credit outcome required")
            path = "rpc/retail_credit_feature2_settle"
            data["p_accepted"] = credit_outcome
        ok = self.admin.request(path, method="POST", data=data)
        if ok is not True:
            # Unsettled reservations conservatively count at their full cap.
            raise StorageUnavailable("AI charge settlement unconfirmed, hold full reservation")


# Legacy campaign transport: reuse existing budget module to preserve the
# reviewed maximum 120-member source package. No extra runtime module.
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
        self.credit_enabled = env.get("RETAIL_CREDIT_LEDGER_ENABLED") == "true"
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
                max_cost_usd=amount, campaign_planner=self.credit_enabled)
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
