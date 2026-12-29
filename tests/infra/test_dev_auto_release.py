"""Offline tests for the automatic DEV release orchestrator (no network, no database)."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import dev_auto_release as auto  # noqa: E402

WORKFLOW = (ROOT / ".github/workflows/retail-dev-auto-release.yml").read_text(encoding="utf-8")
CREDIT_WORKFLOW = (ROOT / ".github/workflows/credit-dev-readiness.yml").read_text(encoding="utf-8")
SHA = "a" * 40
BUNDLE = "b" * 64
HISTORY = "c" * 64
BACKUP = "feature3/123-1-" + "d" * 64 + ".dump"
BASE = ["20261122183402|existing_base"]


class StageOrderTests(unittest.TestCase):
    def test_stages_run_in_migration_version_order_with_real_names(self):
        stages = auto.stages()
        self.assertEqual([s.key for s in stages], ["feature3", "feature7", "credit", "feature4", "feature7_final_output", "feature5_status", "feature6_social", "feature2_ai_cap", "feature7_auto_edit", "feature7_owner_rights", "feature7_attach_draft", "trial_quota_refund", "feature5_gpu_reel", "ad_reel", "ad_reel_motion", "self_model", "ad_reel_length", "ad_reel_long", "self_tryon", "long_video", "long_video_story", "long_video_standalone", "long_video_progress", "long_video_draft_controls", "long_video_manual_plan", "long_video_cancel", "feature7_shorts", "long_video_look"])
        self.assertEqual([s.version for s in stages], sorted(s.version for s in stages))
        for stage in stages:
            self.assertTrue((ROOT / ".github/workflows" / stage.workflow).is_file())
            self.assertIn(stage.confirm, (ROOT / ".github/workflows" / stage.workflow).read_text())

    def test_versions_never_reuse_another_protected_release_row(self):
        # 20261201150000 belongs to the private-media backend-only release; a stage
        # reusing it is treated as a conflicting ledger row and blocks every release.
        import private_media_backend_only_dev_release as media
        versions = [s.version for s in auto.stages()]
        self.assertEqual(len(versions), len(set(versions)))
        self.assertNotIn(media.VERSION, versions)
        rows = sorted(BASE + [media.VERSION + "|" + media.NAME])
        self.assertEqual([s.key for s in auto.pending(rows, auto.stages())],
                         [s.key for s in auto.stages()])

    def test_bundle_identities_are_offline_and_exact(self):
        for stage in auto.stages():
            self.assertRegex(auto.bundle_identity(stage.key), r"^[a-f0-9]{64}$")

    def test_history_digest_matches_release_scripts(self):
        import feature7_protected_dev_release as f7
        rows = BASE + ["20261123000000|other"]
        self.assertEqual(auto.history_sha256(rows), f7.digest("\n".join(rows) + "\n"))


class DispatchTests(unittest.TestCase):
    def fake(self, new_run):
        calls = {"n": 0}
        def github(method, path, body=None):
            if method == "POST":
                return {}
            if path.endswith("per_page=30"):
                calls["n"] += 1
                return {"workflow_runs": [] if calls["n"] == 1 else [new_run]}
            return {**new_run, "status": "completed", "conclusion": "success"}
        return github

    def test_main_moved_during_dispatch_fails_fast(self):
        stage = auto.stages()[0]
        run = {"id": 7, "head_sha": "e" * 40, "html_url": "u"}
        with mock.patch.object(auto, "github", self.fake(run)), mock.patch.object(auto.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "main moved"):
                auto.dispatch_and_wait(stage, {}, SHA, poll=0, limit=60)

    def test_matching_run_is_followed_to_success(self):
        stage = auto.stages()[0]
        run = {"id": 8, "head_sha": SHA, "html_url": "u"}
        with mock.patch.object(auto, "github", self.fake(run)), mock.patch.object(auto.time, "sleep"):
            self.assertEqual(auto.dispatch_and_wait(stage, {}, SHA, poll=0, limit=60)["conclusion"], "success")


class PendingTests(unittest.TestCase):
    def rows(self, *keys):
        by_key = {s.key: s for s in auto.stages()}
        return sorted(BASE + [by_key[k].version + "|" + by_key[k].name for k in keys])

    def test_everything_pending_on_current_dev(self):
        self.assertEqual([s.key for s in auto.pending(self.rows(), auto.stages())],
                         ["feature3", "feature7", "credit", "feature4", "feature7_final_output", "feature5_status", "feature6_social", "feature2_ai_cap", "feature7_auto_edit", "feature7_owner_rights", "feature7_attach_draft", "trial_quota_refund", "feature5_gpu_reel", "ad_reel", "ad_reel_motion", "self_model", "ad_reel_length", "ad_reel_long", "self_tryon", "long_video", "long_video_story", "long_video_standalone", "long_video_progress", "long_video_draft_controls", "long_video_manual_plan", "long_video_cancel", "feature7_shorts", "long_video_look"])

    def test_recorded_stages_are_skipped_so_later_merges_do_nothing(self):
        self.assertEqual([s.key for s in auto.pending(self.rows("feature3"), auto.stages())],
                         ["feature7", "credit", "feature4", "feature7_final_output", "feature5_status", "feature6_social", "feature2_ai_cap", "feature7_auto_edit", "feature7_owner_rights", "feature7_attach_draft", "trial_quota_refund", "feature5_gpu_reel", "ad_reel", "ad_reel_motion", "self_model", "ad_reel_length", "ad_reel_long", "self_tryon", "long_video", "long_video_story", "long_video_standalone", "long_video_progress", "long_video_draft_controls", "long_video_manual_plan", "long_video_cancel", "feature7_shorts", "long_video_look"])
        self.assertEqual(auto.pending(self.rows("feature3", "feature7", "credit", "feature4", "feature7_final_output", "feature5_status", "feature6_social", "feature2_ai_cap", "feature7_auto_edit", "feature7_owner_rights", "feature7_attach_draft", "trial_quota_refund", "feature5_gpu_reel", "ad_reel", "ad_reel_motion", "self_model", "ad_reel_length", "ad_reel_long", "self_tryon", "long_video", "long_video_story", "long_video_standalone", "long_video_progress", "long_video_draft_controls", "long_video_manual_plan", "long_video_cancel", "feature7_shorts"), auto.stages()),
                         [auto.stages()[-1]])
        self.assertEqual(auto.pending(self.rows("feature3", "feature7", "credit", "feature4", "feature7_final_output",
                                                "feature5_status", "feature6_social", "feature2_ai_cap", "feature7_auto_edit", "feature7_owner_rights", "feature7_attach_draft", "trial_quota_refund", "feature5_gpu_reel", "ad_reel", "ad_reel_motion", "self_model", "ad_reel_length", "ad_reel_long", "self_tryon", "long_video", "long_video_story", "long_video_standalone", "long_video_progress", "long_video_draft_controls", "long_video_manual_plan", "long_video_cancel", "feature7_shorts", "long_video_look"), auto.stages()), [])

    def test_conflicting_ledger_rows_stop(self):
        f7 = auto.stages()[1]
        with self.assertRaises(ValueError):
            auto.pending(sorted(BASE + [f7.version + "|something_else"]), auto.stages())
        with self.assertRaises(ValueError):
            auto.pending(sorted(BASE + ["20261201000000|" + f7.name]), auto.stages())

    def test_history_parser_rejects_unexpected_output(self):
        for raw in ("", "oops", "20261122183402|b\n20261122183401|a", "20261122183402|a\n20261122183402|b"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                auto.parse_history(raw)


class DispatchInputTests(unittest.TestCase):
    def test_feature3_uses_its_own_fresh_logical_backup(self):
        inputs = auto.dispatch_inputs(auto.stages()[0], SHA, BUNDLE, HISTORY, "")
        self.assertEqual(inputs["verified_backup_reference"], auto.LOGICAL_REF)
        self.assertEqual(inputs["release_mode"], "YES-F3-DEV-APPLY")

    def test_database_stages_require_fresh_verified_backup(self):
        for stage in auto.stages()[1:]:
            with self.subTest(stage=stage.key):
                with self.assertRaises(ValueError):
                    auto.dispatch_inputs(stage, SHA, BUNDLE, HISTORY, "")
                with self.assertRaises(ValueError):
                    auto.dispatch_inputs(stage, SHA, BUNDLE, HISTORY, "managed:1")
                inputs = auto.dispatch_inputs(stage, SHA, BUNDLE, HISTORY, BACKUP)
                self.assertEqual(inputs, {
                    "release_mode": stage.confirm, "reviewed_main_sha": SHA,
                    "reviewed_bundle_sha256": BUNDLE, "reviewed_history_sha256": HISTORY,
                    "verified_backup_reference": BACKUP})

    def test_identities_must_be_exact(self):
        stage = auto.stages()[1]
        for args in (("main", BUNDLE, HISTORY), (SHA, "x", HISTORY), (SHA, BUNDLE, "")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                auto.dispatch_inputs(stage, *args, BACKUP)


class GateTests(unittest.TestCase):
    GOOD = {"GITHUB_REPOSITORY": auto.REPOSITORY, "GITHUB_REF": "refs/heads/main",
            "GITHUB_EVENT_NAME": "workflow_run",
            "GITHUB_WORKFLOW_REF": auto.REPOSITORY + "/" + auto.SELF_WORKFLOW + "@refs/heads/main"}

    def test_hosted_run_only_from_own_main_workflow(self):
        with mock.patch.dict(os.environ, self.GOOD, clear=True):
            auto.hosted_gate()
        for key, bad in (("GITHUB_REF", "refs/heads/feature"), ("GITHUB_EVENT_NAME", "pull_request"),
                         ("GITHUB_REPOSITORY", "someone/fork"),
                         ("GITHUB_WORKFLOW_REF", auto.REPOSITORY + "/.github/workflows/other.yml@refs/heads/main")):
            with self.subTest(key=key), mock.patch.dict(os.environ, {**self.GOOD, key: bad}, clear=True):
                with self.assertRaises(ValueError):
                    auto.hosted_gate()

    def run_verify(self, run):
        with tempfile.NamedTemporaryFile("w+", delete=False) as fh:
            env_file = fh.name
        env = {"BACKUP_REF": BACKUP, "GITHUB_SHA": SHA, "GITHUB_ENV": env_file, "GH_TOKEN": "x"}
        try:
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(auto, "github", return_value=run):
                auto.cmd_verify_backup_ref(None)
            return Path(env_file).read_text()
        finally:
            os.unlink(env_file)

    def test_credit_accepts_only_backup_from_in_progress_auto_release_of_same_commit(self):
        good = {"path": auto.SELF_WORKFLOW, "head_branch": "main", "head_sha": SHA, "status": "in_progress",
                "run_attempt": 1, "repository": {"full_name": auto.REPOSITORY}}
        self.assertEqual(self.run_verify(good), "AUTO_VERIFIED_BACKUP_REF=" + BACKUP + "\n")
        for key, bad in (("path", ".github/workflows/x.yml"), ("head_sha", "e" * 40),
                         ("status", "completed"), ("run_attempt", 2), ("head_branch", "dev")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_verify({**good, key: bad})

    def test_non_automatic_reference_leaves_protected_variable_in_charge(self):
        with tempfile.NamedTemporaryFile("w+", delete=False) as fh:
            env_file = fh.name
        try:
            with mock.patch.dict(os.environ, {"BACKUP_REF": "owner-verified-ref", "GITHUB_ENV": env_file}, clear=True):
                auto.cmd_verify_backup_ref(None)
            self.assertEqual(Path(env_file).read_text(), "")
        finally:
            os.unlink(env_file)


class WorkflowTests(unittest.TestCase):
    def test_triggered_after_green_main_ci_without_human_inputs(self):
        self.assertIn('workflows: ["RetailGrowthAI Part 1 CI"]', WORKFLOW)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", WORKFLOW)
        self.assertIn("github.event.workflow_run.event == 'push'", WORKFLOW)
        self.assertIn("workflow_dispatch: {}", WORKFLOW)
        self.assertNotIn("inputs.", WORKFLOW)

    def test_keeps_protected_environment_and_least_privilege(self):
        self.assertIn("environment: dev", WORKFLOW)
        self.assertIn("permissions:\n  contents: read\n", WORKFLOW)
        self.assertIn("persist-credentials: false", WORKFLOW)
        self.assertNotIn("contents: write", WORKFLOW)
        code = "\n".join(l for l in WORKFLOW.lower().splitlines() if not l.lstrip().startswith("#"))
        self.assertNotRegex(code, r"gpu|y1|p0249|registry|containerapp")

    def test_credit_variable_still_works_and_auto_reference_is_verified(self):
        self.assertIn("python3 scripts/deploy/dev_auto_release.py verify-backup-ref", CREDIT_WORKFLOW)
        self.assertIn("env.AUTO_VERIFIED_BACKUP_REF || vars.RETAIL_CREDIT_VERIFIED_BACKUP_REF", CREDIT_WORKFLOW)


if __name__ == "__main__":
    unittest.main()
