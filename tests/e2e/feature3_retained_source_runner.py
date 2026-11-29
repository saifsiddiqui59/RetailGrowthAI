"""Protected retained DEV Feature3 read-only acceptance; no customer writes.
Only the existing two marked test credentials may be rotated, under the same
protected workflow concurrency group as the other retained fixture runners.
"""
import os
import re
import secrets
import sys

import f4_reusable_dev_fixtures as fixtures
import feature3_retained_source_pair as source

CONFIRM = "YES-F3-DEV-RETAINED-READ-ONLY"
EXPECTED = {"owned_metadata": 2, "foreign_denied": 4, "invalid_denied": 4,
            "owned_private_bytes": 2, "foreign_storage_denied": 2}


def run(env, report=lambda _: None):
    fixtures.require(env.get("RGAI_F3_RETAINED_CONFIRM") == CONFIRM,
                     "EXACT_F3_CONFIRM_REQUIRED")
    sha = env.get("GITHUB_SHA", "")
    fixtures.require(bool(re.fullmatch(r"[0-9a-f]{40}", sha)) and
                     sha == env.get("RGAI_REVIEWED_MAIN_SHA"),
                     "EXACT_REVIEWED_SOURCE_REQUIRED")
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    existing = fixtures.inventory(key)
    fixtures.require(set(existing) == {email for _, email, _ in fixtures.ACCOUNTS}
                     and len(set(existing.values())) == 2, "RETAINED_PAIR_REQUIRED")
    for _, email, _ in fixtures.ACCOUNTS:
        uid = existing[email]
        fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
    report("F3_RETAINED_INVENTORY=PASS")
    sessions, subjects = [], []
    try:
        for slot, email, name in fixtures.ACCOUNTS:
            uid = existing[email]
            fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
            password = secrets.token_urlsafe(36)
            fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                    data={"password": password}), email, uid)
            bearer = fixtures.sign_in(email, password, uid)
            sessions.append(bearer)
            subjects.append((bearer, fixtures.expected_shop(slot, name, uid), slot, None))
        report("F3_RETAINED_SIGN_IN_PAIR=PASS")
        result = source.verify_retained_feature3_sources(subjects)
        fixtures.require(result == EXPECTED, "INCOMPLETE_F3_SOURCE_PROOF")
    finally:
        primary_failed = sys.exc_info()[0] is not None
        cleanup_failed = False
        for bearer in sessions:
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local",
                                   method="POST", expected=(200, 204))
            except Exception:
                cleanup_failed = True
                report("F3_RETAINED_LOGOUT=FAILED")
        if cleanup_failed and not primary_failed:
            raise RuntimeError("FIXTURE_SESSION_LOGOUT_FAILED")
    return result


if __name__ == "__main__":
    try:
        run(os.environ, report=lambda line: print(line, flush=True))
        print("F3_RETAINED_SOURCE_METADATA=PASS_2_OWN_4_FOREIGN_4_INVALID", flush=True)
        print("F3_RETAINED_STORAGE=PASS_2_OWN_2_FOREIGN", flush=True)
        print("F3_HOSTED_FULL_ACCEPTANCE=false", flush=True)
    except Exception:
        print("F3_RETAINED_SOURCE_STORAGE=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
