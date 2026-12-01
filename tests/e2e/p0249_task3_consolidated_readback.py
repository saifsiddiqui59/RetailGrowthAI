"""Single protected retained pair sign-in for Task 3 partial live acceptance.

Explicit saved-write consent permits no-op PATCH of existing synthetic days.
No campaign POST, account creation, deployment or full acceptance claim.
"""
import os
import re
import secrets
import sys
from datetime import date

import f4_reusable_dev_fixtures as fixtures
import p0249_retained_y1_campaign_parity as parity
import p0249_y1_api_denials as denials
from p0249_y1_denial_media_runner import verify_media
import p0249_saved_write_ledger as saved_writes
import p0249_rendered_download_readback as rendered_downloads
import p0249_retained_revoked_viewer as revoked_viewer

CONFIRM = "YES-P0249-DEV-TASK3-TASK4"


def verify_checks(subjects, report, key=None, allow_patch=False, allow_revoke=False, submit_outputs=None):
    denials.validate_subjects(subjects)
    checks = (
        ("SIGNED_AUTH", lambda: parity.verify_auth_before_campaigns(subjects, report),
         {"signed_not_found": 4, "invalid_denied": 8}),
        ("PRIVATE_PNG", lambda: verify_media(subjects),
         {"owned": 2, "foreign_denied": 2}),
        ("API_DENIALS", lambda: denials.verify_denials(subjects, report=report),
         {"signed_missing_private": 8, "invalid_write_denied": 8}),
        ("SAVED_CAMPAIGNS", lambda: parity.verify_pair(subjects),
         {"own": 4, "foreign_denied": 4, "invalid_denied": 8}),
    )
    failed = []
    def record(label, check, expected):
        try:
            fixtures.require(check() == expected, "INCOMPLETE_PROOF")
        except Exception as exc:
            failed.append(label)
            report("P0249_TASK3_" + label + "=FAILED_OR_BLOCKED")
            # Fixed internal guard codes only (for example
            # ACTIVE_VIEWER_CAMPAIGN_UNVERIFIED); never messages or data.
            reason = str(exc)
            if re.fullmatch(r"[A-Z][A-Z0-9_]{2,80}", reason):
                report("P0249_TASK3_" + label + "_REASON=" + reason)
        else:
            report("P0249_TASK3_" + label + "=PASS")

    for label, check, expected in checks:
        record(label, check, expected)
    if key is not None:
        if allow_patch and failed:
            report("P0249_TASK3_SAVED_WRITE_LEDGER=BLOCKED_SECURITY_PREFLIGHT")
        else:
            record("SAVED_WRITE_LEDGER",
                   lambda: saved_writes.verify(subjects, key, allow_patch=allow_patch),
                   {"reservation_outbox": 2, "own_patch": 2 if allow_patch else 0,
                    "foreign_patch_denied": 2 if allow_patch else 0})
    if allow_revoke:
        if failed or key is None:
            failed.append("REVOKED_VIEWER")
            report("P0249_TASK3_REVOKED_VIEWER=BLOCKED_SECURITY_PREFLIGHT")
        else:
            record("REVOKED_VIEWER",
                   lambda: revoked_viewer.verify(subjects, consent=revoked_viewer.CONFIRM, report=report),
                   {"active_viewer": 1, "same_jwt_revoked_denial": 1, "cleaned": 1})
    if submit_outputs is not None:
        if failed or key is None or not allow_patch or not allow_revoke:
            failed.append("OUTPUT_SUBMISSION")
            report("P0249_TASK3_OUTPUT_SUBMISSION=BLOCKED_SECURITY_PREFLIGHT")
        else:
            record("OUTPUT_SUBMISSION", lambda: submit_outputs(subjects, key), {"renders": 2, "posters": 2})
    # Missing render outputs must not prevent an otherwise safe earlier
    # membership check, and no mutation follows an uncertain revoke.
    record("RENDERED_DOWNLOADS", lambda: rendered_downloads.verify(subjects),
           {"own_status": 4, "own_download": 4, "foreign_or_invalid_denials": 24})
    fixtures.require(not failed, "TASK3_READBACK_INCOMPLETE")


def run(env, report=lambda _: None, submit_outputs=None):
    sha = env.get("GITHUB_SHA", "")
    fixtures.require(env.get("RGAI_P0249_TASK3_TASK4_CONFIRM") == CONFIRM and
                     bool(re.fullmatch(r"[0-9a-f]{40}", sha)) and
                     sha == env.get("RGAI_REVIEWED_MAIN_SHA"), "EXACT_CONFIRM_AND_SHA_REQUIRED")
    allow_patch = env.get("RGAI_P0249_SAVED_WRITE_CONFIRM") == "YES-P0249-DEV-VERIFY-SAVED-WRITES"
    allow_revoke = env.get("RGAI_P0249_REVOKED_VIEWER_CONFIRM") == revoked_viewer.CONFIRM
    if allow_patch or allow_revoke:
        fixtures.require(env.get("GITHUB_RUN_ATTEMPT") == "1", "MUTATING_READBACK_NO_REPLAY")
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    existing = fixtures.inventory(key)
    fixtures.require(set(existing) == {email for _, email, _ in fixtures.ACCOUNTS}
                     and len(set(existing.values())) == 2, "RETAINED_PAIR_REQUIRED")
    for _, email, _ in fixtures.ACCOUNTS:
        uid = existing[email]
        fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
    sessions = []
    subjects = []
    try:
        for slot, email, name in fixtures.ACCOUNTS:
            uid = existing[email]
            password = secrets.token_urlsafe(36)
            fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
            fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                    data={"password": password}), email, uid)
            bearer = fixtures.sign_in(email, password, uid)
            sessions.append(bearer)
            # Existing request inspection reuses the persisted start date.
            subjects.append((bearer, fixtures.expected_shop(slot, name, uid),
                             slot, date.today().isoformat()))
        kwargs = {"key": key, "allow_patch": allow_patch, "allow_revoke": allow_revoke}
        if submit_outputs is not None:
            kwargs["submit_outputs"] = submit_outputs
        verify_checks(subjects, report, **kwargs)
    finally:
        primary_failed = sys.exc_info()[0] is not None
        cleanup_failed = False
        for bearer in sessions:
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local", method="POST",
                                   expected=(200, 204))
            except Exception:
                cleanup_failed = True
                report("P0249_TASK3_LOGOUT=FAILED")
        if cleanup_failed and not primary_failed:
            raise RuntimeError("FIXTURE_SESSION_LOGOUT_FAILED")


if __name__ == "__main__":
    try:
        run(os.environ, report=lambda line: print(line, flush=True))
        print("P0249_TASK3_CONSOLIDATED_READBACK=PASS", flush=True)
        print("P0249_FULL_TASK3_ACCEPTANCE=false", flush=True)
    except Exception:
        print("P0249_TASK3_CONSOLIDATED_READBACK=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
