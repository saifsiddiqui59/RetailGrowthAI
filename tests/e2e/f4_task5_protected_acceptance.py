"""Single protected Task 5 DEV campaign acceptance. No Azure mutations.

The handoff receipt must come from the reviewed, successful protected Y1
worker release, not an inventory or caller-supplied boolean. The release
workflow and receipt producer are owned by Issue #249, not by this module.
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
HANDOFF_PATH = ".github/workflows/p0249-dev-y1-short-workers-protected.yml"
CONFIRM = "YES-RETAILGROWTHAI-DEV-F2-F4-TASK5"
MODES = ("VERIFY_EXISTING", "SUBMIT_ABSENT_ONCE")
PLANNER_WORKERS = ("plan_campaign", "planning_poison", "recover_stale_jobs")
RECEIPT_FLAGS = ("old_planner_drained", "exclusive_y1_planner",
                 "fixture_mode_verified", "producer_pause_and_reconciled",
                 "active_package_verified")
MAX_ZIP = 300 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[2]
require = fixtures.require


def validate_handoff(run, receipt, run_id, now=None):
    """Require the exact reviewed protected workflow and its same-run receipt."""
    require(isinstance(run, dict) and isinstance(receipt, dict) and
            re.fullmatch(r"[1-9][0-9]{0,19}", run_id or "") is not None,
            "HANDOFF_RECEIPT_REQUIRED")
    sha = run.get("head_sha")
    require(str(run.get("id")) == run_id and run.get("path") == HANDOFF_PATH and
            run.get("event") == "workflow_dispatch" and run.get("head_branch") == "main" and
            run.get("status") == "completed" and run.get("conclusion") == "success" and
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
    require(set(receipt) == {"schema_version", "run_id", "source_sha",
                            "package_sha256", "target", *RECEIPT_FLAGS} and
            type(receipt["schema_version"]) is int and receipt["schema_version"] == 1 and receipt["run_id"] == run_id and
            receipt["source_sha"] == sha and
            receipt["target"] == "rgai-dev-y1-p0249-d4e5ddbd" and
            isinstance(receipt["package_sha256"], str) and
            re.fullmatch(r"[0-9a-f]{64}", receipt["package_sha256"]) and
            all(receipt[k] is True for k in RECEIPT_FLAGS),
            "PROTECTED_HANDOFF_RECEIPT_MISMATCH")
    return receipt["package_sha256"]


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
            proof.get("y1_retained_planner_flags_set") is True and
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


def readiness(digest, *, env):
    # Import at runtime so the ordinary offline source tests never use Azure.
    import inspect_worker_ownership as ownership
    import inspect_azure_connections_readonly as azure
    from retirement_gate import RG, Y1, SUPABASE
    def settings():
        values = azure.safe_setting_map(azure.read_azure(
            "functionapp", "config", "appsettings", "list", "-g", RG, "-n", Y1))
        require(values.get("RETAIL_SUPABASE_URL") == SUPABASE,
                "LIVE_DEV_SUPABASE_SCOPE_MISMATCH")
        return values
    check_inventory(ownership.inventory(env), initial=False)
    first = settings()
    uri = first.get("WEBSITE_RUN_FROM_PACKAGE")
    verify_active_zip(uri, digest)
    require(settings().get("WEBSITE_RUN_FROM_PACKAGE") == uri,
            "ACTIVE_PACKAGE_POINTER_CHANGED")
    used = set()
    def grant(slot, shop, payload):
        require(env.get("RGAI_TASK5_MODE") == "SUBMIT_ABSENT_ONCE" and
                slot in ("a", "b") and slot not in used and
                payload.get("shop_id") == shop["id"], "NEW_CAMPAIGN_GRANT_REQUIRED")
        check_inventory(ownership.inventory(env), initial=not used)
        require(settings().get("WEBSITE_RUN_FROM_PACKAGE") == uri,
                "ACTIVE_PACKAGE_POINTER_CHANGED")
        # A stable URI alone cannot exclude an overwritten blob.
        verify_active_zip(uri, digest)
        require(settings().get("WEBSITE_RUN_FROM_PACKAGE") == uri,
                "ACTIVE_PACKAGE_POINTER_CHANGED")
        check_inventory(ownership.inventory(env), initial=not used)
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
    digest = validate_handoff(read_json(env["RGAI_TASK5_HANDOFF_RUN_JSON"]),
                              read_json(env["RGAI_TASK5_HANDOFF_RECEIPT"]),
                              env["RGAI_TASK5_HANDOFF_RUN_ID"])
    grant = readiness(digest, env=env)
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
