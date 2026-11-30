#!/usr/bin/env python3
"""Protected DEV staging of 46-function package with ALL nine listeners disabled.

Only writes exact Y1 appsettings; never touches Flex or activates consumers.
A separate protected handoff must prove drain and ownership before activation.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import p0249_y1_canary_guard as guard
from five_to_38_release import _pinned_package, OWNER as HTTP_OWNER, BACKUP as FIVE_BACKUP
from inspect_azure_connections_readonly import read_azure, safe_setting_map, function_names, inspect
from retirement_gate import ALL_HTTP_FUNCTIONS, EXPECTED_FULL_Y1_INDEX, Y1, RG
from inspect_worker_ownership import WORKERS, inventory

BACKUP = "RGAI_P0249_Y1_46_BASELINE_PACKAGE_REF"
OWNER = "RGAI_P0249_Y1_46_STAGE_RUN_ID"
ABSENT = "RGAI_P0249_Y1_46_BASELINE_ABSENT_DISABLE_FLAGS"
FLAGS = tuple("AzureWebJobs." + w + ".Disabled" for w in sorted(WORKERS))
MARKERS = (BACKUP, OWNER, ABSENT)
CONFIRM = "YES-P0249-DEV-Y1-STAGE-46-ALL-DISABLED"
PRIOR_STAGE = "46258630570"
# Only protected, independently verified successful prior deployments.
VERIFIED_PRIOR_STAGES = frozenset(("46254795341", PRIOR_STAGE))
PLANNER_MARKERS = ("RGAI_P0249_PLANNER_HANDOFF_RUN_ID", "RGAI_P0249_PLANNER_HANDOFF_BASELINE")


def trusted(env):
    if (env.get("GITHUB_ACTIONS") != "true" or env.get("GITHUB_REPOSITORY") !=
            "saifsiddiqui59/RetailGrowthAI" or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_EVENT_NAME") != "workflow_dispatch" or env.get("GITHUB_ENVIRONMENT") != "dev"
            or env.get("RGAI_P0249_STAGE_CONFIRM") != CONFIRM
            or not env.get("GITHUB_RUN_ID", "").isdecimal()
            or env.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("INERT_STAGE_PROTECTED_SCOPE_REQUIRED")
    return env["GITHUB_RUN_ID"]


def settings():
    raw = safe_setting_map(read_azure("functionapp", "config", "appsettings", "list", "-g", RG, "-n", Y1))
    if len({k.casefold() for k in raw}) != len(raw):
        raise RuntimeError("DUPLICATE_SETTING")
    # Linux setting names are case-sensitive. Do not silently normalize.
    expected = set(FLAGS) | set(MARKERS) | {HTTP_OWNER, FIVE_BACKUP, "WEBSITE_RUN_FROM_PACKAGE"}
    if any(k not in expected and k.casefold() in {x.casefold() for x in expected} for k in raw):
        raise RuntimeError("SETTING_CASE_DRIFT")
    return raw


def index():
    names = set(function_names(read_azure("functionapp", "function", "list", "-g", RG, "-n", Y1), Y1))
    if names - EXPECTED_FULL_Y1_INDEX:
        raise RuntimeError("UNKNOWN_OR_LONG_RENDER_INDEX")
    return names


def baseline(s, names):
    if (names != ALL_HTTP_FUNCTIONS or s.get(HTTP_OWNER) != "46234022837"
            or not _pinned_package(s.get(FIVE_BACKUP)) or not _pinned_package(s.get("WEBSITE_RUN_FROM_PACKAGE"))
            or s[FIVE_BACKUP] == s["WEBSITE_RUN_FROM_PACKAGE"]
            or any(k in s for k in MARKERS)
            or any(s.get(k, "true") != "true" for k in FLAGS)
            or s.get("SCM_DO_BUILD_DURING_DEPLOYMENT") != "true"
            or s.get("ENABLE_ORYX_BUILD") != "true"):
        raise RuntimeError("EXACT_38_BASELINE_REQUIRED")
    return {BACKUP: s["WEBSITE_RUN_FROM_PACKAGE"],
            ABSENT: json.dumps([k for k in FLAGS if k not in s], separators=(",", ":"))}


def owned(s, run):
    if (s.get(OWNER) != run or not _pinned_package(s.get(BACKUP))
            or s.get(HTTP_OWNER) != "46234022837" or not _pinned_package(s.get(FIVE_BACKUP))
            or s[BACKUP] == s[FIVE_BACKUP] or any(s.get(k) != "true" for k in FLAGS)):
        raise RuntimeError("INERT_STAGE_OWNER_OR_FLAGS_UNVERIFIED")
    try:
        absent = json.loads(s[ABSENT])
    except (KeyError, ValueError, TypeError):
        raise RuntimeError("INVALID_ABSENT_FLAG_BACKUP") from None
    if (not isinstance(absent, list) or any(type(k) is not str or k not in FLAGS for k in absent)
            or len(set(absent)) != len(absent)):
        raise RuntimeError("INVALID_ABSENT_FLAG_BACKUP")
    return absent


def mutate(args, runner=subprocess.run):
    result = runner(["az", "functionapp", "config", "appsettings", *args, "-g", RG, "-n", Y1,
                     "-o", "none", "--only-show-errors"], capture_output=True, text=True,
                    timeout=100, check=False)
    if result.returncode:
        raise RuntimeError("INERT_STAGE_WRITE_FAILED")


def write(values, runner=subprocess.run):
    if (not values or set(values) - (set(FLAGS) | set(MARKERS) | {"WEBSITE_RUN_FROM_PACKAGE"})
            or any(not isinstance(v, str) for v in values.values())
            or any(values[k] != "true" for k in set(values) & set(FLAGS))):
        raise RuntimeError("UNAPPROVED_STAGE_SETTING")
    with tempfile.TemporaryDirectory(prefix="rgai-inert46-") as root:
        os.chmod(root, 0o700)
        path = Path(root) / "settings.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump([{"name": k, "value": v, "slotSetting": False} for k,v in values.items()], out)
        mutate(["set", "--settings", "@" + str(path)], runner)


def remove_package_pointer(run):
    # Linux Y1 Oryx remote builds require removal of the active external ZIP
    # pointer. The exact rollback URI and all disable flags must exist first.
    current = settings()
    owned(current, run)
    if (current.get("WEBSITE_RUN_FROM_PACKAGE") != current[BACKUP]
            or current.get("ENABLE_ORYX_BUILD") != "true"
            or current.get("SCM_DO_BUILD_DURING_DEPLOYMENT") != "true"
            or index() != ALL_HTTP_FUNCTIONS):
        raise RuntimeError("REMOTE_BUILD_BASELINE_NOT_VERIFIED")
    mutate(["delete", "--setting-names", "WEBSITE_RUN_FROM_PACKAGE"])
    after = settings()
    owned(after, run)
    if ("WEBSITE_RUN_FROM_PACKAGE" in after
            or after.get(BACKUP) != current[BACKUP]
            or after.get("ENABLE_ORYX_BUILD") != "true"
            or after.get("SCM_DO_BUILD_DURING_DEPLOYMENT") != "true"):
        raise RuntimeError("REMOTE_BUILD_MODE_NOT_VERIFIED")


def remove(names, runner=subprocess.run):
    if not names or set(names) - (set(FLAGS) | set(MARKERS)):
        raise RuntimeError("UNAPPROVED_STAGE_DELETE")
    mutate(["delete", "--setting-names", *names], runner)


def connection_proof():
    p = inspect()
    if any(p.get(k) is not True for k in ("y1_running", "flex_running", "y1_same_core_connection_values",
                                          "y1_frontend_cors_allowed", "y1_all_original_http_indexed")):
        raise RuntimeError("CORE_CONNECTIONS_NOT_VERIFIED")
    return p


def reconcile_previous_inert_stage():
    """Retire only the known successful inert stage before refreshing it."""
    before = settings()
    prior = before.get(OWNER)
    if prior not in VERIFIED_PRIOR_STAGES:
        raise RuntimeError("PRIOR_STAGE_OWNER_NOT_VERIFIED")
    owned(before, prior)
    if (any(k in before for k in PLANNER_MARKERS)
            or index() != EXPECTED_FULL_Y1_INDEX
            or not _pinned_package(before.get("WEBSITE_RUN_FROM_PACKAGE"))
            or before["WEBSITE_RUN_FROM_PACKAGE"] == before[BACKUP]):
        raise RuntimeError("PRIOR_INERT_STAGE_NOT_SAFE_TO_REFRESH")
    evidence = inventory()
    if (evidence.get("y1_exact_short_worker_index") is not True
            or evidence.get("duplicate_potential_consumers") != []
            or evidence.get("shared_exact_planning_storage") is not True
            or evidence.get("planning_queues_zero_snapshot") is not True
            or evidence.get("y1_long_render_indexed") is not False
            or any(evidence.get("y1_worker_flags", {}).get(n) != "INDEXED_DISABLED_SETTING"
                   for n in WORKERS - {"render_campaign_reel"})
            or any(evidence.get("flex_worker_flags", {}).get(n) != "INDEXED_POTENTIAL_CONSUMER"
                   for n in WORKERS)):
        raise RuntimeError("PRIOR_STAGE_WORKER_OWNERSHIP_UNVERIFIED")
    guard.probe()
    if settings() != before:
        raise RuntimeError("PRIOR_STAGE_DRIFT")
    rollback(prior)
    print("P0249_INERT_REFRESH=ORIGINAL_38_BASELINE_RESTORED", flush=True)


def prepare(run):
    guard.verify()
    # Explicit prior successful stage, never an arbitrary owner or a
    # partially activated handoff. Restore original 38 using existing guard.
    if settings().get(OWNER) is not None:
        reconcile_previous_inert_stage()
    if connection_proof().get("y1_exact_http_only_index") is not True:
        raise RuntimeError("EXACT_HTTP_BASELINE_REQUIRED")
    before = settings()
    saved = baseline(before, index())
    guard.probe()
    if settings() != before or index() != ALL_HTTP_FUNCTIONS:
        raise RuntimeError("BASELINE_ADVANCED")
    write({**saved, OWNER: run, **{k: "true" for k in FLAGS}})
    after = settings()
    owned(after, run)
    if after.get(BACKUP) != saved[BACKUP] or after.get("WEBSITE_RUN_FROM_PACKAGE") != saved[BACKUP]:
        raise RuntimeError("ROLLBACK_PACKAGE_NOT_RETAINED")
    if index() != ALL_HTTP_FUNCTIONS:
        raise RuntimeError("UNEXPECTED_PREDEPLOY_INDEX")
    remove_package_pointer(run)
    print("P0249_INERT_STAGE_PREPARED=ALL_NINE_DISABLED_38_BACKUP_PINNED_REMOTE_BUILD_READY", flush=True)


def verify(run):
    guard.verify()
    s = settings()
    owned(s, run)
    if (index() != EXPECTED_FULL_Y1_INDEX or not _pinned_package(s.get("WEBSITE_RUN_FROM_PACKAGE"))
            or s["WEBSITE_RUN_FROM_PACKAGE"] == s[BACKUP]
            or connection_proof().get("y1_exact_full_short_worker_index") is not True):
        raise RuntimeError("INERT_46_INDEX_OR_PACKAGE_NOT_VERIFIED")
    guard.probe()
    if index() != EXPECTED_FULL_Y1_INDEX:
        raise RuntimeError("INDEX_CHANGED_AFTER_HEALTH")
    final = settings()
    owned(final, run)
    if final.get("WEBSITE_RUN_FROM_PACKAGE") != s["WEBSITE_RUN_FROM_PACKAGE"]:
        raise RuntimeError("PACKAGE_CHANGED_AFTER_HEALTH")
    print("P0249_INERT_46_STAGE=INDEXED_ALL_WORKERS_DISABLED_NOT_ACTIVATED", flush=True)


def rollback(run):
    guard.verify()
    s = settings()
    if not any(k in s for k in MARKERS):
        baseline(s, index())
        guard.probe()
        print("P0249_INERT_STAGE_ROLLBACK=UNCHANGED_38_NO_WRITE", flush=True)
        return
    if s.get(OWNER) != run:
        # Prepare can fail before claiming ownership. Never restore/delete a
        # prior stage as the new run. Prove the previous inert deployment is
        # still intact before returning a no-write rollback receipt.
        prior = s.get(OWNER)
        if prior not in VERIFIED_PRIOR_STAGES:
            raise RuntimeError("ROLLBACK_FOREIGN_OWNER")
        owned(s, prior)
        if (any(k in s for k in PLANNER_MARKERS)
                or index() != EXPECTED_FULL_Y1_INDEX
                or not _pinned_package(s.get("WEBSITE_RUN_FROM_PACKAGE"))
                or s["WEBSITE_RUN_FROM_PACKAGE"] == s[BACKUP]):
            raise RuntimeError("ROLLBACK_PRIOR_STAGE_UNVERIFIED")
        guard.probe()
        if settings() != s:
            raise RuntimeError("PRIOR_STAGE_DRIFT")
        print("P0249_INERT_STAGE_ROLLBACK=UNCHANGED_PRIOR_INERT_NO_WRITE", flush=True)
        return
    absent = owned(s, run)
    # During Oryx deployment the active ZIP pointer may be absent and the
    # host index temporarily empty. Owned backup and disabled flags are
    # mandatory; unknown/long-render registration still blocks mutation.
    index()
    write({"WEBSITE_RUN_FROM_PACKAGE": s[BACKUP]})
    after = settings()
    owned(after, run)
    if after.get("WEBSITE_RUN_FROM_PACKAGE") != s[BACKUP]:
        raise RuntimeError("ROLLBACK_POINTER_NOT_RESTORED")
    # Only Y1 ARM trigger resync. Never touch original Flex.
    p = subprocess.run(["az", "resource", "invoke-action", "-g", RG, "-n", Y1,
                        "--resource-type", "Microsoft.Web/sites", "--action", "syncfunctiontriggers",
                        "-o", "none", "--only-show-errors"], capture_output=True, timeout=120)
    if p.returncode:
        raise RuntimeError("ROLLBACK_RESYNC_FAILED")
    for _ in range(15):
        if index() == ALL_HTTP_FUNCTIONS:
            break
        time.sleep(12)
    else:
        raise RuntimeError("ROLLBACK_38_INDEX_UNVERIFIED_KEEP_DISABLED")
    guard.probe()
    if index() != ALL_HTTP_FUNCTIONS:
        raise RuntimeError("ROLLBACK_INDEX_DRIFT_KEEP_DISABLED")
    owned(settings(), run)
    remove([*absent, *MARKERS])
    restored = settings()
    baseline(restored, index())
    if restored.get("WEBSITE_RUN_FROM_PACKAGE") != s[BACKUP]:
        raise RuntimeError("ROLLBACK_BASELINE_DRIFT")
    guard.probe()
    print("P0249_INERT_STAGE_ROLLBACK=38_HTTP_RESTORED", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("prepare", "verify", "rollback"))
    args = parser.parse_args()
    try:
        {"prepare": prepare, "verify": verify, "rollback": rollback}[args.operation](trusted(os.environ))
    except Exception as exc:
        # Fixed internal error codes only, never external response content,
        # secrets, signed package pointers or command stderr.
        reasons = {"EXACT_38_BASELINE_REQUIRED", "EXACT_HTTP_BASELINE_REQUIRED",
                   "PRIOR_STAGE_OWNER_NOT_VERIFIED", "PRIOR_INERT_STAGE_NOT_SAFE_TO_REFRESH",
                   "PRIOR_STAGE_WORKER_OWNERSHIP_UNVERIFIED", "PRIOR_STAGE_DRIFT",
                   "ROLLBACK_FOREIGN_OWNER", "ROLLBACK_PRIOR_STAGE_UNVERIFIED",
                   "INERT_STAGE_OWNER_OR_FLAGS_UNVERIFIED", "CORE_CONNECTIONS_NOT_VERIFIED",
                   "INERT_STAGE_WRITE_FAILED", "ROLLBACK_38_INDEX_UNVERIFIED_KEEP_DISABLED",
                   "ROLLBACK_RESYNC_FAILED", "ROLLBACK_POINTER_NOT_RESTORED",
                   "BASELINE_ADVANCED", "INERT_46_INDEX_OR_PACKAGE_NOT_VERIFIED",
                   "REMOTE_BUILD_BASELINE_NOT_VERIFIED", "REMOTE_BUILD_MODE_NOT_VERIFIED"}
        if str(exc) in reasons:
            print("P0249_INERT_STAGE_REASON=" + str(exc), file=sys.stderr)
        print("P0249_INERT_STAGE=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
