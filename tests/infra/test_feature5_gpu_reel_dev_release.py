"""Offline guards for the Feature 5 GPU reel queue protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature5_gpu_reel_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261022085132|p1_private_media",
        "20261202170000|trial_quota_auto_refund_release_bundle"]


class Feature5GpuReelReleaseTests(unittest.TestCase):
    def test_plan_only_adds_the_capped_reel_queue(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261202180000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertNotIn("create or replace", low)
        # Browser may only queue and list; worker RPCs are service-role only.
        self.assertIn("grant execute on function public.feature5_gpu_reel_claim(numeric) to service_role;", low)
        self.assertIn("revoke all on function public.feature5_gpu_reel_claim(numeric) from public, anon, authenticated;", low)
        # Caps: one open per shop, 3 per day, monthly USD and run caps, 2.50 per execution.
        self.assertIn("feature5_gpu_reels_one_open_per_shop", low)
        self.assertIn(">= 3 then", low)
        self.assertIn("monthly_usd constant numeric := 6.00;", low)
        self.assertIn("p_worst_case_usd > 2.50", low)
        # Source must be the shop's own uploaded image; output path is fixed per shop and request.
        self.assertIn("a.source = 'upload'", low)
        self.assertIn("r.shop_id::text || '/renders/' || r.id::text || '.mp4'", low)
        self.assertIn("retail_private.has_role(p_shop, array['owner','editor'])", low)

    def test_candidate_guard_rejects_widened_grants(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("feature5_gpu_reel_claim(numeric) to service_role;",
                          "feature5_gpu_reel_claim(numeric) to service_role, authenticated;")
        self.assertNotEqual(bad, sql)
        bad2 = sql.replace("monthly_usd constant numeric := 6.00;", "monthly_usd constant numeric := 60.00;")
        for text in (bad, bad2):
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_existing_stages(self):
        import trial_quota_refund_dev_release as qref
        self.assertGreater(rel.VERSION, qref.VERSION)
        self.assertIn(rel.LEDGER_ROW, ROWS)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create table retail_private.feature5_gpu_reels")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("F5 GPU reel prerequisite absent"), first)
        self.assertLess(out.index("F5 GPU reel ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'F5R_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "F5R_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "F5R_CONFIRM": "yes"},
               {**base, "F5R_CONFIRM": rel.CONFIRM, "F5R_MAIN_SHA": "b" * 40},
               {**base, "F5R_CONFIRM": rel.CONFIRM, "F5R_BUNDLE_SHA": "0" * 64,
                "F5R_HISTORY_SHA": "c" * 64, "F5R_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-f5-gpu-reel-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/feature5_gpu_reel_dev_release.py --apply", job)
        self.assertIn("tests/security/feature5_gpu_reel_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
