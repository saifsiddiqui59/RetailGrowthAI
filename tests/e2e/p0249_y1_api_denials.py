"""Worker-independent Y1 API denial checks for retained synthetic DEV sessions.

No executable entrypoint. Call only from a separately reviewed protected
runner; do not re-use the existing GET-only authorization for POST/PATCH.
Writes here have no valid credentials or valid payload. No retries.
"""
import json
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request

import p0249_retained_y1_campaign_parity as parity
import f4_reusable_dev_fixtures as fixtures

Y1 = parity.ORIGINS[1]
UNAUTHORIZED = (401, {"error": "UNAUTHORIZED"})
NOT_FOUND = (404, {"error": "NOT_FOUND"})


def _request(method, path, token):
    # Paths are constructed exclusively by verify_denials from canonical UUIDs.
    headers = {"Accept": "application/json", "Cache-Control": "no-store"}
    data = None
    if method in ("POST", "PATCH"):
        headers["Content-Type"] = "application/json"
        data = b"{}"
    if token is not None:
        fixtures.require(isinstance(token, str) and len(token) <= 16384
                         and not any(c in token for c in "\r\n"), "INVALID_BEARER")
        headers["Authorization"] = "Bearer " + token
    req = Request(Y1 + path, method=method, headers=headers, data=data)
    start = time.monotonic()
    try:
        response = fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=parity.TIMEOUT)
    except HTTPError as exc:
        response = exc
    with response:
        fixtures.require(response.geturl() == req.full_url and
                         bool(response.headers.get("X-Request-ID")), "HOSTED_RESPONSE_UNVERIFIED")
        status = response.code
        raw = response.read(parity.MAX_BODY + 1)
    fixtures.require(time.monotonic() - start < parity.TIMEOUT and
                     len(raw) <= parity.MAX_BODY, "HOSTED_RESPONSE_BOUND_EXCEEDED")
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError):
        raise RuntimeError("HOSTED_JSON_INVALID") from None
    return status, body


def validate_subjects(subjects):
    fixtures.require(len(subjects) == 2 and {s[2] for s in subjects} == {"a", "b"},
                     "TWO_RETAINED_SUBJECTS_REQUIRED")
    fixtures.require(len({s[1]["id"] for s in subjects}) == 2 and
                     len({s[1]["owner_user_id"] for s in subjects}) == 2,
                     "DISTINCT_RETAINED_SUBJECTS_REQUIRED")
    tokens = [parity.bearer_token(b, shop) for b, shop, _, _ in subjects]
    fixtures.require(tokens[0] != tokens[1], "DISTINCT_SIGNED_SESSIONS_REQUIRED")
    names = {s: name for s, _, name in fixtures.ACCOUNTS}
    for i, (bearer, shop, slot, _) in enumerate(subjects):
        fixtures.require(shop == fixtures.expected_shop(slot, names[slot], shop["owner_user_id"])
                         and fixtures.validate_memberships(bearer, shop["id"])
                         and fixtures.read_shop(bearer, shop["id"]) == [shop]
                         and fixtures.read_shop(bearer, subjects[1-i][1]["id"]) == [],
                         "RETAINED_OWNER_SCOPE_REQUIRED")
    return tokens


SAFE_ERRORS = frozenset({"NOT_FOUND", "UNAUTHORIZED", "POSTER_RENDER_NOT_CONFIGURED",
                         "RENDER_NOT_CONFIGURED", "SERVICE_NOT_CONFIGURED",
                         "INTERNAL_ERROR", "SERVICE_UNAVAILABLE", "INVALID_REQUEST",
                         "FORBIDDEN", "OUTPUT_NOT_READY", "OUTPUT_NOT_FOUND"})
SAFE_TRANSPORT = frozenset({"HOSTED_RESPONSE_UNVERIFIED", "HOSTED_RESPONSE_BOUND_EXCEEDED",
                            "HOSTED_JSON_INVALID", "INVALID_BEARER"})


def checked_probe(request, method, path, token, expected, label, report):
    # Only fixed route/credential labels, numeric HTTP status and allowlisted
    # public enum are reported. Never log UUIDs, JWT, URL, or response body.
    try:
        result = request(method, path, token)
    except (URLError, TimeoutError, OSError):
        report("P0249_Y1_DENIAL_PROBE=" + label + ":TRANSPORT_FAILURE")
        raise RuntimeError("Y1_PROBE_TRANSPORT_FAILURE") from None
    except Exception as exc:
        reason = str(exc) if str(exc) in SAFE_TRANSPORT else "UNCLASSIFIED"
        report("P0249_Y1_DENIAL_PROBE=" + label + ":" + reason)
        raise RuntimeError("Y1_PROBE_RESPONSE_UNVERIFIED") from None
    status, body = result if isinstance(result, tuple) and len(result) == 2 else (None, None)
    code = str(status) if type(status) is int and 100 <= status <= 599 else "UNKNOWN"
    error = body.get("error") if isinstance(body, dict) else None
    safe_error = error if isinstance(error, str) and error in SAFE_ERRORS else "OTHER"
    passed = result == expected
    report("P0249_Y1_DENIAL_PROBE=" + label + ":" +
           ("PASS" if passed else "FAIL") + ":HTTP_" + code + ":" + safe_error)
    fixtures.require(passed, "Y1_PROBE_EXPECTATION_FAILED")


def verify_denials(subjects, request=_request, report=lambda _: None):
    tokens = validate_subjects(subjects)
    report("P0249_Y1_DENIAL_SCOPE=PASS")
    counts = {"signed_missing_private": 0, "invalid_write_denied": 0}
    def absent(shop, kind):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, fixtures.MARK + ":y1-denial:" + kind + ":" + shop["id"]))
    # Prove both users' missing/modified credential write denials first.
    # Keep valid signed GET checks separate; no valid write token is sent.
    for i, (_, shop, slot, _) in enumerate(subjects):
        cid, day = absent(shop, "campaign"), absent(shop, "day")
        for method, path in (("POST", "/api/campaigns"),
                             ("PATCH", "/api/campaigns/" + cid + "/days/" + day)):
            for kind, token in (("MISSING", None), ("MODIFIED", parity.changed_signature(tokens[i]))):
                checked_probe(request, method, path, token, UNAUTHORIZED,
                              slot.upper() + ":" + method + ":" + kind, report)
                counts["invalid_write_denied"] += 1
    report("P0249_Y1_INVALID_WRITE_SUBCHECK=PASS_8")
    for i, (_, shop, slot, _) in enumerate(subjects):
        for kind, path in (("RENDER_STATUS", "/api/render-jobs/" + absent(shop, "render")),
                           ("RENDER_DOWNLOAD", "/api/render-jobs/" + absent(shop, "render") + "/download"),
                           ("POSTER_STATUS", "/api/poster-jobs/" + absent(shop, "poster")),
                           ("POSTER_DOWNLOAD", "/api/poster-jobs/" + absent(shop, "poster") + "/download")):
            checked_probe(request, "GET", path, tokens[i], NOT_FOUND,
                          slot.upper() + ":" + kind, report)
            counts["signed_missing_private"] += 1
    return counts
