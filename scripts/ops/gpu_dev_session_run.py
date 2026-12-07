#!/usr/bin/env python3
"""One owner-approved DEV GPU session: F3 posters, then F5 motion, on one T4.

Owner approval: "Go for gpu" (2026-12-02 21:02 UTC), within the DEV budget
(rgai-dev-monthly-usd10). Must run as the command of
``gpu_run_guard.py run -- ...`` so teardown always follows (the guard sets
RETAIL_GPU_RUN_GUARD_ACTIVE=1; this script refuses without it).

What it does, in order (stops at the first failure):

1. Refuses unless the DEV monthly cost budget with an alert exists (same
   check as the F3 launcher) and the all-in per-second rate times the 900 s
   job timeout stays under the per-execution cap ($2.50 max).
2. Adds the serverless ``Consumption-GPU-NC8as-T4`` workload profile to the
   existing GPU environment if missing. Serverless GPU bills only while a
   replica runs; the profile itself has no idle cost or minimum nodes.
3. Writes two manual jobs (F3 and F5, each its own job): manual trigger,
   one replica, zero retries, replicaTimeout 900 s, digest-pinned private
   GHCR image, shared read-only model mount.
4. Starts F3, waits for it to end, then starts F5 (never both at once).
5. Downloads outputs from the private blob container to --out.

Secrets (GHCR pull token, output SAS) go into job secrets only and are
never printed. The SAS expires after two hours.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

GROUP = "rg-retailgrowth-dev"
ENVIRONMENT = "rgai-f5-gpu-canary-eastus"
PROFILE_WAIT_S = 1200
PROFILE_NAME = "gpu-t4"
PROFILE_TYPE = "Consumption-GPU-NC8as-T4"
# Owner 2026-12-07 "Lets start on A100": Wan 2.2 S2V-14B talking clips (mode
# talk) run on the serverless A100 profile (quota 2 already in this environment).
# Like T4, the profile has no idle cost; it bills only while a replica runs.
PROFILES = {"t4": (PROFILE_NAME, PROFILE_TYPE, 8.0, "56Gi"),
            "a100": ("gpu-a100", "Consumption-GPU-NC24-A100", 24.0, "220Gi")}
MODEL_BINDING = "rgai-models-readonly"
OUT_ACCOUNT = "rgaimodelseastus26"
OUT_CONTAINER = "gpu-session-outputs"
IMAGE = re.compile(r"^ghcr\.io/saifsiddiqui59/retailgrowthai-feature3-comfyui@sha256:[0-9a-f]{64}$")
# Lip-sync (LatentSync 1.5, owner request 2026-12-06) has its own image.
LIPSYNC_IMAGE = re.compile(r"^ghcr\.io/saifsiddiqui59/retailgrowthai-lipsync@sha256:[0-9a-f]{64}$")
LIPSYNC_FILE = re.compile(r"^(manifest\.json|seg[0-9]{2}\.(png|jpg|jpeg|mp4|wav))$")
LIPSYNC_MAX_FILES = 17
GHCR_USER = "saifsiddiqui59"
TIMEOUT_S = 900
MAX_CAP_USD = Decimal("2.50")
JOBS = {"f3": ("rgai-dev-f3-flux-t4", "feature3"), "f5": ("rgai-dev-f5-wan-t4", "feature5"),
        # Owner's consented self try-on (2026-12-06) reuses the F3 FLUX job.
        "self_tryon": ("rgai-dev-f3-flux-t4", "feature3"),
        "presenter": ("rgai-dev-f3-flux-t4", "feature3"),
        "lipsync": ("rgai-dev-lipsync-t4", "feature5"),
        # Flat ad v3 (2026-12-07): presenter walking clips reuse the F5 Wan job.
        "walk": ("rgai-dev-f5-wan-t4", "feature5"),
        "talk": ("rgai-dev-s2v-a100", "feature5")}
MODE_GPU = {"talk": "a100"}
MODE_SETS = {"f3,f5": ("f3", "f5"), "self_tryon": ("self_tryon",), "presenter": ("presenter",),
             "lipsync": ("lipsync",), "walk": ("walk",),
             "talk": ("talk",)}
WALK_FILE = re.compile(r"^(walk\.json|walk-[0-9]{2}\.png)$")
TALK_FILE = re.compile(r"^(talk\.json|talk-[0-9]{2}\.(png|wav))$")
PRESENTER_FILES = ("bedroom.jpg", "hall.jpg", "kitchen.jpg", "outfit.jpg", "person.jpg")
COMMANDS = {"lipsync": "/opt/retailgrowthai/lipsync/lipsync_session.py"}
SELF_TRYON_FILES = ("person.jpg", "face.jpg", "garment.jpg")
TERMINAL = {"succeeded", "failed", "stopped", "cancelled", "canceled", "degraded"}
API = "2025-01-01"


class SessionDenied(RuntimeError):
    pass


def az(args, *, parse=True, quiet_error=True, timeout=300):
    proc = subprocess.run(["az", *args, "--only-show-errors", "-o", "json"],
                          capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode != 0:
        detail = "" if quiet_error else proc.stderr[-600:]
        raise SessionDenied("Azure call failed: az " + " ".join(args[:4]) + (" " + detail if detail else ""))
    return json.loads(proc.stdout or "null") if parse else None


def log(msg, **kw):
    print(json.dumps({"t": datetime.now(timezone.utc).strftime("%H:%M:%S"), "msg": msg, **kw}), flush=True)


def job_body(*, sub, mode, image, session, shop, location, env_id, extra_env=()):
    name, feature = JOBS[mode]
    gpu = MODE_GPU.get(mode, "t4")
    profile, _, cpu, memory = PROFILES[gpu]
    return {
        "location": location,
        "tags": {"project": "retailgrowthai", "environment": "dev", "feature": feature,
                 "gpu": gpu + "-serverless",
                 "owner-approved": "2026-12-07" if gpu == "a100" else "2026-12-02"},
        "properties": {
            "environmentId": env_id,
            "workloadProfileName": profile,
            "configuration": {
                "triggerType": "Manual",
                "replicaTimeout": TIMEOUT_S,
                "replicaRetryLimit": 0,
                "manualTriggerConfig": {"parallelism": 1, "replicaCompletionCount": 1},
                "secrets": [{"name": "ghcr-pull", "value": os.environ["RGAI_GHCR_TOKEN"]},
                            {"name": "out-sas", "value": os.environ["RGAI_OUT_SAS"]}],
                "registries": [{"server": "ghcr.io", "username": GHCR_USER,
                                "passwordSecretRef": "ghcr-pull"}],
            },
            "template": {
                "containers": [{
                    "name": name,
                    "image": image,
                    "command": ["/usr/bin/timeout", "--signal=TERM", "--kill-after=15s", "870s",
                                "python", COMMANDS.get(mode, "/opt/retailgrowthai/poster-engine/gpu_dev_session.py")],
                    "env": [{"name": "RGAI_SESSION_MODE", "value": mode},
                            {"name": "RGAI_SESSION_ID", "value": session},
                            {"name": "RGAI_SHOP_ID", "value": shop},
                            {"name": "RGAI_OUT_SAS", "secretRef": "out-sas"},
                            *({"name": k, "value": v} for k, v in extra_env)],
                    "resources": {"cpu": cpu, "memory": memory},
                    "volumeMounts": [{"volumeName": "models", "mountPath": "/mnt/retailgrowth-models"}],
                }],
                "volumes": [{"name": "models", "storageType": "AzureFile",
                             "storageName": MODEL_BINDING}],
            },
        },
    }


def check_cost(rate, cap):
    rate, cap = Decimal(rate), Decimal(cap)
    if not (rate > 0 and 0 < cap <= MAX_CAP_USD and rate * TIMEOUT_S <= cap):
        raise SessionDenied(f"Worst case {rate * TIMEOUT_S} USD per execution exceeds cap {cap}")
    return rate * TIMEOUT_S


def wait_for_profile(sub, *, gpu="t4", limit_s=PROFILE_WAIT_S, every_s=20, sleep=time.sleep, now=time.monotonic):
    """Poll until the GPU profile exists and the environment update finished."""
    ptype = PROFILES[gpu][1]
    deadline = now() + limit_s
    while True:
        env = az(["containerapp", "env", "show", "-g", GROUP, "-n", ENVIRONMENT, "--subscription", sub])
        props = env["properties"]
        state = str(props.get("provisioningState", ""))
        has = any(p.get("workloadProfileType") == ptype for p in props.get("workloadProfiles") or [])
        if has and state == "Succeeded":
            log(f"serverless {gpu.upper()} workload profile ready")
            return env
        if state in ("Failed", "Canceled"):
            raise SessionDenied("GPU environment update ended " + state)
        if now() >= deadline:
            raise SessionDenied(f"{gpu.upper()} workload profile not ready after {limit_s} s (state {state})")
        sleep(every_s)


def ensure_profile(sub, gpu="t4"):
    pname, ptype = PROFILES[gpu][:2]
    env = az(["containerapp", "env", "show", "-g", GROUP, "-n", ENVIRONMENT, "--subscription", sub])
    profiles = env["properties"].get("workloadProfiles") or []
    if not any(p.get("workloadProfileType") == ptype for p in profiles):
        log(f"adding serverless {gpu.upper()} workload profile (no idle cost)")
        # Adding a profile is a long-running environment update that can take
        # well over 5 minutes (run 47409244051 timed out the blocking CLI call
        # at 300 s). The ARM operation keeps going when the CLI is stopped, so
        # give the call a short time, then poll the environment.
        try:
            az(["containerapp", "env", "workload-profile", "add", "-g", GROUP, "-n", ENVIRONMENT,
                "--workload-profile-name", pname, "--workload-profile-type", ptype,
                "--subscription", sub], parse=False, quiet_error=False, timeout=120)
        except subprocess.TimeoutExpired:
            log("profile add call is still running; polling the environment")
        env = wait_for_profile(sub, gpu=gpu)
    names = [p.get("name") for p in env["properties"]["workloadProfiles"]
             if p.get("workloadProfileType") == ptype]
    if names != [pname]:
        raise SessionDenied(f"Unexpected {gpu.upper()} profile layout: " + json.dumps(names))
    return env


def make_sas(sub):
    key = az(["storage", "account", "keys", "list", "-g", GROUP, "-n", OUT_ACCOUNT,
              "--subscription", sub])[0]["value"]
    os.environ["AZURE_STORAGE_KEY"] = key
    az(["storage", "container", "create", "--account-name", OUT_ACCOUNT, "--name", OUT_CONTAINER,
        "--public-access", "off", "--auth-mode", "key"])
    expiry = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%MZ")
    token = subprocess.run(
        ["az", "storage", "container", "generate-sas", "--account-name", OUT_ACCOUNT,
         "--name", OUT_CONTAINER, "--permissions", "rcw", "--expiry", expiry, "--https-only",
         "--auth-mode", "key", "-o", "tsv", "--only-show-errors"],
        capture_output=True, text=True, timeout=60, check=True).stdout.strip()
    print("::add-mask::" + token, flush=True)
    os.environ["RGAI_OUT_SAS"] = f"https://{OUT_ACCOUNT}.blob.core.windows.net/{OUT_CONTAINER}?{token}"


def put_job(sub, body, name):
    url = (f"https://management.azure.com/subscriptions/{sub}/resourceGroups/{GROUP}"
           f"/providers/Microsoft.App/jobs/{name}?api-version={API}")
    path = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / f"{name}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(body, f)
    try:
        az(["rest", "--method", "put", "--url", url, "--body", "@" + str(path)], parse=False)
    finally:
        path.unlink(missing_ok=True)
    for _ in range(40):
        live = az(["rest", "--method", "get", "--url", url])
        state = live["properties"].get("provisioningState")
        if state == "Succeeded":
            return live
        if state == "Failed":
            raise SessionDenied("Job provisioning failed: " + name)
        time.sleep(10)
    raise SessionDenied("Job provisioning timed out: " + name)


def run_execution(sub, name):
    started = az(["containerapp", "job", "start", "-g", GROUP, "-n", name, "--subscription", sub])
    execution = started.get("name") or started.get("id", "").rsplit("/", 1)[-1]
    log("execution started", job=name, execution=execution)
    t0 = time.monotonic()
    status = "unknown"
    while time.monotonic() - t0 < TIMEOUT_S + 240:
        time.sleep(20)
        row = az(["containerapp", "job", "execution", "show", "-g", GROUP, "-n", name,
                  "--job-execution-name", execution, "--subscription", sub])
        props = row.get("properties") or row
        status = str(props.get("status", "")).lower()
        if status in TERMINAL:
            break
    else:
        log("execution did not end in time; stopping it", job=name)
        az(["containerapp", "job", "stop", "-g", GROUP, "-n", name,
            "--job-execution-name", execution, "--subscription", sub], parse=False)
    props = row.get("properties") or row
    return {"job": name, "execution": execution, "status": status,
            "start": props.get("startTime"), "end": props.get("endTime"),
            "observed_seconds": round(time.monotonic() - t0, 1)}


def billed_seconds(ex):
    try:
        a = datetime.fromisoformat(ex["start"].replace("Z", "+00:00"))
        b = datetime.fromisoformat(ex["end"].replace("Z", "+00:00"))
        return max(0.0, (b - a).total_seconds())
    except (TypeError, ValueError, AttributeError, KeyError):
        return float(ex.get("observed_seconds") or TIMEOUT_S)


def check_input_names(mode, names):
    if mode == "lipsync":
        if ("manifest.json" not in names or len(names) > LIPSYNC_MAX_FILES
                or not all(LIPSYNC_FILE.fullmatch(n) for n in names)):
            raise SessionDenied("Lip-sync inputs must be manifest.json plus segNN.(png|jpg|mp4|wav)")
    elif mode == "talk":
        if "talk.json" not in names or len(names) > 7 or not all(TALK_FILE.fullmatch(n) for n in names):
            raise SessionDenied("Talk inputs must be talk.json plus up to 3 talk-NN.png/.wav pairs")
    elif mode == "walk":
        if "walk.json" not in names or len(names) > 5 or not all(WALK_FILE.fullmatch(n) for n in names):
            raise SessionDenied("Walk inputs must be walk.json plus up to 4 walk-NN.png")
    elif mode == "presenter":
        if names != sorted(PRESENTER_FILES):
            raise SessionDenied("Presenter inputs must be exactly " + ", ".join(PRESENTER_FILES))
    elif names != sorted(SELF_TRYON_FILES):
        raise SessionDenied("Self try-on inputs must be exactly " + ", ".join(SELF_TRYON_FILES))


def upload_inputs(session, folder, mode="self_tryon"):
    """Private inputs go to <session>/inputs/ of the private container
    (read by the job through its SAS) and are deleted after the run."""
    names = sorted(p.name for p in Path(folder).iterdir())
    check_input_names(mode, names)
    for name in names:
        az(["storage", "blob", "upload", "--account-name", OUT_ACCOUNT, "--container-name", OUT_CONTAINER,
            "--name", f"{session}/inputs/{name}", "--file", str(Path(folder) / name),
            "--overwrite", "true", "--auth-mode", "key"], parse=False)


def delete_inputs(session):
    subprocess.run(["az", "storage", "blob", "delete-batch", "--account-name", OUT_ACCOUNT,
                    "--source", OUT_CONTAINER, "--pattern", session + "/inputs/*",
                    "--auth-mode", "key", "--only-show-errors", "-o", "none"], timeout=300, check=False)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--subscription", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--shop", required=True)
    p.add_argument("--rate-usd-per-second", required=True)
    p.add_argument("--max-usd-per-execution", default="2.50")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--modes", default="f3,f5", choices=sorted(MODE_SETS))
    p.add_argument("--inputs-dir", type=Path)
    p.add_argument("--garment-b64", default="")
    p.add_argument("--presenter-set", default="wide", choices=("wide", "close", "walk"))
    a = p.parse_args(argv)
    if os.environ.get("RETAIL_GPU_RUN_GUARD_ACTIVE") != "1":
        raise SystemExit("Refused: run only inside gpu_run_guard.py run (teardown guaranteed)")
    modes = MODE_SETS[a.modes]
    if not (LIPSYNC_IMAGE if modes == ("lipsync",) else IMAGE).fullmatch(a.image):
        raise SystemExit("Refused: only the digest-pinned private GHCR image for this mode")
    if not os.environ.get("RGAI_GHCR_TOKEN"):
        raise SystemExit("Refused: GHCR pull token absent")
    if ("self_tryon" in modes) != bool(a.garment_b64):
        raise SystemExit("Refused: self_tryon needs --garment-b64 (and only it)")
    if (modes in (("self_tryon",), ("presenter",), ("lipsync",), ("walk",), ("talk",))) != bool(a.inputs_dir):
        raise SystemExit("Refused: self_tryon, presenter, lipsync, walk and talk need --inputs-dir (and only they)")
    worst = check_cost(a.rate_usd_per_second, a.max_usd_per_execution)
    import feature3_flux_gpu as f3
    f3._require_cost_budget(a.subscription, subprocess.run)
    log("budget and per-execution cap verified", worst_case_usd_per_execution=str(worst))
    env = ensure_profile(a.subscription, MODE_GPU.get(modes[0], "t4"))
    make_sas(a.subscription)
    summary = {"schema": "retailgrowth.dev.gpu-session.v1", "session_id": a.session,
               "shop_id": a.shop, "image": a.image, "rate_usd_per_second": a.rate_usd_per_second,
               "worst_case_usd_per_execution": str(worst), "executions": []}
    a.out.mkdir(parents=True, exist_ok=True)
    code = 0
    extra = (("RGAI_SELF_TRYON_GARMENT_B64", a.garment_b64),) if a.garment_b64 else ()
    if modes == ("presenter",):
        extra = (("RGAI_PRESENTER_SET", a.presenter_set),)
    try:
        if a.inputs_dir:
            upload_inputs(a.session, a.inputs_dir, modes[0])
        for mode in modes:
            name = JOBS[mode][0]
            put_job(a.subscription, job_body(sub=a.subscription, mode=mode, image=a.image,
                                             session=a.session, shop=a.shop,
                                             location=env["location"], env_id=env["id"],
                                             extra_env=extra), name)
            ex = run_execution(a.subscription, name)
            ex["estimated_usd"] = str(round(Decimal(a.rate_usd_per_second) * Decimal(billed_seconds(ex)), 4))
            summary["executions"].append({"mode": mode, **ex})
            log("execution ended", **ex)
            if ex["status"] != "succeeded":
                code = 1
                break
    finally:
        if a.inputs_dir:
            delete_inputs(a.session)
        subprocess.run(["az", "storage", "blob", "download-batch", "--account-name", OUT_ACCOUNT,
                        "--source", OUT_CONTAINER, "--pattern", a.session + "/*",
                        "--destination", str(a.out), "--auth-mode", "key", "--only-show-errors",
                        "-o", "none"], timeout=600, check=False)
        summary["estimated_total_usd"] = str(sum(Decimal(e["estimated_usd"]) for e in summary["executions"]))
        (a.out / "session.json").write_text(json.dumps(summary, indent=2))
        os.environ.pop("AZURE_STORAGE_KEY", None)
    return code


if __name__ == "__main__":
    sys.exit(main())
