"""Offline guards for the F7 final-output protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature7_final_output_dev_release as f7o  # noqa: E402

ROWS = ["20261122183402|existing_base", "20261130160000|credit_pilot_feature57_release_bundle"]


class F7FinalOutputReleaseTests(unittest.TestCase):
    def test_plan_is_exact_candidate_digest(self):
        sql, plan = f7o.build_bundle()
        self.assertEqual(plan["bundle_sha256"], f7o.digest(sql))
        self.assertEqual(plan["migration_version"], "20261201130000")
        self.assertIn("feature7_finish_with_output", sql)
        self.assertNotIn("grant execute on function retail_private", sql.lower())

    def test_release_sql_guards_history_acl_and_ledger_in_one_transaction(self):
        sql, plan = f7o.build_bundle()
        out = f7o.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        self.assertLess(out.index("Reviewed history changed"), out.index("create table retail_private.feature7_final_outputs"))
        self.assertLess(out.index("F7 final-output ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'F7O_COMMITTED:" + plan["bundle_sha256"] + "';"))
        for row in ROWS:
            self.assertIn("'" + row + "'", out)

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "F7O_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "F7O_CONFIRM": "yes"},
               {**base, "F7O_CONFIRM": f7o.CONFIRM, "F7O_MAIN_SHA": "b" * 40},
               {**base, "F7O_CONFIRM": f7o.CONFIRM, "F7O_BUNDLE_SHA": "0" * 64,
                "F7O_HISTORY_SHA": "c" * 64, "F7O_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                f7o.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-f7-final-output-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(f7o.CONFIRM, text)


if __name__ == "__main__":
    unittest.main()
