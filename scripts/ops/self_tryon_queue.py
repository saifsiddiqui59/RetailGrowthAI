#!/usr/bin/env python3
"""Supabase side of the try-on on My model queue (service role, DEV only).

Owner request 2026-12-06 ("Build in-app try-on now"). Used by
.github/workflows/retail-dev-self-tryon.yml around ONE guarded GPU execution.
Never starts or touches Azure. Subcommands:

  pending                        print the number of QUEUED try-ons
  claim --worst-usd X --out F    claim the oldest request under the DB caps
  inputs --claim F --out DIR     download the model's photos and the garment,
                                 write person.jpg, face.jpg, garment.jpg
  upload --claim F --dir D --out F2
                                 upload self-tryon-*.png to the fixed private
                                 prefix as <uuid>.png; write the uuids to F2
  finish --claim F (--ok --outputs F2 | --error CODE) --usd X

Env: RGAI_SUPABASE_URL, RGAI_SUPABASE_SERVICE_KEY (never printed). The owner's
photos are written 0600 and never logged.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import re
import sys
import uuid
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from f5_gpu_reel_queue import BUCKET, UUID, QueueError, config, http, rpc  # noqa: E402

MAX_SOURCE = 25 << 20
MAX_PNG = 20 << 20
SIZES = {"person.jpg": (768, 1024), "face.jpg": (640, 768), "garment.jpg": (768, 768)}


def validate_claim(c):
    if not isinstance(c, dict) or c.get("claimed") is not True:
        raise QueueError("Not a claim")
    shop, req = c.get("shop_id", ""), c.get("request_id", "")
    if not (re.fullmatch(UUID, shop) and re.fullmatch(UUID, req) and re.fullmatch(UUID, c.get("lease_token", ""))):
        raise QueueError("Claim ids invalid")
    upload = shop + r"/uploads/" + UUID + r"\.(png|jpg|jpeg|webp)"
    if not re.fullmatch(upload, c.get("garment_object_path", ""), re.I):
        raise QueueError("Garment path outside the shop's uploads")
    photos = c.get("model_photos")
    if (not isinstance(photos, list) or not 1 <= len(photos) <= 10
            or not all(isinstance(p, dict) and p.get("role") in ("face", "body", "hand")
                       and re.fullmatch(upload, p.get("object_path", ""), re.I) for p in photos)
            or not any(p["role"] == "face" for p in photos)):
        raise QueueError("Model photos invalid")
    if c.get("output_prefix") != f"{shop}/posters/{req}/":
        raise QueueError("Output prefix not the fixed try-on path")
    if not isinstance(c.get("garment_text"), str) or not 3 <= len(c["garment_text"]) <= 300:
        raise QueueError("Garment text invalid")
    return c


def load_claim(path):
    return validate_claim(json.loads(Path(path).read_text()))


def pick_refs(photos):
    """person = first face photo (the base the edit keeps), face = the next
    face photo if there is one, else the same."""
    faces = [p["object_path"] for p in photos if p["role"] == "face"]
    return faces[0], faces[1] if len(faces) > 1 else faces[0]


def normalise(data, size):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data)) as im:
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > 40_000_000:
            raise QueueError("Image too large")
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        rgb.thumbnail(size, Image.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, "JPEG", quality=90)  # no metadata carried over
        return buf.getvalue()


def write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def fetch(origin, key, object_path):
    path = "/".join(quote(x) for x in object_path.split("/"))
    return http("GET", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, limit=MAX_SOURCE, timeout=120)


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    c = sub.add_parser("claim")
    c.add_argument("--worst-usd", required=True)
    c.add_argument("--out", required=True, type=Path)
    i = sub.add_parser("inputs")
    i.add_argument("--claim", required=True)
    i.add_argument("--out", required=True, type=Path)
    u = sub.add_parser("upload")
    u.add_argument("--claim", required=True)
    u.add_argument("--dir", required=True, type=Path)
    u.add_argument("--out", required=True, type=Path)
    f = sub.add_parser("finish")
    f.add_argument("--claim", required=True)
    f.add_argument("--usd", required=True)
    f.add_argument("--outputs", type=Path)
    g = f.add_mutually_exclusive_group(required=True)
    g.add_argument("--ok", action="store_true")
    g.add_argument("--error")
    a = p.parse_args(argv)
    cfg = config()

    if a.cmd == "pending":
        n = rpc("self_tryon_pending", {}, cfg)
        if not isinstance(n, int) or n < 0:
            raise QueueError("Unexpected pending count")
        print(n)
        return 0
    if a.cmd == "claim":
        res = rpc("self_tryon_claim", {"p_worst_case_usd": float(a.worst_usd)}, cfg)
        if not isinstance(res, dict):
            raise QueueError("Unexpected claim response")
        if res.get("claimed") is not True:
            print(json.dumps({"claimed": False, "reason": str(res.get("reason"))[:40]}))
            return 0
        validate_claim(res)
        write_private(a.out, json.dumps(res).encode())
        print(json.dumps({"claimed": True, "request_id": res["request_id"], "shop_id": res["shop_id"]}))
        return 0
    claim = load_claim(a.claim)
    origin, key = cfg
    if a.cmd == "inputs":
        a.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        person, face = pick_refs(claim["model_photos"])
        for name, path in (("person.jpg", person), ("face.jpg", face), ("garment.jpg", claim["garment_object_path"])):
            write_private(a.out / name, normalise(fetch(origin, key, path), SIZES[name]))
        print(json.dumps({"inputs": sorted(SIZES), "model_photos": len(claim["model_photos"])}))
        return 0
    if a.cmd == "upload":
        files = sorted(a.dir.glob("self-tryon-*.png"))[:5]
        ids = []
        for png in files:
            data = png.read_bytes()
            if data[:8] != b"\x89PNG\r\n\x1a\n" or not 10_000 < len(data) <= MAX_PNG:
                continue
            out_id = str(uuid.uuid4())
            path = "/".join(quote(x) for x in (claim["output_prefix"] + out_id + ".png").split("/"))
            http("POST", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, data,
                 {"Content-Type": "image/png", "x-upsert": "false", "Cache-Control": "no-store"}, timeout=120)
            ids.append(out_id)
        a.out.write_text(json.dumps(ids))
        print(json.dumps({"uploaded": len(ids)}))
        return 0 if ids else 4
    if a.cmd == "finish":
        if a.error is not None and not re.fullmatch(r"[A-Z0-9_]{3,64}", a.error):
            raise QueueError("Bad error code")
        outputs = None
        if a.ok:
            outputs = json.loads(a.outputs.read_text()) if a.outputs else []
            if not (1 <= len(outputs) <= 5 and all(re.fullmatch(UUID, x) for x in outputs)):
                raise QueueError("Outputs invalid")
        usd = min(max(float(a.usd), 0.0), 2.5)
        res = rpc("self_tryon_finish", {
            "p_request": claim["request_id"], "p_lease": claim["lease_token"], "p_ok": bool(a.ok),
            "p_estimated_usd": round(usd, 4), "p_outputs": outputs, "p_error_code": a.error}, cfg)
        print(json.dumps(res))
        return 0
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except QueueError as exc:
        print("SELF_TRYON_QUEUE_ERROR: " + str(exc), file=sys.stderr)
        sys.exit(3)
