"""Offline guards for the F2 global AI cap protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature2_ai_cap_dev_release as cap  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261026194000|feature2_ai_cost_ledger",
        "20261201170000|feature6_social_release_bundle"]


class F2AiCapReleaseTests(unittest.TestCase):
    def test_plan_is_exact_usd5_guard_candidate(self):
        sql, plan = cap.build_bundle()
        self.assertEqual(plan["bundle_sha256"], cap.digest(sql))
        self.assertEqual(plan["migration_version"], "20261202050000")
        self.assertIn("before insert on public.shop_ai_spend_reservations", sql)
        self.assertIn("cap_usd <= 5", sql)
        self.assertNotIn("grant ", sql.lower())

    def test_version_follows_existing_stages(self):
        import feature6_social_dev_release as f6
        self.assertGreater(cap.VERSION, f6.VERSION)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = cap.build_bundle()
        out = cap.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create table retail_private.feature2_ai_global_cap")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("F2 AI ledger prerequisite absent"), first)
        self.assertLess(out.index("F2 AI cap ACL or trigger mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'F2CAP_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "F2CAP_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "F2CAP_CONFIRM": "yes"},
               {**base, "F2CAP_CONFIRM": cap.CONFIRM, "F2CAP_MAIN_SHA": "b" * 40},
               {**base, "F2CAP_CONFIRM": cap.CONFIRM, "F2CAP_BUNDLE_SHA": "0" * 64,
                "F2CAP_HISTORY_SHA": "c" * 64, "F2CAP_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                cap.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-f2-ai-cap-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(cap.CONFIRM, text)
        self.assertIn("scripts/deploy/feature2_ai_cap_dev_release.py --apply", job)


if __name__ == "__main__":
    unittest.main()
