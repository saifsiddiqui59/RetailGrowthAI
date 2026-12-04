#!/usr/bin/env python3
"""Guaranteed GPU shutdown for RetailGrowthAI DEV (stop-only, never starts).

The owner pays for GPU while it is allocated, so every GPU session must end
with compute billing stopped, whether the run succeeded or failed.

Three layers, all in this file:

* ``run -- <command>``: wraps ONE complete GPU session (Feature 1 through the
  last GPU feature). The command gets a hard wall-clock limit, and a
  ``finally`` block plus SIGTERM/SIGINT/SIGHUP handlers always call
  ``teardown`` afterwards, on success, failure, timeout or cancellation.
* ``teardown``: immediately stops/deallocates every GPU resource found in the
  DEV subscription (grace 0). A workflow that runs GPU work must also call
  this from an ``if: always()`` step, so a killed runner is still covered.
* ``watchdog``: the same sweep with a grace period (default 15 minutes). The
  scheduled workflow ``retail-dev-gpu-watchdog.yml`` runs it every 10 minutes
  as an independent backstop, even if nobody remembers a GPU was started.

What "stop billing" means per resource kind (deallocate, not just stop):

* Container Apps job executions on a GPU workload profile: ``job stop``.
* Container Apps on a GPU workload profile: min replicas set to 0 and every
  active revision deactivated, so no replica stays scheduled.
* Dedicated GPU workload profiles: minimum node count set to 0 so idle GPU
  nodes are released.
* Virtual machines with a GPU size (Standard_N*): ``vm deallocate``. A VM that
  is only "stopped" still bills compute, so it is deallocated as well.
* GPU Container Apps jobs whose own Azure limits drift looser than the hard
  stop (manual trigger, 1 replica, 0 retries, replica timeout <= 900 s) are
  tightened back. Those limits are enforced by Azure itself, so every GPU
  execution ends within 15 minutes even if GitHub never runs this file again.

Nothing is created, started, scaled up or deleted; limits are only tightened. CPU resources are never
touched. Dry-run unless ``--execute``. No secrets are read or printed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import re
import signal
import subprocess
import sys
import time

DEFAULT_GRACE_MINUTES = 15
DEFAULT_RUN_LIMIT_MINUTES = 60
MAX_RUN_LIMIT_MINUTES = 120
TERMINAL = {"succeeded", "failed", "stopped", "cancelled", "canceled", "completed", "degraded"}
# Workload profile types that put a GPU behind the replica: serverless
# Consumption-GPU-NC8as-T4 / -NC24-A100 and dedicated NC/ND/NV families.
_GPU_PROFILE_TYPE = re.compile(r"gpu|^n[cdv]\d", re.I)
_GPU_VM_SIZE = re.compile(r"^standard_n[cdv]", re.I)


class TeardownError(RuntimeError):
    pass


def _az(args, runner=subprocess.run, *, parse=True):
    proc = runner(["az", *args, "--only-show-errors", "-o", "json"],
                  capture_output=True, text=True, timeout=180, check=False)
    if proc.returncode != 0:
        # Azure error text can echo request details; never print it here.
        raise TeardownError("Azure call failed: az " + " ".join(args[:3]))
    if not parse:
        return None
    try:
        return json.loads(proc.stdout or "null")
    except json.JSONDecodeError as exc:
        raise TeardownError("Malformed Azure CLI result: az " + " ".join(args[:3])) from exc


def _list(value):
    return value if isinstance(value, list) else []


def _props(row):
    p = row.get("properties") if isinstance(row, dict) else None
    return p if isinstance(p, dict) else (row if isinstance(row, dict) else {})


def _rg(resource_id):
    m = re.search(r"/resourcegroups/([^/]+)/", str(resource_id), re.I)
    return m.group(1) if m else ""


def _age_seconds(stamp, now):
    if not isinstance(stamp, str) or not stamp:
        return None
    text = stamp.strip().replace("Z", "+00:00")
    text = re.sub(r"\.(\d{6})\d+", r".\1", text)
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (now - when).total_seconds()


def _old_enough(stamp, now, grace_s):
    """Unknown age counts as old: a cost backstop must fail toward stopping."""
    if grace_s <= 0:
        return True
    age = _age_seconds(stamp, now)
    return age is None or age >= grace_s


def gpu_profiles(sub, runner):
    """Map lower-case environment id -> {gpu profile name: profile dict}."""
    result = {}
    for env in _list(_az(["containerapp", "env", "list", "--subscription", sub], runner)):
        env_id = str(env.get("id", "")).lower()
        gpu = {}
        for prof in _list(_props(env).get("workloadProfiles")):
            if isinstance(prof, dict) and _GPU_PROFILE_TYPE.search(str(prof.get("workloadProfileType", ""))):
                gpu[str(prof.get("name", ""))] = prof
        result[env_id] = {"name": env.get("name"), "rg": _rg(env.get("id")), "gpu": gpu}
    return result


MAX_REPLICA_TIMEOUT_S = 900


def job_limit_drift(props):
    """Ways a GPU job's own Azure limits are looser than the hard stop."""
    c = props.get("configuration") or {}
    m = c.get("manualTriggerConfig") or {}
    drift = []
    if str(c.get("triggerType", "")).lower() != "manual":
        drift.append("trigger_not_manual")
    timeout = c.get("replicaTimeout")
    if type(timeout) is not int or not 0 < timeout <= MAX_REPLICA_TIMEOUT_S:
        drift.append("replica_timeout")
    if c.get("replicaRetryLimit") not in (0, None):
        drift.append("retries")
    if m.get("parallelism") not in (1, None) or m.get("replicaCompletionCount") not in (1, None):
        drift.append("parallelism")
    return drift


def plan(sub, runner, *, grace_s, now=None):
    """Read-only: list every action needed to end GPU billing."""
    now = now or datetime.now(timezone.utc)
    envs = gpu_profiles(sub, runner)
    actions = []

    def on_gpu(props):
        env = envs.get(str(props.get("environmentId", "")).lower())
        return bool(env and props.get("workloadProfileName") in env["gpu"])

    for env in envs.values():
        for name, prof in env["gpu"].items():
            if type(prof.get("minimumCount")) is int and prof["minimumCount"] > 0:
                actions.append({"kind": "profile_min_zero", "env": env["name"], "rg": env["rg"],
                                "profile": name, "was": prof["minimumCount"]})

    for job in _list(_az(["containerapp", "job", "list", "--subscription", sub], runner)):
        if not on_gpu(_props(job)):
            continue
        name, rg = job.get("name"), _rg(job.get("id"))
        # Azure's own hard stop: a GPU job must be manual-only, one replica,
        # no retries and killed by Azure after MAX_REPLICA_TIMEOUT_S. That
        # holds even when no GitHub runner or watchdog is alive.
        drift = job_limit_drift(_props(job))
        if drift:
            actions.append({"kind": "job_harden", "job": name, "rg": rg, "drift": drift})
        rows = _az(["containerapp", "job", "execution", "list", "--name", name,
                    "--resource-group", rg, "--subscription", sub], runner)
        for ex in _list(rows):
            p = _props(ex)
            status = str(p.get("status") or ex.get("status") or "").lower()
            if status in TERMINAL:
                continue
            if _old_enough(p.get("startTime") or ex.get("startTime"), now, grace_s):
                actions.append({"kind": "job_stop", "job": name, "rg": rg,
                                "execution": ex.get("name"), "status": status or "unknown"})

    for app in _list(_az(["containerapp", "list", "--subscription", sub], runner)):
        p = _props(app)
        if not on_gpu(p):
            continue
        name, rg = app.get("name"), _rg(app.get("id"))
        scale = (p.get("template") or {}).get("scale") or {}
        if (scale.get("minReplicas") or 0) > 0:
            actions.append({"kind": "app_min_zero", "app": name, "rg": rg})
        revs = _az(["containerapp", "revision", "list", "--name", name,
                    "--resource-group", rg, "--subscription", sub], runner)
        for rev in _list(revs):
            rp = _props(rev)
            if rp.get("active") and _old_enough(rp.get("createdTime"), now, grace_s):
                actions.append({"kind": "app_revision_deactivate", "app": name, "rg": rg,
                                "revision": rev.get("name")})

    for vm in _list(_az(["vm", "list", "-d", "--subscription", sub], runner)):
        size = str(((vm.get("hardwareProfile") or {}).get("vmSize")) or "")
        if not _GPU_VM_SIZE.search(size):
            continue
        power = str(vm.get("powerState") or "").lower()
        if "deallocated" in power:
            continue
        name, rg = vm.get("name"), vm.get("resourceGroup") or _rg(vm.get("id"))
        stamp = None
        if "running" in power and grace_s > 0:
            view = _az(["vm", "get-instance-view", "--name", name, "--resource-group", rg,
                        "--subscription", sub], runner)
            statuses = _list(((view or {}).get("instanceView") or {}).get("statuses"))
            stamp = next((s.get("time") for s in statuses
                          if str(s.get("code", "")).startswith("ProvisioningState/")), None)
            if not _old_enough(stamp, now, grace_s):
                continue
        # Stopped-but-allocated still bills: deallocate regardless of age.
        actions.append({"kind": "vm_deallocate", "vm": name, "rg": rg,
                        "size": size, "power": power or "unknown"})
    return actions


def _apply(action, sub, runner):
    k = action["kind"]
    if k == "job_stop":
        args = ["containerapp", "job", "stop", "--name", action["job"],
                "--job-execution-name", action["execution"]]
    elif k == "app_min_zero":
        args = ["containerapp", "update", "--name", action["app"], "--min-replicas", "0"]
    elif k == "app_revision_deactivate":
        args = ["containerapp", "revision", "deactivate", "--name", action["app"],
                "--revision", action["revision"]]
    elif k == "profile_min_zero":
        args = ["containerapp", "env", "workload-profile", "update", "--name", action["env"],
                "--workload-profile-name", action["profile"], "--min-nodes", "0"]
    elif k == "job_harden":
        if "trigger_not_manual" in action["drift"]:
            # A scheduled/event GPU job can start itself; the CLI cannot turn
            # it back to manual, so a person must delete or fix it.
            raise TeardownError("GPU job is not manual-trigger; fix or delete it by hand")
        args = ["containerapp", "job", "update", "--name", action["job"],
                "--replica-timeout", str(MAX_REPLICA_TIMEOUT_S), "--replica-retry-limit", "0",
                "--parallelism", "1", "--replica-completion-count", "1"]
    elif k == "vm_deallocate":
        args = ["vm", "deallocate", "--name", action["vm"]]
    else:
        raise TeardownError("Unknown action kind")
    _az([*args, "--resource-group", action["rg"], "--subscription", sub], runner, parse=False)


def _key(action):
    return tuple(action.get(k) for k in ("kind", "rg", "job", "execution", "app",
                                          "revision", "env", "profile", "vm"))


def sweep(sub, *, grace_s, execute, runner=subprocess.run, now=None, sleep=time.sleep):
    actions = plan(sub, runner, grace_s=grace_s, now=now)
    done, failed = [], []
    if execute:
        for a in actions:
            try:
                _apply(a, sub, runner)
                done.append(a)
            except TeardownError as exc:
                failed.append({**a, "error": str(exc)})
        if done:
            # Read back. Job stop and VM deallocate are asynchronous, so allow
            # up to ~2 minutes before reporting a resource as still billing.
            wanted = {_key(a) for a in done}
            for attempt in range(5):
                stuck = [r for r in plan(sub, runner, grace_s=0, now=now) if _key(r) in wanted]
                if not stuck:
                    break
                if attempt < 4:
                    sleep(30)
            failed.extend({**s, "error": "still billing after stop"} for s in stuck)
    return {"mode": "LIVE" if execute else "DRY_RUN", "grace_seconds": grace_s,
            "found": len(actions), "actions": actions if not execute else done,
            "failed": failed, "gpu_billing_stopped": execute and not failed}


def _sub(value):
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", str(value or "")):
        raise TeardownError("Explicit canonical Azure subscription UUID required")
    return value


def run_guarded(command, sub, *, limit_s, runner=subprocess.run, popen=subprocess.Popen,
                teardown=None):
    """Run one GPU session, then ALWAYS tear down. Returns the exit code."""
    if not command:
        raise TeardownError("run needs a command after --")
    teardown = teardown or (lambda: sweep(sub, grace_s=0, execute=True, runner=runner))
    child = None
    code = 1

    def _signal(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    old = {s: signal.signal(s, _signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        child = popen(command, env={**os.environ, "RETAIL_GPU_RUN_GUARD_ACTIVE": "1"})
        try:
            code = child.wait(timeout=limit_s)
        except subprocess.TimeoutExpired:
            print(f"GPU session exceeded {limit_s}s hard limit; stopping it", file=sys.stderr)
            code = 124
    except KeyboardInterrupt:
        code = 130
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
        for s, h in old.items():
            signal.signal(s, h)
        result = teardown()
        print(json.dumps({"teardown": result}, sort_keys=True))
        if not result.get("gpu_billing_stopped"):
            print("GPU TEARDOWN INCOMPLETE: billing may continue; watchdog will retry",
                  file=sys.stderr)
            code = code or 3
    return code


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if "--" in argv:
        i = argv.index("--")
        argv, command = argv[:i], argv[i + 1:]
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("teardown", "watchdog", "run"))
    parser.add_argument("--subscription", required=True)
    parser.add_argument("--grace-minutes", type=int, default=DEFAULT_GRACE_MINUTES,
                        help="watchdog only: leave resources younger than this alone")
    parser.add_argument("--limit-minutes", type=int, default=DEFAULT_RUN_LIMIT_MINUTES,
                        help="run only: hard wall-clock limit for the whole GPU session")
    parser.add_argument("--execute", action="store_true",
                        help="teardown/watchdog: otherwise list actions only (run always executes)")
    args = parser.parse_args(argv)
    try:
        sub = _sub(args.subscription)
        if args.action == "run":
            if not 1 <= args.limit_minutes <= MAX_RUN_LIMIT_MINUTES:
                raise TeardownError(f"--limit-minutes must be 1..{MAX_RUN_LIMIT_MINUTES}")
            sys.exit(run_guarded(command, sub, limit_s=args.limit_minutes * 60))
        if not 0 <= args.grace_minutes <= 60:
            raise TeardownError("--grace-minutes must be 0..60")
        grace = 0 if args.action == "teardown" else args.grace_minutes * 60
        result = sweep(sub, grace_s=grace, execute=args.execute)
        print(json.dumps(result, sort_keys=True))
        if result["failed"]:
            sys.exit(3)
    except TeardownError as exc:
        parser.exit(2, "FAILED: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
