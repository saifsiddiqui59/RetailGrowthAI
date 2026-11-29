#!/usr/bin/env python3
"""Protected DEV-only two-planner-listener handoff; not full Task 4.

Requires a successful inert-46 stage run and the exact deployed ZIP digest.
Only moves the planning/poison pair; Flex retains the other seven workers.
Never enables paid Foundry, changes tenant data, deploys a new resource or
accepts user-supplied receipt JSON as proof. Cancellation/uncertainty leaves
ownership markers for a separate reviewed recovery; never auto-replay.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
sys.path.insert(0, str(ROOT / "ops"))
import f4_reusable_dev_fixtures as fixtures
import p0249_y1_canary_guard as guard
from inspect_azure_connections_readonly import inspect, read_azure, safe_setting_map
from inspect_worker_ownership import inventory, exact_storage_connection
from retirement_gate import RG, FLEX, Y1, QUEUE_FUNCTIONS, TIMER_FUNCTIONS
from five_to_38_release import _pinned_package
from prepare_http_only import MEMBER, ORIGINAL, SHORT_HOST, strip_only_long_render_trigger
from stage_poster_runtime_parity import trusted as _parity_trusted

CONFIRM = "YES-P0249-DEV-TASK3-TASK4-HANDOFF-PLANNER"
PROFILE_CONFIRM = "YES-P0249-DEV-TASK3-TASK4-READ-PLANNER-PROFILE"
PAIR = ("plan_campaign", "planning_poison")
ALL = QUEUE_FUNCTIONS | TIMER_FUNCTIONS | {"render_campaign_reel"}
DISABLE = tuple("AzureWebJobs." + n + ".Disabled" for n in PAIR)
MODE = ("RETAIL_ENABLE_MOCK_CAMPAIGNS", "RETAIL_ENABLE_DEV_RETAINED_FIXTURE_PLANNER")
FOUNDRY = ("RETAIL_FOUNDRY_ENDPOINT", "RETAIL_FOUNDRY_DEPLOYMENT", "RETAIL_FOUNDRY_API_KEY")
OWNER = "RGAI_P0249_PLANNER_HANDOFF_RUN_ID"
BACKUP = "RGAI_P0249_PLANNER_HANDOFF_BASELINE"
STAGE_OWNER = "RGAI_P0249_Y1_46_STAGE_RUN_ID"
STAGE_BACKUP = "RGAI_P0249_Y1_46_BASELINE_PACKAGE_REF"
STAGE_PATH = ".github/workflows/p0249-y1-stage-inert-46-protected.yml"
DRAIN_SECONDS = 1800  # Conservative window; original Flex source is 20 minutes.
TARGET_DRAIN_SECONDS = 540  # Y1 short-worker host.json = 9 minutes.


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def trusted(env):
    require(env.get("RGAI_P0249_HANDOFF_CONFIRM") in (CONFIRM, PROFILE_CONFIRM), "EXPLICIT_HANDOFF_REQUIRED")
    # Reuse the existing exact repository/ref/event/SHA/attempt guard.
    owner, _ = _parity_trusted({**env, "RGAI_P0249_PARITY_CONFIRM": "YES-P0249-DEV-TASK3-TASK4"})
    stage = env.get("RGAI_P0249_STAGE_RUN_ID", "")
    require(bool(re.fullmatch(r"[1-9][0-9]{1,19}", stage)), "EXACT_STAGE_RUN_REQUIRED")
    return owner, stage


def settings(app):
    require(app in (Y1, FLEX), "FOREIGN_SITE")
    data = safe_setting_map(read_azure("functionapp", "config", "appsettings", "list", "-g", RG, "-n", app))
    require(len({k.casefold() for k in data}) == len(data), "AMBIGUOUS_SETTINGS")
    keys = {*DISABLE, *MODE, *FOUNDRY, OWNER, BACKUP, STAGE_OWNER, STAGE_BACKUP,
            *("AzureWebJobs." + n + ".Disabled" for n in ALL)}
    require(not any(k.casefold() in {x.casefold() for x in keys} and k not in keys for k in data),
            "SETTING_CASE_DRIFT")
    return data


def verify_stage_meta(meta, stage, sha):
    require(isinstance(meta, dict) and str(meta.get("id")) == stage
            and meta.get("path") == STAGE_PATH
            and meta.get("event") == "workflow_dispatch"
            and meta.get("head_branch") == "main"
            and meta.get("status") == "completed" and meta.get("conclusion") == "success"
            and meta.get("run_attempt") == 1
            and (meta.get("head_repository") or {}).get("full_name") == "saifsiddiqui59/RetailGrowthAI"
            and meta.get("head_sha") == sha, "STAGE_PROVENANCE_UNVERIFIED")


def verified_blob_connection(connection):
    if not exact_storage_connection(connection):
        return False
    fields = {part.partition("=")[0].lower(): part.partition("=")[2]
              for part in connection.rstrip(";").split(";")}
    endpoint = "https://" + guard.STORAGE + ".blob.core.windows.net"
    return fields.get("blobendpoint", endpoint) in (endpoint, endpoint + "/")


def verify_active_sources(package):
    """Bind the deployed bytes to the current reviewed planning contract.

    Never extract or import code from the downloaded package. Compare only
    known bounded members; exact whole-archive SHA was checked separately.
    """
    expected = {MEMBER: strip_only_long_render_trigger(ORIGINAL.read_bytes()),
                "host.json": SHORT_HOST.read_bytes()}
    for filename in ("planning_worker.py", "admin_store.py", "http_api.py",
                     "security.py", "tenant_store.py", "queue_adapter.py",
                     "feature2_ai_budget_store.py"):
        key = "azure-functions/campaign-api/" + filename
        expected[key] = (ROOT / key).read_bytes()
    # Bind cost guard and provider implementation, not only the worker entry.
    for filename in ("providers.py", "feature2_llm.py"):
        expected["ai_agents/" + filename] = (ROOT / "ai-agents" / "src" / "ai_agents" / filename).read_bytes()
    with ZipFile(package) as z:
        for name, data in expected.items():
            require(z.namelist().count(name) == 1
                    and z.getinfo(name).file_size == len(data)
                    and z.read(name) == data, "ACTIVE_PLANNER_SOURCE_DRIFT")


def verify_stage_receipt(env, stage, target):
    require(target.get(STAGE_OWNER) == stage
            and _pinned_package(target.get(STAGE_BACKUP))
            and _pinned_package(target.get("WEBSITE_RUN_FROM_PACKAGE"))
            and target[STAGE_BACKUP] != target["WEBSITE_RUN_FROM_PACKAGE"], "STAGE_POINTER_UNVERIFIED")
    folder = Path(env["RGAI_P0249_STAGE_ARTIFACT_DIR"])
    sha = (folder / "source.sha").read_text().strip()
    line = (folder / "package.sha256").read_text().strip()
    require(bool(re.fullmatch(r"[0-9a-f]{40}", sha))
            and bool(re.fullmatch(r"[0-9a-f]{64}  y1-46-inert-vendored.zip", line)),
            "STAGE_DIGEST_INVALID")
    expected = line[:64]
    token = env.get("RGAI_ACTIONS_READ_TOKEN", "")
    require(bool(token), "ACTIONS_READ_TOKEN_REQUIRED")
    req = Request("https://api.github.com/repos/saifsiddiqui59/RetailGrowthAI/actions/runs/" + stage,
                  headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
    with build_opener(NoRedirect()).open(req, timeout=20) as res:
        raw = res.read(500001)
        require(len(raw) <= 500000, "STAGE_META_TOO_LARGE")
    verify_stage_meta(json.loads(raw), stage, sha)
    # Active package must match the successful stage artifact, not just index
    # metadata or an appsetting marker. Never put its SAS/connection on argv.
    connection = target.get("RETAIL_STORAGE", "")
    require(verified_blob_connection(connection), "EXACT_STORAGE_REQUIRED")
    u = urlsplit(target["WEBSITE_RUN_FROM_PACKAGE"])
    path = unquote(u.path).lstrip("/")
    require("/" in path and bool(re.fullmatch(r"[A-Za-z0-9_./-]+", path))
            and all(x not in ("", ".", "..") for x in path.split("/")), "PACKAGE_PATH_INVALID")
    container, blob = path.split("/", 1)
    with tempfile.TemporaryDirectory(prefix="rgai-y1-stage-digest-") as directory:
        dst = Path(directory) / "active.zip"
        cli_env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "AZURE_CONFIG_DIR", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR")}
        cli_env["AZURE_STORAGE_CONNECTION_STRING"] = connection
        p = subprocess.run(["az", "storage", "blob", "download", "--container-name", container,
                            "--name", blob, "--file", str(dst), "--no-progress",
                            "--only-show-errors", "-o", "none"], env=cli_env,
                           capture_output=True, timeout=180, check=False)
        require(p.returncode == 0 and dst.is_file() and 0 < dst.stat().st_size <= 500_000_000,
                "ACTIVE_PACKAGE_READ_UNVERIFIED")
        with dst.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        require(actual == expected, "ACTIVE_PACKAGE_DIGEST_MISMATCH")
        verify_active_sources(dst)
    print("P0249_PLANNER_STAGE=EXACT_ACTIVE_ZIP_AND_SUCCESSFUL_STAGE_RUN", flush=True)


def timeout_override(settings, maximum):
    values = [v for k, v in settings.items()
              if k.casefold() == "azurefunctionsjobhost__functiontimeout"]
    require(len(values) <= 1, "AMBIGUOUS_HOST_TIMEOUT")
    if values:
        match = re.fullmatch(r"([0-9]{2}):([0-5][0-9]):([0-5][0-9])", values[0])
        require(match is not None, "HOST_TIMEOUT_UNVERIFIED")
        h, m, s = map(int, match.groups())
        require(0 < h * 3600 + m * 60 + s <= maximum, "HOST_TIMEOUT_OUTSIDE_DRAIN_BOUND")


def planner_configuration_summary(old, new):
    """Fixed booleans/categories only: never expose credentials or values."""
    def profile(settings):
        def flag(name):
            value = settings.get(name)
            return ("ABSENT" if value is None else
                    "ON" if value == "true" else
                    "OFF" if value == "false" else "INVALID")
        count = sum(bool(settings.get(k)) for k in FOUNDRY)
        return {"global_mock": flag(MODE[0]), "retained_fixture": flag(MODE[1]),
                "feature2_real_ai": flag("RETAIL_FEATURE2_REAL_AI_ENABLED"),
                "foundry": "ABSENT" if count == 0 else "COMPLETE" if count == 3 else "PARTIAL"}
    return {"flex": profile(old), "y1": profile(new),
            "existing_foundry_values_match": all(old.get(k) == new.get(k) for k in FOUNDRY)}


def baseline(old, new, evidence):
    timeout_override(old, DRAIN_SECONDS)
    timeout_override(new, TARGET_DRAIN_SECONDS)
    require(not any(k in s for s in (old, new) for k in (OWNER, BACKUP)),
            "PRIOR_HANDOFF_REQUIRES_RECONCILIATION")
    require(all(old.get(k, "false") in ("false", "0") for k in DISABLE)
            and all(new.get("AzureWebJobs." + n + ".Disabled") == "true" for n in ALL),
            "INERT_TARGET_OR_FLEX_PAIR_UNVERIFIED")
    print("P0249_PLANNER_PROVIDER_PROFILE=" + json.dumps(planner_configuration_summary(old, new), sort_keys=True), flush=True)
    require(all(s.get(k, "false") == "false" for s in (old, new) for k in MODE)
            and not any(s.get(k) for s in (old, new) for k in FOUNDRY)
            and all(s.get("RETAIL_FEATURE2_REAL_AI_ENABLED", "false") == "false" for s in (old, new)),
            "PAID_OR_INVALID_PLANNER_CONFIGURATION")
    require(evidence.get("y1_exact_short_worker_index") is True
            and evidence.get("y1_long_render_indexed") is False
            and evidence.get("unknown_y1_index") is False
            and evidence.get("shared_exact_planning_storage") is True
            and evidence.get("duplicate_potential_consumers") == []
            and all(evidence.get("flex_worker_flags", {}).get(n) == "INDEXED_POTENTIAL_CONSUMER"
                    and evidence.get("y1_worker_flags", {}).get(n) == "INDEXED_DISABLED_SETTING" for n in PAIR),
            "INERT_INDEX_OR_OWNERSHIP_UNVERIFIED")
    require(evidence.get("planning_queues_zero_snapshot") is True, "PLANNING_QUEUE_NOT_IDLE")


def idle_database(env):
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    ids = fixtures.inventory(key)
    require(set(ids) == {email for _, email, _ in fixtures.ACCOUNTS}
            and len(set(ids.values())) == 2, "RETAINED_PAIR_REQUIRED")
    headers = fixtures.helper.admin_headers(key)
    def get(table, query):
        return fixtures.helper.request(fixtures.helper.SUPABASE + "/rest/v1/" + table + "?" +
              urlencode(query), headers=headers, timeout=25)[1]
    # Only the two exact retained fixtures may exercise the mock lane.
    # Other DEV shops are not removed or modified. Both old and new hosts
    # must have ordinary mock and Foundry OFF; global durable work still must
    # be empty at every drain check. Verify actual fixture shop identities.
    for slot, email, name in fixtures.ACCOUNTS:
        uid = ids[email]
        expected = fixtures.expected_shop(slot, name, uid)
        rows = get("shops", {"select": "id,name,slug,owner_user_id",
                             "id": "eq." + expected["id"], "limit": 2})
        require(rows == [expected], "EXACT_RETAINED_SHOP_UNVERIFIED")
    print("P0249_PLANNER_RETAINED_SHOPS=EXACT_PAIR_VERIFIED", flush=True)
    for table, query in (
        ("campaigns", {"status": "eq.PLANNING"}),
        ("render_jobs", {"status": "in.(QUEUED,RUNNING)"}),
        ("poster_jobs", {"status": "in.(QUEUED,RUNNING)"}),
        ("job_outbox", {"state": "in.(PENDING,CLAIMED)"}),
    ):
        require(get(table, {**query, "select": "id", "limit": 1}) == [], "DEV_ACTIVE_DURABLE_WORK")
        print("P0249_PLANNER_IDLE_" + table.upper() + "=PASS", flush=True)
    require(inventory().get("planning_queues_zero_snapshot") is True, "PLANNING_QUEUE_NOT_IDLE")


def save_baseline(data, keys):
    return json.dumps({k: data.get(k) for k in keys}, sort_keys=True, separators=(",", ":"))


def change(app, values, remove=(), runner=subprocess.run):
    require(app in (FLEX, Y1), "FOREIGN_SITE")
    allowed = {*DISABLE, OWNER, BACKUP} | (set(MODE) if app == Y1 else set())
    require(set(values) | set(remove) <= allowed and not (set(values) & set(remove)),
            "UNAPPROVED_HANDOFF_SETTING")
    require(all(isinstance(v, str) for v in values.values()), "INVALID_HANDOFF_SETTING")
    def cli(args):
        p = runner(["az", "functionapp", "config", "appsettings", *args, "-g", RG, "-n", app,
                    "-o", "none", "--only-show-errors"], capture_output=True, timeout=120, check=False)
        require(p.returncode == 0, "HANDOFF_SETTING_WRITE_FAILED")
    if values:
        # Only boolean flags and the nonsecret owned baseline are written.
        with tempfile.TemporaryDirectory(prefix="rgai-planner-handoff-") as root:
            path = Path(root) / "settings.json"
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as out:
                json.dump([{"name": k, "value": v, "slotSetting": False} for k,v in values.items()], out)
            cli(["set", "--settings", "@" + str(path)])
    if remove:
        cli(["delete", "--setting-names", *remove])


def prove_exact(app, expected):
    require(settings(app) == expected, "HANDOFF_SETTING_DRIFT")


def drain(env, seconds, old_expected, new_expected, sleep=time.sleep):
    # Full previous host execution ceiling, not a flag-only inference.
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        prove_exact(FLEX, old_expected)
        prove_exact(Y1, new_expected)
        idle_database(env)
        sleep(max(0, min(60, deadline - time.monotonic())))
    prove_exact(FLEX, old_expected)
    prove_exact(Y1, new_expected)
    idle_database(env)


def restore(app, original, owned, keys):
    prove_exact(app, owned)
    keep = {k: original[k] for k in keys if k in original}
    remove = tuple(k for k in (*keys, OWNER, BACKUP) if k not in original)
    change(app, keep, remove)
    prove_exact(app, original)


def run(env):
    owner, stage = trusted(env)
    guard.verify()
    p = inspect()
    require(all(p.get(k) is True for k in ("flex_running", "y1_running",
            "y1_same_core_connection_values", "y1_exact_full_short_worker_index",
            "y1_frontend_cors_allowed")), "CORE_SCOPE_OR_INDEX_UNVERIFIED")
    old, new = settings(FLEX), settings(Y1)
    if env.get("RGAI_P0249_HANDOFF_CONFIRM") == PROFILE_CONFIRM:
        # Read only. Do not use this receipt as handoff authorization.
        print("P0249_PLANNER_PROVIDER_PROFILE=" + json.dumps(planner_configuration_summary(old, new), sort_keys=True), flush=True)
        print("P0249_PLANNER_PROFILE=READ_ONLY_NO_HANDOFF", flush=True)
        return
    baseline(old, new, inventory())
    verify_stage_receipt(env, stage, new)
    idle_database(env)
    print("P0249_PLANNER_PREMUTATION=ALL_GUARDS_PASSED", flush=True)
    old_disabled = {**old, **dict.fromkeys(DISABLE, "true"), OWNER: owner,
                    BACKUP: save_baseline(old, DISABLE)}
    new_active = {**new, **dict.fromkeys(DISABLE, "false"), MODE[0]: "false", MODE[1]: "true",
                  OWNER: owner, BACKUP: save_baseline(new, (*DISABLE, *MODE))}
    prove_exact(FLEX, old)
    prove_exact(Y1, new)
    try:
        change(FLEX, {k: old_disabled[k] for k in (*DISABLE, OWNER, BACKUP)})
        prove_exact(FLEX, old_disabled)
        drain(env, DRAIN_SECONDS, old_disabled, new)
        change(Y1, {k: new_active[k] for k in (*DISABLE, *MODE, OWNER, BACKUP)})
        prove_exact(Y1, new_active)
        prove_exact(FLEX, old_disabled)
        guard.probe()
        final = inventory()
        require(final.get("duplicate_potential_consumers") == []
                and final.get("y1_exact_short_worker_index") is True
                and final.get("y1_fixture_only_planner_flags_set") is True
                and all(final.get("flex_worker_flags", {}).get(n) == "INDEXED_DISABLED_SETTING"
                        and final.get("y1_worker_flags", {}).get(n) == "INDEXED_POTENTIAL_CONSUMER" for n in PAIR),
                "PLANNER_HANDOFF_READBACK_FAILED")
        prove_exact(FLEX, old_disabled)
        prove_exact(Y1, new_active)
    except Exception:
        # An uncertain write is never overwritten. Once target activation
        # occurred, pause it first and wait its full execution ceiling before
        # restoring old ownership. Any new work/drift blocks auto-recovery.
        current = settings(Y1)
        if current == new_active:
            target_paused = {**new_active, **dict.fromkeys(DISABLE, "true")}
            change(Y1, dict.fromkeys(DISABLE, "true"))
            drain(env, TARGET_DRAIN_SECONDS, old_disabled, target_paused)
            restore(Y1, new, target_paused, (*DISABLE, *MODE))
        elif current != new:
            raise RuntimeError("HANDOFF_UNCERTAIN_KEEP_MARKERS") from None
        if settings(FLEX) == old_disabled:
            idle_database(env)
            restore(FLEX, old, old_disabled, DISABLE)
        elif settings(FLEX) != old:
            raise RuntimeError("HANDOFF_UNCERTAIN_KEEP_MARKERS") from None
        raise
    print("P0249_PLANNER_HANDOFF=EXCLUSIVE_PAIR_AND_ZERO_PAID_CONFIGURATION", flush=True)
    print("P0249_FULL_TASK4_ACCEPTANCE=false", flush=True)


if __name__ == "__main__":
    try:
        run(os.environ)
    except Exception as exc:
        # Only fixed allowlisted internal codes; never external response text.
        reason = str(exc)
        if reason in {"EXACT_RETAINED_SHOP_UNVERIFIED", "DEV_ACTIVE_DURABLE_WORK",
                      "PLANNING_QUEUE_NOT_IDLE", "PAID_OR_INVALID_PLANNER_CONFIGURATION",
                      "RETAINED_PAIR_REQUIRED", "PROTECTED_DEV_GUARD", "MISSING_DEV_ADMIN_KEY",
                      "ACTIVE_PLANNER_SOURCE_DRIFT", "HANDOFF_UNCERTAIN_KEEP_MARKERS"}:
            print("P0249_PLANNER_BLOCK_REASON=" + reason, file=sys.stderr)
        print("P0249_PLANNER_HANDOFF=FAILED_OR_BLOCKED_RECONCILE_OWNER_MARKERS", file=sys.stderr)
        raise SystemExit(2) from None
