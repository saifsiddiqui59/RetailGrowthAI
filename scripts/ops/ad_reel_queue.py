#!/usr/bin/env python3
"""Supabase side of the one-click "Make my ad reel" queue (service role, DEV only).

Used by .github/workflows/retail-dev-ad-reel.yml. Never starts or touches
Azure compute. Subcommands:

  pending                          print the number of QUEUED requests
  claim --out F                    claim the oldest request (file written 0600)
  source --claim F --out P         download the retailer's photo as a clean PNG
                                   (EXIF-rotated, metadata dropped, <= 1600 px)
  progress --claim F --step S [--charge OP ...] [--script J]
                                   charge finished steps, show progress/script
  upload --claim F --mp4 P         upload the MP4 to its fixed private path
  finish --claim F (--ok | --error CODE) --inr X
  report [--limit N]               recent reels with cost in INR (no tenant data)
  motion-allowed --claim F         print 1 if the retailer allowed AI motion shots, else 0
  motion-start --claim F --script J
                                   queue the plan's AI motion shot on the GPU queue
  motion --claim F --wait-until T --out P
                                   if the reel asked for an AI motion shot, wait
                                   (until unix time T) for the GPU clip and save it
  motion-settle --claim F (--used | --unused)
                                   charge or refund the motion shot's credits
  upload-blob --claim F --mp4 P    upload a long reel (over 1 minute) to the private
                                   reels container in Azure Blob (RGAI_REELS_SAS_URL)
  parts --claim F --out-dir D      the reel's length; download its extra photos
                                   (photo02.png ...) and write parts.json
  draft-claim --out-dir D          Long video tab: claim the oldest script to write;
                                   writes D/draft.json (0600) and D/photo01.png ...
  draft-save --draft F (--script J | --error CODE)
                                   save the written script (READY) or the failure
  approved --claim F --out J       the approved Long video script of this reel
                                   (prints 1 and writes J), else prints 0

Env: RGAI_SUPABASE_URL (https://<ref>.supabase.co), RGAI_SUPABASE_SERVICE_KEY.
The key is never printed. Nothing about the retailer (photo, line, script) is
printed either: the workflow logs of this public repository are public.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from f5_gpu_reel_queue import BUCKET, UUID, QueueError, config, http, rpc  # noqa: E402

MAX_SOURCE = 25 << 20
MAX_MP4 = 200 << 20
MAX_SCRIPT = 200_000
MAX_LONG_MP4 = 2 << 30   # a 15-minute reel at the 4 Mb/s cap is ~0.5 GB
BLOCK = 8 << 20
REELS_SAS_URL = re.compile(r"https://[a-z0-9]{3,24}\.blob\.core\.windows\.net/[a-z0-9-]{3,63}\?[A-Za-z0-9%&=._~:/+-]+")  # a long reel's script (all parts and its shot plan)
MAX_SIDE = 1600
STEPS = ("SCRIPT", "VOICE", "MUSIC", "RENDER")
CHARGES = ("prompt", "campaign_copy", "voiceover", "feature4_cpu_render")
MAX_DRAFT = 400_000


def valid_seconds(seconds, low=30):
    """Any whole number of 30-second parts up to 15 minutes (Long video slider)."""
    return isinstance(seconds, int) and low <= seconds <= 900 and seconds % 30 == 0


def validate_draft(c):
    if not isinstance(c, dict) or c.get("claimed") is not True:
        raise QueueError("Not a draft claim")
    shop, vid = c.get("shop_id", ""), c.get("video_id", "")
    if not (re.fullmatch(UUID, shop) and re.fullmatch(UUID, vid) and re.fullmatch(UUID, c.get("lease_token", ""))):
        raise QueueError("Draft ids invalid")
    if not valid_seconds(c.get("length_seconds"), 60) or c["length_seconds"] % 60:
        raise QueueError("Draft length invalid")
    paths = c.get("photo_object_paths")
    story = isinstance(c.get("options"), dict) and c["options"].get("video_type") == "cartoon_story"
    if not isinstance(paths, list) or not (0 if story else 1) <= len(paths) <= 20 or not all(
            isinstance(x, str) and re.fullmatch(shop + r"/uploads/" + UUID + r"\.(png|jpg|jpeg|webp)", x, re.I)
            for x in paths):
        raise QueueError("Draft photo outside the shop's uploads")
    if not isinstance(c.get("line"), str) or not 3 <= len(c["line"]) <= (2000 if story and not paths else 300) or c.get("voice") not in ("female", "male"):
        raise QueueError("Draft line or voice invalid")
    if not isinstance(c.get("options"), dict) or len(json.dumps(c["options"])) > 2000:
        raise QueueError("Draft options invalid")
    fb = c.get("feedback")
    if fb is not None and (not isinstance(fb, str) or len(fb) > 500):
        raise QueueError("Draft feedback invalid")
    return c


def validate_claim(c):
    if not isinstance(c, dict) or c.get("claimed") is not True:
        raise QueueError("Not a claim")
    shop, req = c.get("shop_id", ""), c.get("request_id", "")
    if not (re.fullmatch(UUID, shop) and re.fullmatch(UUID, req) and re.fullmatch(UUID, c.get("lease_token", ""))):
        raise QueueError("Claim ids invalid")
    src = c.get("source_object_path", "")
    standalone = c.get("standalone_story") is True
    if standalone and src is not None:
        raise QueueError("Standalone story must have no source path")
    if not standalone and (not isinstance(src, str) or not re.fullmatch(shop + r"/uploads/" + UUID + r"\.(png|jpg|jpeg|webp)", src, re.I)):
        raise QueueError("Source path outside the shop's uploads")
    if c.get("output_object_path") != f"{shop}/renders/{req}.mp4":
        raise QueueError("Output path not the fixed reel path")
    if not isinstance(c.get("line"), str) or not 3 <= len(c["line"]) <= 300:
        raise QueueError("Line invalid")
    if c.get("voice") not in ("female", "male"):
        raise QueueError("Voice invalid")
    if not isinstance(c.get("shop_name", ""), str) or len(c.get("shop_name", "")) > 80:
        raise QueueError("Shop name invalid")
    return c


def load_claim(path):
    return validate_claim(json.loads(Path(path).read_text()))


def write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh)


def normalise(data):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data)) as im:
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > 40_000_000:
            raise QueueError("Source image too large")
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        rgb.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, "PNG")  # no metadata carried over
        return buf.getvalue()


def put_long_reel(claim, mp4, sas_url, send=None):
    """Upload in 8 MiB blocks to <container>/<shop>/renders/<reel>.mp4 (the
    same fixed path the database records). Container SAS: create/write only."""
    import base64
    from urllib.request import Request, urlopen
    if not REELS_SAS_URL.fullmatch(sas_url or ""):
        raise QueueError("Long reel storage not configured")
    base, sas = sas_url.split("?", 1)
    url = base + "/" + claim["output_object_path"]

    def default_send(method, target, body, headers):
        req = Request(target, data=body, method=method, headers={"x-ms-version": "2022-11-02", **headers})
        with urlopen(req, timeout=300) as r:
            if r.status not in (200, 201):
                raise QueueError("Blob upload failed")
    send = send or default_send
    size = mp4.stat().st_size
    if not 10_000 < size <= MAX_LONG_MP4:
        raise QueueError("Not a plausible long reel")
    ids = []
    with mp4.open("rb") as fh:
        head = fh.read(8)
        if head[4:8] != b"ftyp":
            raise QueueError("Not a plausible MP4")
        fh.seek(0)
        while True:
            chunk = fh.read(BLOCK)
            if not chunk:
                break
            bid = base64.b64encode(b"%08d" % len(ids)).decode()
            ids.append(bid)
            send("PUT", url + "?comp=block&blockid=" + quote(bid, safe="") + "&" + sas, chunk,
                 {"Content-Length": str(len(chunk))})
    body = ("<?xml version=\"1.0\" encoding=\"utf-8\"?><BlockList>"
            + "".join("<Latest>%s</Latest>" % b for b in ids) + "</BlockList>").encode()
    send("PUT", url + "?comp=blocklist&" + sas, body,
         {"Content-Type": "application/xml", "x-ms-blob-content-type": "video/mp4",
          "x-ms-blob-cache-control": "private, no-store"})
    return {"uploaded_bytes": size, "blocks": len(ids), "stored": "blob"}


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    c = sub.add_parser("claim")
    c.add_argument("--out", required=True, type=Path)
    s = sub.add_parser("source")
    s.add_argument("--claim", required=True)
    s.add_argument("--out", required=True, type=Path)
    g = sub.add_parser("progress")
    g.add_argument("--claim", required=True)
    g.add_argument("--step", required=True, choices=STEPS)
    g.add_argument("--charge", action="append", default=[], choices=CHARGES)
    g.add_argument("--script", type=Path)
    u = sub.add_parser("upload")
    u.add_argument("--claim", required=True)
    u.add_argument("--mp4", required=True, type=Path)
    f = sub.add_parser("finish")
    f.add_argument("--claim", required=True)
    f.add_argument("--inr", required=True)
    m = f.add_mutually_exclusive_group(required=True)
    m.add_argument("--ok", action="store_true")
    m.add_argument("--error")
    f.add_argument("--blob", action="store_true", help="the reel was stored in Azure Blob (over 1 minute)")
    ub = sub.add_parser("upload-blob")
    ub.add_argument("--claim", required=True)
    ub.add_argument("--mp4", required=True, type=Path)
    ma = sub.add_parser("motion-allowed")
    ma.add_argument("--claim", required=True)
    mst = sub.add_parser("motion-start")
    mst.add_argument("--claim", required=True)
    mst.add_argument("--script", required=True, type=Path)
    mo = sub.add_parser("motion")
    mo.add_argument("--claim", required=True)
    mo.add_argument("--wait-until", required=True, type=float)
    mo.add_argument("--out", required=True, type=Path)
    ms = sub.add_parser("motion-settle")
    ms.add_argument("--claim", required=True)
    mu = ms.add_mutually_exclusive_group(required=True)
    mu.add_argument("--used", action="store_true")
    mu.add_argument("--unused", action="store_true")
    pa = sub.add_parser("parts")
    pa.add_argument("--claim", required=True)
    pa.add_argument("--out-dir", required=True, type=Path)
    r = sub.add_parser("report")
    r.add_argument("--limit", type=int, default=10)
    dc = sub.add_parser("draft-claim")
    dc.add_argument("--out-dir", required=True, type=Path)
    ds = sub.add_parser("draft-save")
    ds.add_argument("--draft", required=True, type=Path)
    dm = ds.add_mutually_exclusive_group(required=True)
    dm.add_argument("--script", type=Path)
    dm.add_argument("--error")
    ap = sub.add_parser("approved")
    ap.add_argument("--claim", required=True)
    ap.add_argument("--out", required=True, type=Path)
    a = p.parse_args(argv)
    cfg = config()

    if a.cmd == "pending":
        n = rpc("ad_reel_pending", {}, cfg)
        if not isinstance(n, int) or n < 0:
            raise QueueError("Unexpected pending count")
        print(n)
        return 0
    if a.cmd == "claim":
        res = rpc("ad_reel_claim", {}, cfg)
        if not isinstance(res, dict):
            raise QueueError("Unexpected claim response")
        if res.get("claimed") is not True:
            print(json.dumps({"claimed": False, "reason": str(res.get("reason"))[:40]}))
            return 0
        validate_claim(res)
        write_private(a.out, res)
        print(json.dumps({"claimed": True, "request": res["request_id"][:8]}))
        return 0
    if a.cmd == "report":
        rows = rpc("ad_reel_report", {"p_limit": max(1, min(a.limit, 100))}, cfg)
        for row in rows or []:
            print(json.dumps({k: row.get(k) for k in ("status", "step", "error_code", "credits_quoted",
                                                     "cost_inr", "created_at", "finished_at")}))
        return 0
    if a.cmd == "draft-claim":
        res = rpc("long_video_claim", {}, cfg)
        if not isinstance(res, dict):
            raise QueueError("Unexpected draft claim response")
        if res.get("claimed") is not True:
            print(json.dumps({"claimed": False, "reason": str(res.get("reason"))[:40]}))
            return 0
        validate_draft(res)
        origin, key = cfg
        a.out_dir.mkdir(parents=True, exist_ok=True)
        photos = []
        for i, src in enumerate(res["photo_object_paths"], 1):
            path = "/".join(quote(x) for x in src.split("/"))
            data = http("GET", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, limit=MAX_SOURCE, timeout=120)
            out = a.out_dir / f"photo{i:02d}.png"
            out.write_bytes(normalise(data))
            os.chmod(out, 0o600)
            photos.append(str(out))
        res["photos"] = photos
        write_private(a.out_dir / "draft.json", res)
        print(json.dumps({"claimed": True, "video": res["video_id"][:8], "seconds": res["length_seconds"],
                          "photos": len(photos), "rewrite": res.get("feedback") is not None}))
        return 0
    if a.cmd == "draft-save":
        d = validate_draft(json.loads(a.draft.read_text()))
        args = {"p_video": d["video_id"], "p_lease": d["lease_token"], "p_script": None, "p_error": None}
        if a.error is not None:
            if not re.fullmatch(r"[A-Z0-9_]{3,64}", a.error):
                raise QueueError("Bad error code")
            args["p_error"] = a.error
        else:
            script = json.loads(a.script.read_text())
            story = (d.get("options") or {}).get("video_type") == "cartoon_story"
            n = len(script.get("parts") or []) if isinstance(script, dict) else -1
            # A product video has one part per 30 seconds; a cartoon story one per scene.
            if not isinstance(script, dict) or len(json.dumps(script)) > MAX_DRAFT \
                    or (script.get("kind") == "story") != story \
                    or not (1 <= n <= 16 if story else n == d["length_seconds"] // 30):
                raise QueueError("Draft script does not fit")
            args["p_script"] = script
        print(json.dumps(rpc("long_video_save", args, cfg)))
        return 0
    claim = load_claim(a.claim)
    origin, key = cfg
    if a.cmd == "approved":
        res = rpc("long_video_for_reel", {"p_request": claim["request_id"], "p_lease": claim["lease_token"]}, cfg)
        if not isinstance(res, dict) or not isinstance(res.get("script"), dict):
            print(0)
            return 0
        if len(json.dumps(res)) > MAX_DRAFT + 4000:
            raise QueueError("Approved script too large")
        write_private(a.out, res)
        print(1)
        return 0
    if a.cmd == "source":
        if claim.get("standalone_story") is True:
            raise QueueError("Standalone stories do not download source photos")
        path = "/".join(quote(x) for x in claim["source_object_path"].split("/"))
        data = http("GET", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, limit=MAX_SOURCE, timeout=120)
        a.out.write_bytes(normalise(data))
        os.chmod(a.out, 0o600)
        print(json.dumps({"source_png_bytes": a.out.stat().st_size}))
        return 0
    if a.cmd == "parts":
        res = rpc("ad_reel_parts", {"p_request": claim["request_id"], "p_lease": claim["lease_token"]}, cfg) or {}
        seconds, paths = res.get("length_seconds"), res.get("photo_object_paths") or []
        if not valid_seconds(seconds) or res.get("parts") != seconds // 30 \
                or not isinstance(paths, list) or len(paths) > 19:
            raise QueueError("Unexpected parts response")
        photos = []
        for i, src in enumerate(paths, 2):
            if not isinstance(src, str) or not re.fullmatch(claim["shop_id"] + r"/uploads/" + UUID
                                                            + r"\.(png|jpg|jpeg|webp)", src, re.I):
                raise QueueError("Photo path outside the shop's uploads")
            path = "/".join(quote(x) for x in src.split("/"))
            data = http("GET", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, limit=MAX_SOURCE, timeout=120)
            out = a.out_dir / f"photo{i:02d}.png"
            out.write_bytes(normalise(data))
            os.chmod(out, 0o600)
            photos.append(out.name)
        write_private(a.out_dir / "parts.json", {"seconds": seconds, "parts": seconds // 30, "photos": photos})
        print(json.dumps({"seconds": seconds, "parts": seconds // 30, "extra_photos": len(photos)}))
        return 0
    if a.cmd == "progress":
        script = None
        if a.script:
            script = json.loads(a.script.read_text())
            if not isinstance(script, dict) or len(json.dumps(script)) > MAX_SCRIPT:
                raise QueueError("Script too large")
        res = rpc("ad_reel_progress", {"p_request": claim["request_id"], "p_lease": claim["lease_token"],
                                       "p_step": a.step, "p_charge": a.charge, "p_script": script}, cfg)
        print(json.dumps(res))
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
    if a.cmd == "upload-blob":
        print(json.dumps(put_long_reel(claim, a.mp4, os.environ.get("RGAI_REELS_SAS_URL", ""))))
        return 0
    if a.cmd == "motion-allowed":
        res = rpc("ad_reel_motion", {"p_request": claim["request_id"], "p_lease": claim["lease_token"]}, cfg) or {}
        print(1 if res.get("allowed") else 0)
        return 0
    if a.cmd == "motion-start":
        script = json.loads(a.script.read_text())
        shot = next((x for x in script.get("lines", []) if x.get("kind") == "ai_motion"), None)
        if shot is None:
            print(json.dumps({"started": False, "reason": "NOT_PLANNED"}))
            return 0
        res = rpc("ad_reel_motion_start", {"p_request": claim["request_id"], "p_lease": claim["lease_token"],
                                           "p_prompt": str(shot.get("motion") or "")[:300]}, cfg)
        print(json.dumps({"started": bool((res or {}).get("started")), "reason": (res or {}).get("reason")}))
        return 0
    if a.cmd == "motion":
        args = {"p_request": claim["request_id"], "p_lease": claim["lease_token"]}
        while True:
            res = rpc("ad_reel_motion", args, cfg) or {}
            status = res.get("status")
            if not res.get("motion") or status in ("SUCCEEDED", "FAILED") or time.time() >= a.wait_until:
                break
            time.sleep(30)
        out = {"motion": bool(res.get("motion")), "status": status, "clip": False}
        path = res.get("object_path") or ""
        if status == "SUCCEEDED" and re.fullmatch(claim["shop_id"] + r"/renders/" + UUID + r"\.mp4", path):
            data = http("GET", f"{origin}/storage/v1/object/{BUCKET}/{path}", key, limit=MAX_MP4, timeout=120)
            if data[4:8] == b"ftyp":
                a.out.write_bytes(data)
                os.chmod(a.out, 0o600)
                out["clip"] = True
        print(json.dumps(out))
        return 0
    if a.cmd == "motion-settle":
        res = rpc("ad_reel_motion_settle", {"p_request": claim["request_id"], "p_lease": claim["lease_token"],
                                            "p_used": bool(a.used)}, cfg)
        print(json.dumps(res))
        return 0
    if a.cmd == "finish":
        if a.error is not None and not re.fullmatch(r"[A-Z0-9_]{3,64}", a.error):
            raise QueueError("Bad error code")
        inr = min(max(float(a.inr), 0.0), 500.0)
        if a.ok and a.blob:
            res = rpc("ad_reel_finish_blob", {"p_request": claim["request_id"], "p_lease": claim["lease_token"],
                                              "p_cost_inr": round(inr, 2)}, cfg)
            print(json.dumps(res))
            return 0
        res = rpc("ad_reel_finish", {
            "p_request": claim["request_id"], "p_lease": claim["lease_token"], "p_ok": bool(a.ok),
            "p_cost_inr": round(inr, 2), "p_error_code": a.error}, cfg)
        print(json.dumps(res))
        return 0
    return 2



CANCELLED_EXIT = 75


class JobCancelled(SystemExit):
    """The retailer pressed Cancel: stop this step now (no more AI calls or CPU)."""
    def __init__(self):
        super().__init__(CANCELLED_EXIT)


def job_cancelled(job, phase, fetch=None):
    """True only when the database says the retailer cancelled this job."""
    try:
        if fetch is None:
            origin, key = config()
            fetch = lambda args: http("POST", f"{origin}/rest/v1/rpc/long_video_job_cancelled", key,
                                      json.dumps(args).encode(), {"Content-Type": "application/json",
                                                                  "Accept": "application/json"}, timeout=3, limit=64)
        return json.loads(fetch({"p_job": job, "p_phase": phase})) is True
    except Exception:  # noqa: BLE001 - older database or network: keep working
        return False


def progress_reporter(claim, phase, *, cancelled=job_cancelled):
    """Best-effort, bounded telemetry; never changes billing or retries jobs.
    A missing RPC on an older deployment does not fail generation. When the
    progress row is refused because the retailer cancelled, raises
    JobCancelled so the step stops instead of finishing unseen work.
    """
    job = claim.get("video_id" if phase == "script" else "request_id")
    lease = claim.get("lease_token")
    last = [None, 0.0]
    disabled = [False]
    def report(stage, done=0, total=0, seconds_done=0, seconds_total=0):
        if disabled[0] or not job or not lease:
            return
        now = time.monotonic()
        if last[0] == stage and now - last[1] < 10 and done != total:
            return
        last[:] = [stage, now]
        try:
            args = {
                "p_job": job, "p_lease": lease, "p_phase": phase, "p_stage": stage,
                "p_done": int(done), "p_total": int(total),
                "p_seconds_done": int(seconds_done), "p_seconds_total": int(seconds_total),
            }
            origin, key = config()
            ok = json.loads(http("POST", f"{origin}/rest/v1/rpc/long_video_report_progress", key,
                                 json.dumps(args).encode(), {"Content-Type": "application/json", "Accept": "application/json"},
                                 timeout=3, limit=1024))
            if ok is not True:
                disabled[0] = True
                if cancelled(job, phase):
                    print("cancelled by the retailer; stopping", file=sys.stderr, flush=True)
                    raise JobCancelled()
        except Exception:
            # No exception details: may contain provider configuration.
            disabled[0] = True
    return report

if __name__ == "__main__":
    try:
        sys.exit(main())
    except QueueError as exc:
        print("AD_REEL_QUEUE_ERROR: " + str(exc), file=sys.stderr)
        sys.exit(3)
