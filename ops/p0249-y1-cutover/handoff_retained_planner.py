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
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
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
PROVIDER_STAGE_CONFIRM = "YES-P0249-DEV-TASK3-TASK4-STAGE-PROVIDER"
PROVIDER_STAGE_OWNER = "RGAI_P0249_PROVIDER_STAGE_RUN_ID"
PROVIDER_ACCOUNT = "rgai-dev-openai-d4e5ddbd"
PROVIDER_DEPLOYMENT = "rgai-gpt-41-mini"
PROVIDER_ORIGIN = "https://" + PROVIDER_ACCOUNT + ".openai.azure.com"
METERED_FLAG = "RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER"
REAL_AI_FLAG = "RETAIL_FEATURE2_REAL_AI_ENABLED"
RATE_KEYS = ("RETAIL_FEATURE2_INPUT_USD_PER_MILLION",
             "RETAIL_FEATURE2_OUTPUT_USD_PER_MILLION", "RETAIL_FEATURE2_MAX_CALL_USD")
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
FAILED_HANDOFF = "46284484705"
HANDOFF_PATH = ".github/workflows/p0249-task3-task4-completion.yml"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def trusted(env):
    require(env.get("RGAI_P0249_HANDOFF_CONFIRM") in (CONFIRM, PROFILE_CONFIRM, PROVIDER_STAGE_CONFIRM), "EXPLICIT_HANDOFF_REQUIRED")
    # Reuse the existing exact repository/ref/event/SHA/attempt guard.
    owner, _ = _parity_trusted({**env, "RGAI_P0249_PARITY_CONFIRM": "YES-P0249-DEV-TASK3-TASK4"})
    stage = env.get("RGAI_P0249_STAGE_RUN_ID", "")
    require(bool(re.fullmatch(r"[1-9][0-9]{1,19}", stage)), "EXACT_STAGE_RUN_REQUIRED")
    return owner, stage


def settings(app):
    require(app in (Y1, FLEX), "FOREIGN_SITE")
    data = safe_setting_map(read_azure("functionapp", "config", "appsettings", "list", "-g", RG, "-n", app))
    require(len({k.casefold() for k in data}) == len(data), "AMBIGUOUS_SETTINGS")
    keys = {*DISABLE, *MODE, *FOUNDRY, *RATE_KEYS, METERED_FLAG, REAL_AI_FLAG,
            PROVIDER_STAGE_OWNER, REAL_AI_ENABLE_OWNER, OWNER, BACKUP, STAGE_OWNER, STAGE_BACKUP,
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


FIXTURE_STAGE_RUN = "46275139568"
FIXTURE_STAGE_SHA = "4d04b1497c77d44089181a24f539cca4a5e68684"
FIXTURE_HANDOFF_RUN = "46311874968"
# The exact reviewed Git blob identities at the already deployed stage.
# Credit integration changed these two files on main after that handoff.
# Neither is permitted to differ arbitrarily, and the full ZIP SHA-256
# is still verified against the successful stage artifact.
FIXTURE_STAGE_BLOBS = {
    "azure-functions/campaign-api/feature2_ai_activation.py": "0e8cecffc28bad0bc33ea56af7fd09ac517721a3",
    "azure-functions/campaign-api/feature2_ai_budget_store.py": "7d24ddee7d10eb5f5de2368fd87507c419467d76",
}


def verify_active_sources(package, *, historical_blobs=None):
    """Bind the deployed bytes to the current reviewed planning contract.

    Never extract or import code from the downloaded package. Compare only
    known bounded members; exact whole-archive SHA was checked separately.
    """
    expected = {MEMBER: strip_only_long_render_trigger(ORIGINAL.read_bytes()),
                "host.json": SHORT_HOST.read_bytes()}
    for filename in ("planning_worker.py", "admin_store.py", "http_api.py",
                     "security.py", "tenant_store.py", "queue_adapter.py",
                     "feature2_ai_budget_store.py", "feature2_ai_activation.py"):
        key = "azure-functions/campaign-api/" + filename
        expected[key] = (ROOT / key).read_bytes()
    # Bind cost guard and provider implementation, not only the worker entry.
    for filename in ("providers.py", "feature2_llm.py"):
        expected["ai_agents/" + filename] = (ROOT / "ai-agents" / "src" / "ai_agents" / filename).read_bytes()
    historical_blobs = {} if historical_blobs is None else historical_blobs
    require(set(historical_blobs) <= set(expected), "ACTIVE_PLANNER_SOURCE_DRIFT")
    with ZipFile(package) as z:
        for name, data in expected.items():
            require(z.namelist().count(name) == 1, "ACTIVE_PLANNER_SOURCE_DRIFT")
            info = z.getinfo(name)
            if name in historical_blobs:
                require(0 < info.file_size <= 2_000_000, "ACTIVE_PLANNER_SOURCE_DRIFT")
                archived = z.read(name)
                blob = hashlib.sha1(b"blob " + str(len(archived)).encode("ascii") + bytes([0]) + archived).hexdigest()
                require(blob == historical_blobs[name], "ACTIVE_PLANNER_SOURCE_DRIFT")
            else:
                require(info.file_size == len(data) and z.read(name) == data,
                        "ACTIVE_PLANNER_SOURCE_DRIFT")


def verify_fixture_stage_sources(package):
    verify_active_sources(package, historical_blobs=FIXTURE_STAGE_BLOBS)


def verify_stage_receipt(env, stage, target, *, source_verifier=verify_active_sources):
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
        source_verifier(dst)
    print("P0249_PLANNER_STAGE=EXACT_ACTIVE_ZIP_AND_SUCCESSFUL_STAGE_RUN", flush=True)


from f2_real_ai_profile import (APPROVED_REAL_AI_RATES, REAL_AI_ENABLE_OWNER,  # noqa: E402
                                approved_real_ai_profile, zero_paid_profile)


def verify_retained_fixture_stage_receipt(env, stage, target):
    """Explicit historical stage verifier for the active fixture-only lane.

    Caller must independently verify live exclusive ownership, current
    retained subscriptions and protected handoff provenance before POST.
    Does not authorize use of older paid implementation or a new deployment.
    """
    require(stage == FIXTURE_STAGE_RUN and target.get(STAGE_OWNER) == stage
            and target.get(OWNER) == FIXTURE_HANDOFF_RUN and target.get(BACKUP)
            and target.get(MODE[0]) == "false" and target.get(MODE[1]) == "true"
            and (zero_paid_profile(target) or approved_real_ai_profile(target)),
            "FIXTURE_HISTORICAL_STAGE_SCOPE_UNVERIFIED")
    folder = Path(env["RGAI_P0249_STAGE_ARTIFACT_DIR"])
    require((folder / "source.sha").read_text().strip() == FIXTURE_STAGE_SHA,
            "FIXTURE_HISTORICAL_STAGE_SHA_MISMATCH")
    verify_stage_receipt(env, stage, target, source_verifier=verify_fixture_stage_sources)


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
                "feature2_real_ai": flag(REAL_AI_FLAG),
                "metered_planner": flag(METERED_FLAG),
                "rate_settings_present": sum(bool(settings.get(k)) for k in RATE_KEYS),
                "foundry": "ABSENT" if count == 0 else "COMPLETE" if count == 3 else "PARTIAL"}
    return {"flex": profile(old), "y1": profile(new),
            "existing_foundry_values_match": all(old.get(k) == new.get(k) for k in FOUNDRY)}


def inert_baseline(old, new, evidence):
    timeout_override(old, DRAIN_SECONDS)
    timeout_override(new, TARGET_DRAIN_SECONDS)
    require(not any(k in s for s in (old, new) for k in (OWNER, BACKUP)),
            "PRIOR_HANDOFF_REQUIRES_RECONCILIATION")
    require(all(old.get(k, "false") in ("false", "0") for k in DISABLE)
            and all(new.get("AzureWebJobs." + n + ".Disabled") == "true" for n in ALL),
            "INERT_TARGET_OR_FLEX_PAIR_UNVERIFIED")
    print("P0249_PLANNER_PROVIDER_PROFILE=" + json.dumps(planner_configuration_summary(old, new), sort_keys=True), flush=True)
    require(all(s.get(k, "false") == "false" for s in (old, new)
                for k in (*MODE, REAL_AI_FLAG, METERED_FLAG)),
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


def baseline(old, new, evidence):
    inert_baseline(old, new, evidence)
    # DEV fixture handoff does not need or migrate Flex's existing provider.
    # Reject any target provider (including partially staged settings). The
    # protected execution separately proves only retained subscriptions can
    # submit and repeats that proof throughout the old-listener drain.
    require(not any(k in new for k in (*FOUNDRY, PROVIDER_STAGE_OWNER)),
            "PAID_OR_INVALID_PLANNER_CONFIGURATION")
    if any(k in old for k in FOUNDRY):
        require(old.get(FOUNDRY[0]) in (PROVIDER_ORIGIN, PROVIDER_ORIGIN + "/")
                and old.get(FOUNDRY[1]) == PROVIDER_DEPLOYMENT
                and isinstance(old.get(FOUNDRY[2]), str)
                and 8 <= len(old[FOUNDRY[2]]) <= 4096,
                "EXISTING_DEV_PROVIDER_UNVERIFIED")


def provider_stage_plan(old, new, owner):
    """Return only absent, exact existing DEV provider settings; never activate."""
    require(bool(re.fullmatch(r"[1-9][0-9]{1,19}", owner))
            and PROVIDER_STAGE_OWNER not in old, "PROVIDER_STAGE_OWNER_INVALID")
    require(old.get(FOUNDRY[0]) in (PROVIDER_ORIGIN, PROVIDER_ORIGIN + "/")
            and old.get(FOUNDRY[1]) == PROVIDER_DEPLOYMENT
            and isinstance(old.get(FOUNDRY[2]), str)
            and 8 <= len(old[FOUNDRY[2]]) <= 4096
            and all(32 < ord(c) < 127 for c in old[FOUNDRY[2]]),
            "EXISTING_DEV_PROVIDER_UNVERIFIED")
    require(all(new[k] == old[k] for k in FOUNDRY if k in new),
            "TARGET_PROVIDER_VALUE_DRIFT")
    missing = {k: old[k] for k in FOUNDRY if k not in new}
    if PROVIDER_STAGE_OWNER in new:
        require(not missing and bool(re.fullmatch(r"[1-9][0-9]{1,19}", new[PROVIDER_STAGE_OWNER])),
                "PRIOR_PROVIDER_STAGE_REQUIRES_RECONCILIATION")
    return {**missing, PROVIDER_STAGE_OWNER: owner} if missing else {}


def verify_provider_resource(env, old, runner=subprocess.run):
    """ARM metadata only; no account key list, inference, or resource change."""
    sub = env["AZURE_SUBSCRIPTION_ID"]
    require(bool(re.fullmatch(r"[0-9a-fA-F-]{36}", sub)), "PROVIDER_SUBSCRIPTION_INVALID")
    prefix = ("/subscriptions/" + sub + "/resourceGroups/" + RG
              + "/providers/Microsoft.CognitiveServices/accounts/" + PROVIDER_ACCOUNT)
    def read(args):
        p = runner(["az", "cognitiveservices", "account", *args, "-g", RG,
                    "-n", PROVIDER_ACCOUNT, "-o", "json", "--only-show-errors"],
                   capture_output=True, text=True, timeout=60, check=False)
        require(p.returncode == 0 and len(p.stdout) <= 500000, "PROVIDER_ARM_READ_FAILED")
        try:
            value = json.loads(p.stdout)
        except ValueError:
            raise RuntimeError("PROVIDER_ARM_READ_FAILED") from None
        require(isinstance(value, dict), "PROVIDER_ARM_READ_FAILED")
        return value
    account = read(["show"])
    ap = account.get("properties") or {}
    require(str(account.get("id", "")).lower() == prefix.lower()
            and account.get("name") == PROVIDER_ACCOUNT
            and str(account.get("location", "")).replace(" ", "").lower() == "southindia"
            and account.get("kind") == "OpenAI"
            and (account.get("sku") or {}).get("name") == "S0"
            and ap.get("provisioningState") == "Succeeded"
            and str(ap.get("endpoint", "")).rstrip("/") == old[FOUNDRY[0]].rstrip("/"),
            "EXISTING_DEV_PROVIDER_ARM_DRIFT")
    dep = read(["deployment", "show", "--deployment-name", PROVIDER_DEPLOYMENT])
    dp = dep.get("properties") or {}
    model = dp.get("model") or {}
    sku = dep.get("sku") or {}
    require(str(dep.get("id", "")).lower() == (prefix + "/deployments/" + PROVIDER_DEPLOYMENT).lower()
            and dep.get("name") == PROVIDER_DEPLOYMENT
            and dp.get("provisioningState") == "Succeeded"
            and model.get("name") == "gpt-4.1-mini" and model.get("version") == "2025-04-14"
            and sku.get("name") == "Standard" and type(sku.get("capacity")) is int
            and sku["capacity"] == 1, "EXISTING_DEV_MODEL_ARM_DRIFT")
    print("P0249_EXISTING_PROVIDER=EXACT_DEV_SOUTH_INDIA_STANDARD", flush=True)


def verify_public_prices(fetch=None):
    # Reuse the existing reviewed Microsoft public-meter parser. A public
    # rate is not a contracted price, budget approval or permission to spend.
    sys.path.insert(0, str(ROOT / "scripts" / "ci"))
    from feature2_price_probe import choose_meters, fetch_prices
    try:
        meters = choose_meters(fetch_prices() if fetch is None else fetch_prices(fetch))
        inp, out = (Decimal(meters[k]["usd_per_million"]) for k in ("input", "output"))
        require(Decimal(0) < inp <= Decimal("0.44")
                and Decimal(0) < out <= Decimal("1.76"), "PROVIDER_PRICE_REVIEW_REQUIRED")
    except Exception:
        raise RuntimeError("PROVIDER_PRICE_REVIEW_REQUIRED") from None
    print("P0249_PROVIDER_PUBLIC_RATES_USD_PER_MILLION="
          + format(inp, "f") + "," + format(out, "f")
          + ";NO_SPEND_APPROVAL", flush=True)


def assert_fixture_subscription_scope(get, fixture_ids, now=None):
    """No ordinary current subscription may be affected by this DEV test handoff.

    Read at most three rows: the exact pair is the only accepted result,
    not a sampled inventory or a caller-supplied Boolean. Do not write or
    modify billing, subscriptions, membership, or ordinary shop data.
    """
    require(len(fixture_ids) == 2, "RETAINED_PAIR_REQUIRED")
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    rows = get("shop_subscriptions", {
        "select": "shop_id", "status": "in.(TRIAL,ACTIVE)",
        "valid_from": "lte." + stamp, "valid_until": "gt." + stamp,
        "period_start": "lte." + stamp, "period_end": "gt." + stamp,
        "limit": 3,
    })
    require(isinstance(rows, list) and len(rows) == 2
            and all(isinstance(r, dict) and set(r) == {"shop_id"}
                    and isinstance(r["shop_id"], str) for r in rows)
            and {r["shop_id"] for r in rows} == set(fixture_ids),
            "NONFIXTURE_OR_UNVERIFIED_CURRENT_SUBSCRIPTION")
    print("P0249_PLANNER_SUBSCRIPTION_SCOPE=EXACT_TWO_RETAINED_ONLY", flush=True)


def idle_database(env, *, fixture_scope=False):
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    ids = fixtures.inventory(key)
    require(set(ids) == {email for _, email, _ in fixtures.ACCOUNTS}
            and len(set(ids.values())) == 2, "RETAINED_PAIR_REQUIRED")
    headers = fixtures.helper.admin_headers(key)
    def get(table, query):
        return fixtures.helper.request(fixtures.helper.SUPABASE + "/rest/v1/" + table + "?" +
              urlencode(query), headers=headers, timeout=25)[1]
    # Only the two exact retained fixtures may exercise the mock lane.
    # Flex may retain its existing provider configuration, but Y1 has none.
    # Other shops are not removed or modified; prove exact fixture identities.
    fixture_ids = set()
    for slot, email, name in fixtures.ACCOUNTS:
        uid = ids[email]
        expected = fixtures.expected_shop(slot, name, uid)
        rows = get("shops", {"select": "id,name,slug,owner_user_id",
                             "id": "eq." + expected["id"], "limit": 2})
        require(rows == [expected], "EXACT_RETAINED_SHOP_UNVERIFIED")
        fixture_ids.add(expected["id"])
    print("P0249_PLANNER_RETAINED_SHOPS=EXACT_PAIR_VERIFIED", flush=True)
    if fixture_scope:
        assert_fixture_subscription_scope(get, fixture_ids)
    for table, query in (
        ("campaigns", {"status": "eq.PLANNING"}),
        ("render_jobs", {"status": "in.(QUEUED,RUNNING)"}),
        ("poster_jobs", {"status": "in.(QUEUED,RUNNING)"}),
        ("job_outbox", {"state": "in.(PENDING,CLAIMED)"}),
    ):
        require(get(table, {**query, "select": "id", "limit": 1}) == [], "DEV_ACTIVE_DURABLE_WORK")
        print("P0249_PLANNER_IDLE_" + table.upper() + "=PASS", flush=True)
    proof = inventory()
    require(proof.get("shared_exact_planning_storage") is True, "PLANNING_STORAGE_SCOPE_UNVERIFIED")
    counts = proof.get("planning_queue_approximate_counts", {})
    require(isinstance(counts, dict) and set(counts) == {"retail-campaign-planning", "retail-campaign-planning-poison"},
            "PLANNING_QUEUE_INVENTORY_INVALID")
    if any(type(n) is int and n != 0 for n in counts.values()):
        raise RuntimeError("PLANNING_QUEUE_NOT_IDLE")
    require(all(type(n) is int and n == 0 for n in counts.values()), "PLANNING_QUEUE_METADATA_UNAVAILABLE")
    require(proof.get("planning_queues_zero_snapshot") is True, "PLANNING_QUEUE_NOT_IDLE")


def save_baseline(data, keys):
    return json.dumps({k: data.get(k) for k in keys}, sort_keys=True, separators=(",", ":"))


def change(app, values, remove=(), runner=subprocess.run):
    require(app in (FLEX, Y1), "FOREIGN_SITE")
    allowed = {*DISABLE, OWNER, BACKUP} | (set(MODE) if app == Y1 else set())
    require(set(values) | set(remove) <= allowed and not (set(values) & set(remove)),
            "UNAPPROVED_HANDOFF_SETTING")
    require(all(isinstance(v, str) for v in values.values()), "INVALID_HANDOFF_SETTING")
    _write_settings(app, values, remove, runner)


def _write_settings(app, values, remove, runner):
    def cli(args):
        p = runner(["az", "functionapp", "config", "appsettings", *args, "-g", RG, "-n", app,
                    "-o", "none", "--only-show-errors"], capture_output=True, timeout=120, check=False)
        require(p.returncode == 0, "HANDOFF_SETTING_WRITE_FAILED")
    if values:
        # Never put secret values in argv, GitHub output, or rollback markers.
        with tempfile.TemporaryDirectory(prefix="rgai-planner-handoff-") as root:
            path = Path(root) / "settings.json"
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as out:
                json.dump([{"name": k, "value": v, "slotSetting": False} for k,v in values.items()], out)
            cli(["set", "--settings", "@" + str(path)])
    if remove:
        cli(["delete", "--setting-names", *remove])


def provider_stage_change(values, remove=(), runner=subprocess.run):
    allowed = {*FOUNDRY, PROVIDER_STAGE_OWNER}
    require(set(values) | set(remove) <= allowed and not (set(values) & set(remove))
            and all(isinstance(v, str) for v in values.values()),
            "UNAPPROVED_PROVIDER_STAGE_SETTING")
    require(not values or PROVIDER_STAGE_OWNER in values, "PROVIDER_STAGE_OWNER_INVALID")
    _write_settings(Y1, values, remove, runner)


def stage_provider(env, owner, stage, old, new):
    """Stage credentials only into the verified inert package; never activate."""
    inert_baseline(old, new, inventory())
    updates = provider_stage_plan(old, new, owner)
    verify_stage_receipt(env, stage, new)
    idle_database(env)
    verify_provider_resource(env, old)
    verify_public_prices()
    prove_exact(FLEX, old)
    prove_exact(Y1, new)
    if not updates:
        print("P0249_PROVIDER_STAGE=ALREADY_EQUAL_PAID_FLAGS_OFF", flush=True)
        return
    expected = {**new, **updates}
    try:
        provider_stage_change(updates)
        prove_exact(FLEX, old)
        prove_exact(Y1, expected)
        guard.probe()
        prove_exact(FLEX, old)
        prove_exact(Y1, expected)
    except Exception:
        current = settings(Y1)
        if current == expected:
            provider_stage_change({}, tuple(updates))
            prove_exact(Y1, new)
            print("P0249_PROVIDER_STAGE=RESTORED_INERT_BASELINE", flush=True)
        elif current != new:
            raise RuntimeError("PROVIDER_STAGE_UNCERTAIN_KEEP_MARKER") from None
        raise
    print("P0249_PROVIDER_STAGE=MISSING_ONLY_PAID_FLAGS_OFF_NO_HANDOFF", flush=True)


def prove_exact(app, expected):
    require(settings(app) == expected, "HANDOFF_SETTING_DRIFT")


def transient_read(exc):
    # Do not retry drift, auth denials, nonempty queues, invalid data, or writes.
    if isinstance(exc, HTTPError):
        return exc.code in (429, 502, 503, 504)
    if isinstance(exc, (URLError, TimeoutError, subprocess.TimeoutExpired)):
        return True
    return type(exc) is RuntimeError and str(exc) in {
        "AZURE_READ_ONLY_INVENTORY_FAILED", "PLANNING_QUEUE_METADATA_UNAVAILABLE"}


def read_checkpoint(check, sleep=time.sleep):
    for attempt in range(3):
        try:
            return check()
        except Exception as exc:
            if not transient_read(exc) or attempt == 2:
                raise
            print("P0249_PLANNER_READ_RETRY=TRANSIENT_READ_ONLY", flush=True)
            sleep(5 * (attempt + 1))


def drain(env, seconds, old_expected, new_expected, sleep=time.sleep, *, fixture_scope=False):
    # On a transient observation failure retry the *whole* read-only check.
    # No activation until a full final observation succeeds; real drift fails.
    deadline = time.monotonic() + seconds
    def checkpoint():
        prove_exact(FLEX, old_expected)
        prove_exact(Y1, new_expected)
        idle_database(env, fixture_scope=fixture_scope)
    while time.monotonic() < deadline:
        read_checkpoint(checkpoint, sleep)
        sleep(max(0, min(60, deadline - time.monotonic())))
    read_checkpoint(checkpoint, sleep)
    print("P0249_PLANNER_DRAIN=COMPLETE", flush=True)


def restore(app, original, owned, keys):
    prove_exact(app, owned)
    keep = {k: original[k] for k in keys if k in original}
    remove = tuple(k for k in (*keys, OWNER, BACKUP) if k not in original)
    change(app, keep, remove)
    prove_exact(app, original)


def recover_failed_flex_pause(env, stage, old, new):
    """Only reconcile the exact failed run's Flex-only pause; no replay or target writes."""
    require(old.get(OWNER) == FAILED_HANDOFF and BACKUP in old
            and not any(k in new for k in (OWNER, BACKUP))
            and all(old.get(k) == "true" for k in DISABLE)
            and all(new.get("AzureWebJobs." + n + ".Disabled") == "true" for n in ALL),
            "PRIOR_HANDOFF_REQUIRES_RECONCILIATION")
    try:
        saved = json.loads(old[BACKUP])
    except (TypeError, ValueError):
        raise RuntimeError("PRIOR_HANDOFF_BACKUP_INVALID") from None
    require(isinstance(saved, dict) and set(saved) == set(DISABLE)
            and all(v in (None, "false", "0") for v in saved.values()),
            "PRIOR_HANDOFF_BACKUP_INVALID")
    token = env.get("RGAI_ACTIONS_READ_TOKEN", "")
    require(bool(token), "ACTIONS_READ_TOKEN_REQUIRED")
    req = Request("https://api.github.com/repos/saifsiddiqui59/RetailGrowthAI/actions/runs/" + FAILED_HANDOFF,
                  headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
    with build_opener(NoRedirect()).open(req, timeout=20) as res:
        raw = res.read(500001)
    require(len(raw) <= 500000, "PRIOR_HANDOFF_PROVENANCE_UNVERIFIED")
    meta = json.loads(raw)
    require(str(meta.get("id")) == FAILED_HANDOFF and meta.get("path") == HANDOFF_PATH
            and meta.get("head_sha") == "5d56c0fbc8030713e04c573cb036922a56583943"
            and meta.get("head_branch") == "main" and meta.get("event") == "workflow_dispatch"
            and meta.get("status") == "completed" and meta.get("conclusion") == "failure"
            and meta.get("run_attempt") == 1
            and (meta.get("head_repository") or {}).get("full_name") == "saifsiddiqui59/RetailGrowthAI",
            "PRIOR_HANDOFF_PROVENANCE_UNVERIFIED")
    evidence = inventory()
    require(evidence.get("y1_exact_short_worker_index") is True
            and evidence.get("unknown_y1_index") is False
            and evidence.get("y1_long_render_indexed") is False
            and evidence.get("shared_exact_planning_storage") is True
            and evidence.get("duplicate_potential_consumers") == []
            and all(evidence.get("flex_worker_flags", {}).get(n) == "INDEXED_DISABLED_SETTING"
                    and evidence.get("y1_worker_flags", {}).get(n) == "INDEXED_DISABLED_SETTING" for n in PAIR),
            "PRIOR_HANDOFF_OWNERSHIP_UNVERIFIED")
    verify_stage_receipt(env, stage, new)
    read_checkpoint(lambda: idle_database(env))
    prove_exact(FLEX, old)
    prove_exact(Y1, new)
    original = {k: v for k, v in old.items() if k not in (*DISABLE, OWNER, BACKUP)}
    original.update({k: v for k, v in saved.items() if v is not None})
    # Only the prior run's saved disable flags are restored. No target is
    # active; no ordinary shop scope requirement prevents restoring Flex.
    restore(FLEX, original, old, DISABLE)
    prove_exact(Y1, new)
    guard.probe()
    print("P0249_PRIOR_HANDOFF=EXACT_FLEX_BASELINE_RESTORED", flush=True)
    return original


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
    if env.get("RGAI_P0249_HANDOFF_CONFIRM") == PROVIDER_STAGE_CONFIRM:
        stage_provider(env, owner, stage, old, new)
        return
    if any(k in host for host in (old, new) for k in (OWNER, BACKUP)):
        old = recover_failed_flex_pause(env, stage, old, new)
    baseline(old, new, inventory())
    verify_stage_receipt(env, stage, new)
    idle_database(env, fixture_scope=True)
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
        drain(env, DRAIN_SECONDS, old_disabled, new, fixture_scope=True)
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
        idle_database(env, fixture_scope=True)
    except Exception as exc:
        log_failure(exc)
        # An uncertain write is never overwritten. Once target activation
        # occurred, pause it first and wait its full execution ceiling before
        # restoring old ownership. Any new work/drift blocks auto-recovery.
        current = read_checkpoint(lambda: settings(Y1))
        if current == new_active:
            target_paused = {**new_active, **dict.fromkeys(DISABLE, "true")}
            change(Y1, dict.fromkeys(DISABLE, "true"))
            drain(env, TARGET_DRAIN_SECONDS, old_disabled, target_paused)
            restore(Y1, new, target_paused, (*DISABLE, *MODE))
        elif current != new:
            raise RuntimeError("HANDOFF_UNCERTAIN_KEEP_MARKERS") from None
        current_flex = read_checkpoint(lambda: settings(FLEX))
        if current_flex == old_disabled:
            read_checkpoint(lambda: idle_database(env))
            restore(FLEX, old, old_disabled, DISABLE)
        elif current_flex != old:
            raise RuntimeError("HANDOFF_UNCERTAIN_KEEP_MARKERS") from None
        prove_exact(FLEX, old)
        prove_exact(Y1, new)
        print("P0249_PLANNER_ROLLBACK=EXACT_ORIGINAL_OWNERSHIP_RESTORED", flush=True)
        raise
    print("P0249_PLANNER_HANDOFF=EXCLUSIVE_PAIR_AND_ZERO_PAID_CONFIGURATION", flush=True)
    print("P0249_PLANNER_HANDOFF_SCOPE=DEV_RETAINED_ONLY_NO_ORDINARY_TRAFFIC", flush=True)
    print("P0249_FULL_TASK4_ACCEPTANCE=false", flush=True)


def log_failure(exc):
    # Never emit raw provider responses, credentials, URLs or CLI stderr.
    codes = {"EXACT_RETAINED_SHOP_UNVERIFIED", "DEV_ACTIVE_DURABLE_WORK",
             "PLANNING_QUEUE_NOT_IDLE", "PAID_OR_INVALID_PLANNER_CONFIGURATION",
             "RETAINED_PAIR_REQUIRED", "PROTECTED_DEV_GUARD", "MISSING_DEV_ADMIN_KEY",
             "ACTIVE_PLANNER_SOURCE_DRIFT", "HANDOFF_UNCERTAIN_KEEP_MARKERS",
             "EXISTING_DEV_PROVIDER_UNVERIFIED", "TARGET_PROVIDER_VALUE_DRIFT",
             "PRIOR_PROVIDER_STAGE_REQUIRES_RECONCILIATION", "PROVIDER_PRICE_REVIEW_REQUIRED",
             "EXISTING_DEV_PROVIDER_ARM_DRIFT", "EXISTING_DEV_MODEL_ARM_DRIFT",
             "PROVIDER_STAGE_UNCERTAIN_KEEP_MARKER", "NONFIXTURE_OR_UNVERIFIED_CURRENT_SUBSCRIPTION",
             "HANDOFF_SETTING_DRIFT", "HANDOFF_SETTING_WRITE_FAILED", "AZURE_READ_ONLY_INVENTORY_FAILED",
             "AZURE_INVENTORY_SHAPE_INVALID", "PLANNING_QUEUE_METADATA_UNAVAILABLE",
             "PLANNING_STORAGE_SCOPE_UNVERIFIED", "PLANNING_QUEUE_INVENTORY_INVALID",
             "PRIOR_HANDOFF_REQUIRES_RECONCILIATION", "PRIOR_HANDOFF_BACKUP_INVALID",
             "PRIOR_HANDOFF_PROVENANCE_UNVERIFIED", "PRIOR_HANDOFF_OWNERSHIP_UNVERIFIED",
             "STAGE_POINTER_UNVERIFIED", "ACTIVE_PACKAGE_DIGEST_MISMATCH", "STAGE_PROVENANCE_UNVERIFIED",
             "INERT_INDEX_OR_OWNERSHIP_UNVERIFIED", "INERT_TARGET_OR_FLEX_PAIR_UNVERIFIED",
             "PLANNER_HANDOFF_READBACK_FAILED", "CORE_SCOPE_OR_INDEX_UNVERIFIED"}
    reason = str(exc) if str(exc) in codes else (
        "TRANSIENT_READ_EXHAUSTED" if transient_read(exc) else "UNCLASSIFIED_FAIL_CLOSED")
    print("P0249_PLANNER_BLOCK_REASON=" + reason, file=sys.stderr, flush=True)


if __name__ == "__main__":
    try:
        run(os.environ)
    except Exception as exc:
        log_failure(exc)
        print("P0249_PLANNER_HANDOFF=FAILED_OR_BLOCKED_RECONCILE_OWNER_MARKERS", file=sys.stderr)
        raise SystemExit(2) from None
