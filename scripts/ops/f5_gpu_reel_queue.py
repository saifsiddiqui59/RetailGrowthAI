#!/usr/bin/env python3
"""Supabase side of the Feature 5 GPU reel queue (service role, DEV only).

Used by .github/workflows/retail-dev-f5-gpu-reel.yml around ONE guarded GPU
execution. Never starts or touches Azure. Subcommands:

  pending                       print the number of QUEUED requests
  claim --worst-usd X --out F   claim the oldest request under the DB caps
  source --claim F --out P      download the retailer's image and normalise it
                                to a 480x832 portrait PNG (centre crop)
  upload --claim F --mp4 P      upload the MP4 to its fixed private path
  finish --claim F (--ok --usd X | --error CODE --usd X)

Env: RGAI_SUPABASE_URL (https://<ref>.supabase.co), RGAI_SUPABASE_SERVICE_KEY.
The key is never printed. Claim files are written 0600.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

BUCKET = "retailgrowth-media"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
ORIGIN = re.compile(r"https://[a-z0-9]{20}\.supabase\.co")
WIDTH, HEIGHT = 480, 832
MAX_SOURCE = 25 << 20
MAX_MP4 = 200 << 20


class QueueError(RuntimeError):
    pass


def config(env=os.environ):
    origin = (env.get("RGAI_SUPABASE_URL") or "").rstrip("/")
    key = env.get("RGAI_SUPABASE_SERVICE_KEY") or ""
    if not ORIGIN.fullmatch(origin) or len(key) < 20:
        raise QueueError("Supabase DEV URL or service key missing")
    return origin, key


def headers(key, extra=None):
    h = {"apikey": key}
    if not key.startswith("sb_secret_"):
        h["Authorization"] = "Bearer " + key
    h.update(extra or {})
    return h


def http(method, url, key, body=None, extra=None, limit=1 << 20, timeout=60):
    req = Request(url, data=body, method=method, headers=headers(key, extra))
    try:
        with urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1)
    except HTTPError as exc:
        raise QueueError(f"{method} {url.split('?')[0].rsplit('/', 2)[-2:]} -> HTTP {exc.code}") from None
    if len(data) > limit:
        raise QueueError("Response too large")
    return data


def rpc(name, args, cfg):
    origin, key = cfg
    out = http("POST", f"{origin}/rest/v1/rpc/{name}", key, json.dumps(args).encode(),
               {"Content-Type": "application/json", "Accept": "application/json"})
    return json.loads(out or b"null")


def validate_claim(c):
    if not isinstance(c, dict) or c.get("claimed") is not True:
        raise QueueError("Not a claim")
    shop, req = c.get("shop_id", ""), c.get("request_id", "")
    if not (re.fullmatch(UUID, shop) and re.fullmatch(UUID, req) and re.fullmatch(UUID, c.get("lease_token", ""))):
        raise QueueError("Claim ids invalid")
    src = c.get("source_object_path", "")
    if not re.fullmatch(shop + r"/uploads/" + UUID + r"\.(png|jpg|jpeg|webp)", src, re.I):
        raise QueueError("Source path outside the shop's uploads")
    if c.get("output_object_path") != f"{shop}/renders/{req}.mp4":
        raise QueueError("Output path not the fixed reel path")
    if not isinstance(c.get("prompt"), str) or not 3 <= len(c["prompt"]) <= 300:
        raise QueueError("Prompt invalid")
    return c


def load_claim(path):
    return validate_claim(json.loads(Path(path).read_text()))


def motion_prompt(user_line):
    """The retailer's line, framed for a steady product advert."""
    line = " ".join(user_line.split())[:300]
    return ("Premium retail product advert, vertical reel, steady camera, smooth gentle motion, "
            "realistic lighting, keep the product and any text unchanged. " + line)


def normalise(data):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data)) as im:
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > 40_000_000:
            raise QueueError("Source image too large")
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        fitted = ImageOps.fit(rgb, (WIDTH, HEIGHT), method=Image.LANCZOS, centering=(0.5, 0.5))
        buf = io.BytesIO()
        fitted.save(buf, "PNG")  # no metadata carried over
        return buf.getvalue()


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    c = sub.add_parser("claim")
    c.add_argument("--worst-usd", required=True)
    c.add_argument("--out", required=True, type=Path)
    s = sub.add_parser("source")
    s.add_argument("--claim", required=True)
    s.add_argument("--out", required=True, type=Path)
    u = sub.add_parser("upload")
    u.add_argument("--claim", required=True)
    u.add_argument("--mp4", required=True, type=Path)
    f = sub.add_parser("finish")
    f.add_argument("--claim", required=True)
    f.add_argument("--usd", required=True)
    g = f.add_mutually_exclusive_group(required=True)
    g.add_argument("--ok", action="store_true")
    g.add_argument("--error")
    a = p.parse_args(argv)
    cfg = config()

    if a.cmd == "pending":
        n = rpc("feature5_gpu_reel_pending", {}, cfg)
        if not isinstance(n, int) or n < 0:
            raise QueueError("Unexpected pending count")
        print(n)
        return 0
    if a.cmd == "claim":
        res = rpc("feature5_gpu_reel_claim", {"p_worst_case_usd": float(a.worst_usd)}, cfg)
        if not isinstance(res, dict):
            raise QueueError("Unexpected claim response")
        if res.get("claimed") is not True:
            print(json.dumps({"claimed": False, "reason": str(res.get("reason"))[:40]}))
            return 0
        validate_claim(res)
        fd = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(res, fh)
        print(json.dumps({"claimed": True, "request_id": res["request_id"], "shop_id": res["shop_id"]}))
        return 0
    claim = load_claim(a.claim)
    origin, key = cfg
    if a.cmd == "source":
        path = "/".join(quote(x) for x in claim["source_object_path"].split("/"))
        data = http("GET", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, limit=MAX_SOURCE, timeout=120)
        a.out.write_bytes(normalise(data))
        print(json.dumps({"source_png_bytes": a.out.stat().st_size, "width": WIDTH, "height": HEIGHT}))
        return 0
    if a.cmd == "upload":
        data = a.mp4.read_bytes()
        if not 10_000 < len(data) <= MAX_MP4 or data[4:8] != b"ftyp":
            raise QueueError("Not a plausible MP4")
        path = "/".join(quote(x) for x in claim["output_object_path"].split("/"))
        http("POST", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, data,
             {"Content-Type": "video/mp4", "x-upsert": "false", "Cache-Control": "no-store"}, timeout=300)
        print(json.dumps({"uploaded_bytes": len(data)}))
        return 0
    if a.cmd == "finish":
        if a.error is not None and not re.fullmatch(r"[A-Z0-9_]{3,64}", a.error):
            raise QueueError("Bad error code")
        usd = min(max(float(a.usd), 0.0), 2.5)
        res = rpc("feature5_gpu_reel_finish", {
            "p_request": claim["request_id"], "p_lease": claim["lease_token"], "p_ok": bool(a.ok),
            "p_estimated_usd": round(usd, 4), "p_error_code": a.error}, cfg)
        print(json.dumps(res))
        return 0
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except QueueError as exc:
        print("F5_REEL_QUEUE_ERROR: " + str(exc), file=sys.stderr)
        sys.exit(3)
