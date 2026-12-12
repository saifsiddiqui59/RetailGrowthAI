"""Offline guards and worker telemetry tests; no network."""
from pathlib import Path
import json
import sys
import unittest
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
sys.path.insert(0, str(ROOT / "scripts/ops"))
import long_video_manual_plan_dev_release as rel
import ad_reel_queue as queue


class ManualPlanReleaseTests(unittest.TestCase):
    def test_atomic_candidate_scope(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(rel.digest(sql), plan["bundle_sha256"])
        out = rel.release_sql(sql, [rel.LEDGER_ROW], plan["bundle_sha256"])
        self.assertLess(out.index("Reviewed history changed"), out.index("create function public.long_video_plan_save"))
        self.assertLess(out.index("Long video manual plan ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertIn("LVMP_COMMITTED:", out)
        for bad in (sql.replace("to authenticated;", "to anon;"), sql.replace("v.discarded_at is not null", "false"),
                    sql.replace("coalesce(v.script->>'stage', '') = 'plan'", "false"),
                    sql.replace("rewrites", "x") + "\n-- rewrites = rewrites + 1"):
            with mock.patch.object(Path, "read_text", return_value=bad), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_release_requires_worker_deployment_and_disposable_sql(self):
        c = (ROOT / ".github/workflows/retail-dev-long-video-manual-plan-release.yml").read_text()
        self.assertIn("environment: dev",c)
        self.assertIn("group: rgai-dev-supabase-migration",c)
        self.assertIn("retail-dev-ad-reel-azure-release.yml/runs?branch=main&head_sha=$GITHUB_SHA",c)
        self.assertIn("tests/security/long_video_manual_plan_negative.sql",c)
