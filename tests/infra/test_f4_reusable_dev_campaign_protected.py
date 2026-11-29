"""Offline guards for the consolidated protected Task 5 runner."""
import copy
import io
import zipfile
import sys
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
                    "head_branch": "main", "status": "completed", "conclusion": "success",
                    "head_sha": "a"*40, "updated_at": "2026-11-29T08:00:00Z",
                    "head_repository": {"full_name": t.REPO},
                    "repository": {"full_name": t.REPO}}
        self.receipt = {"schema_version": 1, "run_id": "123", "source_sha": "a"*40,
                        "package_sha256": "b"*64, "target": "rgai-dev-y1-p0249-d4e5ddbd",
                        **{k: True for k in t.RECEIPT_FLAGS}}
        self.inventory = {"shared_exact_planning_storage": True,
                          "y1_retained_planner_flags_set": True,
                          "y1_exact_short_worker_index": True,
                          "y1_long_render_indexed": False, "unknown_y1_index": False,
                          "duplicate_potential_consumers": [],
                          "flex_worker_flags": {k: "INDEXED_DISABLED_SETTING" for k in t.PLANNER_WORKERS},
                          "y1_worker_flags": {k: "INDEXED_POTENTIAL_CONSUMER" for k in t.PLANNER_WORKERS},
                          "planning_queue_approximate_counts": {"retail-campaign-planning": 0,
                                                              "retail-campaign-planning-poison": 0}}

    def test_exact_successful_protected_receipt(self):
        self.assertEqual(t.validate_handoff(self.handoff_run, self.receipt, "123", self.now), "b"*64)

    def test_wrong_workflow_or_failed_run_rejected(self):
        for patch in ({"path": ".github/workflows/diagnostic.yml"}, {"conclusion": "failure"},
                      {"event": "pull_request"}, {"head_branch": "feature"},
                      {"updated_at": "2026-11-27T08:00:00Z"}):
            with self.assertRaises(RuntimeError):
                t.validate_handoff({**self.handoff_run, **patch}, self.receipt, "123", self.now)

    def test_receipt_must_bind_run_source_and_all_proofs(self):
        for patch in ({"run_id": "124"}, {"source_sha": "c"*40}, {"old_planner_drained": False},
                      {"active_package_verified": 1}, {"schema_version": True}, {"package_sha256": "wrong"}):
            with self.assertRaises(RuntimeError):
                t.validate_handoff(self.handoff_run, {**self.receipt, **patch}, "123", self.now)

    def test_inventory_rejects_duplicate_consumer_or_missing_fixture_flags(self):
        t.check_inventory(self.inventory, initial=True)
        for patch in ({"duplicate_potential_consumers": ["plan_campaign"]},
                      {"y1_retained_planner_flags_set": False},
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
        for value in ("workflow_dispatch:", "environment: dev", "group: rgai-dev-live-canary",
                      "cancel-in-progress: false", "GITHUB_RUN_ATTEMPT",
                      "f4_task5_protected_acceptance.py", "azure/login@v3"):
            self.assertIn(value, text)
        self.assertNotIn("workflow_run:", text)
        self.assertNotIn("actions: write", text)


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
