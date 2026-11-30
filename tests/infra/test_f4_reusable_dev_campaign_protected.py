"""Offline guards for the consolidated protected Task 5 runner."""
import copy
import io
import zipfile
import sys
from unittest.mock import Mock, patch
from types import SimpleNamespace
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import f4_task5_protected_acceptance as t


class ProtectedTask5(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 29, 9, tzinfo=timezone.utc)
        self.handoff_run = {"id": 123, "path": t.HANDOFF_PATH, "event": "workflow_dispatch",
                    "head_branch": "main", "status": "completed", "conclusion": "failure", "run_attempt": 1,
                    "head_sha": "a"*40, "updated_at": "2026-11-29T08:00:00Z",
                    "head_repository": {"full_name": t.REPO},
                    "repository": {"full_name": t.REPO}}
        self.jobs = {"total_count":2,"jobs":[
            {"name":name,"run_id":123,"head_sha":"a"*40,"run_attempt":1,
             "status":"completed","conclusion":"success",
             "steps":[{"name":t.HANDOFF_STEP,"status":"completed","conclusion":"success"}] if name=="planner" else []}
            for name in ("preflight","planner")]}
        self.inventory = {"shared_exact_planning_storage": True,
                          "y1_retained_planner_flags_set": False,
                          "y1_fixture_only_planner_flags_set": True,
                          "y1_exact_short_worker_index": True,
                          "y1_long_render_indexed": False, "unknown_y1_index": False,
                          "duplicate_potential_consumers": [],
                          "flex_worker_flags": {**{k: "INDEXED_DISABLED_SETTING" for k in t.PLANNER_WORKERS},
                                                t.RECOVERY_WORKER:"INDEXED_POTENTIAL_CONSUMER"},
                          "y1_worker_flags": {**{k: "INDEXED_POTENTIAL_CONSUMER" for k in t.PLANNER_WORKERS},
                                              t.RECOVERY_WORKER:"INDEXED_DISABLED_SETTING"},
                          "planning_queue_approximate_counts": {"retail-campaign-planning": 0,
                                                              "retail-campaign-planning-poison": 0}}

    def test_successful_planner_job_unblocks_despite_unrelated_full_gate_failure(self):
        self.assertEqual(t.validate_handoff(self.handoff_run, self.jobs, "123", self.now), "a"*40)

    def test_wrong_workflow_or_unfinished_run_rejected(self):
        for change in ({"path": ".github/workflows/diagnostic.yml"}, {"conclusion": "cancelled"},
                      {"event": "pull_request"}, {"head_branch": "feature"}, {"run_attempt":2},
                      {"updated_at": "2026-11-27T08:00:00Z"}):
            with self.assertRaises(RuntimeError):
                t.validate_handoff({**self.handoff_run, **change}, self.jobs, "123", self.now)

    def test_exact_planner_job_and_activation_step_required(self):
        for change in ({"run_id":124},{"head_sha":"c"*40},{"conclusion":"skipped"},
                       {"run_attempt":2},{"steps":[]},{"status":"in_progress"}):
            sample=copy.deepcopy(self.jobs)
            sample["jobs"][1].update(change)
            with self.assertRaises(RuntimeError):
                t.validate_handoff(self.handoff_run,sample,"123",self.now)
        sample=copy.deepcopy(self.jobs)
        sample["jobs"][1]["steps"][0]["conclusion"]="failure"
        with self.assertRaises(RuntimeError):
            t.validate_handoff(self.handoff_run,sample,"123",self.now)

    def test_recovery_timer_stays_exclusive_on_flex(self):
        for change in (("flex_worker_flags","INDEXED_DISABLED_SETTING"),
                       ("y1_worker_flags","INDEXED_POTENTIAL_CONSUMER")):
            sample=copy.deepcopy(self.inventory)
            sample[change[0]][t.RECOVERY_WORKER]=change[1]
            with self.assertRaisesRegex(RuntimeError,"RECOVERY_TIMER_OWNERSHIP_NOT_READY"):
                t.check_inventory(sample,initial=True)

    def test_inventory_rejects_duplicate_consumer_or_missing_fixture_flags(self):
        t.check_inventory(self.inventory, initial=True)
        for patch in ({"duplicate_potential_consumers": ["plan_campaign"]},
                      {"y1_retained_planner_flags_set": True},
                      {"y1_fixture_only_planner_flags_set": False},
                      {"y1_fixture_only_planner_flags_set": None},
                      {"y1_exact_short_worker_index": False},
                      {"flex_worker_flags": {}}):
            with self.assertRaises(RuntimeError):
                t.check_inventory({**self.inventory, **patch}, initial=True)

    def test_queue_snapshot_must_be_known_and_initially_empty(self):
        for count in (None, "0", False, 1):
            sample = copy.deepcopy(self.inventory)
            sample["planning_queue_approximate_counts"]["retail-campaign-planning"] = count
            with self.assertRaises(RuntimeError):
                t.check_inventory(sample, initial=True)
        sample = copy.deepcopy(self.inventory)
        sample["planning_queue_approximate_counts"]["retail-campaign-planning"] = 1
        t.check_inventory(sample, initial=False)

    def test_foreign_or_missing_package_pointer_refused(self):
        for uri in (None, "http://rgaid4e5ddbdf0d21d96.blob.core.windows.net/x",
                    "https://example.invalid/package.zip", "https://user@rgaid4e5ddbdf0d21d96.blob.core.windows.net/x"):
            with self.assertRaisesRegex(RuntimeError, "ACTIVE_PLANNER_PACKAGE_UNVERIFIED"):
                t.verify_active_zip(uri, "b"*64)

    def test_workflow_is_single_manual_protected_job(self):
        text = (ROOT / ".github/workflows/retail-dev-f2-f4-task5-acceptance.yml").read_text()
        for value in ("workflow_dispatch:", "environment: dev", "group: rgai-dev-live-canary", "group: rgai-p0249-y1-five-get-release", "stage_run_id",
                      "cancel-in-progress: false", "GITHUB_RUN_ATTEMPT",
                      "f4_task5_protected_acceptance.py", "azure/login@v3"):
            self.assertIn(value, text)
        self.assertNotIn("workflow_run:", text)
        self.assertNotIn("actions: write", text)
        inputs = text.split("    inputs:\n", 1)[1].split("\npermissions:", 1)[0]
        for name, value in (("confirm", "YES-RETAILGROWTHAI-DEV-F2-F4-TASK5"),
                            ("mode", "SUBMIT_ABSENT_ONCE"),
                            ("planner_handoff_run_id", "'46311874968'"),
                            ("stage_run_id", "'46275139568'")):
            block = inputs.split("      " + name + ":\n", 1)[1]
            block = "\n".join(line for line in block.splitlines()[:5] if line.startswith("        "))
            self.assertIn("        default: " + value, block)
        sha = inputs.split("      reviewed_main_sha:\n", 1)[1].split("\n      planner_handoff_run_id:", 1)[0]
        self.assertIn("required: true", sha)
        self.assertNotIn("default:", sha)


    def package(self, *, changed=None, omit=None, trigger_extra=b"", duplicate=None):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            for member, source in t.PLANNER_SOURCE_MEMBERS.items():
                if member == omit:
                    continue
                data = (ROOT / source).read_bytes()
                z.writestr(member, data + (b"\n# drift" if member == changed else b""))
                if member == duplicate:
                    z.writestr(member, data)
            source = (ROOT / t.TRIGGER_MEMBER).read_bytes()
            z.writestr(t.TRIGGER_MEMBER, source + trigger_extra)
        stream.seek(0)
        return zipfile.ZipFile(stream)

    def test_active_package_matches_real_repository_planner_sources(self):
        with self.package(trigger_extra=b"\n# unrelated packaging comment\n") as package:
            t.verify_planner_source(package)

    def test_active_package_rejects_provider_or_schema_drift_and_missing_worker(self):
        for kwargs in ({"changed": "ai_agents/providers.py"},
                       {"changed": "ai_agents/schemas.py"},
                       {"omit": "azure-functions/campaign-api/planning_worker.py"}):
            with self.package(**kwargs) as package:
                with self.assertRaisesRegex(RuntimeError, "ACTIVE_FIXTURE_PLANNER_SOURCE_MISMATCH"):
                    t.verify_planner_source(package)

    def test_active_package_rejects_duplicate_trigger_registration(self):
        with self.package(trigger_extra=b"\ndef plan_campaign(message):\n    pass\n") as package:
            with self.assertRaisesRegex(RuntimeError, "ACTIVE_PLANNER_TRIGGER_MISMATCH"):
                t.verify_planner_source(package)


    def test_live_marker_and_stage_contract_reused_before_new_post(self):
        y1="y1"; flex="flex"; supabase=t.fixtures.helper.SUPABASE
        new={"RETAIL_SUPABASE_URL":supabase,"RETAIL_SUPABASE_PUBLISHABLE_KEY":t.fixtures.helper.PUBLIC,
             "owner":"123","stage":"456","backup":"{}"}
        old={"RETAIL_SUPABASE_URL":supabase,"owner":"123","backup":"{}"}
        handoff=SimpleNamespace(OWNER="owner",STAGE_OWNER="stage",BACKUP="backup",
            FOUNDRY=("paid_key",),settings=Mock(side_effect=lambda name: dict(new if name==y1 else old)),
            verify_retained_fixture_stage_receipt=Mock(), idle_database=Mock())
        inventory=SimpleNamespace(inventory=Mock(return_value=self.inventory))
        gate=SimpleNamespace(RG="rg",FLEX=flex,Y1=y1,SUPABASE=supabase)
        env={"RGAI_TASK5_HANDOFF_RUN_ID":"123","RGAI_TASK5_STAGE_RUN_ID":"456",
             "RGAI_TASK5_MODE":"SUBMIT_ABSENT_ONCE"}
        with patch.dict(sys.modules,{"handoff_retained_planner":handoff,
                 "inspect_worker_ownership":inventory,"retirement_gate":gate}):
            grant=t.readiness(env=env)
            grant("a",{"id":"shop-a"},{"shop_id":"shop-a"})
            self.assertEqual(handoff.verify_retained_fixture_stage_receipt.call_count,2)
            handoff.idle_database.assert_called_once_with(env,fixture_scope=True)
            handoff.idle_database.side_effect=RuntimeError("NONFIXTURE_OR_UNVERIFIED_CURRENT_SUBSCRIPTION")
            with self.assertRaisesRegex(RuntimeError,"NONFIXTURE_OR_UNVERIFIED_CURRENT_SUBSCRIPTION"):
                grant("b",{"id":"shop-b"},{"shop_id":"shop-b"})
            handoff.idle_database.side_effect=None
            old["RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER"]="true"
            with self.assertRaises(RuntimeError):
                grant("b",{"id":"shop-b"},{"shop_id":"shop-b"})
            del old["RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER"]
            with self.assertRaises(RuntimeError):
                grant("a",{"id":"shop-a"},{"shop_id":"shop-a"})
            new["paid_key"]="not-allowed"
            with self.assertRaises(RuntimeError):
                grant("b",{"id":"shop-b"},{"shop_id":"shop-b"})


    def test_runner_temp_only_in_execution_step_context(self):
        # GitHub rejects runner.* in jobs.<job_id>.env before scheduling
        # any job, even when regular PR CI passes. Protect actual registration.
        workflow = (ROOT / ".github/workflows/retail-dev-f2-f4-task5-acceptance.yml").read_text()
        before_steps, steps = workflow.split("    steps:\n", 1)
        self.assertNotIn("runner.", before_steps)
        self.assertEqual(steps.count("RGAI_P0249_STAGE_ARTIFACT_DIR:"), 1)
        final_step = steps.split("      - name: Verify active planner, submit retained pair once, verify saved drafts and Y1 isolation", 1)[1]
        self.assertIn("RGAI_P0249_STAGE_ARTIFACT_DIR: ${{ runner.temp }}/stage-proof", final_step)
        self.assertIn("path: ${{ runner.temp }}/stage-proof", steps)
