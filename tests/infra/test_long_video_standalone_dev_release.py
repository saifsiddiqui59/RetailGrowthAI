"""Offline standalone release checks (no hosted connection)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import long_video_standalone_dev_release as rel


class StandaloneReleaseTests(unittest.TestCase):
    def test_exact_atomic_candidate_and_history_guards(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(rel.digest(sql), plan["bundle_sha256"])
        out = rel.release_sql(sql, [rel.LEDGER_ROW], plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        self.assertLess(out.index("Reviewed history changed"), out.index("alter table"))
        self.assertLess(out.index("Standalone story ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertIn("LVST_COMMITTED:" + plan["bundle_sha256"], out)

    def test_scope_and_role_fences(self):
        sql, _ = rel.build_bundle()
        for bad in (sql.replace("ad_reel_claim() to service_role;", "ad_reel_claim() to authenticated;"),
                    sql.replace("and not motion_allowed", "and motion_allowed"),
                    sql.replace("begin;\n", "begin;\ndrop table public.shops;\n", 1)):
            self.assertNotEqual(sql, bad)
            with mock.patch.object(Path, "read_text", return_value=bad), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_workflow_keeps_protected_environment_and_exact_worker_gate(self):
        workflow = (ROOT / ".github/workflows/retail-dev-long-video-standalone-release.yml").read_text()
        self.assertIn("environment: dev", workflow)
        self.assertIn("group: rgai-dev-supabase-migration", workflow)
        self.assertIn("retail-dev-ad-reel-azure-release.yml/runs?branch=main&head_sha=$GITHUB_SHA", workflow)
        self.assertIn("tests/security/long_video_standalone_negative.sql", workflow)
        self.assertIn("reviewed_history_sha256", workflow)
        self.assertIn("verified_backup_reference", workflow)
