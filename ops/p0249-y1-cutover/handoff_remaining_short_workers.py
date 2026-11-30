#!/usr/bin/env python3
"""Protected DEV transfer of the remaining six bounded workers as one batch.

Preserve the successful two-planner handoff. Long rendering stays on Flex.
Require actual F2-F4 signed campaign acceptance before moving its recovery
timer. No resource creation, paid inference, new queue or frontend cutover.
"""
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime
from urllib.request import Request, build_opener
from zipfile import ZipFile

import handoff_retained_planner as h
import stage_poster_runtime_parity as parity
from inspect_worker_ownership import inventory, read_queue_metadata, MIGRATION_QUEUES
from retirement_gate import FLEX, Y1, QUEUE_FUNCTIONS, TIMER_FUNCTIONS

CONFIRM = "YES-P0249-DEV-TASK3-TASK4-HANDOFF-REMAINING-SHORT"
REPO = "saifsiddiqui59/RetailGrowthAI"
PLANNER_RUN = "46311874968"
PLANNER_SHA = "e32be6a05006ec3ee2ff4577a077d6c5ae47894b"
STAGE_RUN = "46275139568"
STAGE_SHA = "4d04b1497c77d44089181a24f539cca4a5e68684"
# Exact reviewed historical DEV stage member: later F3 VTON RPC allowlist
# additions are not deployed in this package. No arbitrary source drift.
STAGE_MEMBER_BLOBS = {
    "azure-functions/campaign-api/admin_store.py": "61de1a8f77e89d1447bf16be75054fc9914c06d1",
}
TASK5_PATH = ".github/workflows/retail-dev-f2-f4-task5-acceptance.yml"
TASK5_STEP = "Verify active planner, submit retained pair once, verify saved drafts and Y1 isolation"
SHORT = QUEUE_FUNCTIONS | TIMER_FUNCTIONS
REMAINING = tuple(sorted(SHORT - set(h.PAIR)))
FLAGS = tuple("AzureWebJobs." + n + ".Disabled" for n in REMAINING)
OWNER = "RGAI_P0249_SHORT_HANDOFF_RUN_ID"
BACKUP = "RGAI_P0249_SHORT_HANDOFF_BASELINE"
LONG = "render_campaign_reel"
COLLECT = "RETAIL_FEATURE2_COLLECTION_ENABLED"
RSS = "RETAIL_TRENDS_GOOGLE_RSS_ENABLED"
YOUTUBE = "RETAIL_TRENDS_YOUTUBE_ENABLED"
EMAIL = "RETAIL_NOTIFICATIONS_ENABLED"
TREND_FLAGS = (COLLECT, RSS)
ACTIVE = "INDEXED_POTENTIAL_CONSUMER"
DISABLED = "INDEXED_DISABLED_SETTING"
require = h.require


def github_read(env, path):
    token = env.get("RGAI_ACTIONS_READ_TOKEN", "")
    require(bool(token) and path.startswith("/actions/") and not path.startswith("//"),
            "SHORT_RECEIPT_TOKEN_REQUIRED")
    req = Request("https://api.github.com/repos/" + REPO + path,
                  headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
    with build_opener(h.NoRedirect()).open(req, timeout=30) as response:
        raw = response.read(2000001)
    require(len(raw) <= 2000000, "SHORT_RECEIPT_OVERSIZED")
    return json.loads(raw)


def successful_run(meta, run_id, path):
    require(isinstance(meta, dict) and str(meta.get("id")) == run_id
            and meta.get("path") == path and meta.get("head_branch") == "main"
            and meta.get("event") == "workflow_dispatch" and meta.get("run_attempt") == 1
            and meta.get("status") == "completed" and meta.get("conclusion") == "success"
            and (meta.get("head_repository") or {}).get("full_name") == REPO
            and (meta.get("repository") or {}).get("full_name") == REPO
            and re.fullmatch(r"[a-f0-9]{40}", meta.get("head_sha", "")) is not None,
            "SHORT_RECEIPT_NOT_PROTECTED_SUCCESS")


def successful_step(meta, jobs, name, step):
    rows = jobs.get("jobs")
    require(isinstance(rows, list) and jobs.get("total_count") == len(rows)
            and 0 < len(rows) <= 30, "SHORT_RECEIPT_JOB_INVENTORY_INVALID")
    selected = [row for row in rows if row.get("name") == name]
    require(len(selected) == 1, "SHORT_RECEIPT_JOB_MISSING")
    job = selected[0]
    require(job.get("run_id") == meta["id"] and job.get("head_sha") == meta["head_sha"]
            and job.get("run_attempt") == 1 and job.get("status") == "completed"
            and job.get("conclusion") == "success", "SHORT_RECEIPT_JOB_FAILED")
    steps = [s for s in job.get("steps", []) if s.get("name") == step]
    require(len(steps) == 1 and steps[0].get("status") == "completed"
            and steps[0].get("conclusion") == "success", "SHORT_RECEIPT_STEP_FAILED")


def verify_receipts(env, read=github_read):
    require(env.get("RGAI_P0249_STAGE_RUN_ID") == STAGE_RUN, "SHORT_STAGE_MISMATCH")
    planner = read(env, "/actions/runs/" + PLANNER_RUN)
    successful_run(planner, PLANNER_RUN, h.HANDOFF_PATH)
    require(planner["head_sha"] == PLANNER_SHA, "SHORT_PLANNER_SHA_MISMATCH")
    successful_step(planner, read(env, "/actions/runs/" + PLANNER_RUN + "/attempts/1/jobs?per_page=30"),
                    "planner", "Activate only the two planning listeners after protected drain")
    # Default to the latest explicit Task5 dispatch. Do not fall back to an
    # older green run when the latest attempt failed, is running, or is absent.
    result = read(env, "/actions/workflows/retail-dev-f2-f4-task5-acceptance.yml/runs?event=workflow_dispatch&per_page=5")
    runs = result.get("workflow_runs")
    require(isinstance(runs, list) and runs and isinstance(runs[0], dict),
            "SHORT_TASK5_REQUIRED")
    task5 = runs[0]
    task5_id = str(task5.get("id", ""))
    require(re.fullmatch(r"[1-9][0-9]{1,19}", task5_id) is not None, "SHORT_TASK5_REQUIRED")
    successful_run(task5, task5_id, TASK5_PATH)
    require(datetime.fromisoformat(task5["created_at"].replace("Z", "+00:00")) >=
            datetime.fromisoformat(planner["updated_at"].replace("Z", "+00:00")),
            "SHORT_TASK5_PREDATES_HANDOFF")
    successful_step(task5, read(env, "/actions/runs/" + task5_id + "/attempts/1/jobs?per_page=30"),
                    "task5", TASK5_STEP)
    print("P0249_SHORT_PREREQUISITES=PLANNER_AND_TASK5_VERIFIED", flush=True)


def verify_remaining_sources(package):
    # The entire active ZIP is first tied to the protected stage SHA/digest.
    # Main can have newer, undeployed AI credit source. Do NOT reinterpret
    # that as current live source, or weaken the planner verifier used by Task5.
    # Bind all six worker entry points and relevant local runtime modules.
    expected = {h.MEMBER: h.strip_only_long_render_trigger(h.ORIGINAL.read_bytes()),
                "host.json": h.SHORT_HOST.read_bytes()}
    for name in ("admin_store.py", "tenant_store.py", "queue_adapter.py", "recovery_runtime.py",
                 "poster_admin.py", "poster_queue.py", "poster_worker.py", "private_poster_media.py",
                 "notification_store.py", "notification_worker.py", "feature2_store.py"):
        key = "azure-functions/campaign-api/" + name
        expected[key] = (h.ROOT / key).read_bytes()
    for name in ("trend_runtime.py", "trend_intelligence.py"):
        expected["ai_agents/" + name] = (h.ROOT / "ai-agents/src/ai_agents" / name).read_bytes()
    require(set(STAGE_MEMBER_BLOBS) <= set(expected), "SHORT_ACTIVE_SOURCE_DRIFT")
    with ZipFile(package) as z:
        for name, data in expected.items():
            # Only fixed source member names are logged; never log bytes or credentials.
            if z.namelist().count(name) != 1:
                print("P0249_SHORT_SOURCE_MISMATCH=" + name, flush=True)
                raise RuntimeError("SHORT_ACTIVE_SOURCE_DRIFT")
            info = z.getinfo(name)
            if name in STAGE_MEMBER_BLOBS:
                valid = False
                if 0 < info.file_size <= 2_000_000:
                    archived = z.read(name)
                    blob = hashlib.sha1(b"blob " + str(len(archived)).encode("ascii")
                                        + bytes([0]) + archived).hexdigest()
                    valid = blob == STAGE_MEMBER_BLOBS[name]
            else:
                valid = info.file_size == len(data) and z.read(name) == data
            if not valid:
                print("P0249_SHORT_SOURCE_MISMATCH=" + name, flush=True)
                raise RuntimeError("SHORT_ACTIVE_SOURCE_DRIFT")
    print("P0249_SHORT_ACTIVE_SOURCE=EXACT_REVIEWED_STAGE_MEMBERS", flush=True)


def trend_handoff_plan(old, new):
    """Preserve the existing approved free RSS lane; never copy credentials.

    Target listener is still disabled before the handoff. Enable its two
    exact free-source flags only in the same write as listener activation.
    No paid provider, SMTP or new collection source is authorized.
    """
    flags = (*TREND_FLAGS, YOUTUBE, EMAIL)
    def category(host, key):
        value = host.get(key)
        return "ABSENT" if value is None else "ON" if value == "true" else "OFF" if value == "false" else "INVALID"
    print("P0249_SHORT_TIMER_PROFILE=" + json.dumps({
        name: {key: category(host, key) for key in flags}
        for name, host in (("flex", old), ("y1", new))
    }, sort_keys=True), flush=True)
    require(all(category(host, k) != "INVALID" for host in (old, new) for k in flags),
            "SHORT_TIMER_FLAG_INVALID")
    require(all(host.get(EMAIL, "false") == "false" and host.get(YOUTUBE, "false") == "false"
                for host in (old, new)), "SHORT_EXTERNAL_TIMER_NOT_APPROVED")
    require(not new.get("RETAIL_YOUTUBE_DATA_API_KEY"), "SHORT_TARGET_PAID_SOURCE_CREDENTIAL_PRESENT")
    if old.get(COLLECT, "false") == "false":
        require(new.get(COLLECT, "false") == "false" and new.get(RSS, "false") == "false",
                "SHORT_UNAPPROVED_TARGET_TREND_SOURCE")
        return {}
    require(old.get(RSS) == "true", "SHORT_EXISTING_FREE_RSS_NOT_VERIFIED")
    return {k: "true" for k in TREND_FLAGS if new.get(k) != "true"}


def validate_configuration(old, new, evidence, *, migrated=False):
    h.timeout_override(old, h.DRAIN_SECONDS)
    h.timeout_override(new, h.TARGET_DRAIN_SECONDS)
    require(old.get(h.OWNER) == new.get(h.OWNER) == PLANNER_RUN
            and old.get(h.BACKUP) and new.get(h.BACKUP)
            and new.get(h.STAGE_OWNER) == STAGE_RUN, "SHORT_PLANNER_OWNER_UNVERIFIED")
    require(all(old.get(k) == "true" and new.get(k) == "false" for k in h.DISABLE)
            and new.get(h.MODE[0]) == "false" and new.get(h.MODE[1]) == "true"
            and old.get(h.MODE[0], "false") == "false" and old.get(h.MODE[1], "false") == "false"
            and not any(k in new for k in (*h.FOUNDRY, h.PROVIDER_STAGE_OWNER))
            and all(host.get(k, "false") == "false" for host in (old, new)
                    for k in (h.METERED_FLAG, h.REAL_AI_FLAG,
                              EMAIL, YOUTUBE)),
            "SHORT_PROVIDER_OR_TIMER_MODE_UNVERIFIED")
    trend_changes = trend_handoff_plan(old, new)
    if migrated:
        require(not trend_changes, "SHORT_FREE_RSS_PARITY_REQUIRED")
    require(all(old.get(k) == new.get(k) == "true" for k in parity.FLAGS),
            "SHORT_POSTER_PARITY_REQUIRED")
    require(evidence.get("y1_exact_short_worker_index") is True
            and evidence.get("y1_long_render_indexed") is False
            and evidence.get("unknown_y1_index") is False
            and evidence.get("shared_exact_planning_storage") is True
            and evidence.get("duplicate_potential_consumers") == [],
            "SHORT_INDEX_OR_STORAGE_UNVERIFIED")
    a, b = evidence.get("flex_worker_flags", {}), evidence.get("y1_worker_flags", {})
    require(set(a) == set(b) == SHORT | {LONG}
            and a[LONG] == ACTIVE and b[LONG] == "NOT_INDEXED"
            and all(a[n] == DISABLED and b[n] == ACTIVE for n in h.PAIR),
            "SHORT_PLANNER_OR_LONG_OWNERSHIP_CHANGED")
    require(all(a[n] == (DISABLED if migrated else ACTIVE)
                and b[n] == (ACTIVE if migrated else DISABLED) for n in REMAINING),
            "SHORT_REMAINING_OWNERSHIP_UNVERIFIED")
    require(all(old.get(k, "false") in ("false", "0") and new.get(k) == "true"
                for k in FLAGS) if not migrated else
            all(old.get(k) == "true" and new.get(k) == "false" for k in FLAGS),
            "SHORT_REMAINING_FLAGS_INVALID")


def settings(app):
    result = h.settings(app)
    exact = (OWNER, BACKUP, *TREND_FLAGS, YOUTUBE, EMAIL, "RETAIL_YOUTUBE_DATA_API_KEY")
    require(not any(k.casefold() in {x.casefold() for x in exact} and k not in exact
                    for k in result), "SHORT_OWNER_CASE_DRIFT")
    return result


def prove(app, expected):
    require(settings(app) == expected, "SHORT_SETTING_DRIFT")


def idle(env, *, fixture_scope=True):
    h.idle_database(env, fixture_scope=fixture_scope)
    for queue in MIGRATION_QUEUES:
        count = read_queue_metadata(env["AZURE_SUBSCRIPTION_ID"], queue)
        require(type(count) is int and count == 0, "SHORT_QUEUE_NOT_IDLE")
    print("P0249_SHORT_RENDER_POSTER_QUEUES=ZERO", flush=True)


def change(app, values, remove=(), runner=h.subprocess.run):
    allowed = {*FLAGS, OWNER, BACKUP} | (set(TREND_FLAGS) if app == Y1 else set())
    require(app in (FLEX, Y1) and set(values) | set(remove) <= allowed
            and not (set(values) & set(remove))
            and all(isinstance(v, str) for v in values.values()), "SHORT_UNAPPROVED_SETTING")
    h._write_settings(app, values, remove, runner)


def restore(app, original, owned, keys=FLAGS):
    prove(app, owned)
    change(app, {k: original[k] for k in keys if k in original},
           tuple(k for k in (*keys, OWNER, BACKUP) if k not in original))
    prove(app, original)


def drain(env, seconds, old, new, *, fixture_scope=True, sleep=time.sleep):
    def checkpoint():
        prove(FLEX, old)
        prove(Y1, new)
        idle(env, fixture_scope=fixture_scope)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        h.read_checkpoint(checkpoint, sleep)
        sleep(max(0, min(60, deadline-time.monotonic())))
    h.read_checkpoint(checkpoint, sleep)


def transfer(env, owner, old, new):
    require(not any(k in x for x in (old, new) for k in (OWNER, BACKUP)),
            "SHORT_PRIOR_HANDOFF_RECONCILIATION_REQUIRED")
    paused = {**old, **dict.fromkeys(FLAGS, "true"), OWNER: owner, BACKUP: h.save_baseline(old, FLAGS)}
    trend = trend_handoff_plan(old, new)
    target_keys = (*FLAGS, *trend)
    active = {**new, **dict.fromkeys(FLAGS, "false"), **trend,
              OWNER: owner, BACKUP: h.save_baseline(new, target_keys)}
    keys = (*FLAGS, OWNER, BACKUP)
    prove(FLEX, old)
    prove(Y1, new)
    try:
        change(FLEX, {k: paused[k] for k in keys})
        prove(FLEX, paused)
        drain(env, h.DRAIN_SECONDS, paused, new)
        print("P0249_SHORT_FLEX_DRAIN=COMPLETE", flush=True)
        if trend:
            print("P0249_SHORT_EXISTING_FREE_RSS=TRANSFER_WITH_LISTENER", flush=True)
        change(Y1, {k: active[k] for k in (*target_keys, OWNER, BACKUP)})
        prove(Y1, active)
        prove(FLEX, paused)
        h.guard.probe()
        validate_configuration(paused, active, inventory(), migrated=True)
        idle(env)
        prove(FLEX, paused)
        prove(Y1, active)
    except Exception:
        # No mutation retry. Unknown ownership leaves markers intact.
        current = h.read_checkpoint(lambda: settings(Y1))
        if current == active:
            target_paused = {**active, **dict.fromkeys(FLAGS, "true")}
            change(Y1, dict.fromkeys(FLAGS, "true"))
            drain(env, h.TARGET_DRAIN_SECONDS, paused, target_paused, fixture_scope=False)
            restore(Y1, new, target_paused, target_keys)
        elif current != new:
            raise RuntimeError("SHORT_UNCERTAIN_KEEP_MARKERS") from None
        current = h.read_checkpoint(lambda: settings(FLEX))
        if current == paused:
            h.read_checkpoint(lambda: idle(env, fixture_scope=False))
            restore(FLEX, old, paused)
        elif current != old:
            raise RuntimeError("SHORT_UNCERTAIN_KEEP_MARKERS") from None
        prove(FLEX, old)
        prove(Y1, new)
        print("P0249_SHORT_ROLLBACK=EXACT_BASELINE_RESTORED", flush=True)
        raise
    print("P0249_SHORT_HANDOFF=ALL_EIGHT_EXCLUSIVE_LONG_STAYS_FLEX", flush=True)


def run(env):
    require(env.get("RGAI_P0249_SHORT_CONFIRM") == CONFIRM, "SHORT_EXPLICIT_CONSENT_REQUIRED")
    owner, stage = h.trusted({**env, "RGAI_P0249_HANDOFF_CONFIRM": h.CONFIRM})
    verify_receipts(env)
    h.guard.verify()
    proof = h.inspect()
    require(all(proof.get(k) is True for k in ("flex_running", "y1_running",
                "y1_same_core_connection_values", "y1_exact_full_short_worker_index",
                "y1_frontend_cors_allowed")), "SHORT_CORE_CONNECTIONS_UNVERIFIED")
    old, new = settings(FLEX), settings(Y1)
    require(not any(k in host for host in (old, new) for k in (OWNER, BACKUP)),
            "SHORT_PRIOR_HANDOFF_RECONCILIATION_REQUIRED")
    require((h.Path(env["RGAI_P0249_STAGE_ARTIFACT_DIR"]) / "source.sha").read_text().strip() == STAGE_SHA,
            "SHORT_STAGE_SHA_MISMATCH")
    h.verify_stage_receipt(env, stage, new, source_verifier=verify_remaining_sources)
    evidence = inventory()
    # Verify all unrelated settings/ownership before a missing-only poster
    # parity write. The prospective map is NOT accepted as live evidence.
    prospective = {**new, **{k: "true" for k in parity.missing_flags(old, new, evidence)}}
    validate_configuration(old, prospective, evidence)
    idle(env)
    prove(FLEX, old)
    prove(Y1, new)
    parity.run({**env, "RGAI_P0249_PARITY_CONFIRM": parity.STAGE})
    old_after, new_after = settings(FLEX), settings(Y1)
    require(old_after == old, "SHORT_FLEX_CHANGED_DURING_PARITY")
    validate_configuration(old_after, new_after, inventory())
    idle(env)
    transfer(env, owner, old_after, new_after)
    print("P0249_FULL_TASK4_ACCEPTANCE=false", flush=True)


if __name__ == "__main__":
    try:
        run(os.environ)
    except Exception as exc:
        reason = str(exc)
        allowed = {"SHORT_TASK5_REQUIRED", "SHORT_RECEIPT_NOT_PROTECTED_SUCCESS",
                   "SHORT_RECEIPT_STEP_FAILED", "SHORT_RECEIPT_JOB_FAILED",
                   "SHORT_STAGE_SHA_MISMATCH", "SHORT_ACTIVE_SOURCE_DRIFT",
                   "SHORT_QUEUE_NOT_IDLE", "SHORT_SETTING_DRIFT",
                   "SHORT_PROVIDER_OR_TIMER_MODE_UNVERIFIED", "SHORT_POSTER_PARITY_REQUIRED",
                   "SHORT_REMAINING_OWNERSHIP_UNVERIFIED", "SHORT_PRIOR_HANDOFF_RECONCILIATION_REQUIRED",
                   "SHORT_UNCERTAIN_KEEP_MARKERS", "SHORT_PLANNER_OWNER_UNVERIFIED",
                   "SHORT_TIMER_FLAG_INVALID", "SHORT_EXTERNAL_TIMER_NOT_APPROVED",
                   "SHORT_TARGET_PAID_SOURCE_CREDENTIAL_PRESENT", "SHORT_UNAPPROVED_TARGET_TREND_SOURCE",
                   "SHORT_EXISTING_FREE_RSS_NOT_VERIFIED", "SHORT_FREE_RSS_PARITY_REQUIRED"}
        print("P0249_SHORT_BLOCK_REASON=" + (reason if reason in allowed else "FAILED_OR_BLOCKED"),
              file=sys.stderr, flush=True)
        raise SystemExit(2) from None
