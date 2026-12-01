#!/usr/bin/env python3
"""Protected DEV refresh of the LIVE Y1 46-function package from reviewed main.

The Y1 app is the exclusive owner of the eight short workers (Flex copies are
disabled) and must keep that ownership. Unlike the inert stage, this never
changes a worker flag or Flex: it pins the current package for rollback,
publishes the same-run verified 46 package, then proves the exact index,
unchanged worker flags, unchanged exclusive ownership and health. Any failure
restores the pinned package pointer. Writes only Y1 app settings it owns.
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
from five_to_38_release import _pinned_package
from inspect_azure_connections_readonly import read_azure, safe_setting_map, function_names
from inspect_worker_ownership import WORKERS
from retirement_gate import EXPECTED_FULL_Y1_INDEX, Y1, RG

CONFIRM = "YES-P0249-DEV-Y1-LIVE-REFRESH-46"
OWNER = "RGAI_P0249_Y1_LIVE_REFRESH_RUN_ID"
BACKUP = "RGAI_P0249_Y1_LIVE_REFRESH_BASELINE"
MARKERS = (OWNER, BACKUP)
POINTER = "WEBSITE_RUN_FROM_PACKAGE"
FLAGS = tuple("AzureWebJobs." + w + ".Disabled" for w in sorted(WORKERS))
LONG = "render_campaign_reel"


def added_functions(env=os.environ):
    """Functions this release adds: on main's expected index, not yet live."""
    raw = env.get("RGAI_P0249_ADDED_FUNCTIONS", "") or ""
    names = {x.strip() for x in raw.split(",") if x.strip()}
    require(names <= EXPECTED_FULL_Y1_INDEX - {"p0249_health"} and LONG not in names,
            "ADDED_FUNCTIONS_NOT_ON_MAIN")
    return frozenset(names)


def before_index():
    return EXPECTED_FULL_Y1_INDEX - added_functions()


def scoped():
    """Exact DEV subscription and Y1 identity. Flex was retired on
    2026-12-01 (run 46724881457), so guard.verify(), which pins Flex, no
    longer applies."""
    expected = os.environ.get("RGAI_DEV_EXPECTED_SUBSCRIPTION", "")
    require(expected and guard.command("account", "show").get("id") == expected,
            "DEV_SUBSCRIPTION_UNVERIFIED")
    site = guard.resource(guard.SITE, "Microsoft.Web/sites")
    plan = guard.resource(guard.PLAN, "Microsoft.Web/serverfarms")
    require(site.get("name") == guard.SITE and plan.get("name") == guard.PLAN
            and (plan.get("sku") or {}).get("name") == "Y1", "Y1_IDENTITY_UNVERIFIED")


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
            and env.get("RGAI_P0249_REFRESH_CONFIRM") == CONFIRM
            and env.get("GITHUB_RUN_ID", "").isdecimal()
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and len(sha) == 40 and sha == env.get("REVIEWED_MAIN_SHA"),
            "LIVE_REFRESH_PROTECTED_SCOPE_REQUIRED")
    return env["GITHUB_RUN_ID"]


def settings(reader=read_azure):
    raw = safe_setting_map(reader("functionapp", "config", "appsettings", "list", "-g", RG, "-n", Y1))
    require(len({k.casefold() for k in raw}) == len(raw), "DUPLICATE_SETTING")
    known = set(FLAGS) | set(MARKERS) | {POINTER}
    require(not any(k not in known and k.casefold() in {x.casefold() for x in known} for k in raw),
            "SETTING_CASE_DRIFT")
    return raw


def index(reader=read_azure):
    names = set(function_names(reader("functionapp", "function", "list", "-g", RG, "-n", Y1), Y1))
    require(not names - EXPECTED_FULL_Y1_INDEX, "UNKNOWN_OR_LONG_RENDER_INDEX")
    return names


def flags(s):
    """Exact worker-flag state, including absence; never reinterpreted."""
    return {k: s.get(k) for k in FLAGS}


def live_owner_state(names, s):
    """Y1 is the only worker host: every indexed short worker enabled, the
    780 s renderer never indexed (it runs as the CPU job)."""
    require(LONG not in names, "LEGACY_LONG_RENDER_NOT_DISABLED")
    short = (WORKERS - {LONG}) & names
    require(short >= (WORKERS - {LONG}) - added_functions(), "WORKER_INVENTORY_INCOMPLETE")
    require(all(str(s.get("AzureWebJobs." + w + ".Disabled", "false")).lower() in ("false", "0")
                for w in short), "EIGHT_SHORT_WORKERS_NOT_EXCLUSIVE")


def mutate(args, runner=subprocess.run):
    result = runner(["az", "functionapp", "config", "appsettings", *args, "-g", RG, "-n", Y1,
                     "-o", "none", "--only-show-errors"], capture_output=True, text=True,
                    timeout=100, check=False)
    require(result.returncode == 0, "LIVE_REFRESH_WRITE_FAILED")


def write(values, runner=subprocess.run):
    require(values and not set(values) - {*MARKERS, POINTER}
            and all(isinstance(v, str) for v in values.values()), "UNAPPROVED_REFRESH_SETTING")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="rgai-y1-refresh-") as root:
        os.chmod(root, 0o700)
        path = Path(root) / "settings.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump([{"name": k, "value": v, "slotSetting": False} for k, v in values.items()], out)
        mutate(["set", "--settings", "@" + str(path)], runner)


def owned(s, run):
    require(s.get(OWNER) == run and _pinned_package(s.get(BACKUP)), "LIVE_REFRESH_OWNER_UNVERIFIED")


def prepare(run):
    scoped()
    before = settings()
    # A prior successful refresh leaves its markers; a failed one restores
    # and removes them. Anything else is ambiguous and blocks.
    prior = before.get(OWNER)
    require(prior is None or (prior.isdecimal() and _pinned_package(before.get(BACKUP))),
            "PRIOR_REFRESH_STATE_UNVERIFIED")
    live = index()
    require(live == before_index(), "LIVE_46_INDEX_REQUIRED")
    require(_pinned_package(before.get(POINTER)), "LIVE_PACKAGE_POINTER_UNPINNED")
    require(before.get("SCM_DO_BUILD_DURING_DEPLOYMENT") == "true"
            and before.get("ENABLE_ORYX_BUILD") == "true", "REMOTE_BUILD_SETTINGS_REQUIRED")
    live_owner_state(live, before)
    guard.probe()
    require(settings() == before, "BASELINE_ADVANCED")
    write({OWNER: run, BACKUP: before[POINTER]})
    after = settings()
    owned(after, run)
    require(after.get(BACKUP) == before[POINTER] and after.get(POINTER) == before[POINTER]
            and flags(after) == flags(before), "ROLLBACK_PACKAGE_NOT_RETAINED")
    # Linux Y1 Oryx remote build requires removing the external ZIP pointer.
    mutate(["delete", "--setting-names", POINTER])
    removed = settings()
    owned(removed, run)
    require(POINTER not in removed and flags(removed) == flags(before),
            "REMOTE_BUILD_MODE_NOT_VERIFIED")
    print("P0249_LIVE_REFRESH_PREPARED=BACKUP_PINNED_FLAGS_UNCHANGED", flush=True)
    return flags(before)


def verify(run, expected_flags):
    scoped()
    s = settings()
    owned(s, run)
    require(index() == EXPECTED_FULL_Y1_INDEX and _pinned_package(s.get(POINTER))
            and s[POINTER] != s[BACKUP] and flags(s) == expected_flags,
            "LIVE_46_INDEX_PACKAGE_OR_FLAGS_NOT_VERIFIED")
    live_owner_state(index(), s)
    guard.probe()
    final = settings()
    require(index() == EXPECTED_FULL_Y1_INDEX and final.get(POINTER) == s[POINTER]
            and flags(final) == expected_flags, "LIVE_STATE_CHANGED_AFTER_HEALTH")
    print("P0249_LIVE_REFRESH=46_INDEXED_SHORT_OWNERSHIP_UNCHANGED_HEALTHY", flush=True)


def rollback(run, sleep=time.sleep):
    scoped()
    s = settings()
    if s.get(OWNER) != run:
        # Prepare failed before claiming: nothing of ours to restore.
        require(index() == before_index() and _pinned_package(s.get(POINTER)),
                "ROLLBACK_UNOWNED_STATE_UNVERIFIED")
        print("P0249_LIVE_REFRESH_ROLLBACK=UNCHANGED_NO_WRITE", flush=True)
        return
    owned(s, run)
    index()
    write({POINTER: s[BACKUP]})
    after = settings()
    require(after.get(POINTER) == s[BACKUP], "ROLLBACK_POINTER_NOT_RESTORED")
    p = subprocess.run(["az", "resource", "invoke-action", "-g", RG, "-n", Y1,
                        "--resource-type", "Microsoft.Web/sites", "--action", "syncfunctiontriggers",
                        "-o", "none", "--only-show-errors"], capture_output=True, timeout=120)
    require(p.returncode == 0, "ROLLBACK_RESYNC_FAILED")
    for _ in range(15):
        if index() == before_index():
            break
        sleep(12)
    else:
        raise RuntimeError("ROLLBACK_46_INDEX_UNVERIFIED")
    guard.probe()
    mutate(["delete", "--setting-names", *MARKERS])
    restored = settings()
    require(restored.get(POINTER) == s[BACKUP] and not any(k in restored for k in MARKERS),
            "ROLLBACK_BASELINE_DRIFT")
    print("P0249_LIVE_REFRESH_ROLLBACK=PRIOR_PACKAGE_RESTORED", flush=True)


REASONS = {
    "LIVE_REFRESH_PROTECTED_SCOPE_REQUIRED", "PRIOR_REFRESH_STATE_UNVERIFIED",
    "LIVE_46_INDEX_REQUIRED", "LIVE_PACKAGE_POINTER_UNPINNED", "REMOTE_BUILD_SETTINGS_REQUIRED",
    "BASELINE_ADVANCED", "ROLLBACK_PACKAGE_NOT_RETAINED", "REMOTE_BUILD_MODE_NOT_VERIFIED",
    "LIVE_46_INDEX_PACKAGE_OR_FLAGS_NOT_VERIFIED", "LIVE_STATE_CHANGED_AFTER_HEALTH",
    "LIVE_REFRESH_OWNER_UNVERIFIED", "LIVE_REFRESH_WRITE_FAILED", "ROLLBACK_POINTER_NOT_RESTORED",
    "ROLLBACK_RESYNC_FAILED", "ROLLBACK_46_INDEX_UNVERIFIED", "ROLLBACK_BASELINE_DRIFT",
    "ROLLBACK_UNOWNED_STATE_UNVERIFIED", "LIVE_SHORT_INDEX_UNVERIFIED",
    "ADDED_FUNCTIONS_NOT_ON_MAIN", "DEV_SUBSCRIPTION_UNVERIFIED", "Y1_IDENTITY_UNVERIFIED",
    "Y1_INDEX_OR_QUEUE_OWNERSHIP_INCOMPLETE", "EIGHT_SHORT_WORKERS_NOT_EXCLUSIVE",
    "LEGACY_LONG_RENDER_NOT_DISABLED", "WORKER_INVENTORY_INCOMPLETE",
}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("prepare", "verify", "rollback"))
    parser.add_argument("--flags-file")
    args = parser.parse_args()
    try:
        run = trusted(os.environ)
        if args.operation == "prepare":
            snapshot = prepare(run)
            # Worker flag values are booleans/absence, not secrets.
            Path(args.flags_file).write_text(json.dumps(snapshot, sort_keys=True))
        elif args.operation == "verify":
            verify(run, json.loads(Path(args.flags_file).read_text()))
        else:
            rollback(run)
    except Exception as exc:
        if str(exc) in REASONS:
            print("P0249_LIVE_REFRESH_REASON=" + str(exc), file=sys.stderr)
        print("P0249_LIVE_REFRESH=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
