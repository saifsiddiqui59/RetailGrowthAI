#!/usr/bin/env python3
"""ONE Feature 5 GPU reel execution for a retailer's /reel request (DEV).

Owner request 2026-12-02: "Lets add gpu as well for standalone reel and I
should able download it". Must run as the command of
``gpu_run_guard.py run -- ...`` so teardown always follows (the guard sets
RETAIL_GPU_RUN_GUARD_ACTIVE=1; this script refuses without it).

Reuses the one-pass session's pieces (scripts/ops/gpu_dev_session_run.py):
the same budget check, per-execution cap, serverless T4 profile, private
output container and the SAME manual job ``rgai-dev-f5-wan-t4`` (manual
trigger, 1 replica, 0 retries, replicaTimeout 900 s). Only F5 runs; no F3.
The retailer's normalised image is uploaded as ``<request>/reel-source.png``
and the job reads it with the motion prompt from its env.

The database claim, source download, MP4 upload and finish happen outside
this script (scripts/ops/f5_gpu_reel_queue.py), so no tenant credential is
ever given to the GPU container.
"""
from __future__ import annotations

import argparse
import base64
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gpu_dev_session_run as s  # noqa: E402
import f5_gpu_reel_queue as q  # noqa: E402

INPUT_NAME = "reel-source.png"


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--subscription", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--source", required=True, type=Path)
    p.add_argument("--rate-usd-per-second", required=True)
    p.add_argument("--max-usd-per-execution", default="2.50")
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args(argv)
    if os.environ.get("RETAIL_GPU_RUN_GUARD_ACTIVE") != "1":
        raise SystemExit("Refused: run only inside gpu_run_guard.py run (teardown guaranteed)")
    if not s.IMAGE.fullmatch(a.image):
        raise SystemExit("Refused: only the digest-pinned private ComfyUI GHCR image")
    if not os.environ.get("RGAI_GHCR_TOKEN"):
        raise SystemExit("Refused: GHCR pull token absent")
    claim = q.load_claim(a.claim)
    data = a.source.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) > 8 << 20:
        raise SystemExit("Refused: normalised PNG source required")
    worst = s.check_cost(a.rate_usd_per_second, a.max_usd_per_execution)
    import feature3_flux_gpu as f3
    f3._require_cost_budget(a.subscription, subprocess.run)
    s.log("budget and per-execution cap verified", worst_case_usd_per_execution=str(worst))
    env = s.ensure_profile(a.subscription)
    s.make_sas(a.subscription)
    session = claim["request_id"]
    a.out.mkdir(parents=True, exist_ok=True)
    result = {"schema": "retailgrowth.dev.f5-gpu-reel.v1", "request_id": session,
              "shop_id": claim["shop_id"], "image": a.image, "executions": []}
    code = 1
    try:
        s.az(["storage", "blob", "upload", "--account-name", s.OUT_ACCOUNT, "--container-name",
              s.OUT_CONTAINER, "--name", f"{session}/{INPUT_NAME}", "--file", str(a.source),
              "--content-type", "image/png", "--overwrite", "true", "--auth-mode", "key"], parse=False)
        prompt = base64.b64encode(q.motion_prompt(claim["prompt"]).encode()).decode()
        name = s.JOBS["f5"][0]
        s.put_job(a.subscription, s.job_body(
            sub=a.subscription, mode="f5", image=a.image, session=session, shop=claim["shop_id"],
            location=env["location"], env_id=env["id"],
            extra_env=(("RGAI_F5_INPUT_NAME", INPUT_NAME), ("RGAI_F5_PROMPT_B64", prompt))), name)
        ex = s.run_execution(a.subscription, name)
        ex["estimated_usd"] = str(round(Decimal(a.rate_usd_per_second) * Decimal(s.billed_seconds(ex)), 4))
        result["executions"].append(ex)
        s.log("execution ended", **ex)
        code = 0 if ex["status"] == "succeeded" else 1
    finally:
        subprocess.run(["az", "storage", "blob", "download-batch", "--account-name", s.OUT_ACCOUNT,
                        "--source", s.OUT_CONTAINER, "--pattern", session + "/f5-*",
                        "--destination", str(a.out), "--auth-mode", "key", "--only-show-errors",
                        "-o", "none"], timeout=600, check=False)
        result["estimated_usd"] = (result["executions"][0]["estimated_usd"] if result["executions"]
                                   else "0")
        (a.out / "reel-run.json").write_text(json.dumps(result, indent=2))
        os.environ.pop("AZURE_STORAGE_KEY", None)
    return code


if __name__ == "__main__":
    sys.exit(main())
