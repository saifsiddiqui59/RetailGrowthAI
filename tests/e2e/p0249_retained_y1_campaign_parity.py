"""Read-only hosted Y1/Flex comparison for already-approved retained DEV fixtures.

No entrypoint, credentials provisioning, write API, queue dispatch or deployment.
Call only within an authorized protected runner after the 38-route acceptance
and separate saved-pair proof. Never print bearer tokens or campaign bodies.
"""
import json
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_campaign as campaign

ORIGINS = (
    "https://rgai-dev-functions-d4e5ddbd.azurewebsites.net",
    "https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net",
)
MAX_BODY = 1024 * 1024
FLEX_UNAVAILABLE = "FLEX_UNAVAILABLE"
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
    fixtures.require(marked, "HOSTED_REQUEST_MARKER_MISSING")
    fixtures.require(elapsed < TIMEOUT, "HOSTED_RESPONSE_TIMEOUT")
    fixtures.require(len(raw) <= MAX_BODY, "HOSTED_RESPONSE_TOO_LARGE")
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
        for origin in reversed(ORIGINS):
            for campaign_id, token, want, reason in (
                (cid, tokens[i], (200, expected), "OWN_CAMPAIGN_PARITY_FAILED"),
                (foreign, tokens[i], (404, {"error": "NOT_FOUND"}), "FOREIGN_CAMPAIGN_DENIAL_FAILED"),
                (cid, None, (401, {"error": "UNAUTHORIZED"}), "JWT_DENIAL_FAILED"),
                (cid, changed_signature(tokens[i]), (401, {"error": "UNAUTHORIZED"}), "JWT_DENIAL_FAILED"),
            ):
                try:
                    got = read_campaign(origin, campaign_id, token)
                except (URLError, TimeoutError, OSError):
                    # Only the retiring Flex gateway may be unreachable (#249).
                    fixtures.require(origin == ORIGINS[0], reason)
                    continue
                fixtures.require(got == want, reason)
        fixtures.require(campaign.inspect_campaign(bearer, shop, payload) == current,
                         "SAVED_DRAFT_CHANGED")
    return {"own": 4, "foreign_denied": 4, "invalid_denied": 8}

def auth_probe(origin, cid, token, expected, kind, report):
    host = "Y1" if origin == ORIGINS[1] else "FLEX"
    label = "P0249_AUTH_PROBE=" + host + ":" + kind + ":"
    try:
        status, body = read_campaign(origin, cid, token)
    except (URLError, TimeoutError, OSError):
        report(label + "TRANSPORT_FAILURE")
        return FLEX_UNAVAILABLE if host == "FLEX" else False
    except RuntimeError as exc:
        reason = str(exc)
        if reason not in {"HOSTED_REDIRECT_REFUSED", "HOSTED_REQUEST_MARKER_MISSING",
                          "HOSTED_RESPONSE_TIMEOUT", "HOSTED_RESPONSE_TOO_LARGE",
                          "HOSTED_JSON_INVALID"}:
            reason = "UNCLASSIFIED_FAILURE"
        report(label + reason)
        return False
    if type(status) is not int or not 100 <= status <= 599:
        report(label + "INVALID_STATUS")
        return False
    passed = (status, body) == expected
    report(label + ("PASS" if passed else "FAIL") + ":HTTP_" + str(status))
    return passed


def verify_auth_before_campaigns(subjects, report=lambda _: None):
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
    # Validate both shops before any host probe. No tenant identifiers in receipts.
    probes = []
    for i, (bearer, shop, slot, _) in enumerate(subjects):
        names = {s: name for s, _, name in fixtures.ACCOUNTS}
        fixtures.require(shop == fixtures.expected_shop(slot, names[slot], shop["owner_user_id"])
                         and fixtures.validate_memberships(bearer, shop["id"])
                         and fixtures.read_shop(bearer, shop["id"]) == [shop],
                         "RETAINED_OWNER_SCOPE_REQUIRED")
        fixtures.require(fixtures.read_shop(bearer, subjects[1-i][1]["id"]) == [],
                         "FOREIGN_SHOP_VISIBLE")
        cid = str(uuid.uuid5(uuid.NAMESPACE_URL, fixtures.MARK + ":absent-probe:" + shop["id"]))
        probes.append((cid, tokens[i]))
    # Check Y1 first even if the original Flex gateway is unhealthy. No retry
    # or replay. All 6 Y1 probes must pass. Flex is the host being retired
    # for its gateway outages (#249): an unreachable Flex probe is reported
    # and tolerated, but any wrong answer from Flex still fails.
    outcomes = []
    for origin in reversed(ORIGINS):
        for cid, token in probes:
            for kind, credential, expected in (
                ("SIGNED", token, (404, {"error": "NOT_FOUND"})),
                ("MISSING", None, (401, {"error": "UNAUTHORIZED"})),
                ("MODIFIED", changed_signature(token), (401, {"error": "UNAUTHORIZED"})),
            ):
                outcomes.append((origin, auth_probe(origin, cid, credential, expected, kind, report)))
    fixtures.require(len(outcomes) == 12, "SIGNED_AUTH_PARITY_FAILED")
    fixtures.require(all(ok is True for origin, ok in outcomes if origin == ORIGINS[1]),
                     "SIGNED_AUTH_PARITY_FAILED")
    fixtures.require(all(ok in (True, FLEX_UNAVAILABLE) for origin, ok in outcomes
                         if origin == ORIGINS[0]), "SIGNED_AUTH_PARITY_FAILED")
    return {"signed_not_found": 4, "invalid_denied": 8}
