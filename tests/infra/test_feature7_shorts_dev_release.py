"""Offline guards for the F7 shorts protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature7_shorts_dev_release as cap  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261026194000|feature2_ai_cost_ledger",
        "20261130150000|feature7_private_video_review_release_bundle",
        "20261202050000|feature2_ai_global_cap_release_bundle",
        "20261202100000|feature7_auto_edit_requests_release_bundle"]


class F7ShortsReleaseTests(unittest.TestCase):
    def test_plan_is_additive_with_only_list_and_decide_for_browsers(self):
        sql, plan = cap.build_bundle()
        self.assertEqual(plan["bundle_sha256"], cap.digest(sql))
        self.assertEqual(plan["migration_version"], "20261228100000")
        low = sql.lower()
        self.assertEqual(low.count(" to authenticated;"), 2)
        self.assertNotIn(" to anon", low)
        self.assertIn("to service_role;", low)
        self.assertIn("state = 'running' and attempt_token = p_token", low)
        self.assertIn("'/renders/'", low)

    def test_version_follows_existing_stages(self):
        import feature7_auto_edit_dev_release as f7auto
        import long_video_cancel_dev_release as lvc
        self.assertGreater(cap.VERSION, f7auto.VERSION)
        self.assertGreater(cap.VERSION, lvc.VERSION)
        self.assertEqual(cap.LEDGER_ROW, f7auto.VERSION + "|" + f7auto.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = cap.build_bundle()
        out = cap.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create table retail_private.feature7_shorts")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("F7 auto-edit prerequisite absent"), first)
        self.assertLess(out.index("F7 shorts ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'F7SHORTS_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "F7SHORTS_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "F7SHORTS_CONFIRM": "yes"},
               {**base, "F7SHORTS_CONFIRM": cap.CONFIRM, "F7SHORTS_MAIN_SHA": "b" * 40},
               {**base, "F7SHORTS_CONFIRM": cap.CONFIRM, "F7SHORTS_BUNDLE_SHA": "0" * 64,
                "F7SHORTS_HISTORY_SHA": "c" * 64, "F7SHORTS_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                cap.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-f7-shorts-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(cap.CONFIRM, text)
        self.assertIn("scripts/deploy/feature7_shorts_dev_release.py --apply", job)


if __name__ == "__main__":
    unittest.main()
