"""Offline guards and worker telemetry tests; no network."""
from pathlib import Path
import json
import sys
import unittest
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
sys.path.insert(0, str(ROOT / "scripts/ops"))
import long_video_progress_dev_release as rel
import ad_reel_queue as queue


class ProgressReleaseTests(unittest.TestCase):
    def test_atomic_candidate_scope(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(rel.digest(sql), plan["bundle_sha256"])
        out = rel.release_sql(sql, [rel.LEDGER_ROW], plan["bundle_sha256"])
        self.assertLess(out.index("Reviewed history changed"), out.index("create table"))
        self.assertLess(out.index("Long video progress ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertIn("LVP_COMMITTED:", out)
        for bad in (sql.replace("to service_role;", "to authenticated;"), sql.replace("v.lease_token=p_lease", "true")):
            with mock.patch.object(Path, "read_text", return_value=bad), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_progress_reports_real_counts_and_disables_on_failure(self):
        claim = {"video_id":"video", "lease_token":"lease"}
        with mock.patch.object(queue, "config", return_value=("https://example.invalid","test")), mock.patch.object(queue, "http", side_effect=[b"true", OSError("offline")]) as http:
            report = queue.progress_reporter(claim,"script")
            report("writing",1,6)
            report("writing",2,6)
            report("reviewing",1,6)
            report("saving",6,6)
            self.assertEqual(http.call_count,2)
            payload = json.loads(http.call_args_list[0].args[3])
            self.assertEqual((payload["p_done"],payload["p_total"],payload["p_lease"]),(1,6,"lease"))
            self.assertLessEqual(http.call_args_list[0].kwargs["timeout"],5)

    def test_release_requires_worker_deployment_and_disposable_sql(self):
        c = (ROOT / ".github/workflows/retail-dev-long-video-progress-release.yml").read_text()
        self.assertIn("environment: dev",c)
        self.assertIn("group: rgai-dev-supabase-migration",c)
        self.assertIn("retail-dev-ad-reel-azure-release.yml/runs?branch=main&head_sha=$GITHUB_SHA",c)
        self.assertIn("tests/security/long_video_progress_negative.sql",c)
