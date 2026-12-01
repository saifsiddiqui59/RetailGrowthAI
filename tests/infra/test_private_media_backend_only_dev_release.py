"""Offline guards for the private-media backend-only protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import private_media_backend_only_dev_release as pm  # noqa: E402

ROWS = ["20261122183402|existing_base", "20261201130000|feature7_final_output_registry_release_bundle"]


class PrivateMediaReleaseTests(unittest.TestCase):
    def test_plan_is_exact_policy_only_candidate(self):
        sql, plan = pm.build_bundle()
        self.assertEqual(plan["bundle_sha256"], pm.digest(sql))
        self.assertEqual(plan["migration_version"], "20261201150000")
        self.assertIn("drop policy if exists retailgrowth_media_read", sql)
        self.assertIn("create policy retailgrowth_media_orphan_read", sql)
        self.assertIn("create policy retailgrowth_media_read", plan["rollback_sql"])
        self.assertNotIn("feature3/gpu", sql)

    def test_release_sql_guards_history_state_and_ledger_in_one_transaction(self):
        sql, plan = pm.build_bundle()
        out = pm.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        self.assertLess(out.index("Reviewed history changed"), out.index("drop policy if exists retailgrowth_media_read"))
        self.assertLess(out.index("create policy retailgrowth_media_orphan_read"), out.index("policy state mismatch after apply"))
        self.assertLess(out.index("policy state mismatch after apply"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'PM_COMMITTED:" + plan["bundle_sha256"] + "';"))
        for row in ROWS:
            self.assertIn("'" + row + "'", out)

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "PM_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature", "PM_CONFIRM": pm.CONFIRM},
               {**base, "PM_CONFIRM": "yes"},
               {**base, "GITHUB_EVENT_NAME": "push", "PM_CONFIRM": pm.CONFIRM},
               {**base, "PM_CONFIRM": pm.CONFIRM, "PM_MAIN_SHA": "b" * 40},
               {**base, "PM_CONFIRM": pm.CONFIRM, "PM_BUNDLE_SHA": "0" * 64, "PM_HISTORY_SHA": "c" * 64}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                pm.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-private-media-backend-only-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(pm.CONFIRM, text)
        self.assertNotIn("pull_request_target", text)


if __name__ == "__main__":
    unittest.main()
