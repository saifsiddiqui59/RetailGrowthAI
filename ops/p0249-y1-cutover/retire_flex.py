#!/usr/bin/env python3
"""#249 Task 7: retire ONLY the original DEV Flex app and its FC1 plan.

Owner-authorized (2026-12-01 18:05 UTC, "You should delete flex"). Three
operations, each fail-closed and scoped to exact DEV resource names:

  gate    read-only: exact DEV scope, Y1 identity, exclusive Y1 worker
          ownership (all Flex workers disabled), Y1 20/20 health, and the
          Flex plan hosts only the Flex site.
  stop    stop Flex, require Stopped, then prove Y1 still healthy. On a
          failed Y1 proof, start Flex again (rollback) and fail.
  delete  require Flex Stopped and its plan exclusive, delete the site and
          then the empty FC1 plan, and prove both absent and Y1 healthy.

Never touches Y1, the shared storage account, queues, the CPU job, SWA,
Supabase, PROD or WineShopPOS.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import p0249_y1_canary_guard as guard
from inspect_worker_ownership import inventory
from verify_task4_runtime_config import validate_ownership

CONFIRM = "YES-P0249-DEV-RETIRE-FLEX-DELETE"
RG, FLEX, FLEX_PLAN = guard.RG, guard.FLEX_SITE, guard.FLEX_PLAN
SITE_TYPE, PLAN_TYPE = "Microsoft.Web/sites", "Microsoft.Web/serverfarms"


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def trusted(env):
    sha = env.get("GITHUB_SHA", "")
    require(env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_REPOSITORY") == "saifsiddiqui59/RetailGrowthAI"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_ENVIRONMENT") == "dev"
            and env.get("RGAI_P0249_RETIRE_CONFIRM") == CONFIRM
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and len(sha) == 40 and sha == env.get("REVIEWED_MAIN_SHA"),
            "RETIRE_PROTECTED_SCOPE_REQUIRED")


def az(*args, runner=subprocess.run, timeout=300):
    p = runner(["az", *args, "-o", "none", "--only-show-errors"],
               capture_output=True, text=True, timeout=timeout, check=False)
    require(p.returncode == 0, "AZURE_WRITE_FAILED")


def state():
    site = guard.resource(FLEX, SITE_TYPE)
    require(site.get("name") == FLEX, "FLEX_IDENTITY_MISMATCH")
    props = site.get("properties") or {}
    return props.get("state") or site.get("state")


def plan_is_exclusive():
    """The FC1 plan must exist and host exactly the Flex site, nothing else."""
    plan = guard.resource(FLEX_PLAN, PLAN_TYPE)
    require(plan.get("name") == FLEX_PLAN and (plan.get("sku") or {}).get("name") == "FC1",
            "FLEX_PLAN_IDENTITY_MISMATCH")
    sites = guard.command("resource", "list", "-g", RG, "--resource-type", SITE_TYPE)
    require(isinstance(sites, list), "SITE_INVENTORY_UNAVAILABLE")
    pid = str(plan.get("id", "")).lower()
    hosted = sorted(str(s.get("name")) for s in sites if isinstance(s, dict)
                    and str((s.get("properties") or {}).get("serverFarmId", "")).lower() == pid)
    # resource list may omit properties; fall back to reading each site.
    if not hosted:
        for s in sites:
            name = s.get("name") if isinstance(s, dict) else None
            if not isinstance(name, str):
                continue
            full = guard.resource(name, SITE_TYPE)
            if str((full.get("properties") or {}).get("serverFarmId", "")).lower() == pid:
                hosted.append(name)
    require(hosted == [FLEX], "FLEX_PLAN_NOT_EXCLUSIVE")
    return True


def gate():
    guard.group_scoped()
    guard.verify()
    observed = inventory()
    validate_ownership(observed)
    flags = observed.get("flex_worker_flags") or {}
    require(flags and all(v == "INDEXED_DISABLED_SETTING" for v in flags.values()),
            "FLEX_WORKERS_NOT_ALL_DISABLED")
    require(state() == "Running", "FLEX_STATE_UNEXPECTED")
    plan_is_exclusive()
    guard.probe()
    print("P0249_RETIRE_GATE=Y1_EXCLUSIVE_HEALTHY_FLEX_WORKERS_DISABLED_PLAN_EXCLUSIVE", flush=True)


def wait_state(expected, sleep=time.sleep, tries=20):
    for _ in range(tries):
        if state() == expected:
            return
        sleep(6)
    raise RuntimeError("FLEX_STATE_NOT_" + expected.upper())


def stop(sleep=time.sleep):
    guard.group_scoped()
    require(state() == "Running", "FLEX_STATE_UNEXPECTED")
    az("functionapp", "stop", "-g", RG, "-n", FLEX)
    wait_state("Stopped", sleep)
    print("P0249_FLEX_STOPPED=VERIFIED", flush=True)
    sleep(90)
    try:
        guard.verify()
        guard.probe()
    except Exception:
        az("functionapp", "start", "-g", RG, "-n", FLEX)
        wait_state("Running", sleep)
        print("P0249_FLEX_STOP_ROLLBACK=STARTED_AGAIN", flush=True)
        raise RuntimeError("Y1_UNHEALTHY_AFTER_FLEX_STOP")
    print("P0249_Y1_AFTER_FLEX_STOP=HEALTHY_20_OF_20", flush=True)


def delete():
    guard.group_scoped()
    require(state() == "Stopped", "FLEX_NOT_STOPPED")
    plan_is_exclusive()
    az("functionapp", "delete", "-g", RG, "-n", FLEX, "--keep-empty-plan")
    guard.assert_absent(FLEX, SITE_TYPE)
    print("P0249_FLEX_SITE=DELETED_ABSENT", flush=True)
    plans = guard.command("resource", "list", "-g", RG, "--resource-type", PLAN_TYPE)
    require(isinstance(plans, list), "SITE_INVENTORY_UNAVAILABLE")
    if any(isinstance(x, dict) and x.get("name") == FLEX_PLAN for x in plans):
        az("functionapp", "plan", "delete", "-g", RG, "-n", FLEX_PLAN, "--yes")
    guard.assert_absent(FLEX_PLAN, PLAN_TYPE)
    print("P0249_FLEX_PLAN=DELETED_ABSENT", flush=True)
    # guard.verify() pins the original Flex identity, which no longer exists;
    # re-read only the exact Y1 site and plan, then probe Y1 health.
    site, plan = guard.resource(guard.SITE, SITE_TYPE), guard.resource(guard.PLAN, PLAN_TYPE)
    require(site.get("name") == guard.SITE and plan.get("name") == guard.PLAN
            and (plan.get("sku") or {}).get("name") == "Y1", "Y1_IDENTITY_AFTER_DELETE")
    guard.probe()
    print("P0249_Y1_AFTER_FLEX_DELETE=HEALTHY_20_OF_20", flush=True)


REASONS = {"RETIRE_PROTECTED_SCOPE_REQUIRED", "AZURE_WRITE_FAILED", "FLEX_IDENTITY_MISMATCH",
           "FLEX_PLAN_IDENTITY_MISMATCH", "SITE_INVENTORY_UNAVAILABLE", "FLEX_PLAN_NOT_EXCLUSIVE",
           "FLEX_WORKERS_NOT_ALL_DISABLED", "FLEX_STATE_UNEXPECTED", "FLEX_STATE_NOT_STOPPED",
           "FLEX_STATE_NOT_RUNNING", "Y1_UNHEALTHY_AFTER_FLEX_STOP", "FLEX_NOT_STOPPED",
           "Y1_INDEX_OR_QUEUE_OWNERSHIP_INCOMPLETE", "WORKER_INVENTORY_INCOMPLETE",
           "EIGHT_SHORT_WORKERS_NOT_EXCLUSIVE", "LEGACY_LONG_RENDER_NOT_DISABLED",
           "Y1_IDENTITY_AFTER_DELETE"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("gate", "stop", "delete"))
    args = parser.parse_args()
    try:
        trusted(os.environ)
        {"gate": gate, "stop": stop, "delete": delete}[args.operation]()
    except Exception as exc:
        if str(exc) in REASONS:
            print("P0249_RETIRE_REASON=" + str(exc), file=sys.stderr)
        print("P0249_RETIRE_" + args.operation.upper() + "=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
