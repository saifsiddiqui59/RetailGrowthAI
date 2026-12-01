#!/usr/bin/env python3
"""Feature 1 hosted DEV credit acceptance across the two retained test shops.

Read-only for credits: no reservation, grant, rate change, job, paid model or
GPU call. Uses only the marked reusable DEV fixture identities and normal
signed sessions (publishable key + user JWT), so every RLS/ROOT check applies.
Run only after the protected credit migration and the 1,000-credit pilot.
"""
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import f4_reusable_dev_fixtures as fx  # noqa: E402

CONFIRM = "OWNER-AUTHORIZED-F1-CREDIT-ACCEPTANCE"
DENIED = (400, 401, 403, 404)
OP = "campaign"


def guard(env):
    fx.require(env.get("GITHUB_ACTIONS") == "true"
               and env.get("GITHUB_REPOSITORY") == "saifsiddiqui59/RetailGrowthAI"
               and env.get("GITHUB_REF") == "refs/heads/main"
               and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
               and env.get("RGAI_F1_CREDIT_ACCEPTANCE_CONFIRM") == CONFIRM
               and env.get("RGAI_DEV_PUBLISHABLE_KEY") == fx.helper.PUBLIC,
               "PROTECTED_DEV_GUARD")
    pilot = env.get("CREDIT_APPROVED_SHOP", "")
    fx.require(str(uuid.UUID(pilot)) == pilot, "PILOT_SHOP_UNSET")
    key = env.get("RGAI_DEV_SERVICE_KEY", "")
    fx.require(len(key) >= 40, "MISSING_DEV_ADMIN_KEY")
    fx.helper.admin_headers(key)
    return key, pilot


def rpc(bearer, name, body, expected=(200,)):
    return fx.helper.request(fx.helper.SUPABASE + "/rest/v1/rpc/" + name, method="POST",
                             data=body, headers=bearer, expected=expected, timeout=25)[1]


def check_enabled_summary(v, shop):
    fx.require(isinstance(v, dict) and v.get("shop_id") == shop and v.get("enabled") is True,
               "PILOT_SUMMARY_NOT_ENABLED")
    for k in ("allowance", "balance"):
        fx.require(type(v.get(k)) is int and v[k] >= 0, "PILOT_SUMMARY_INVALID")
    fx.require(v["allowance"] == 1000, "PILOT_ALLOWANCE_NOT_1000")
    grants = v.get("grants")
    fx.require(isinstance(grants, list) and all(isinstance(g, dict) and type(g.get("amount")) is int
               and g["amount"] > 0 for g in grants), "PILOT_GRANTS_INVALID")
    fx.require(v["balance"] <= v["allowance"] + sum(g["amount"] for g in grants), "PILOT_BALANCE_EXCEEDS_ALLOCATION")


def check_disabled_summary(v, shop):
    fx.require(isinstance(v, dict) and v.get("shop_id") == shop and v.get("enabled") is False
               and v.get("balance") is None, "NON_PILOT_SHOP_NOT_DISABLED")


def check_estimate(v, shop, enabled):
    fx.require(isinstance(v, dict) and v.get("shop_id") == shop and v.get("operation") == OP
               and v.get("enabled") is enabled, "ESTIMATE_STATE_WRONG")
    if enabled:
        fx.require(type(v.get("credits")) is int and v["credits"] > 0, "ESTIMATE_MISSING")
    else:
        fx.require(v.get("credits") is None, "DISABLED_ESTIMATE_EXPOSED_RATE")


def run(subjects, pilot):
    """subjects: [(bearer, shop_id, uid)] for the two distinct fixture owners."""
    shops = [s for _, s, _ in subjects]
    fx.require(len(set(shops)) == 2 and pilot in shops, "PILOT_NOT_A_RETAINED_FIXTURE_SHOP")
    results = []
    for i, (bearer, own, uid) in enumerate(subjects):
        foreign = subjects[1 - i][1]
        enabled = own == pilot
        summary = rpc(bearer, "retail_credit_owner_summary", {"p_shop": own})
        (check_enabled_summary if enabled else check_disabled_summary)(summary, own)
        check_estimate(rpc(bearer, "retail_credit_estimate", {"p_shop": own, "p_operation": OP}), own, enabled)
        # Cross-tenant and privilege boundaries must refuse, never return data.
        rpc(bearer, "retail_credit_owner_summary", {"p_shop": foreign}, DENIED)
        rpc(bearer, "retail_credit_estimate", {"p_shop": foreign, "p_operation": OP}, DENIED)
        rpc(bearer, "retail_credit_admin_summary", {"p_shop": own}, DENIED)
        rpc(bearer, "retail_credit_admin_watch", {"p_hold_hours": 24}, DENIED)
        rpc(bearer, "retail_credit_reserve", {"p_shop": own, "p_actor": uid, "p_operation": OP,
                                              "p_job": str(uuid.uuid4()), "p_quantity": 1}, DENIED)
        rpc(bearer, "retail_credit_admin_grant", {"p_shop": own, "p_request": str(uuid.uuid4()),
            "p_amount": 1, "p_reason": "acceptance must be denied", "p_expected_period_start": "2026-01-01T00:00:00Z"}, DENIED)
        after = rpc(bearer, "retail_credit_owner_summary", {"p_shop": own})
        if enabled:
            fx.require(after.get("balance") == summary["balance"], "BALANCE_CHANGED_DURING_READ_ONLY_RUN")
        results.append(("PILOT" if enabled else "CONTROL", summary.get("balance")))
    return results


def main():
    key, pilot = guard(os.environ)
    existing = fx.inventory(key)
    subjects = []
    for slot, email, name in fx.ACCOUNTS:
        fx.require(email in existing, "RETAINED_FIXTURE_ACCOUNT_MISSING")
        uid, bearer = fx.provision(key, existing, email)
        expected = fx.expected_shop(slot, name, uid)
        fx.require(fx.validate_memberships(bearer, expected["id"])
                   and fx.read_shop(bearer, expected["id"]) == [expected], "RETAINED_FIXTURE_SHOP_MISSING")
        subjects.append((bearer, expected["id"], uid))
    for label, balance in run(subjects, pilot):
        print("F1_CREDIT_" + label + "=PASS" + ("" if balance is None else " balance=" + str(balance)), flush=True)
    print("F1_CREDIT_TWO_SHOP_ACCEPTANCE=PASS (read-only; no reservation, grant, job or paid call)", flush=True)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print("F1_CREDIT_TWO_SHOP_ACCEPTANCE=FAILED " + str(exc)[:80], file=sys.stderr)
        raise SystemExit(2) from None
