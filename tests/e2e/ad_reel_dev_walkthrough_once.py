#!/usr/bin/env python3
"""Make one 30 s ad reel on DEV through the same steps the website uses.

Signed in as the retained synthetic owner of Synthetic Boutique A (credit
pilot shop): upload a CC0 test clothing photo through Storage + the
register_uploaded_image RPC (exactly like the Media library), read the price
(ad_reel_quote), press "Make my ad reel" (ad_reel_request), wait for the CPU
worker, fetch the finished MP4 through the private-media gateway and check
it. Synthetic Boutique B must not see the reel. No GPU, no real retailer.
Prints no token, key or private URL; only ids' first 8 characters.
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import f4_reusable_dev_fixtures as fixtures
import p0249_task6_reliability as t6
from pilot_dev_walkthrough_once import SB, StepFailed, call, need, rpc

CONFIRM = "YES-RGAI-DEV-AD-REEL-WALKTHROUGH"
# CC0 test photo (WordPress Photo Directory): mannequin in traditional attire.
PHOTO_URL = "https://pd.w.org/2026/03/56669bb5cbcdf73a2.05869731.jpeg"
PHOTO_PAGE = "https://wordpress.org/photos/photo/56669bb5cb/"
LINE = ("New festive collection: colourful traditional outfit with statement necklaces, "
        "perfect for Navratri. Visit our store this week.")


def fetch_test_photo():
    with urlopen(Request(PHOTO_URL, headers={"User-Agent": "rgai-dev-ad-reel-walkthrough"}), timeout=120) as r:
        data = r.read(30 << 20)
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data)) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        rgb.thumbnail((1600, 1600), Image.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, "JPEG", quality=90)
    print("test_photo_sha256=%s size=%sx%s" % (hashlib.sha256(data).hexdigest()[:16], rgb.width, rgb.height))
    return buf.getvalue()


def upload(tok, shop):
    import uuid
    oid = str(uuid.uuid4())
    path = shop + "/uploads/" + oid + ".jpg"
    status, _ = call(SB + "/storage/v1/object/retailgrowth-media/" + path, "POST", tok, fetch_test_photo(),
                     headers={"Content-Type": "image/jpeg", "x-upsert": "false"})
    need(status == 200, "UPLOAD_HTTP_%s" % status)
    status, asset = rpc("register_uploaded_image", tok, {
        "p_shop_id": shop, "p_object_path": path, "p_license_name": "cc0",
        "p_license_url": PHOTO_PAGE,
        "p_attribution": "CC0 test photo from the WordPress Photo Directory, used for the DEV ad reel walk-through."})
    need(status == 200 and isinstance(asset, str), "REGISTER_HTTP_%s" % status)
    print("uploaded asset=%s" % asset[:8])
    return asset


def main():
    env = dict(os.environ)
    need(env.get("RGAI_AD_REEL_WALKTHROUGH_CONFIRM") == CONFIRM, "CONFIRM_REQUIRED")
    pilot = fixtures.canonical(env.get("RGAI_PILOT_SHOP_ID", ""))
    _, _, subjects = t6.signed_pair(env, print)
    by_shop = {fixtures.canonical(s[1]["id"]): s for s in subjects}
    need(pilot in by_shop, "PILOT_SHOP_NOT_A_RETAINED_FIXTURE")
    bearer, shop, _, _ = by_shop[pilot]
    other = [s for sid, s in by_shop.items() if sid != pilot][0]
    tok = bearer["Authorization"].split(" ", 1)[1]
    tok_b = other[0]["Authorization"].split(" ", 1)[1]
    sid = shop["id"]
    report = {}

    asset = env.get("RGAI_REUSE_ASSET_ID") or upload(tok, sid)
    status, quote = rpc("ad_reel_quote", tok, {"p_shop": sid})
    need(status == 200 and isinstance(quote, dict), "QUOTE_HTTP_%s" % status)
    report["quote_total_credits"] = quote.get("total")
    report["balance_before"] = quote.get("balance")
    print("quote: total=%s credits, balance=%s, metered=%s" % (quote.get("total"), quote.get("balance"), quote.get("metered")))

    status, rid = rpc("ad_reel_request", tok, {"p_shop": sid, "p_source_asset": asset, "p_line": LINE, "p_voice": "female"})
    need(status == 200 and isinstance(rid, str), "REQUEST_HTTP_%s %s" % (status, str(rid)[:120]))
    print("queued request=%s" % rid[:8])
    started = time.time()
    last = None
    while time.time() - started < 50 * 60:
        status, rows = rpc("ad_reels", tok, {"p_shop": sid, "p_limit": 5})
        need(status == 200 and isinstance(rows, list), "LIST_HTTP_%s" % status)
        row = next((r for r in rows if r.get("id") == rid), None)
        need(row is not None, "REQUEST_NOT_LISTED")
        if row["step"] != last:
            print("t+%ds status=%s step=%s" % (time.time() - started, row["status"], row["step"]), flush=True)
            last = row["step"]
        if row["status"] in ("SUCCEEDED", "FAILED"):
            break
        time.sleep(20)
    need(row["status"] == "SUCCEEDED", "REEL_%s_%s" % (row["status"], row.get("error_code")))
    report["minutes_to_ready"] = round((time.time() - started) / 60, 1)
    report["credits_charged"] = row.get("credits_charged")
    report["script_lines"] = len((row.get("script") or {}).get("lines") or [])

    q = urlencode({"shop_id": sid, "asset_id": row["output_asset_id"], "mode": "sign"})
    status, signed = call(SB + "/functions/v1/private-media?" + q, token=tok)
    need(status == 200 and isinstance(signed, dict) and signed.get("mime_type") == "video/mp4", "SIGN_HTTP_%s" % status)
    status, data = call(signed["url"], raw=True, limit=200 << 20, timeout=180)
    need(status == 200 and data[4:8] == b"ftyp", "DOWNLOAD_HTTP_%s" % status)
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as fh:
        fh.write(data)
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                       "stream=codec_type,width,height,r_frame_rate,duration", "-of", "json", fh.name],
                                      capture_output=True, text=True, check=True).stdout)
    os.unlink(fh.name)
    report["download_bytes"] = len(data)
    report["streams"] = [{k: s.get(k) for k in ("codec_type", "width", "height", "r_frame_rate", "duration")}
                         for s in probe["streams"]]

    # Shop B cannot list shop A's reels or sign the video.
    status_b, _ = rpc("ad_reels", tok_b, {"p_shop": sid, "p_limit": 5})
    status_c, _ = call(SB + "/functions/v1/private-media?" + q, token=tok_b)
    report["shop_b_list_denied"] = status_b in (401, 403) or status_b >= 400
    report["shop_b_video_denied"] = status_c != 200
    need(report["shop_b_list_denied"] and report["shop_b_video_denied"], "SHOP_B_NOT_DENIED")
    status, quote2 = rpc("ad_reel_quote", tok, {"p_shop": sid})
    report["balance_after"] = (quote2 or {}).get("balance") if status == 200 else None
    print("AD_REEL_WALKTHROUGH=PASS " + json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except StepFailed as exc:
        print("AD_REEL_WALKTHROUGH=FAIL " + str(exc))
        sys.exit(1)
