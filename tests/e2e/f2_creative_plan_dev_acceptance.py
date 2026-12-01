"""Feature 2 creative plan: signed two-shop acceptance on the live Y1 origin (DEV only).

Signs in the two retained synthetic owners (same pattern as #249 Task 6), reads
their saved campaign days, and checks GET /creative-plan returns a valid,
tenant-bound DRAFT plan, while foreign and unsigned reads are denied.
Read only: creates no campaign, render, poster, credit or AI call.
"""
import json
import os
import re
import sys
import time

from ai_agents.feature2_creative_plan import validate_creative_plan

import f4_reusable_dev_campaign as campaign
import f4_reusable_dev_fixtures as fixtures
import p0249_task6_reliability as t6
import p0249_y1_api_denials as denials

CONFIRM = "YES-F2-DEV-CREATIVE-PLAN-ENABLE"
WARM_SECONDS = 240


def path(saved):
    return ("/api/campaigns/" + fixtures.canonical(saved["campaign_id"]) + "/days/"
            + fixtures.canonical(saved["day_id"]) + "/creative-plan")


def wait_enabled(route, token, get=t6.timed_get, sleep=time.sleep, now=time.monotonic):
    """The setting restarts Y1: wait while the route still reports disabled or 5xx."""
    deadline = now() + WARM_SECONDS
    while True:
        status, body, _ = get(route, token)
        if status == 200 or now() > deadline:
            return status, body
        t6.require(status in (0, 502, 503, 504), "CREATIVE_PLAN_HTTP_%d" % status)
        sleep(10)


def check(plan, shop, saved):
    plan = validate_creative_plan(plan)
    src = plan["source"]
    t6.require(src["shop_id"] == shop["id"]
               and src["campaign_id"] == fixtures.canonical(saved["campaign_id"])
               and src["day_id"] == fixtures.canonical(saved["day_id"]), "PLAN_NOT_TENANT_BOUND")
    review = plan["review"]
    t6.require(review["state"] == "DRAFT" and review["can_publish"] is False
               and review["gpu_enabled"] is False, "PLAN_NOT_REVIEW_ONLY_DRAFT")
    return plan["plan_sha256"]


def run(env, report=print, get=t6.timed_get, sleep=time.sleep):
    sha = env.get("GITHUB_SHA", "")
    t6.require(env.get("RGAI_F2_PLAN_CONFIRM") == CONFIRM
               and bool(re.fullmatch(r"[0-9a-f]{40}", sha))
               and sha == env.get("RGAI_REVIEWED_MAIN_SHA"), "EXACT_CONFIRM_AND_SHA")
    _, sessions, subjects = t6.signed_pair(env, report)
    try:
        pair = campaign.read_saved_pair(subjects)
        tokens = denials.validate_subjects(subjects)
        out = []
        for i, (_, shop, _, _) in enumerate(subjects):
            route = path(pair[i])
            status, body = wait_enabled(route, tokens[i], get, sleep)
            t6.require(status == 200 and isinstance(body, dict), "CREATIVE_PLAN_HTTP_%d" % status)
            digest = check(body.get("plan"), shop, pair[i])
            t6.require(get(route, tokens[1 - i])[0] == 404, "FOREIGN_PLAN_NOT_DENIED")
            t6.require(get(route, "")[0] == 401, "UNSIGNED_PLAN_NOT_DENIED")
            out.append({"shop": "ab"[i], "plan_sha256": digest[:12]})
        report("F2_CREATIVE_PLAN_DEV=" + json.dumps(out, sort_keys=True))
        return out
    finally:
        for bearer in sessions:
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local", method="POST",
                                   expected=(200, 204, 401, 403))
            except Exception:
                report("F2_CREATIVE_PLAN_LOGOUT=UNCERTAIN")


if __name__ == "__main__":
    try:
        run(os.environ, report=lambda line: print(line, flush=True))
        print("F2_CREATIVE_PLAN_DEV_ACCEPTANCE=PASS", flush=True)
    except Exception as exc:
        reason = str(exc)
        if re.fullmatch(r"[A-Z][A-Z0-9_]{2,80}", reason):
            print("F2_CREATIVE_PLAN_REASON=" + reason, file=sys.stderr, flush=True)
        print("F2_CREATIVE_PLAN_DEV_ACCEPTANCE=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
