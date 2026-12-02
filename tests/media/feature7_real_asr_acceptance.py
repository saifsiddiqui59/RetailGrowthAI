#!/usr/bin/env python3
"""Feature7 REAL CPU speech-to-text acceptance (no mocks, no GPU, no network).

Run by .github/workflows/retailgrowthai-f7-real-asr.yml after the pinned
faster-whisper wheels and the SHA-verified Systran/faster-whisper-small
checkpoint are installed. Synthesises a short spoken MP4 (espeak-ng, two
phrases separated by a deliberate 2 s pause), then drives the production path:

  faster_whisper_cpu.mjs  (private MP4 -> 16 kHz WAV -> real CTranslate2 int8
                           decode -> signed transcript evidence)
  gap_cut_advisory.mjs    (pause-trim suggestions from the real word timings)

and checks that the model heard the words and that the pause is proposed for
trimming. Writes a small JSON receipt (no audio, no transcript text beyond the
synthetic phrase) for the CI artifact.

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

ROOT = Path(__file__).resolve().parents[2]
PHRASE_A = "Welcome to our store."
PHRASE_B = "Big Diwali sale today, twenty percent off on every saree."
EXPECTED = ("welcome", "store", "sale", "today", "percent", "off")
PAUSE_SECONDS = 2.0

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


def make_video(work: Path) -> Path:
    a, b, gap = work / "a.wav", work / "b.wav", work / "gap.wav"
    run(["espeak-ng", "-v", "en-us", "-s", "150", "-w", str(a), PHRASE_A])
    run(["espeak-ng", "-v", "en-us", "-s", "150", "-w", str(b), PHRASE_B])
    run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
         f"anullsrc=r=22050:cl=mono", "-t", str(PAUSE_SECONDS), str(gap)])
    speech = work / "speech.wav"
    run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(a), "-i", str(gap), "-i", str(b),
         "-filter_complex", "[0:a]aresample=22050[x];[1:a]aresample=22050[y];"
         "[2:a]aresample=22050[z];[x][y][z]concat=n=3:v=0:a=1[o]", "-map", "[o]", str(speech)])
    root = work / "private"
    root.mkdir(mode=0o700)
    video = root / "spoken.mp4"
    run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=navy:s=360x640:r=24",
         "-i", str(speech), "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(video)])
    return video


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
    t, gaps = result["transcript"], result["gaps"]
    heard = [re.sub(r"[^a-z]", "", w["word"].lower()) for w in t["words"]]
    found = [w for w in EXPECTED if w in heard]
    pauses = [g for g in gaps["removable_gap_candidates"] if g["proposed_remove_ms"] >= 1000]
    receipt = {
        "version": "feature7_real_cpu_asr_acceptance_v1",
        "transcription_status": t["transcription_status"],
        "local_cpu_inference_invoked": t["local_cpu_inference_invoked"],
        "model_revision": t["model_revision"], "model_bin_sha256": t["model_bin_sha256"],
        "language": t["language"], "word_count": len(t["words"]),
        "heard_words": heard, "expected_words_found": found,
        "decode_wall_seconds": t["actual_decode_wall_seconds"],
        "realtime_factor": t["actual_decode_realtime_factor"],
        "peak_rss_bytes": t["process_peak_rss_bytes"],
        "pause_trim_candidates_ms": [g["proposed_remove_ms"] for g in gaps["removable_gap_candidates"]],
        "gpu_used": False, "network_models": False,
    }
    Path(args.report).write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    assert t["transcription_status"] == "real_local_cpu_decoder_output", "not a real decode"
    assert t["local_cpu_inference_invoked"] is True and t["language"] == "en"
    assert len(found) >= 4, f"model heard too few expected words: {found}"
    assert len(pauses) == 1, f"expected exactly one >=1 s pause-trim candidate, got {gaps}"
    first_b = next(w for w in t["words"] if re.sub(r"[^a-z]", "", w["word"].lower()) in ("big", "diwali", "sale"))
    assert pauses[0]["source_end_ms"] <= first_b["startMs"] + 1, "pause candidate overlaps speech"
    print("PASS: real CPU faster-whisper transcript drives captions words and pause trim")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
