"""Source-only Task 5 orchestration for the existing retained DEV pair.

No executable entrypoint, credentials, release dispatch or
worker activation. A future protected runner must hold the shared fixture
lease, prove exclusive active planner ownership and exact zero-cost flags,
and supply a pinned signed transport. This module is not that proof.
"""
import json
import time
from urllib.error import HTTPError
from urllib.request import Request

import f4_reusable_dev_campaign as campaign
import p0249_retained_y1_campaign_parity as parity

require = campaign.require


def wait_for_draft(bearer, shop, prior, *, timeout_seconds=600,
                   now=time.monotonic, sleep=time.sleep):
    """Read-only exact campaign settlement before another guarded submit."""
    require(type(timeout_seconds) is int and 1 <= timeout_seconds <= 600,
            "INVALID_POLL_BUDGET")
    deadline = now() + timeout_seconds
    while now() < deadline:
        current = campaign.inspect_campaign(bearer, shop, prior["request"])
        require(current is not None and
                current["campaign_id"] == prior["campaign_id"] and
                current["request"] == prior["request"] and
                current["status"] in ("PLANNING", "DRAFT"),
                "SUBMITTED_CAMPAIGN_CHANGED")
        if current["status"] == "DRAFT":
            return current
        remaining = deadline - now()
        require(remaining > 0, "SAVED_CAMPAIGN_POLL_TIMEOUT")
        sleep(min(3, remaining))
    raise RuntimeError("SAVED_CAMPAIGN_POLL_TIMEOUT")


def submit_pair_once(subjects, *, authorize_new, post_campaign, serial_settlement=False):
    """Prepare both subjects before any mutation; recover existing campaigns.

    authorize_new(slot, shop, payload) must independently verify current
    protected readiness and an explicit one-shot submission grant; it must
    raise if unavailable. post_campaign(bearer, payload) must use only the
    approved DEV endpoint, no redirects or retries, and return (status, body).
    An uncertain acknowledgment aborts the entire batch. Never automatically
    rerun a batch with an uncertain POST; reconcile the durable inventory and
    obtain a new explicit grant if absence can be independently established.
    The existing v1 POST has no client idempotency key.
    """
    require(len(subjects) == 2 and {s[2] for s in subjects} == {"a", "b"},
            "TWO_RETAINED_SUBJECTS_REQUIRED")
    require(len({s[1]["id"] for s in subjects}) == 2 and
            len({s[1]["owner_user_id"] for s in subjects}) == 2,
            "DISTINCT_RETAINED_SUBJECTS_REQUIRED")
    require(subjects[0][0] != subjects[1][0], "DISTINCT_SIGNED_SESSIONS_REQUIRED")
    prepared = []
    for bearer, shop, slot, start_date in subjects:
        payload = campaign.prepare(bearer, shop, slot, start_date)
        current = campaign.inspect_campaign(bearer, shop, payload)
        prepared.append((bearer, shop, slot, payload, current))
    # A current reciprocal foreign shop check precedes every possible write.
    for i, (bearer, _, _, _, _) in enumerate(prepared):
        require(campaign.fixtures.read_shop(bearer, prepared[1-i][1]["id"]) == [],
                "FOREIGN_SHOP_VISIBLE")
    # The protected fixture-only lane uses the existing global idle/scope
    # guard before each new POST. Settle any existing in-flight fixture first.
    if serial_settlement and any(item[4] is None for item in prepared):
        prepared = [(bearer, shop, slot, payload,
                     wait_for_draft(bearer, shop, current)
                     if current is not None and current["status"] == "PLANNING" else current)
                    for bearer, shop, slot, payload, current in prepared]
    result = []
    for bearer, shop, slot, payload, current in prepared:
        if current is not None:
            result.append(current)
            continue
        authorize_new(slot, shop, payload)
        require(campaign.inspect_campaign(bearer, shop, payload) is None,
                "CAMPAIGN_INVENTORY_CHANGED_BEFORE_POST")
        # No automatic retry, no exception translation into an empty result.
        status, body = post_campaign(bearer, payload)
        require(status == 202 and isinstance(body, dict) and
                set(body) == {"campaign_id", "status"} and
                body["status"] == "PLANNING", "CAMPAIGN_ACK_UNVERIFIED")
        cid = campaign.fixtures.canonical(body["campaign_id"])
        confirmed = campaign.inspect_campaign(bearer, shop, payload)
        require(confirmed is not None and confirmed["campaign_id"] == cid and
                confirmed["request"] == payload, "CAMPAIGN_ACK_NOT_PERSISTED")
        result.append(wait_for_draft(bearer, shop, confirmed)
                      if serial_settlement else confirmed)
    require(result[0]["campaign_id"] != result[1]["campaign_id"],
            "DISTINCT_CAMPAIGNS_REQUIRED")
    return result


def post_y1_once(token, payload):
    """One real signed POST to the already-accepted fixed DEV Y1 origin.

    Only the guarded orchestration below should call this transport. No
    retry, redirect, fallback to Flex, or response-body logging.
    """
    require(isinstance(token, str) and 0 < len(token) <= 16384 and
            not any(ch in token for ch in "\r\n"), "INVALID_BEARER")
    campaign.CampaignBrief.from_dict(payload)
    request = Request(parity.ORIGINS[1] + "/api/campaigns",
                      data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
                      headers={"Authorization": "Bearer " + token,
                               "Content-Type": "application/json",
                               "Accept": "application/json",
                               "Cache-Control": "no-store"}, method="POST")
    start = time.monotonic()
    try:
        response = campaign.fixtures.helper.NO_REDIRECT_OPENER.open(
            request, timeout=parity.TIMEOUT)
    except HTTPError as exc:
        response = exc
    with response:
        require(response.geturl() == request.full_url, "HOSTED_REDIRECT_REFUSED")
        require(bool(response.headers.get("X-Request-ID")), "HOSTED_REQUEST_MARKER_MISSING")
        status = response.code
        raw = response.read(parity.MAX_BODY + 1)
    require(time.monotonic() - start < parity.TIMEOUT and
            len(raw) <= parity.MAX_BODY, "HOSTED_RESPONSE_BOUND_EXCEEDED")
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError):
        raise RuntimeError("HOSTED_JSON_INVALID") from None
    return status, body


def accept_y1_pair(subjects, submitted, *, timeout_seconds=600,
                   now=time.monotonic, sleep=time.sleep):
    """Read-only bounded polling, persisted draft and signed Y1 acceptance."""
    require(type(timeout_seconds) is int and 1 <= timeout_seconds <= 600,
            "INVALID_POLL_BUDGET")
    require(len(subjects) == len(submitted) == 2 and
            len({r["campaign_id"] for r in submitted}) == 2,
            "DISTINCT_SUBMITTED_CAMPAIGNS_REQUIRED")
    deadline = now() + timeout_seconds
    while True:
        statuses = []
        for (bearer, shop, _, _), prior in zip(subjects, submitted):
            require(now() < deadline, "SAVED_CAMPAIGN_POLL_TIMEOUT")
            current = campaign.inspect_campaign(bearer, shop, prior["request"])
            require(current is not None and
                    current["campaign_id"] == prior["campaign_id"] and
                    current["request"] == prior["request"],
                    "SUBMITTED_CAMPAIGN_CHANGED")
            statuses.append(current["status"])
        if statuses == ["DRAFT", "DRAFT"]:
            break
        require(all(state in ("PLANNING", "DRAFT") for state in statuses),
                "CAMPAIGN_NOT_RECOVERABLE")
        remaining = deadline - now()
        require(remaining > 0, "SAVED_CAMPAIGN_POLL_TIMEOUT")
        sleep(min(3, remaining))
    require(now() < deadline, "SAVED_CAMPAIGN_POLL_TIMEOUT")
    pair = campaign.read_saved_pair(subjects)
    require([r["campaign_id"] for r in pair] ==
            [r["campaign_id"] for r in submitted], "SAVED_PAIR_CHANGED")
    for i, (bearer, shop, _, _) in enumerate(subjects):
        token = parity.bearer_token(bearer, shop)
        cid = pair[i]["campaign_id"]
        expected = campaign.generate_campaign(
            campaign.CampaignBrief.from_dict(submitted[i]["request"]), campaign_id=cid)
        for credential, target, wanted in (
            (token, cid, (200, expected)),
            (token, pair[1-i]["campaign_id"], (404, {"error": "NOT_FOUND"})),
            (None, cid, (401, {"error": "UNAUTHORIZED"})),
            (parity.changed_signature(token), cid, (401, {"error": "UNAUTHORIZED"})),
        ):
            require(parity.read_campaign(parity.ORIGINS[1], target, credential) == wanted,
                    "SIGNED_Y1_CAMPAIGN_ACCEPTANCE_FAILED")
    return pair


def run_signed_pair(subjects, *, authorize_new):
    """Protected caller supplies the actual readiness and one-shot grant.

    Validate both retailer JWT shapes before any possible write. Real server
    JWT verification and RLS remain authoritative. No standalone execution.
    """
    require(len(subjects) == 2, "TWO_RETAINED_SUBJECTS_REQUIRED")
    by_shop = {shop["id"]: (bearer, shop) for bearer, shop, _, _ in subjects}
    require(len(by_shop) == 2, "DISTINCT_RETAINED_SUBJECTS_REQUIRED")
    tokens = [parity.bearer_token(bearer, shop) for bearer, shop in by_shop.values()]
    require(tokens[0] != tokens[1], "DISTINCT_SIGNED_SESSIONS_REQUIRED")

    def post(bearer, payload):
        expected, shop = by_shop[payload["shop_id"]]
        require(bearer == expected, "SIGNED_SUBMISSION_SCOPE_MISMATCH")
        return post_y1_once(parity.bearer_token(bearer, shop), payload)

    submitted = submit_pair_once(subjects, authorize_new=authorize_new, post_campaign=post,
                                 serial_settlement=True)
    return accept_y1_pair(subjects, submitted)
