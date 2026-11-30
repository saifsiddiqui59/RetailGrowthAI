"""Single protected Task 5 DEV campaign acceptance. No Azure mutations.

Use the actual protected #249 planner job, its existing inert-stage artifact,
and current live ownership. No dependency on unrelated full Task 3/4 success.
"""
import ast
import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request
from zoneinfo import ZoneInfo

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_campaign_submit as submit

REPO = "saifsiddiqui59/RetailGrowthAI"
HANDOFF_PATH = ".github/workflows/p0249-task3-task4-completion.yml"
CONFIRM = "YES-RETAILGROWTHAI-DEV-F2-F4-TASK5"
MODES = ("VERIFY_EXISTING", "SUBMIT_ABSENT_ONCE")
PLANNER_WORKERS = ("plan_campaign", "planning_poison")
RECOVERY_WORKER = "recover_stale_jobs"
HANDOFF_STEP = "Activate only the two planning listeners after protected drain"
MAX_ZIP = 300 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[2]
require = fixtures.require


def validate_handoff(run, jobs, run_id, now=None):
    """The protected planner job may succeed while unrelated Y1 jobs fail."""
    require(isinstance(run, dict) and isinstance(jobs, dict) and
            re.fullmatch(r"[1-9][0-9]{0,19}", run_id or "") is not None,
            "HANDOFF_RECEIPT_REQUIRED")
    sha = run.get("head_sha")
    require(str(run.get("id")) == run_id and run.get("path") == HANDOFF_PATH and
            run.get("event") == "workflow_dispatch" and run.get("head_branch") == "main" and
            run.get("status") == "completed" and run.get("conclusion") in ("success", "failure") and
            run.get("run_attempt") == 1 and
            (run.get("head_repository") or {}).get("full_name") == REPO and
            (run.get("repository") or {}).get("full_name") == REPO and
            isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha),
            "PROTECTED_HANDOFF_RUN_UNVERIFIED")
    try:
        updated = datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))
        age = ((now or datetime.now(timezone.utc)) - updated).total_seconds()
    except (KeyError, TypeError, ValueError, AttributeError):
        raise RuntimeError("HANDOFF_AGE_UNVERIFIED") from None
    require(0 <= age <= 86400, "HANDOFF_RECEIPT_STALE")
    rows = jobs.get("jobs")
    require(isinstance(rows, list) and jobs.get("total_count") == len(rows) and
            0 < len(rows) <= 30 and all(isinstance(j, dict) for j in rows),
            "HANDOFF_JOB_INVENTORY_UNVERIFIED")
    for name in ("preflight", "planner"):
        matched = [j for j in rows if j.get("name") == name]
        require(len(matched) == 1, "HANDOFF_JOB_MISSING_OR_AMBIGUOUS")
        job = matched[0]
        require(str(job.get("run_id")) == run_id and job.get("head_sha") == sha and
                job.get("run_attempt") == 1 and job.get("status") == "completed" and
                job.get("conclusion") == "success", "PROTECTED_HANDOFF_JOB_FAILED")
        if name == "planner":
            steps = job.get("steps")
            require(isinstance(steps, list), "HANDOFF_STEP_UNVERIFIED")
            proof = [s for s in steps if s.get("name") == HANDOFF_STEP]
            require(len(proof) == 1 and proof[0].get("status") == "completed" and
                    proof[0].get("conclusion") == "success", "HANDOFF_STEP_UNVERIFIED")
    return sha


def read_json(path):
    p = Path(path)
    require(p.is_file() and not p.is_symlink() and p.stat().st_size <= 65536,
            "HANDOFF_FILE_UNVERIFIED")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        raise RuntimeError("HANDOFF_FILE_INVALID") from None


def check_inventory(proof, *, initial):
    require(proof.get("shared_exact_planning_storage") is True and
            proof.get("y1_fixture_only_planner_flags_set") is True and
            proof.get("y1_retained_planner_flags_set") is False and
            proof.get("y1_exact_short_worker_index") is True and
            proof.get("y1_long_render_indexed") is False and
            proof.get("unknown_y1_index") is False and
            proof.get("duplicate_potential_consumers") == [],
            "PLANNER_INVENTORY_NOT_READY")
    for name in PLANNER_WORKERS:
        require(proof.get("flex_worker_flags", {}).get(name) in
                ("INDEXED_DISABLED_SETTING", "NOT_INDEXED") and
                proof.get("y1_worker_flags", {}).get(name) ==
                "INDEXED_POTENTIAL_CONSUMER", "PLANNER_OWNERSHIP_NOT_READY")
    # In the actual partial handoff the durable-outbox recovery timer stays
    # on Flex; it must remain exclusive, or a 202 can strand the campaign.
    old = proof.get("flex_worker_flags", {}).get(RECOVERY_WORKER)
    new = proof.get("y1_worker_flags", {}).get(RECOVERY_WORKER)
    require(old == "INDEXED_POTENTIAL_CONSUMER" and new == "INDEXED_DISABLED_SETTING",
            "RECOVERY_TIMER_OWNERSHIP_NOT_READY")
    counts = proof.get("planning_queue_approximate_counts", {})
    require(type(counts.get("retail-campaign-planning")) is int and
            counts["retail-campaign-planning"] >= 0 and
            type(counts.get("retail-campaign-planning-poison")) is int and
            counts["retail-campaign-planning-poison"] == 0,
            "PLANNER_QUEUE_METADATA_NOT_READY")
    if initial:
        require(counts["retail-campaign-planning"] == 0,
                "PLANNER_QUEUE_NOT_EMPTY_BEFORE_SUBMISSION")


PLANNER_SOURCE_MEMBERS = {
    **{"azure-functions/campaign-api/" + name: "azure-functions/campaign-api/" + name
       for name in ("planning_worker.py", "admin_store.py", "tenant_store.py")},
    **{"ai_agents/" + name: "ai-agents/src/ai_agents/" + name
       for name in ("providers.py", "planner.py", "schemas.py", "reviewer.py")},
}
TRIGGER_MEMBER = "azure-functions/campaign-api/function_app.py"


def verify_planner_source(package, root=ROOT):
    """Check actual fixture-provider path and selected trigger registrations."""
    def read(member):
        require(package.namelist().count(member) == 1 and
                package.getinfo(member).file_size <= 2 * 1024 * 1024,
                "ACTIVE_FIXTURE_PLANNER_SOURCE_MISMATCH")
        return package.read(member)
    for member, source in PLANNER_SOURCE_MEMBERS.items():
        require(read(member) == (root / source).read_bytes(),
                "ACTIVE_FIXTURE_PLANNER_SOURCE_MISMATCH")
    def triggers(source):
        tree = ast.parse(source)
        found = [node for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and
                 node.name in PLANNER_WORKERS]
        require(len(found) == len(PLANNER_WORKERS) and
                {node.name for node in found} == set(PLANNER_WORKERS),
                "ACTIVE_PLANNER_TRIGGER_MISMATCH")
        return {node.name: ast.dump(node, include_attributes=False) for node in found}
    require(triggers(read(TRIGGER_MEMBER)) ==
            triggers((root / TRIGGER_MEMBER).read_bytes()),
            "ACTIVE_PLANNER_TRIGGER_MISMATCH")


def verify_active_zip(uri, expected_digest):
    # The private package URI is read from the exact DEV app. Never log or
    # persist the URI, SAS, package bytes, or an HTTP exception containing it.
    try:
        u = urlsplit(uri)
        require(u.scheme == "https" and
                u.hostname == "rgaid4e5ddbdf0d21d96.blob.core.windows.net" and
                u.username is None and u.password is None and u.port in (None, 443) and
                u.path.startswith("/") and not u.path.startswith("//") and
                not u.fragment, "ACTIVE_PACKAGE_URI_UNVERIFIED")
        digest = hashlib.sha256()
        size = 0
        start = time.monotonic()
        with tempfile.TemporaryFile() as package:
            with fixtures.helper.NO_REDIRECT_OPENER.open(
                    Request(uri, method="GET"), timeout=30) as response:
                require(response.status == 200 and response.geturl() == uri,
                        "ACTIVE_PACKAGE_READ_UNVERIFIED")
                while True:
                    data = response.read(1024 * 1024)
                    if not data:
                        break
                    size += len(data)
                    require(size <= MAX_ZIP and time.monotonic() - start <= 120,
                            "ACTIVE_PACKAGE_BOUND_EXCEEDED")
                    digest.update(data)
                    package.write(data)
            require(size > 0 and digest.hexdigest() == expected_digest,
                    "ACTIVE_PACKAGE_DIGEST_MISMATCH")
            package.seek(0)
            with zipfile.ZipFile(package) as z:
                verify_planner_source(z)
    except Exception:
        raise RuntimeError("ACTIVE_PLANNER_PACKAGE_UNVERIFIED") from None


def readiness(*, env):
    # Reuse the actual #1198 protected stage verifier, including exact stage
    # run provenance, active ZIP digest and source comparisons. Import only
    # in the live path: offline tests need no Azure or #1198 branch checkout.
    import inspect_worker_ownership as ownership
    import handoff_retained_planner as handoff
    from retirement_gate import RG, FLEX, Y1, SUPABASE

    run_id = env["RGAI_TASK5_HANDOFF_RUN_ID"]
    stage = env["RGAI_TASK5_STAGE_RUN_ID"]
    require(re.fullmatch(r"[1-9][0-9]{0,19}", stage) is not None,
            "EXACT_STAGE_RUN_REQUIRED")
    def live():
        values = handoff.settings(Y1)
        old = handoff.settings(FLEX)
        require(values.get("RETAIL_SUPABASE_URL") == SUPABASE and
                old.get("RETAIL_SUPABASE_URL") == SUPABASE and
                values.get("RETAIL_SUPABASE_PUBLISHABLE_KEY") == fixtures.helper.PUBLIC and
                values.get(handoff.OWNER) == old.get(handoff.OWNER) == run_id and
                values.get(handoff.STAGE_OWNER) == stage and
                bool(values.get(handoff.BACKUP)) and bool(old.get(handoff.BACKUP)) and
                not any(values.get(k) for k in handoff.FOUNDRY) and
                all(s.get(flag, "false") == "false" for s in (values, old)
                    for flag in ("RETAIL_FEATURE2_REAL_AI_ENABLED",
                                 "RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER")),
                "LIVE_HANDOFF_MARKERS_OR_ZERO_PAID_SCOPE_UNVERIFIED")
        return values, old

    check_inventory(ownership.inventory(env), initial=False)
    baseline = live()
    handoff.verify_retained_fixture_stage_receipt(env, stage, baseline[0])
    require(live() == baseline, "ACTIVE_HANDOFF_SETTINGS_CHANGED")
    used = set()
    def grant(slot, shop, payload):
        require(env.get("RGAI_TASK5_MODE") == "SUBMIT_ABSENT_ONCE" and
                slot in ("a", "b") and slot not in used and
                payload.get("shop_id") == shop["id"], "NEW_CAMPAIGN_GRANT_REQUIRED")
        check_inventory(ownership.inventory(env), initial=True)
        require(live() == baseline, "ACTIVE_HANDOFF_SETTINGS_CHANGED")
        handoff.verify_retained_fixture_stage_receipt(env, stage, baseline[0])
        require(live() == baseline, "ACTIVE_HANDOFF_SETTINGS_CHANGED")
        # Reuse the existing reviewed read-only Y1 exact retained-subscription
        # and idle-work guard; no new privileged client or settings mutation.
        handoff.idle_database(env, fixture_scope=True)
        check_inventory(ownership.inventory(env), initial=True)
        require(live() == baseline, "ACTIVE_HANDOFF_SETTINGS_CHANGED")
        used.add(slot)
    return grant


def run(env, *, report=lambda _: None):
    require(env.get("RGAI_TASK5_CONFIRM") == CONFIRM and
            env.get("RGAI_TASK5_MODE") in MODES and env.get("GITHUB_RUN_ATTEMPT") == "1",
            "EXPLICIT_ONE_SHOT_TASK5_CONSENT_REQUIRED")
    sha = env.get("GITHUB_SHA", "")
    require(re.fullmatch(r"[0-9a-f]{40}", sha) and
            sha == env.get("RGAI_REVIEWED_MAIN_SHA"), "EXACT_REVIEWED_SOURCE_REQUIRED")
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    validate_handoff(read_json(env["RGAI_TASK5_HANDOFF_RUN_JSON"]),
                     read_json(env["RGAI_TASK5_HANDOFF_JOBS_JSON"]),
                     env["RGAI_TASK5_HANDOFF_RUN_ID"])
    grant = readiness(env=env)
    report("F2F4_TASK5_STAGE=ACTIVE_PLANNER:PASS")
    existing = fixtures.inventory(key)
    require(set(existing) == {email for _, email, _ in fixtures.ACCOUNTS} and
            len(set(existing.values())) == 2, "RETAINED_PAIR_REQUIRED")
    for _, email, _ in fixtures.ACCOUNTS:
        uid = existing[email]
        fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
    subjects, sessions = [], []
    try:
        for slot, email, name in fixtures.ACCOUNTS:
            uid = existing[email]
            password = secrets.token_urlsafe(36)
            fixtures.verify_account(fixtures.admin(key, "/" + uid), email, uid)
            fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                    data={"password": password}), email, uid)
            bearer = fixtures.sign_in(email, password, uid)
            sessions.append(bearer)
            shop = fixtures.expected_shop(slot, name, uid)
            state = fixtures.user_call(bearer, "/rest/v1/rpc/retail_onboarding_status",
                                       method="POST", data={})
            require(isinstance(state, dict) and state.get("status") == "APPROVED",
                    "NORMAL_ONBOARDING_REQUIRED")
            subjects.append((bearer, shop, slot,
                             datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()))
        report("F2F4_TASK5_STAGE=RETAINED_SIGNED_OWNERS:PASS")
        pair = submit.run_signed_pair(subjects, authorize_new=grant)
        require(len(pair) == 2, "INCOMPLETE_SAVED_PAIR")
        report("F2F4_TASK5_STAGE=SAVED_DRAFT_AND_Y1_ISOLATION:PASS")
    finally:
        primary_failed = sys.exc_info()[0] is not None
        cleanup_failed = False
        for bearer in sessions:
            try:
                fixtures.user_call(bearer, "/auth/v1/logout?scope=local", method="POST",
                                   expected=(200, 204))
            except Exception:
                cleanup_failed = True
        if cleanup_failed and not primary_failed:
            raise RuntimeError("FIXTURE_SESSION_LOGOUT_FAILED")
    return pair


if __name__ == "__main__":
    try:
        run(os.environ, report=lambda line: print(line, flush=True))
        print("F2F4_TASK5_HOSTED_ACCEPTANCE=PASS_TWO_SAVED_SEVEN_DAY_DRAFTS", flush=True)
    except Exception:
        print("F2F4_TASK5_HOSTED_ACCEPTANCE=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
