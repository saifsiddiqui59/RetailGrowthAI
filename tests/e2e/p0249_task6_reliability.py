"""#249 Task 6: retained two-shop E2E and measured Y1 reliability (DEV only).

Protected manual runner. Reuses the reviewed Task 3 checks (signed auth,
private PNG, API denials, saved campaigns, revoked viewer, private render and
poster downloads), then adds:

* duplicate POSTs of the already-succeeded render and poster, which must
  return the same job and create nothing, while the foreign shop gets 404;
* two measured signed read windows on the served Y1 origin, separated by a
  240 s idle gap, reporting p50/p95/p99/max and counting any 5xx/503;
* a real expired-token check: the run keeps one access token per shop and
  probes after its exp claim passes.

No Azure call, no new campaign, render, poster or credit. Latency numbers are
reported as measured, never compared with an invented threshold; any 5xx or
gateway error fails the run.
"""
import json
import math
import os
import re
import secrets
import sys
import time
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.request import Request

import f4_reusable_dev_campaign as campaign
import f4_reusable_dev_fixtures as fixtures
import p0249_retained_y1_campaign_parity as parity
import p0249_y1_api_denials as denials
import p0249_rendered_download_readback as downloads
import p0249_task3_consolidated_readback as task3

CONFIRM = "YES-P0249-DEV-TASK6-TWO-SHOP-RELIABILITY"
PRESET = "instagram_reel_30s"
ROUNDS = 30
PACE_SECONDS = 0.2
IDLE_SECONDS = 240
EXPIRY_GRACE_SECONDS = 20
MAX_EXPIRY_WAIT_SECONDS = 3700


def require(ok, reason):
    fixtures.require(ok, reason)


def percentile(values, q):
    """Nearest-rank percentile over measured values (no interpolation)."""
    require(values, "LATENCY_SAMPLES_REQUIRED")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


def summary(samples):
    ms = [s["ms"] for s in samples]
    return {"n": len(ms), "p50": round(percentile(ms, 50)), "p95": round(percentile(ms, 95)),
            "p99": round(percentile(ms, 99)), "max": round(max(ms)),
            "5xx": sum(1 for s in samples if s["status"] >= 500),
            "503": sum(1 for s in samples if s["status"] == 503),
            "transport": sum(1 for s in samples if s["status"] == 0)}


def timed_get(path, token, clock=time.monotonic):
    """One signed GET on the Y1 origin; status 0 means a transport failure."""
    req = Request(denials.Y1 + path, method="GET", headers={
        "Authorization": "Bearer " + token, "Accept": "application/json",
        "Cache-Control": "no-store"})
    start = clock()
    try:
        res = fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=parity.TIMEOUT)
    except HTTPError as exc:
        res = exc
    except (URLError, TimeoutError, OSError):
        return 0, None, (clock() - start) * 1000
    with res:
        raw = res.read(parity.MAX_BODY + 1)
        status = res.code
        same = res.geturl() == req.full_url
    elapsed = (clock() - start) * 1000
    require(same, "HOSTED_RESPONSE_REDIRECTED")
    try:
        body = json.loads(raw) if len(raw) <= parity.MAX_BODY else None
    except (ValueError, UnicodeError):
        body = None
    return status, body, elapsed


def targets(subjects):
    """Exact retained signed read routes and their expected bodies per shop."""
    pair = campaign.read_saved_pair(subjects)
    tokens = denials.validate_subjects(subjects)
    out = []
    for i, (bearer, shop, _, _) in enumerate(subjects):
        saved = pair[i]
        rjid, _, _, _, rstatus = downloads.inventory(bearer, shop, saved, "render")
        pjid, _, _, _, pstatus = downloads.inventory(bearer, shop, saved, "poster")
        cid, did = fixtures.canonical(saved["campaign_id"]), fixtures.canonical(saved["day_id"])
        out.append({"token": tokens[i], "shop": i, "campaign_id": cid, "day_id": did,
                    "render_job": rjid, "poster_job": pjid,
                    "poster_id": pstatus["poster_id"], "routes": (
                        ("campaign", "/api/campaigns/" + cid, None),
                        ("day_posters", "/api/campaigns/" + cid + "/days/" + did + "/posters", None),
                        ("poster_draft", "/api/poster-drafts/" + pstatus["poster_id"], None),
                        ("render_status", "/api/render-jobs/" + rjid, rstatus),
                        ("poster_status", "/api/poster-jobs/" + pjid, pstatus))})
    return out


def duplicates(subjects, plan, send):
    """Re-POST the succeeded render and poster: same job, nothing new."""
    tokens = denials.validate_subjects(subjects)
    for t in plan:
        i = t["shop"]
        render_path = "/api/campaigns/" + t["campaign_id"] + "/renders"
        body = {"day_id": t["day_id"], "preset": PRESET}
        require(send(render_path, tokens[1 - i], body) == denials.NOT_FOUND,
                "FOREIGN_DUPLICATE_RENDER_NOT_DENIED")
        require(send(render_path, tokens[i], body) ==
                (200, {"job_id": t["render_job"], "status": "SUCCEEDED"}),
                "DUPLICATE_RENDER_NOT_IDEMPOTENT")
        poster_path = "/api/poster-drafts/" + t["poster_id"] + "/renders"
        require(send(poster_path, tokens[1 - i], {}) == denials.NOT_FOUND,
                "FOREIGN_DUPLICATE_POSTER_NOT_DENIED")
        code, reply = send(poster_path, tokens[i], {})
        require(code == 202 and isinstance(reply, dict)
                and reply.get("job_id") == t["poster_job"], "DUPLICATE_POSTER_NOT_IDEMPOTENT")
    # Inventory again: still exactly one SUCCEEDED render and poster job per shop.
    again = targets(subjects)
    require([(t["render_job"], t["poster_job"]) for t in again] ==
            [(t["render_job"], t["poster_job"]) for t in plan], "DUPLICATE_CREATED_NEW_JOB")
    return {"duplicate_same_job": 4, "foreign_duplicate_denied": 4}


def window(plan, get=timed_get, sleep=time.sleep, rounds=ROUNDS):
    samples = []
    for _ in range(rounds):
        for t in plan:
            for name, path, expected in t["routes"]:
                status, body, ms = get(path, t["token"])
                samples.append({"route": name, "status": status, "ms": ms,
                                "ok": status == 200 and (expected is None or body == expected)})
                sleep(PACE_SECONDS)
    return samples


def measure(plan, report, get=timed_get, sleep=time.sleep, rounds=ROUNDS):
    warm = window(plan, get, sleep, rounds)
    sleep(IDLE_SECONDS)
    first = window(plan, get, sleep, 1)
    after = window(plan, get, sleep, rounds)
    result = {}
    for label, samples in (("warm", warm), ("post_idle_first", first),
                           ("post_idle", after), ("all", warm + first + after)):
        result[label] = summary(samples)
        report("P0249_TASK6_LATENCY_" + label.upper() + "=" +
               json.dumps(result[label], sort_keys=True, separators=(",", ":")))
    everything = warm + first + after
    for route in sorted({s["route"] for s in everything}):
        report("P0249_TASK6_ROUTE_" + route.upper() + "=" + json.dumps(
            summary([s for s in everything if s["route"] == route]),
            sort_keys=True, separators=(",", ":")))
    require(result["all"]["5xx"] == 0 and result["all"]["transport"] == 0,
            "TASK6_GATEWAY_OR_TRANSPORT_ERRORS")
    require(all(s["ok"] for s in everything), "TASK6_SIGNED_READ_MISMATCH")
    return result


def token_exp(token):
    claims = fixtures.helper.jwt_claims_for_local_shape_only(token)
    exp = claims.get("exp")
    require(type(exp) is int, "TOKEN_EXP_REQUIRED")
    return exp


def expired(plan, report, get=timed_get, sleep=time.sleep, now=time.time):
    """Wait until both kept access tokens are past exp, then require 401."""
    deadline = max(token_exp(t["token"]) for t in plan) + EXPIRY_GRACE_SECONDS
    wait = deadline - now()
    require(wait <= MAX_EXPIRY_WAIT_SECONDS, "TOKEN_LIFETIME_UNBOUNDED")
    if wait > 0:
        report("P0249_TASK6_EXPIRY_WAIT_SECONDS=" + str(int(wait)))
        sleep(wait)
    denied = 0
    for t in plan:
        for name, path, _ in t["routes"]:
            status, body, _ = get(path, t["token"])
            require((status, body) == denials.UNAUTHORIZED, "EXPIRED_TOKEN_NOT_DENIED")
            denied += 1
    return {"expired_denied": denied}


def signed_pair(env, report):
    """Sign in the two retained synthetic owners (same pattern as Task 3)."""
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    existing = fixtures.inventory(key)
    require(set(existing) == {email for _, email, _ in fixtures.ACCOUNTS}
            and len(set(existing.values())) == 2, "RETAINED_PAIR_REQUIRED")
    sessions, subjects = [], []
    for slot, email, name in fixtures.ACCOUNTS:
        uid = existing[email]
        fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
        password = secrets.token_urlsafe(36)
        fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                data={"password": password}), email, uid)
        bearer = fixtures.sign_in(email, password, uid)
        sessions.append(bearer)
        subjects.append((bearer, fixtures.expected_shop(slot, name, uid), slot,
                         date.today().isoformat()))
    return key, sessions, subjects


def run(env, report=print, send=None, get=timed_get, sleep=time.sleep):
    sha = env.get("GITHUB_SHA", "")
    require(env.get("RGAI_P0249_TASK6_CONFIRM") == CONFIRM
            and bool(re.fullmatch(r"[0-9a-f]{40}", sha))
            and sha == env.get("RGAI_REVIEWED_MAIN_SHA")
            and env.get("GITHUB_RUN_ATTEMPT") == "1", "EXACT_CONFIRM_SHA_AND_FIRST_ATTEMPT")
    if send is None:
        import p0249_retained_output_acceptance as output
        send = output.post
    key, sessions, subjects = signed_pair(env, report)
    try:
        # Reviewed Task 3 functional and security checks, read-only saved writes.
        task3.verify_checks(subjects, report, key=key, allow_patch=False, allow_revoke=True)
        plan = targets(subjects)
        report("P0249_TASK6_DUPLICATES=" + json.dumps(duplicates(subjects, plan, send),
                                                      sort_keys=True))
        measure(plan, report, get, sleep)
        report("P0249_TASK6_EXPIRED=" + json.dumps(expired(plan, report, get, sleep),
                                                   sort_keys=True))
    finally:
        # Access tokens are expired by now; local logout may be refused, and
        # a refused logout leaves only an already-expired access token.
        for bearer in sessions:
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local", method="POST",
                                   expected=(200, 204, 401, 403))
            except Exception:
                report("P0249_TASK6_LOGOUT=UNCERTAIN")
    return {"task3_checks": "PASS", "duplicates": 4, "expired_denied": 10}


if __name__ == "__main__":
    out = lambda line: print(line, flush=True)
    try:
        run(os.environ, report=out)
        out("P0249_TASK6_TWO_SHOP_E2E_AND_RELIABILITY=PASS")
    except Exception as exc:
        reason = str(exc)
        if re.fullmatch(r"[A-Z][A-Z0-9_]{2,80}", reason):
            print("P0249_TASK6_REASON=" + reason, file=sys.stderr, flush=True)
        print("P0249_TASK6_TWO_SHOP_E2E_AND_RELIABILITY=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
