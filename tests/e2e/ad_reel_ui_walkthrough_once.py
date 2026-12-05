#!/usr/bin/env python3
"""Make one ad reel on DEV the way a shop owner does: in a real browser.

The only scripted parts are the test set-up a person would not need: a fresh
random password for the retained synthetic owner of Synthetic Boutique A
(credit pilot shop) and downloading the CC0 test photo to "the computer".
Everything else (sign in, upload, Create a reel, pick photo, type the line,
choose voice, press "Make my ad reel", wait, play, Download MP4) is clicked
and typed in the live website by Playwright (frontend/e2e/ad-reel-ui-walkthrough.mjs).
The reel itself is made by the normal 5-minute scheduled worker, not started
by hand. Prints step names and numbers only; never passwords or tokens.
"""
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import f4_reusable_dev_fixtures as fixtures
from ad_reel_dev_walkthrough_once import LINE, PHOTO_PAGE, fetch_test_photo

ROOT = Path(__file__).resolve().parents[2]
CONFIRM = "YES-RGAI-DEV-AD-REEL-UI"


def owner_login(env):
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    pilot = fixtures.canonical(env.get("RGAI_PILOT_SHOP_ID", ""))
    existing = fixtures.inventory(key)
    for slot, email, name in fixtures.ACCOUNTS:
        uid = existing.get(email)
        if uid and fixtures.canonical(fixtures.expected_shop(slot, name, uid)["id"]) == pilot:
            fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
            password = secrets.token_urlsafe(36)
            fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT", data={"password": password}), email, uid)
            return pilot, email, password
    raise RuntimeError("PILOT_SHOP_OWNER_NOT_FOUND")


def main():
    env = dict(os.environ)
    if env.get("RGAI_AD_REEL_UI_CONFIRM") != CONFIRM:
        raise RuntimeError("CONFIRM_REQUIRED")
    shop, email, password = owner_login(env)
    print("AD_REEL_UI_STEP set_up=scripted (fresh password for the test owner, test photo saved to disk)", flush=True)
    with tempfile.TemporaryDirectory() as d:
        photo = Path(d) / "festive-outfit.jpg"
        photo.write_bytes(fetch_test_photo())
        out = Path(d) / "ad-reel.mp4"
        child = {k: env[k] for k in ("PATH", "HOME", "TMPDIR") if env.get(k)}
        child.update({
            "RGAI_AD_REEL_UI_CONFIRM": CONFIRM, "RGAI_UI_SHOP_ID": shop, "RGAI_UI_EMAIL": email,
            "RGAI_UI_PASSWORD": password, "RGAI_UI_PHOTO_PATH": str(photo), "RGAI_UI_LICENSE_URL": PHOTO_PAGE,
            "RGAI_UI_LINE": LINE, "RGAI_UI_DOWNLOAD_PATH": str(out),
        })
        # The child gets no service-role key; it only knows the owner login.
        result = subprocess.run(["node", "e2e/ad-reel-ui-walkthrough.mjs"], cwd=ROOT / "frontend", env=child,
                                capture_output=True, text=True, timeout=65 * 60, check=False)
        for line in result.stdout.splitlines():
            if line.startswith("AD_REEL_UI"):
                print(line.replace(password, "<password>"), flush=True)
        if result.returncode != 0 or "AD_REEL_UI=PASS" not in result.stdout:
            print("AD_REEL_UI_WALKTHROUGH=FAIL")
            return 1
        probe = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-count_frames", "-show_entries",
             "stream=codec_type,width,height,r_frame_rate,nb_read_frames,duration", "-of", "json", str(out)],
            capture_output=True, text=True, check=True).stdout)
        streams = [{k: s.get(k) for k in ("codec_type", "width", "height", "r_frame_rate", "nb_read_frames", "duration")}
                   for s in probe["streams"]]
        print("AD_REEL_UI_DOWNLOADED_FILE=" + json.dumps({"bytes": out.stat().st_size, "streams": streams}))
    print("AD_REEL_UI_WALKTHROUGH=PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - print only the category
        print("AD_REEL_UI_WALKTHROUGH=FAIL " + type(exc).__name__ + " " + str(exc)[:80])
        sys.exit(1)
