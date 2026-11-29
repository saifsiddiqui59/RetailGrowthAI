"""Protected retained-fixture authentication canary. No campaign or media writes."""
import os
import secrets
import sys

import f4_reusable_dev_fixtures as fixtures
import p0249_retained_y1_campaign_parity as parity

CONFIRM = "YES-P0249-DEV-RETAINED-AUTH-ONLY"


def run(env):
    fixtures.require(env.get("RGAI_P0249_AUTH_CONFIRM") == CONFIRM,
                     "EXACT_AUTH_TEST_CONFIRM_REQUIRED")
    fixtures.require(env.get("RGAI_REVIEWED_MAIN_SHA") == env.get("GITHUB_SHA")
                     and len(env.get("GITHUB_SHA", "")) == 40,
                     "EXACT_REVIEWED_SOURCE_REQUIRED")
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    existing = fixtures.inventory(key)
    fixtures.require(set(existing) == {email for _, email, _ in fixtures.ACCOUNTS}
                     and len(set(existing.values())) == 2, "RETAINED_PAIR_REQUIRED")
    # Preflight both marked identities before either password rotation.
    for _, email, _ in fixtures.ACCOUNTS:
        uid = existing[email]
        fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
    subjects = []
    try:
        for slot, email, name in fixtures.ACCOUNTS:
            uid = existing[email]
            password = secrets.token_urlsafe(36)
            # Existing marked identities only; no call to create/provision.
            fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
            fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                    data={"password": password}), email, uid)
            bearer = fixtures.sign_in(email, password, uid)
            subjects.append((bearer, fixtures.expected_shop(slot, name, uid), slot, None))
        result = parity.verify_auth_before_campaigns(subjects)
        fixtures.require(result == {"signed_not_found": 4, "invalid_denied": 8},
                         "INCOMPLETE_AUTH_PROOF")
    finally:
        cleanup_failed = False
        for bearer, _, _, _ in subjects:
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local", method="POST",
                                   expected=(200, 204))
            except Exception:
                cleanup_failed = True
        fixtures.require(not cleanup_failed, "FIXTURE_SESSION_LOGOUT_FAILED")
    print("P0249_RETAINED_SIGNED_AUTH=PASS_4_SIGNED_8_INVALID", flush=True)
    print("P0249_FULL_TASK3_ACCEPTANCE=false", flush=True)


if __name__ == "__main__":
    try:
        run(os.environ)
    except Exception:
        print("P0249_RETAINED_SIGNED_AUTH=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
