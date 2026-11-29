"""Read-only hosted Y1/Flex comparison for already-approved retained DEV fixtures.

No entrypoint, credentials provisioning, write API, queue dispatch or deployment.
Call only within an authorized protected runner after the 38-route acceptance
and separate saved-pair proof. Never print bearer tokens or campaign bodies.
"""
import json
import time
import uuid
from urllib.error import HTTPError
from urllib.request import Request

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_campaign as campaign

ORIGINS = (
    "https://rgai-dev-functions-d4e5ddbd.azurewebsites.net",
    "https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net",
)
MAX_BODY = 1024 * 1024
TIMEOUT = 25


def read_campaign(origin, cid, token):
    fixtures.require(origin in ORIGINS, "UNAPPROVED_API_ORIGIN")
    cid = fixtures.canonical(cid)
    headers = {"Cache-Control": "no-store", "Accept": "application/json"}
    if token is not None:
        fixtures.require(isinstance(token, str) and len(token) <= 16384 and
                         all(c not in token for c in "\r\n"), "INVALID_BEARER")
        headers["Authorization"] = "Bearer " + token
    req = Request(origin + "/api/campaigns/" + cid, headers=headers, method="GET")
    start = time.monotonic()
    try:
        response = fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=TIMEOUT)
    except HTTPError as exc:
        response = exc
    with response:
        status = response.code
        fixtures.require(response.geturl() == req.full_url, "HOSTED_REDIRECT_REFUSED")
        marked = bool(response.headers.get("X-Request-ID"))
        raw = response.read(MAX_BODY + 1)
    elapsed = time.monotonic() - start
    fixtures.require(marked and elapsed < TIMEOUT and len(raw) <= MAX_BODY,
                     "HOSTED_RESPONSE_UNVERIFIED")
    try:
        body = json.loads(raw)
    except (UnicodeError, ValueError):
        raise RuntimeError("HOSTED_JSON_INVALID") from None
    return status, body


def changed_signature(token):
    parts = token.split(".")
    fixtures.require(len(parts) == 3 and all(parts), "INVALID_SIGNED_TOKEN")
    parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
    return ".".join(parts)


def bearer_token(bearer, shop):
    fixtures.require(set(bearer) == {"apikey", "Authorization"} and
                     bearer["apikey"] == fixtures.helper.PUBLIC and
                     bearer["Authorization"].startswith("Bearer "),
                     "SIGNED_RETAILER_REQUIRED")
    token = bearer["Authorization"][7:]
    claims = fixtures.helper.jwt_claims_for_local_shape_only(token)
    fixtures.require(claims.get("sub") == shop["owner_user_id"] and
                     claims.get("role") == "authenticated" and
                     type(claims.get("exp")) is int and
                     claims["exp"] > time.time() + 300,
                     "FIXTURE_TOKEN_SCOPE_OR_EXPIRY")
    return token


def verify_pair(subjects):
    """Check exact saved drafts plus reciprocal foreign and invalid JWT denial.

    Only GETs against two fixed DEV hosts; fixture prechecks are existing
    signed read-only contracts. Does not prove writes, revocation, private
    download, worker execution, or entire Task 3 acceptance.
    """
    fixtures.require(len(subjects) == 2, "TWO_SUBJECTS_REQUIRED")
    tokens = [bearer_token(bearer, shop) for bearer, shop, _, _ in subjects]
    fixtures.require(tokens[0] != tokens[1], "DISTINCT_SIGNED_SESSIONS_REQUIRED")
    pair = campaign.read_saved_pair(subjects)
    for i, (bearer, shop, slot, start_date) in enumerate(subjects):
        cid = pair[i]["campaign_id"]
        foreign = pair[1-i]["campaign_id"]
        payload = campaign.prepare(bearer, shop, slot, start_date)
        current = campaign.inspect_campaign(bearer, shop, payload)
        fixtures.require(current is not None and current["campaign_id"] == cid and
                         current["status"] == "DRAFT", "SAVED_DRAFT_CHANGED")
        expected = campaign.generate_campaign(
            campaign.CampaignBrief.from_dict(current["request"]), campaign_id=cid)
        for origin in ORIGINS:
            fixtures.require(read_campaign(origin, cid, tokens[i]) == (200, expected),
                             "OWN_CAMPAIGN_PARITY_FAILED")
            fixtures.require(read_campaign(origin, foreign, tokens[i]) ==
                             (404, {"error": "NOT_FOUND"}), "FOREIGN_CAMPAIGN_DENIAL_FAILED")
            for bad in (None, changed_signature(tokens[i])):
                fixtures.require(read_campaign(origin, cid, bad) ==
                                 (401, {"error": "UNAUTHORIZED"}), "JWT_DENIAL_FAILED")
        fixtures.require(campaign.inspect_campaign(bearer, shop, payload) == current,
                         "SAVED_DRAFT_CHANGED")
    return {"own": 4, "foreign_denied": 4, "invalid_denied": 8}

def verify_auth_before_campaigns(subjects):
    """Run signed authentication checks even before saved campaigns exist.

    Only exact retained shop owners; deterministic nonexistent campaign IDs
    derived from their own fixture shops. No account creation or changes.
    A valid JWT must reach RLS and return 404, not merely an anonymous 401.
    """
    fixtures.require(len(subjects) == 2 and {s[2] for s in subjects} == {"a", "b"},
                     "TWO_RETAINED_SUBJECTS_REQUIRED")
    fixtures.require(len({s[1]["owner_user_id"] for s in subjects}) == 2 and
                     len({s[1]["id"] for s in subjects}) == 2,
                     "DISTINCT_RETAINED_SUBJECTS_REQUIRED")
    tokens = [bearer_token(bearer, shop) for bearer, shop, _, _ in subjects]
    fixtures.require(tokens[0] != tokens[1], "DISTINCT_SIGNED_SESSIONS_REQUIRED")
    for i, (bearer, shop, slot, _) in enumerate(subjects):
        names = {s: name for s, _, name in fixtures.ACCOUNTS}
        fixtures.require(shop == fixtures.expected_shop(slot, names[slot], shop["owner_user_id"])
                         and fixtures.validate_memberships(bearer, shop["id"])
                         and fixtures.read_shop(bearer, shop["id"]) == [shop],
                         "RETAINED_OWNER_SCOPE_REQUIRED")
        fixtures.require(fixtures.read_shop(bearer, subjects[1-i][1]["id"]) == [],
                         "FOREIGN_SHOP_VISIBLE")
        cid = str(uuid.uuid5(uuid.NAMESPACE_URL, fixtures.MARK + ":absent-probe:" + shop["id"]))
        for origin in ORIGINS:
            fixtures.require(read_campaign(origin, cid, tokens[i]) ==
                             (404, {"error": "NOT_FOUND"}), "SIGNED_AUTH_NOT_VERIFIED")
            for bad in (None, changed_signature(tokens[i])):
                fixtures.require(read_campaign(origin, cid, bad) ==
                                 (401, {"error": "UNAUTHORIZED"}), "JWT_DENIAL_FAILED")
    return {"signed_not_found": 4, "invalid_denied": 8}
