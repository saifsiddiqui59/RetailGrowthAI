"""Offline guards for the Feature 6 social protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature6_social_dev_release as f6  # noqa: E402

ROWS = ["20261122183402|existing_base", "20261201130000|feature7_final_output_registry_release_bundle"]


class F6SocialReleaseTests(unittest.TestCase):
    def test_bundle_is_the_twenty_pending_files_in_one_transaction(self):
        sql, plan = f6.build_bundle()
        self.assertEqual(plan["bundle_sha256"], f6.digest(sql))
        self.assertEqual(plan["source_files"], 20)
        self.assertEqual(sql.count("\nbegin;\n"), 1)
        self.assertTrue(sql.endswith("\ncommit;\n"))
        names = [p.name for p in f6.source_files()]
        self.assertEqual(names, sorted(names))
        positions = [sql.index("-- " + n + "\n") for n in names]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("create table public.social_accounts", sql)
        self.assertNotIn("grant all on table retail_private", sql.lower())

    def test_release_sql_guards_history_acl_and_ledger_in_one_transaction(self):
        sql, plan = f6.build_bundle()
        out = f6.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        self.assertLess(out.index("Reviewed history changed"), out.index("create table public.social_accounts"))
        self.assertLess(out.index("Feature 6 RLS/ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'F6_COMMITTED:" + plan["bundle_sha256"] + "';"))
        for table in f6.PUBLIC_TABLES + f6.PRIVATE_TABLES:
            self.assertIn("'" + table + "'", out)

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "F6_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "F6_CONFIRM": "yes"},
               {**base, "F6_CONFIRM": f6.CONFIRM, "F6_MAIN_SHA": "b" * 40},
               {**base, "F6_CONFIRM": f6.CONFIRM, "F6_BUNDLE_SHA": "0" * 64,
                "F6_HISTORY_SHA": "c" * 64, "F6_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                f6.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-f6-social-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(f6.CONFIRM, text)


if __name__ == "__main__":
    unittest.main()
