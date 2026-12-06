#!/usr/bin/env python3
"""One ad reel, start to finish, inside the Azure Container Apps job.

Same steps as .github/workflows/retail-dev-ad-reel.yml (claim -> script ->
voice -> music/captions/render -> self-check -> upload -> finish), run as one
process so the Azure job can start it within about two minutes of the
retailer pressing "Make my ad reel". Credits are charged per finished step and
refunded on failure exactly as before. Prints numbers and step names only.

Environment: RGAI_SUPABASE_URL, RGAI_SUPABASE_SERVICE_KEY, RGAI_FOUNDRY_ENDPOINT,
RGAI_FOUNDRY_DEPLOYMENT, RGAI_FOUNDRY_API_KEY, optional RGAI_COMPUTE_USD_PER_SECOND.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
QUEUE = [sys.executable, str(HERE / "ad_reel_queue.py")]
MAKE = [sys.executable, str(HERE / "ad_reel_make.py")]
WAKE = [sys.executable, str(HERE / "ad_reel_wake.py")]
INR_FLOOR = 95.0
# Consumption pricing for the job's 4 vCPU + 8 GiB (USD 0.000024 per vCPU-s,
# 0.000003 per GiB-s); the monthly free grant is not subtracted here.
COMPUTE_USD_PER_SECOND = 4 * 0.000024 + 8 * 0.000003
# Longest wait for the GPU motion clip, counted from the claim (cold GPU start
# ~10 min + ~8 min run). The job's hard limit is 50 min.
MOTION_WAIT = 30 * 60


def run(cmd, *, capture=False):
    out = subprocess.run(cmd, check=True, text=True, stdout=subprocess.PIPE if capture else None)
    return out.stdout if capture else ""


def usd_inr(fetch=urlopen):
    """Owner rule: today's USD/INR rate, never below 95."""
    try:
        with fetch("https://api.frankfurter.app/latest?from=USD&to=INR", timeout=10) as r:
            return max(float(json.loads(r.read(4000))["rates"]["INR"]), INR_FLOOR)
    except Exception:  # noqa: BLE001 - the floor is always a valid rate
        return INR_FLOOR


def cost_inr(llm_usd, seconds, rate, per_second=COMPUTE_USD_PER_SECOND):
    return round((max(0.0, llm_usd) + max(0.0, seconds) * per_second) * max(rate, INR_FLOOR), 2)


def main():
    work = Path(tempfile.mkdtemp(prefix="adreel-"))
    os.chmod(work, 0o700)
    claim, photo, script, voice, mp4 = (work / "claim.json", work / "photo.png", work / "script.json",
                                        work / "voice", work / "reel.mp4")
    if os.environ.get("RGAI_AD_REEL_QUEUE_URL"):
        run(WAKE + ["take"])  # best effort: stops KEDA starting a 2nd worker for this reel
    summary = json.loads(run(QUEUE + ["claim", "--out", str(claim)], capture=True))
    print(json.dumps(summary), flush=True)
    if not summary.get("claimed"):
        return 0
    started = time.time()
    per_second = float(os.environ.get("RGAI_COMPUTE_USD_PER_SECOND") or COMPUTE_USD_PER_SECOND)
    rate, llm, fail, uploaded = INR_FLOOR, 0.0, "SCRIPT_FAILED", False
    try:
        run(QUEUE + ["source", "--claim", str(claim), "--out", str(photo)])
        rate = usd_inr()
        # The retailer's "Allow AI motion (GPU)" lets the plan use one GPU shot.
        try:
            allowed = run(QUEUE + ["motion-allowed", "--claim", str(claim)], capture=True).strip() == "1"
        except subprocess.CalledProcessError:  # AI motion not released on this database yet
            allowed = False
        usage = json.loads(run(MAKE + ["script", "--photo", str(photo), "--claim", str(claim), "--out", str(script),
                                       "--max-motion", "1" if allowed else "0"], capture=True))
        llm = float(usage.get("usd") or 0)
        print("step 1 script: " + json.dumps(usage), flush=True)
        planned_motion = False
        if allowed:  # queue the plan's GPU shot now, so the GPU works while CPU voices
            try:
                started_gpu = json.loads(run(QUEUE + ["motion-start", "--claim", str(claim), "--script",
                                                      str(script)], capture=True))
            except subprocess.CalledProcessError:
                started_gpu = {"started": False, "reason": "START_FAILED"}
            print("AI motion shot: " + json.dumps(started_gpu), flush=True)
            planned_motion = bool(started_gpu.get("started"))
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "VOICE", "--charge", "prompt",
                     "--charge", "campaign_copy", "--script", str(script)])
        fail = "VOICE_FAILED"
        run(MAKE + ["voice", "--script", str(script), "--claim", str(claim), "--out-dir", str(voice)])
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "MUSIC", "--charge", "voiceover"])
        fail = "RENDER_FAILED"
        run(MAKE + ["music", "--script", str(script), "--voice-dir", str(voice), "--out-dir", str(voice)])
        # AI motion shot (GPU, optional): wait for the clip at most until
        # MOTION_WAIT after the claim, then render without it if it is late.
        clip = work / "motion.mp4"
        motion = {"motion": False, "clip": False}
        if planned_motion:
            motion = json.loads(run(QUEUE + ["motion", "--claim", str(claim), "--out", str(clip),
                                             "--wait-until", str(started + MOTION_WAIT)], capture=True))
            print("motion shot: " + json.dumps(motion), flush=True)
        # Show the retailer the plan in seconds (what runs on CPU and GPU).
        shown = json.loads(script.read_text())
        shown["shot_plan"] = json.loads((voice / "plan.json").read_text()).get("shots", [])
        (work / "shown.json").write_text(json.dumps(shown))
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "RENDER", "--script", str(work / "shown.json")])
        extra = ["--motion", str(clip)] if motion.get("clip") else []
        try:
            run(MAKE + ["render", "--photo", str(photo), "--script", str(script), "--voice-dir", str(voice),
                        "--claim", str(claim), "--out", str(mp4), *extra])
        except subprocess.CalledProcessError:
            if not extra:
                raise
            print("motion shot unusable, rendering without it", flush=True)
            extra = []
            run(MAKE + ["render", "--photo", str(photo), "--script", str(script), "--voice-dir", str(voice),
                        "--claim", str(claim), "--out", str(mp4)])
        if allowed:  # charge the GPU shot only if it is in the reel; else refund
            run(QUEUE + ["motion-settle", "--claim", str(claim), "--used" if extra else "--unused"])
        print("self-check: " + run(MAKE + ["qa", "--mp4", str(mp4), "--script", str(script),
                                           "--voice-dir", str(voice)], capture=True).strip(), flush=True)
        run(QUEUE + ["upload", "--claim", str(claim), "--mp4", str(mp4)])
        uploaded = True
    except (subprocess.CalledProcessError, ValueError, KeyError) as exc:
        print("step failed: %s (%s)" % (fail, type(exc).__name__), flush=True)
    finally:
        seconds = time.time() - started
        cost = cost_inr(llm, seconds, rate, per_second)
        print("cost to us: INR %.2f (script USD %.6f + %d s compute, USD/INR %.2f, floor 95)"
              % (cost, llm, seconds, rate), flush=True)
        args = ["--ok"] if uploaded else ["--error", fail]
        run(QUEUE + ["finish", "--claim", str(claim), *args, "--inr", str(cost)])
        for p in sorted(work.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        work.rmdir()
    return 0 if uploaded else 1


if __name__ == "__main__":
    sys.exit(main())
