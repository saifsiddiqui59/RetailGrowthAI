"""Offline guards and worker telemetry tests; no network."""
from pathlib import Path
import json
import sys
import unittest
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
sys.path.insert(0, str(ROOT / "scripts/ops"))
import long_video_draft_controls_dev_release as rel
import ad_reel_queue as queue


class DraftControlsReleaseTests(unittest.TestCase):
    def test_atomic_candidate_scope(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(rel.digest(sql), plan["bundle_sha256"])
        out = rel.release_sql(sql, [rel.LEDGER_ROW], plan["bundle_sha256"])
        self.assertLess(out.index("Reviewed history changed"), out.index("create table"))
        self.assertLess(out.index("Long video draft controls ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertIn("LVDC_COMMITTED:", out)
        for bad in (sql.replace("to authenticated;", "to anon;"), sql.replace("v.discarded_at is not null", "false").replace("v.shop_id = p_shop and v.discarded_at is null","true")):
            with mock.patch.object(Path, "read_text", return_value=bad), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_release_requires_worker_deployment_and_disposable_sql(self):
        c = (ROOT / ".github/workflows/retail-dev-long-video-draft-controls-release.yml").read_text()
        self.assertIn("environment: dev",c)
        self.assertIn("group: rgai-dev-supabase-migration",c)
        self.assertIn("retail-dev-ad-reel-azure-release.yml/runs?branch=main&head_sha=$GITHUB_SHA",c)
        self.assertIn("tests/security/long_video_draft_controls_negative.sql",c)
