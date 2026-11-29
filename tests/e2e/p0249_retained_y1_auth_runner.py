"""Protected retained-fixture authentication canary. No campaign or media writes."""
import os
import re
from contextlib import contextmanager
import secrets
import sys

import f4_reusable_dev_fixtures as fixtures
import p0249_retained_y1_campaign_parity as parity

CONFIRM = "YES-P0249-DEV-RETAINED-AUTH-ONLY"


SAFE_REASONS = frozenset({
    "EXACT_AUTH_TEST_CONFIRM_REQUIRED", "EXACT_REVIEWED_SOURCE_REQUIRED",
    "PROTECTED_DEV_GUARD", "MISSING_DEV_ADMIN_KEY", "RETAINED_PAIR_REQUIRED",
    "AUTH_IDENTITY_MISMATCH", "UNMARKED_OR_NONDEV_ACCOUNT_REFUSED",
    "AUTH_IDENTITY_CHANGED", "AUTH_INVENTORY_UNVERIFIABLE", "AUTH_INVENTORY_LIMIT",
    "AUTH_PAGINATION_INVALID", "DUPLICATE_FIXTURE_EMAIL", "INVALID_UUID",
    "LOGIN_NO_TOKEN", "LOGIN_WRONG_USER", "AUTH_DID_NOT_ISSUE_JWT",
    "AUTH_JWT_ROLE_WRONG", "AUTH_JWT_ISSUER_WRONG", "SIGNED_RETAILER_REQUIRED",
    "FIXTURE_TOKEN_SCOPE_OR_EXPIRY", "RETAINED_OWNER_SCOPE_REQUIRED",
    "FOREIGN_SHOP_VISIBLE", "FOREIGN_OR_INACTIVE_MEMBERSHIP_REFUSED",
    "UNEXPECTED_SHOP_MEMBERSHIPS", "SHOP_RLS_RESPONSE_INVALID",
    "DISTINCT_RETAINED_SUBJECTS_REQUIRED", "DISTINCT_SIGNED_SESSIONS_REQUIRED",
    "TWO_RETAINED_SUBJECTS_REQUIRED", "SIGNED_AUTH_PARITY_FAILED",
    "INCOMPLETE_AUTH_PROOF", "FIXTURE_SESSION_LOGOUT_FAILED",
})


def safe_reason(exc):
    # Never echo exception text from Azure/Supabase/HTTP transports.
    value = str(exc)
    if value in SAFE_REASONS:
        return value
    if re.fullmatch(r"DEV_TEST_UNEXPECTED_HTTP_[1-5][0-9]{2}_ON_(GET|POST|PUT)", value):
        return value
    return "UNCLASSIFIED_FAILURE"


@contextmanager
def stage(name, report):
    try:
        yield
    except Exception as exc:
        report("P0249_AUTH_STAGE=" + name + ":FAIL:" + safe_reason(exc))
        raise
    else:
        report("P0249_AUTH_STAGE=" + name + ":PASS")


def run(env, report=lambda _: None):
    with stage("PREFLIGHT", report):
        fixtures.require(env.get("RGAI_P0249_AUTH_CONFIRM") == CONFIRM,
                         "EXACT_AUTH_TEST_CONFIRM_REQUIRED")
        fixtures.require(env.get("RGAI_REVIEWED_MAIN_SHA") == env.get("GITHUB_SHA")
                         and bool(re.fullmatch(r"[0-9a-f]{40}", env.get("GITHUB_SHA", ""))),
                         "EXACT_REVIEWED_SOURCE_REQUIRED")
        key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    with stage("INVENTORY", report):
        existing = fixtures.inventory(key)
        fixtures.require(set(existing) == {email for _, email, _ in fixtures.ACCOUNTS}
                         and len(set(existing.values())) == 2, "RETAINED_PAIR_REQUIRED")
        for _, email, _ in fixtures.ACCOUNTS:
            uid = existing[email]
            fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
    subjects = []
    try:
        for slot, email, name in fixtures.ACCOUNTS:
            uid = existing[email]
            password = secrets.token_urlsafe(36)
            with stage("ROTATE_" + slot.upper(), report):
                fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
                fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                        data={"password": password}), email, uid)
            with stage("SIGN_IN_" + slot.upper(), report):
                bearer = fixtures.sign_in(email, password, uid)
                subjects.append((bearer, fixtures.expected_shop(slot, name, uid), slot, None))
        with stage("SIGNED_PROBES", report):
            result = parity.verify_auth_before_campaigns(subjects, report=report)
            fixtures.require(result == {"signed_not_found": 4, "invalid_denied": 8},
                             "INCOMPLETE_AUTH_PROOF")
    finally:
        primary_failed = sys.exc_info()[0] is not None
        cleanup_failed = False
        for i, (bearer, _, _, _) in enumerate(subjects):
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local", method="POST",
                                   expected=(200, 204))
            except Exception:
                cleanup_failed = True
                report("P0249_AUTH_LOGOUT_" + str(i + 1) + "=FAILED")
        if cleanup_failed and not primary_failed:
            raise RuntimeError("FIXTURE_SESSION_LOGOUT_FAILED")
    return result


if __name__ == "__main__":
    try:
        run(os.environ, report=lambda line: print(line, flush=True))
        # These live receipts are emitted exclusively by the executable entrypoint,
        # never by the mocked run() unit tests.
        print("P0249_RETAINED_SIGNED_AUTH=PASS_4_SIGNED_8_INVALID", flush=True)
        print("P0249_FULL_TASK3_ACCEPTANCE=false", flush=True)
    except Exception:
        print("P0249_RETAINED_SIGNED_AUTH=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
