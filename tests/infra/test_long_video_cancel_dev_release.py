"""Offline guards for the long video Cancel stage and the worker's early stop; no network."""
from pathlib import Path
import json
import subprocess
import sys
import unittest
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
sys.path.insert(0, str(ROOT / "scripts/ops"))
import long_video_cancel_dev_release as rel
import ad_reel_queue as queue


class CancelReleaseTests(unittest.TestCase):
    def test_atomic_candidate_scope(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(rel.digest(sql), plan["bundle_sha256"])
        out = rel.release_sql(sql, [rel.LEDGER_ROW], plan["bundle_sha256"])
        self.assertLess(out.index("Reviewed history changed"), out.index("create function public.long_video_cancel"))
        self.assertLess(out.index("Long video cancel ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertIn("LVC_COMMITTED:", out)
        for bad in (sql.replace("to authenticated;", "to anon;"),
                    sql.replace("to service_role;", "to authenticated;"),
                    sql.replace("v.discarded_at is not null", "false"),
                    sql.replace("perform retail_private.ad_reel_refund_open(r.shop_id, r.id);", ""),
                    sql.replace("greatest(rewrites - 1, 0)", "rewrites + 1"),
                    sql.replace("(select auth.role()) is distinct from 'service_role'", "false")):
            with mock.patch.object(Path, "read_text", return_value=bad), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_worker_stops_only_when_the_retailer_cancelled(self):
        claim = {"video_id": "video", "lease_token": "lease"}
        with mock.patch.object(queue, "config", return_value=("https://example.invalid", "test")), \
                mock.patch.object(queue, "http", return_value=b"false"):
            report = queue.progress_reporter(claim, "script", cancelled=lambda job, phase: True)
            with self.assertRaises(queue.JobCancelled) as stop:
                report("writing", 1, 6)
            self.assertEqual(stop.exception.code, queue.CANCELLED_EXIT)
            asked = []
            report = queue.progress_reporter(claim, "script", cancelled=lambda job, phase: asked.append((job, phase)) or False)
            report("writing", 1, 6)
            report("reviewing", 2, 6)  # disabled after the first refusal: no second check
            self.assertEqual(asked, [("video", "script")])
        self.assertTrue(queue.job_cancelled("r", "render", fetch=lambda args: b"true"))
        self.assertFalse(queue.job_cancelled("r", "render", fetch=lambda args: b"false"))
        self.assertFalse(queue.job_cancelled("r", "render", fetch=lambda args: (_ for _ in ()).throw(OSError())))

    def test_job_survives_refused_finish_and_names_cancelled_drafts(self):
        src = (ROOT / "scripts/ops/ad_reel_job.py").read_text()
        self.assertIn("finish refused (reel cancelled or lease lost)", src)
        self.assertIn('exc.returncode == 75', src)
        self.assertEqual(queue.CANCELLED_EXIT, 75)
        self.assertTrue(issubclass(queue.JobCancelled, SystemExit))
        self.assertFalse(issubclass(queue.JobCancelled, Exception))

    def test_release_requires_worker_deployment_and_disposable_sql(self):
        c = (ROOT / ".github/workflows/retail-dev-long-video-cancel-release.yml").read_text()
        self.assertIn("environment: dev", c)
        self.assertIn("group: rgai-dev-supabase-migration", c)
        self.assertIn("retail-dev-ad-reel-azure-release.yml/runs?branch=main&head_sha=$GITHUB_SHA", c)
        self.assertIn("tests/security/long_video_cancel_negative.sql", c)
        self.assertIn("YES-LONG-VIDEO-CANCEL-DEV-APPLY", c)


if __name__ == "__main__":
    unittest.main()
