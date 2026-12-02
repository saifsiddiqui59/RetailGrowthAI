#!/usr/bin/env python3
"""Feature7 REAL CPU speech-to-text acceptance (no mocks, no GPU, no network).

Run by .github/workflows/retailgrowthai-f7-real-asr.yml after the pinned
faster-whisper wheels and the SHA-verified Systran/faster-whisper-small
checkpoint are installed. Takes real human speech (the pinned CC0
fixture already used by test_feature7_public_cc0.py) and splices a deliberate
2.5 s silent pause between two sentences, then drives the production path:

  faster_whisper_cpu.mjs  (private MP4 -> 16 kHz WAV -> real CTranslate2 int8
                           decode -> signed transcript evidence)
  gap_cut_advisory.mjs    (pause-trim suggestions from the real word timings)

and checks that the model heard the words and that the pause is proposed for
trimming. Writes a small JSON receipt (no audio) for the CI artifact.

Usage: feature7_real_asr_acceptance.py --python <asr-venv python>
         --model-dir <dir> --manifest <json> --report <json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
# Real human speech: CC0 public fixture already used by test_feature7_public_cc0.py.
SOURCE = ("https://raw.githubusercontent.com/shotstack/test-media/"
          "b790a2b72325feecd189291c52663ed8123b1839/captioning/")
FILES = {"scott-ko.mp4": (33_513_207, "6a7fcaae6d30c66fd6c40ea76379676499f40276")}
# Human reference (SRT cues 1-5): first part ends 10.86 s, second starts 11.25 s.
REFERENCE = ("Hi, my name's Scott Ko, as an entrepreneur, I cannot overstate how important "
             "it is these days to use video as a tool to reach your audience, your community, "
             "and your customers. People connect with stories and video allows us to be the "
             "most authentic we can be in order to tell those stories.")
CUT_A = (0.0, 10.95)
CUT_B = (10.95, 17.95)
PAUSE_SECONDS = 2.5

JS = r"""
import fs from 'node:fs';
import crypto from 'node:crypto';
import {transcribePrivateVideoWithFasterWhisperCPU} from './video-engine/feature7/faster_whisper_cpu.mjs';
import {suggestGapCuts} from './video-engine/feature7/gap_cut_advisory.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
const t=transcribePrivateVideoWithFasterWhisperCPU({...p,evidence_key:crypto.randomBytes(32)});
const gaps=suggestGapCuts({asset_id:p.asset_id,source_scene_index:0,words:t.words,
  source_duration_seconds:t.source_duration_seconds,
  target_duration_seconds:Math.max(0.5,t.source_duration_seconds-1)});
process.stdout.write(JSON.stringify({transcript:t,gaps}));
"""


def run(cmd, **kw):
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop("timeout", 120), **kw)
    if out.returncode:
        raise SystemExit(f"command failed: {cmd[0]}: {out.stderr[-2000:]}")
    return out


def _fetch(name, target):
    size, blob = FILES[name]
    with urllib.request.urlopen(SOURCE + name, timeout=120) as response:
        data = response.read(size + 1)
    git = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    if len(data) != size or git != blob:
        raise SystemExit("pinned CC0 fixture changed: " + name)
    target.write_bytes(data)


def make_video(work: Path) -> Path:
    """Real speech with a deliberate 2.5 s silent pause spliced between sentences."""
    src = work / "scott-ko.mp4"
    _fetch("scott-ko.mp4", src)
    root = work / "private"
    root.mkdir(mode=0o700)
    video = root / "spoken.mp4"
    (a0, a1), (b0, b1) = CUT_A, CUT_B
    graph = (f"[0:v]trim={a0}:{a1},setpts=PTS-STARTPTS,scale=360:640:force_original_aspect_ratio=increase,"
             f"crop=360:640,fps=24,format=yuv420p[va];"
             f"[0:v]trim={b0}:{b1},setpts=PTS-STARTPTS,scale=360:640:force_original_aspect_ratio=increase,"
             f"crop=360:640,fps=24,format=yuv420p[vb];"
             f"[0:a]atrim={a0}:{a1},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=mono[aa];"
             f"[0:a]atrim={b0}:{b1},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=mono[ab];"
             f"color=c=black:s=360x640:r=24:d={PAUSE_SECONDS},format=yuv420p[vg];"
             f"anullsrc=r=44100:cl=mono:d={PAUSE_SECONDS}[ag];"
             f"[va][aa][vg][ag][vb][ab]concat=n=3:v=1:a=1[v][a]")
    run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-filter_complex", graph,
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
         "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(video)], timeout=240)
    src.unlink()
    return video


def _tokens(text):
    return [w for w in (re.sub(r"[^a-z0-9']", "", x.lower()) for x in text.split()) if w]


def run_review_engine(args, video, sha):
    """The "Auto-edit this video" engine (review_producer.mjs) with the REAL model:
    F4 bridge draft -> signed transcript -> review with captions and pause trims."""
    import sys
    import uuid
    sys.path[:0] = [str(ROOT / "video-engine"), str(ROOT / "video-engine/feature7")]
    from feature4_review_bridge import build_feature7_review_view
    from review_producer_job import build_draft
    shop, campaign, actor, req, asset, approval = (str(uuid.uuid4()) for _ in range(6))
    script = {"source_feature": "feature2", "approved": True, "approval_id": approval,
              "approved_text": ["Big sale today", "Visit us"], "cta": "Visit us"}
    snapshot = {"shop_id": shop, "campaign_id": campaign, "video_job_id": req, "approval_id": approval,
                "idempotency_key": "feature7-auto-" + req, "script": script,
                "brand": {"shop_name": "Acceptance", "primary_color": "#202020", "logo_asset_id": None},
                "assets": {asset: {"shop_id": shop, "kind": "video", "source_feature": "retailer",
                                   "approved": True, "storage_bucket": "retailgrowth-media",
                                   "object_path": f"{shop}/uploads/{uuid.uuid4()}.mp4",
                                   "mime_type": "video/mp4", "license_name": "owned",
                                   "rights_evidence": "CC0 public test speech", "rights_source": "CC0"}}}
    view = build_feature7_review_view(build_draft(shop, asset, script, 20.0), snapshot)
    job = {"shop_id": shop, "campaign_id": campaign, "actor_id": actor, "request_id": req,
           "role": "OWNER", "f4_view": view,
           "video": {"asset_id": asset, "root": str(video.parent), "relative_path": video.name,
                     "sha256": sha, "rights_revision": "1", "has_audio": True},
           "asr": {"python_bin": str(Path(args.python).absolute()),
                   "model_dir": str(Path(args.model_dir).resolve()),
                   "model_manifest": str(Path(args.manifest).resolve()), "threads": 2}}
    out = run(["node", str(ROOT / "video-engine/feature7/review_producer.mjs")],
              input=json.dumps(job), timeout=600)
    produced = json.loads(out.stdout)
    proposal = produced["request"]["proposal"]
    assert proposal["approved"] is False and proposal["renderable"] is False
    assert produced["request"]["source_ids"] == [asset]
    assert produced["summary"]["pause_trim_candidates"] >= 1, produced["summary"]
    return produced["summary"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="f7-real-asr-") as tmp:
        work = Path(tmp)
        video = make_video(work)
        sha = hashlib.sha256(video.read_bytes()).hexdigest()
        shop, asset = "acceptance-shop", "acceptance-video"
        request = {
            "shop_id": shop, "asset_id": asset, "job_id": "f7-real-asr-ci",
            "root": str(video.parent), "relative_path": video.name, "expected_sha256": sha,
            "grant": {"shop_id": shop, "asset_id": asset, "issued_by": "trusted_server",
                      "source": "retailer_upload", "active": True, "rights_status": "APPROVED",
                      "media_type": "video", "mime_type": "video/mp4",
                      "relative_path": video.name, "sha256": sha, "has_audio": True},
            "model_dir": str(Path(args.model_dir).resolve()),
            "model_manifest": str(Path(args.manifest).resolve()),
            "python_bin": str(Path(args.python).absolute()),
            "language": "en", "threads": 2, "timeout_ms": 300000,
        }
        out = run(["node", "--input-type=module", "-e", JS], cwd=ROOT,
                  input=json.dumps(request), timeout=360)
        result = json.loads(out.stdout)
        produced = run_review_engine(args, video, sha)
    t, gaps = result["transcript"], result["gaps"]
    heard = _tokens(" ".join(w["word"] for w in t["words"]))
    reference = _tokens(REFERENCE)
    recall = sum(1 for w in set(reference) if w in set(heard)) / len(set(reference))
    pause_start = (CUT_A[1] - CUT_A[0]) * 1000
    pause_end = pause_start + PAUSE_SECONDS * 1000
    covering = [g for g in gaps["removable_gap_candidates"]
                if g["source_start_ms"] <= pause_start + 400 and g["source_end_ms"] >= pause_end - 400]
    receipt = {
        "version": "feature7_real_cpu_asr_acceptance_v1",
        "speech": "CC0 human speech (shotstack/test-media scott-ko.mp4) with a spliced 2.5 s pause",
        "transcription_status": t["transcription_status"],
        "local_cpu_inference_invoked": t["local_cpu_inference_invoked"],
        "model_revision": t["model_revision"], "model_bin_sha256": t["model_bin_sha256"],
        "language": t["language"], "word_count": len(t["words"]),
        "reference_vocabulary_recall": round(recall, 3),
        "decode_wall_seconds": t["actual_decode_wall_seconds"],
        "realtime_factor": t["actual_decode_realtime_factor"],
        "peak_rss_bytes": t["process_peak_rss_bytes"],
        "pause_trim_candidates": gaps["removable_gap_candidates"],
        "review_engine": produced,
        "gpu_used": False, "network_models": False,
    }
    Path(args.report).write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    assert t["transcription_status"] == "real_local_cpu_decoder_output", "not a real decode"
    assert t["local_cpu_inference_invoked"] is True and t["language"] == "en"
    assert recall >= 0.8, f"real model recall of the human reference too low: {recall:.2f}"
    assert covering, f"spliced pause was not proposed for trimming: {gaps}"
    assert all(not (w["startMs"] < covering[0]["source_end_ms"] and w["endMs"] > covering[0]["source_start_ms"])
               for w in t["words"]), "pause candidate overlaps a spoken word"
    print("PASS: real CPU faster-whisper transcript (human speech) drives caption words and pause trim")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
