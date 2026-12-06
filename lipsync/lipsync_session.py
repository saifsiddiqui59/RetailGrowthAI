"""One DEV lip-sync GPU execution (mode lipsync) on the serverless T4.

Reads <session>/inputs/manifest.json and the files it names from the private
output container (job SAS only), runs LatentSync 1.5 once per segment with
one loaded model, and writes <session>/<name>.mp4 plus lipsync-receipt.json.
Never starts or configures Azure resources; the operator workflow does that
inside scripts/ops/gpu_run_guard.py with teardown.

manifest.json: {"segments": [{"name": "seg01", "face": "seg01.png",
                              "audio": "seg01.wav", "steps": 20}]}
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
import wave
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "poster-engine"))

from gpu_dev_session import SessionError, Uploader, _gpu_info, _uuid  # noqa: E402

LATENTSYNC_ROOT = "/opt/latentsync"
WEIGHTS = "/mnt/retailgrowth-models/lipsync"
NAME = re.compile(r"^seg[0-9]{2}$")
FACE = re.compile(r"^seg[0-9]{2}\.(png|jpg|jpeg|mp4)$")
AUDIO = re.compile(r"^seg[0-9]{2}\.wav$")
MAX_SEGMENTS = 8
MAX_AUDIO_SECONDS = 20.0
BUDGET_SECONDS = 800  # container hard limit is 870 s
RECEIPT = "lipsync-receipt.json"


def parse_manifest(data):
    m = json.loads(data.decode("utf-8"))
    segs = m.get("segments") if isinstance(m, dict) else None
    if not isinstance(segs, list) or not 1 <= len(segs) <= MAX_SEGMENTS:
        raise SessionError("manifest needs 1-%d segments" % MAX_SEGMENTS)
    seen, out = set(), []
    for s in segs:
        name, face, audio = s.get("name"), s.get("face"), s.get("audio")
        steps = int(s.get("steps", 20))
        if not (isinstance(name, str) and NAME.fullmatch(name) and isinstance(face, str)
                and FACE.fullmatch(face) and isinstance(audio, str) and AUDIO.fullmatch(audio)):
            raise SessionError("bad segment entry")
        if name in seen or not 8 <= steps <= 30:
            raise SessionError("duplicate segment or steps out of range")
        seen.add(name)
        out.append({"name": name, "face": face, "audio": audio, "steps": steps})
    return out


def wav_seconds(path):
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def probe_seconds(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nk=1:nw=1", str(path)], capture_output=True, text=True, timeout=60)
    try:
        return round(float(out.stdout.strip()), 2)
    except ValueError:
        return None


def should_start(elapsed, audio_s, rate):
    """Start a segment only if it should finish inside the budget."""
    expected = audio_s * (rate if rate else 25.0)
    return elapsed + expected <= BUDGET_SECONDS


def main():
    if os.environ.get("RGAI_SESSION_MODE") != "lipsync":
        raise SystemExit("RGAI_SESSION_MODE must be lipsync")
    session = _uuid(os.environ.get("RGAI_SESSION_ID"), "RGAI_SESSION_ID")
    _uuid(os.environ.get("RGAI_SHOP_ID"), "RGAI_SHOP_ID")
    up = Uploader(os.environ.get("RGAI_OUT_SAS"), session)
    os.environ.pop("RGAI_OUT_SAS", None)
    receipt = {"schema": "retailgrowth.dev.lipsync-execution.v1", "mode": "lipsync",
               "session_id": session, "model": "LatentSync 1.5 (Apache-2.0)",
               "face_points": "MediaPipe Face Landmarker (Apache-2.0)", "gpu": _gpu_info(),
               "segments": {}, "ok": False, "human_reviewed": False,
               "commercial_publishing_allowed": False}
    t0 = time.monotonic()
    try:
        segments = parse_manifest(up.get("inputs/manifest.json", limit=64 * 1024))
        with tempfile.TemporaryDirectory(prefix="rgai-lipsync-") as tmp:
            tmp = Path(tmp)
            for s in segments:
                for key in ("face", "audio"):
                    (tmp / s[key]).write_bytes(up.get("inputs/" + s[key], limit=40 * 1024 * 1024))
                s["audio_seconds"] = round(wav_seconds(tmp / s["audio"]), 2)
                if not 0.5 <= s["audio_seconds"] <= MAX_AUDIO_SECONDS:
                    raise SessionError("segment audio must be 0.5-%d s" % MAX_AUDIO_SECONDS)
            from latentsync_runner import build_pipeline, lipsync
            boot = time.monotonic()
            pipe = build_pipeline(LATENTSYNC_ROOT, WEIGHTS, device="cuda")
            receipt["model_load_seconds"] = round(time.monotonic() - boot, 2)
            rate, done = None, 0
            for i, s in enumerate(segments):
                name = s["name"]
                if not should_start(time.monotonic() - t0, s["audio_seconds"], rate):
                    receipt["segments"][name] = {"skipped": "time budget", "audio_seconds": s["audio_seconds"]}
                    continue
                out = tmp / (name + ".mp4")
                try:
                    secs = lipsync(pipe, tmp / s["face"], tmp / s["audio"], out,
                                   steps=s["steps"], seed=1247 + i)
                except Exception as exc:  # noqa: BLE001 - record and go on
                    receipt["segments"][name] = {"error": (type(exc).__name__ + ": " + str(exc))[:500]}
                    continue
                rate = secs / max(s["audio_seconds"], 0.5)
                data = out.read_bytes()
                up.put(name + ".mp4", data, "video/mp4")
                receipt["segments"][name] = {"seconds": secs, "audio_seconds": s["audio_seconds"],
                                             "video_seconds": probe_seconds(out), "steps": s["steps"],
                                             "gpu_seconds_per_audio_second": round(rate, 2),
                                             "midshot_crop": pipe._rgai.get("last_crop"),
                                             "sha256": sha256(data).hexdigest(), "bytes": len(data)}
                done += 1
            if not done:
                raise SessionError("No lip-sync clip was produced")
            receipt["ok"] = True
    except BaseException as exc:  # noqa: BLE001 - always record why
        receipt["error"] = (type(exc).__name__ + ": " + str(exc))[:2000]
        receipt["traceback"] = traceback.format_exc()[-4000:]
    finally:
        receipt["execution_seconds"] = round(time.monotonic() - t0, 2)
        up.put(RECEIPT, json.dumps(receipt, indent=2).encode(), "application/json")
    print(json.dumps({k: receipt.get(k) for k in ("ok", "model_load_seconds", "execution_seconds")}))
    return 0 if receipt["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
