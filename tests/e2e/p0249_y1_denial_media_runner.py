"""Protected live DEV Y1 API denial + retained private PNG readback.
No customer writes, valid campaign POST/PATCH, new users, queue calls or deploy.
"""
import os
import re
import secrets
import sys

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_media as media
import p0249_y1_api_denials as denials

CONFIRM = "YES-P0249-DEV-Y1-API-DENIALS-AND-MEDIA"


def verify_media(subjects):
    expected = [media.expected_metadata(shop) for _, shop, _, _ in subjects]
    for i, (bearer, shop, slot, _) in enumerate(subjects):
        rows = media.metadata(bearer, expected[i])
        fixtures.require(len(rows) == 1 and isinstance(rows[0], dict),
                         "OWNED_MEDIA_REQUIRED")
        aid = fixtures.canonical(rows[0].get("id"))
        fixtures.require(rows[0] == {"id": aid, **expected[i]},
                         "OWNED_MEDIA_METADATA_MISMATCH")
        fixtures.require(media.storage(bearer, expected[i]["object_path"]) ==
                         (200, media.png(slot)), "OWNED_MEDIA_BYTES_MISMATCH")
        fixtures.require(media.metadata(bearer, expected[1-i]) == [],
                         "FOREIGN_MEDIA_METADATA_VISIBLE")
        status, body = media.storage(bearer, expected[1-i]["object_path"])
        fixtures.require(status in (400, 403, 404) and body == b"",
                         "FOREIGN_MEDIA_BYTES_NOT_DENIED")
    return {"owned": 2, "foreign_denied": 2}


def run(env, report=lambda _: None):
    fixtures.require(env.get("RGAI_P0249_DENIAL_MEDIA_CONFIRM") == CONFIRM,
                     "EXACT_DENIAL_MEDIA_CONFIRM_REQUIRED")
    sha = env.get("GITHUB_SHA", "")
    fixtures.require(bool(re.fullmatch(r"[0-9a-f]{40}", sha)) and
                     sha == env.get("RGAI_REVIEWED_MAIN_SHA"),
                     "EXACT_REVIEWED_SOURCE_REQUIRED")
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    existing = fixtures.inventory(key)
    fixtures.require(set(existing) == {email for _, email, _ in fixtures.ACCOUNTS}
                     and len(set(existing.values())) == 2, "RETAINED_PAIR_REQUIRED")
    # Validate both dedicated accounts before either password is rotated.
    for _, email, _ in fixtures.ACCOUNTS:
        uid = existing[email]
        fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
    report("P0249_DENIAL_MEDIA_STAGE=INVENTORY:PASS")
    subjects = []
    sessions = []
    try:
        for slot, email, name in fixtures.ACCOUNTS:
            uid = existing[email]
            password = secrets.token_urlsafe(36)
            fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
            fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                    data={"password": password}), email, uid)
            bearer = fixtures.sign_in(email, password, uid)
            sessions.append(bearer)
            subjects.append((bearer, fixtures.expected_shop(slot, name, uid), slot, None))
        report("P0249_DENIAL_MEDIA_STAGE=SIGN_IN_PAIR:PASS")
        # Before any storage GET or Y1 probe prove both exact ordinary
        # signed owners and reciprocal shop denial. Run storage first so a
        # disabled poster route cannot suppress independent storage evidence.
        denials.validate_subjects(subjects)
        report("P0249_DENIAL_MEDIA_STAGE=SCOPE:PASS")
        storage = verify_media(subjects)
        fixtures.require(storage == {"owned": 2, "foreign_denied": 2},
                         "INCOMPLETE_MEDIA_PROOF")
        report("P0249_DENIAL_MEDIA_STAGE=PRIVATE_STORAGE:PASS")
        api = denials.verify_denials(subjects, report=report)
        fixtures.require(api == {"signed_missing_private": 8, "invalid_write_denied": 8},
                         "INCOMPLETE_Y1_DENIAL_PROOF")
        report("P0249_DENIAL_MEDIA_STAGE=Y1_API_DENIALS:PASS")
    finally:
        primary_failed = sys.exc_info()[0] is not None
        cleanup_failed = False
        for bearer in sessions:
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local", method="POST",
                                   expected=(200, 204))
            except Exception:
                cleanup_failed = True
                report("P0249_DENIAL_MEDIA_STAGE=LOGOUT:FAIL")
        if cleanup_failed and not primary_failed:
            raise RuntimeError("FIXTURE_SESSION_LOGOUT_FAILED")
    return {"api": api, "storage": storage}


if __name__ == "__main__":
    try:
        run(os.environ, report=lambda line: print(line, flush=True))
        print("P0249_Y1_INVALID_WRITE_DENIALS=PASS_8", flush=True)
        print("P0249_Y1_SIGNED_PRIVATE_ABSENCE=PASS_8", flush=True)
        print("P0249_DEV_SIGNED_PRIVATE_PNG_STORAGE=PASS_2_OWN_2_FOREIGN_DENIED", flush=True)
        print("P0249_FULL_TASK3_ACCEPTANCE=false", flush=True)
    except Exception:
        # No arbitrary exception text, JWT, credentials, paths or response bodies.
        print("P0249_Y1_DENIAL_MEDIA=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
