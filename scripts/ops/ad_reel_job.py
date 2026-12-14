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
STORY = [sys.executable, str(HERE / "story_video" / "story_render.py")]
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


def run_traced(cmd, props):
    """Like run(capture=True), and every stderr line also goes to the console
    and (status lines only) to App Insights, so a failed story leaves a trace."""
    from worker_trace import trace
    proc = subprocess.Popen(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    import threading
    out = []
    reader = threading.Thread(target=lambda: out.append(proc.stdout.read()), daemon=True)
    reader.start()
    for line in proc.stderr:
        sys.stderr.write(line)
        trace(line, props)
    proc.wait()
    reader.join()
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd)
    return out[0] if out else ""


def say(line, props=None):
    """Print a worker status line and send it to App Insights."""
    from worker_trace import trace
    print(line, flush=True)
    trace(line, props)


def usd_inr(fetch=urlopen):
    """Owner rule: today's USD/INR rate, never below 95."""
    try:
        with fetch("https://api.frankfurter.app/latest?from=USD&to=INR", timeout=10) as r:
            return max(float(json.loads(r.read(4000))["rates"]["INR"]), INR_FLOOR)
    except Exception:  # noqa: BLE001 - the floor is always a valid rate
        return INR_FLOOR


def cost_inr(llm_usd, seconds, rate, per_second=COMPUTE_USD_PER_SECOND):
    return round((max(0.0, llm_usd) + max(0.0, seconds) * per_second) * max(rate, INR_FLOOR), 2)


class LongReelFailed(Exception):
    def __init__(self, step, llm, cause):
        super().__init__(step)
        self.step, self.llm, self.cause = step, llm, cause


def long_reel(claim, work, photos, parts, allowed, started):
    """A 1-15 minute reel as 30-second parts: a script per part (each knows
    what earlier parts said), one voice model for all parts, one music bed,
    parts joined into one MP4. Same steps, credits and checks as a 30 s reel.
    Returns (script cost in USD, stored in Azure Blob); raises LongReelFailed."""
    pdir, mp4, shown, clip = work / "parts", work / "reel.mp4", work / "shown.json", work / "motion.mp4"
    step, llm = "SCRIPT_FAILED", 0.0
    from ad_reel_queue import progress_reporter
    report = progress_reporter(json.loads(Path(claim).read_text()), "render")
    try:
        # Long video tab: the retailer already read (and maybe edited) and
        # approved the Creative Director's script, so it is used as is.
        approved = work / "approved.json"
        try:
            has_approved = run(QUEUE + ["approved", "--claim", str(claim), "--out", str(approved)],
                               capture=True).strip() == "1"
        except subprocess.CalledProcessError:  # Long video not released on this database yet
            has_approved = False
        if has_approved and (json.loads(approved.read_text()).get("script") or {}).get("kind") == "story":
            return story_reel(claim, work, photos, parts, approved)
        if not photos:
            raise LongReelFailed("SCRIPT_FAILED", 0.0, "STANDALONE_APPROVAL_REQUIRED")
        if has_approved:
            report("preparing")
            usage = json.loads(run(MAKE + ["parts-approved", "--approved", str(approved), "--out-dir", str(pdir)],
                                   capture=True))
            usage["approved_script"] = True
        else:
            usage = json.loads(run(MAKE + ["parts-script", "--photos", *photos, "--claim", str(claim), "--parts",
                                           str(parts), "--out-dir", str(pdir), "--max-motion",
                                           "1" if allowed else "0"], capture=True))
        llm = float(usage.get("usd") or 0)
        print("step 1 script (%d parts): %s" % (parts, json.dumps(usage)), flush=True)
        planned_motion = False
        if allowed:
            try:
                got = json.loads(run(QUEUE + ["motion-start", "--claim", str(claim), "--script",
                                              str(pdir / "part01.json")], capture=True))
            except subprocess.CalledProcessError:
                got = {"started": False, "reason": "START_FAILED"}
            print("AI motion shot: " + json.dumps(got), flush=True)
            planned_motion = bool(got.get("started"))
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "VOICE", "--charge", "prompt",
                     "--charge", "campaign_copy"])
        step = "VOICE_FAILED"
        print("step 2 voice: " + run(MAKE + ["parts-voice", "--dir", str(pdir), "--claim", str(claim)],
                                     capture=True).strip(), flush=True)
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "MUSIC", "--charge", "voiceover"])
        step = "RENDER_FAILED"
        print("plan: " + run(MAKE + ["parts-plan", "--dir", str(pdir), "--out", str(shown)], capture=True).strip(),
              flush=True)
        motion = {"motion": False, "clip": False}
        if planned_motion:
            motion = json.loads(run(QUEUE + ["motion", "--claim", str(claim), "--out", str(clip),
                                             "--wait-until", str(started + MOTION_WAIT)], capture=True))
            print("motion shot: " + json.dumps(motion), flush=True)
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "RENDER", "--script", str(shown)])
        extra = ["--motion", str(clip)] if motion.get("clip") else []
        base = MAKE + ["parts-render", "--photos", *photos, "--dir", str(pdir), "--claim", str(claim), "--out", str(mp4)]
        try:
            print("render: " + run(base + extra, capture=True).strip(), flush=True)
        except subprocess.CalledProcessError:
            if not extra:
                raise
            print("motion shot unusable, rendering without it", flush=True)
            extra = []
            print("render: " + run(base, capture=True).strip(), flush=True)
        if allowed:
            run(QUEUE + ["motion-settle", "--claim", str(claim), "--used" if extra else "--unused"])
        report("checking")
        print("self-check: " + run(MAKE + ["parts-qa", "--mp4", str(mp4), "--dir", str(pdir)], capture=True).strip(),
              flush=True)
        report("uploading")
        # Over 1 minute: too big for the media bucket (50 MB a file), so the
        # private reels container in Azure Blob (owner decision 2026-12-06).
        if parts > 2:
            print("stored: " + run(QUEUE + ["upload-blob", "--claim", str(claim), "--mp4", str(mp4)],
                                   capture=True).strip(), flush=True)
            return llm, True
        run(QUEUE + ["upload", "--claim", str(claim), "--mp4", str(mp4)])
        return llm, False
    except (subprocess.CalledProcessError, ValueError, KeyError) as exc:
        raise LongReelFailed(step, llm, type(exc).__name__) from None


def story_reel(claim, work, photos, parts, approved):
    """Long video "Cartoon story": the approved Hindi story drawn on CPU
    (cairo puppets, Kokoro voices, synthesised music), ending on the shop's
    photo. Same steps and credits as any reel; never any GPU."""
    mp4, step = work / "reel.mp4", "VOICE_FAILED"
    from ad_reel_queue import progress_reporter
    report = progress_reporter(json.loads(Path(claim).read_text()), "render")
    try:
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "VOICE", "--charge", "prompt",
                     "--charge", "campaign_copy"])
        cmd = STORY + ["render", "--script", str(approved), "--out", str(mp4), "--work", str(work / "story"), "--claim", str(claim)]
        step = "RENDER_FAILED"
        meta = json.loads(run(cmd, capture=True))
        print("story render: " + json.dumps(meta)[-2000:], flush=True)
        report("checking", 0, 0, int(meta["seconds"]), int(meta["seconds"]))
        # Verify actual output streams before storage, not visual quality.
        probe = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(mp4)], capture=True))
        if not {"video", "audio"}.issubset({s.get("codec_type") for s in probe.get("streams", [])}):
            raise ValueError("missing output streams")
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "MUSIC", "--charge", "voiceover"])
        run(QUEUE + ["progress", "--claim", str(claim), "--step", "RENDER"])
        report("uploading", 0, 0, int(meta["seconds"]), int(meta["seconds"]))
        if parts > 2:
            print("stored: " + run(QUEUE + ["upload-blob", "--claim", str(claim), "--mp4", str(mp4)],
                                   capture=True).strip(), flush=True)
            return 0.0, True
        run(QUEUE + ["upload", "--claim", str(claim), "--mp4", str(mp4)])
        return 0.0, False
    except (subprocess.CalledProcessError, ValueError, KeyError, IndexError) as exc:
        raise LongReelFailed(step, 0.0, type(exc).__name__) from None


def write_draft_once():
    """Long video tab: write one waiting script (the retailer reviews it
    before any video is made). Never raises: a failure is saved on the
    draft (an earlier script stays) and the reel queue still runs."""
    work = Path(tempfile.mkdtemp(prefix="lvdraft-"))
    os.chmod(work, 0o700)
    draft, out = work / "draft.json", work / "script.json"
    try:
        try:
            summary = json.loads(run(QUEUE + ["draft-claim", "--out-dir", str(work)], capture=True))
        except (subprocess.CalledProcessError, ValueError):  # Long video not released on this database yet
            return False
        props = {"video": str(summary.get("video", ""))[:8]}
        say("long video script: " + json.dumps(summary), props)
        if not summary.get("claimed"):
            return False
        started = time.time()
        try:
            usage = json.loads(run_traced(MAKE + ["draft", "--draft", str(draft), "--out-dir", str(work / "parts"),
                                                  "--out", str(out)], props))
            say("script written: " + json.dumps(usage), props)
            print(run(QUEUE + ["draft-save", "--draft", str(draft), "--script", str(out)], capture=True).strip(),
                  flush=True)
            cost = cost_inr(float(usage.get("usd") or 0), time.time() - started, usd_inr())
            say("script cost to us: INR %.2f" % cost, props)
        except (subprocess.CalledProcessError, ValueError, KeyError) as exc:
            from ad_reel_make import STORY_DRAFT_FAILURES
            code = (STORY_DRAFT_FAILURES.get(exc.returncode,
                    "STORY_QUALITY_REJECTED" if exc.returncode == 6 else "SCRIPT_FAILED")
                    if isinstance(exc, subprocess.CalledProcessError) else "SCRIPT_FAILED")
            if isinstance(exc, subprocess.CalledProcessError) and exc.returncode == 75:
                code = "CANCELLED_BY_USER"
            say("script failed: " + code, props)
            try:
                run(QUEUE + ["draft-save", "--draft", str(draft), "--error",
                             code])
            except subprocess.CalledProcessError:
                pass  # the 40-minute sweep frees it
        return True
    finally:
        for p in sorted(work.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        work.rmdir()


def main():
    work = Path(tempfile.mkdtemp(prefix="adreel-"))
    os.chmod(work, 0o700)
    claim, photo, script, voice, mp4 = (work / "claim.json", work / "photo.png", work / "script.json",
                                        work / "voice", work / "reel.mp4")
    if os.environ.get("RGAI_AD_REEL_QUEUE_URL"):
        run(WAKE + ["take"])  # best effort: stops KEDA starting a 2nd worker for this reel
    write_draft_once()  # Long video scripts are short work: do one first, then a reel
    summary = json.loads(run(QUEUE + ["claim", "--out", str(claim)], capture=True))
    print(json.dumps(summary), flush=True)
    if not summary.get("claimed"):
        return 0
    started = time.time()
    per_second = float(os.environ.get("RGAI_COMPUTE_USD_PER_SECOND") or COMPUTE_USD_PER_SECOND)
    rate, llm, fail, uploaded, blob = INR_FLOOR, 0.0, "SCRIPT_FAILED", False, False
    try:
        standalone = json.loads(claim.read_text()).get("standalone_story") is True
        if not standalone:
            run(QUEUE + ["source", "--claim", str(claim), "--out", str(photo)])
        rate = usd_inr()
        # Reel length (30 s, or 1-15 min made as 30-second parts) and extra photos.
        try:
            parts = json.loads(run(QUEUE + ["parts", "--claim", str(claim), "--out-dir", str(work)], capture=True))
        except (subprocess.CalledProcessError, ValueError):  # lengths not released on this database yet
            if standalone:
                raise
            parts = {"parts": 1}
        print("length: " + json.dumps(parts), flush=True)
        # The retailer's "Allow AI motion (GPU)" lets the plan use one GPU shot.
        try:
            allowed = run(QUEUE + ["motion-allowed", "--claim", str(claim)], capture=True).strip() == "1"
        except subprocess.CalledProcessError:  # AI motion not released on this database yet
            allowed = False
        if int(parts.get("parts") or 1) > 1:
            meta = json.loads((work / "parts.json").read_text())
            photos = ([] if standalone else [str(photo)]) + [str(work / n) for n in meta["photos"]]
            llm, blob = long_reel(claim, work, photos, int(meta["parts"]), allowed, started)
            uploaded = True
            return 0
        if standalone:
            raise LongReelFailed("SCRIPT_FAILED", 0.0, "STANDALONE_LENGTH_INVALID")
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
    except LongReelFailed as exc:
        fail, llm = exc.step, exc.llm
        print("step failed: %s (%s)" % (fail, exc.cause), flush=True)
    except (subprocess.CalledProcessError, ValueError, KeyError) as exc:
        print("step failed: %s (%s)" % (fail, type(exc).__name__), flush=True)
    finally:
        seconds = time.time() - started
        cost = cost_inr(llm, seconds, rate, per_second)
        print("cost to us: INR %.2f (script USD %.6f + %d s compute, USD/INR %.2f, floor 95)"
              % (cost, llm, seconds, rate), flush=True)
        args = (["--ok"] + (["--blob"] if blob else [])) if uploaded else ["--error", fail]
        try:
            run(QUEUE + ["finish", "--claim", str(claim), *args, "--inr", str(cost)])
        except subprocess.CalledProcessError:
            # Cancelled by the retailer: the reel is already closed and refunded.
            print("finish refused (reel cancelled or lease lost)", flush=True)
        for p in sorted(work.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        work.rmdir()
    return 0 if uploaded else 1


if __name__ == "__main__":
    sys.exit(main())
