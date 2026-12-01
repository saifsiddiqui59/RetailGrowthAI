"""Offline guards for the F5 motion-status protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature5_status_dev_release as f5s  # noqa: E402

ROWS = ["20261122183402|existing_base", "20261130160000|credit_pilot_feature57_release_bundle",
        "20261201130000|feature7_final_output_registry_release_bundle"]


class F5StatusReleaseTests(unittest.TestCase):
    def test_plan_is_exact_read_only_candidate_digest(self):
        sql, plan = f5s.build_bundle()
        self.assertEqual(plan["bundle_sha256"], f5s.digest(sql))
        self.assertEqual(plan["migration_version"], "20261201160000")
        self.assertIn("public.feature5_motion_jobs", sql)
        self.assertNotIn("grant execute on function retail_private", sql.lower())
        self.assertNotIn("to anon", sql.lower())

    def test_version_follows_existing_stages(self):
        import feature7_final_output_dev_release as f7o
        self.assertGreater(f5s.VERSION, f7o.VERSION)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = f5s.build_bundle()
        out = f5s.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        self.assertLess(out.index("Reviewed history changed"), out.index("create function public.feature5_motion_jobs"))
        self.assertLess(out.index("F5 credit prerequisite absent"), out.index("create function public.feature5_motion_jobs"))
        self.assertLess(out.index("F5 motion status ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'F5S_COMMITTED:" + plan["bundle_sha256"] + "';"))
        for row in ROWS:
            self.assertIn("'" + row + "'", out)

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "F5S_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "F5S_CONFIRM": "yes"},
               {**base, "F5S_CONFIRM": f5s.CONFIRM, "F5S_MAIN_SHA": "b" * 40},
               {**base, "F5S_CONFIRM": f5s.CONFIRM, "F5S_BUNDLE_SHA": "0" * 64,
                "F5S_HISTORY_SHA": "c" * 64, "F5S_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                f5s.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-f5-status-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(f5s.CONFIRM, text)
        self.assertIn("scripts/deploy/feature5_status_dev_release.py --apply", job)


if __name__ == "__main__":
    unittest.main()
