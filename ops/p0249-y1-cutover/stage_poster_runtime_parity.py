#!/usr/bin/env python3
"""Protected Y1 configuration parity for existing DEV CPU poster service.

No new cloud resource, paid provider, queue operation or Flex setting write.
Copy only absent, independently enabled Flex CPU poster flags. Existing false
or ambiguous configuration remains blocked. Readback is not full acceptance.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import p0249_y1_canary_guard as guard
from inspect_azure_connections_readonly import inspect, read_azure, safe_setting_map
from inspect_worker_ownership import inventory
from retirement_gate import RG, FLEX, Y1

READ_ONLY = "YES-P0249-DEV-TASK3-TASK4"
STAGE = "YES-P0249-DEV-TASK3-TASK4-STAGE-PARITY"
FLAGS = ("RETAIL_ENABLE_POSTER_DRAFTS", "RETAIL_ENABLE_POSTER_RENDERING")
OWNER = "RGAI_P0249_POSTER_PARITY_STAGE_RUN_ID"


def trusted(env):
    sha = env.get("GITHUB_SHA", "")
    if (env.get("GITHUB_ACTIONS") != "true"
            or env.get("GITHUB_REPOSITORY") != "saifsiddiqui59/RetailGrowthAI"
            or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or env.get("GITHUB_ENVIRONMENT") != "dev"
            or env.get("RGAI_P0249_PARITY_CONFIRM") not in (READ_ONLY, STAGE)
            or env.get("GITHUB_RUN_ATTEMPT") != "1"
            or not env.get("GITHUB_RUN_ID", "").isdecimal()
            or not re.fullmatch(r"[0-9a-f]{40}", sha)
            or sha != env.get("REVIEWED_MAIN_SHA")):
        raise RuntimeError("PROTECTED_PARITY_SCOPE_REQUIRED")
    return env["GITHUB_RUN_ID"], env["RGAI_P0249_PARITY_CONFIRM"] == STAGE


def settings(app):
    if app not in (FLEX, Y1):
        raise RuntimeError("FOREIGN_SITE")
    value = safe_setting_map(read_azure("functionapp", "config", "appsettings",
                                       "list", "-g", RG, "-n", app))
    if len({key.casefold() for key in value}) != len(value):
        raise RuntimeError("DUPLICATE_SETTING")
    if any(key.casefold() in {f.casefold() for f in (*FLAGS, OWNER)}
           and key not in (*FLAGS, OWNER) for key in value):
        raise RuntimeError("SETTING_CASE_DRIFT")
    return value


def missing_flags(old, new, worker):
    if any(old.get(f) != "true" for f in FLAGS):
        raise RuntimeError("FLEX_POSTER_NOT_ENABLED")
    if any(new.get(f, "true") != "true" for f in FLAGS):
        raise RuntimeError("EXPLICIT_Y1_FLAG_DRIFT")
    if worker.get("shared_exact_planning_storage") is not True or worker.get("duplicate_potential_consumers") != []:
        raise RuntimeError("QUEUE_SCOPE_OR_OWNERSHIP_UNVERIFIED")
    # Both poster functions must be on the same exclusive side. A completed
    # transfer permits read-only verification only when all Y1 flags already
    # match. Never copy producer flags after ownership moves.
    pair = ("render_campaign_poster", "dispatch_pending_posters")
    a, b = worker.get("flex_worker_flags", {}), worker.get("y1_worker_flags", {})
    flex_only = all(a.get(n) == "INDEXED_POTENTIAL_CONSUMER" and
                    b.get(n) in ("NOT_INDEXED", "INDEXED_DISABLED_SETTING") for n in pair)
    y1_only = all(a.get(n) == "INDEXED_DISABLED_SETTING" and
                  b.get(n) == "INDEXED_POTENTIAL_CONSUMER" for n in pair)
    if not flex_only and not (y1_only and all(new.get(f) == "true" for f in FLAGS)):
        raise RuntimeError("POSTER_OWNER_NOT_EXCLUSIVE_OR_FLAGS_MISSING")
    if OWNER in new and (not re.fullmatch(r"[1-9][0-9]{1,19}", new[OWNER])
                         or any(new.get(f) != "true" for f in FLAGS)):
        raise RuntimeError("PRIOR_PARITY_STAGE_OWNER_REQUIRES_RECONCILIATION")
    return tuple(f for f in FLAGS if f not in new)


def require_connections():
    proof = inspect()
    if any(proof.get(k) is not True for k in ("y1_running", "flex_running",
            "y1_same_core_connection_values", "y1_all_original_http_indexed",
            "y1_frontend_cors_allowed")):
        raise RuntimeError("CORE_CONNECTIONS_UNVERIFIED")
    if not (proof.get("y1_exact_http_only_index") is True or
            proof.get("y1_exact_full_short_worker_index") is True):
        raise RuntimeError("UNAPPROVED_Y1_INDEX")


def mutate(operation, names, run, runner=subprocess.run):
    if not names or set(names) - set(FLAGS) or len(set(names)) != len(names):
        raise RuntimeError("UNAPPROVED_PARITY_CHANGE")
    if operation == "set":
        args = ["set", "--settings", *[f + "=true" for f in names], OWNER + "=" + run]
    elif operation == "delete":
        args = ["delete", "--setting-names", *names, OWNER]
    else:
        raise RuntimeError("UNAPPROVED_PARITY_OPERATION")
    p = runner(["az", "functionapp", "config", "appsettings", *args,
                "-g", RG, "-n", Y1, "-o", "none", "--only-show-errors"],
               capture_output=True, timeout=120, check=False)
    if p.returncode:
        raise RuntimeError("PARITY_MUTATION_FAILED")


def run(env):
    owner, apply = trusted(env)
    guard.verify()
    require_connections()
    old, new = settings(FLEX), settings(Y1)
    names = missing_flags(old, new, inventory())
    if not names:
        print("P0249_POSTER_CONFIG=ALREADY_PARITY", flush=True)
        return
    if not apply:
        print("P0249_POSTER_CONFIG=MISSING_EXISTING_FLEX_FLAGS", flush=True)
        raise RuntimeError("EXPLICIT_PARITY_STAGE_REQUIRED")
    # Preserve all other appsettings, including the exact package reference.
    # Recheck immediately before changing settings. Never overwrite drift.
    if settings(FLEX) != old or settings(Y1) != new:
        raise RuntimeError("PARITY_BASELINE_CHANGED")
    try:
        mutate("set", names, owner)
        after = settings(Y1)
        expected = {**new, **{f: "true" for f in names}, OWNER: owner}
        if after != expected or settings(FLEX) != old:
            raise RuntimeError("PARITY_READBACK_MISMATCH")
        require_connections()
        # Only anonymous health here; signed checks are in the following
        # protected task3 job. An indexed potential consumer is not drain.
        guard.probe()
        if settings(Y1) != expected or settings(FLEX) != old:
            raise RuntimeError("PARITY_POSTPROBE_DRIFT")
    except Exception:
        # Never delete settings that another operation might own. For an
        # uncertain or partial mutation leave the owner marker for recovery.
        current = settings(Y1)
        if current == {**new, **{f: "true" for f in names}, OWNER: owner}:
            mutate("delete", names, owner)
            if settings(Y1) != new:
                raise RuntimeError("PARITY_ROLLBACK_UNVERIFIED") from None
            guard.probe()
            print("P0249_POSTER_CONFIG=RESTORED_BASELINE", flush=True)
        elif current != new:
            print("P0249_POSTER_CONFIG=UNCERTAIN_RECONCILIATION_REQUIRED", flush=True)
        raise
    print("P0249_POSTER_CONFIG=STAGED_MISSING_ONLY_SIGNED_ACCEPTANCE_PENDING", flush=True)


if __name__ == "__main__":
    try:
        run(os.environ)
    except Exception as exc:
        allowed = {"FLEX_POSTER_NOT_ENABLED", "EXPLICIT_Y1_FLAG_DRIFT",
                   "QUEUE_SCOPE_OR_OWNERSHIP_UNVERIFIED", "POSTER_OWNER_NOT_EXCLUSIVE_OR_FLAGS_MISSING",
                   "PRIOR_PARITY_STAGE_OWNER_REQUIRES_RECONCILIATION",
                   "EXPLICIT_PARITY_STAGE_REQUIRED"}
        reason = str(exc) if str(exc) in allowed else "FAILED_OR_BLOCKED"
        print("P0249_POSTER_CONFIG=" + reason, file=sys.stderr)
        raise SystemExit(2) from None
