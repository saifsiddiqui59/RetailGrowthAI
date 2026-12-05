"""Offline guards for the ad reel queue protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import ad_reel_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261022085132|p1_private_media",
        "20261202180000|feature5_gpu_reel_release_bundle"]


class AdReelReleaseTests(unittest.TestCase):
    def test_plan_only_adds_the_capped_credit_reserving_queue(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261204220000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertNotIn("create or replace", low)
        for fn in rel.WORKER:
            self.assertIn("grant execute on function " + fn + " to service_role;", low)
            self.assertIn("revoke all on function " + fn + " from public, anon, authenticated;", low)
        # Caps: one open per shop, 5 per shop per day, 60 per day in total.
        self.assertIn("ad_reels_one_open_per_shop", low)
        self.assertIn(">= 5 then", low)
        self.assertIn(">= 60 then", low)
        # Credits reserved up front for every step, refunded on failure.
        self.assertIn("retail_private.credit_reserve(p_shop, (select auth.uid()), st.operation, v_id, 1)", low)
        self.assertIn("perform retail_private.ad_reel_refund_open(r.shop_id, r.id);", low)
        # Source must be the shop's own uploaded photo; output path fixed per shop and request.
        self.assertIn("a.source = 'upload'", low)
        self.assertIn("r.shop_id::text || '/renders/' || r.id::text || '.mp4'", low)
        self.assertIn("retail_private.has_role(p_shop, array['owner','editor'])", low)

    def test_candidate_guard_rejects_widened_grants(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("ad_reel_claim() to service_role;", "ad_reel_claim() to service_role, authenticated;")
        bad2 = sql.replace(">= 60 then", ">= 6000 then")
        bad3 = sql.replace("begin;\n", "begin;\nupdate retail_private.credit_wallets set balance=1;\n", 1)
        for text in (bad, bad2, bad3):
            self.assertNotEqual(text, sql)
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_existing_stages(self):
        import feature5_gpu_reel_dev_release as f5
        self.assertGreater(rel.VERSION, f5.VERSION)
        self.assertEqual(rel.LEDGER_ROW, f5.VERSION + "|" + f5.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create table retail_private.ad_reels")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Ad reel prerequisite absent"), first)
        self.assertLess(out.index("Ad reel ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'ADR_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "ADR_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "ADR_CONFIRM": "yes"},
               {**base, "ADR_CONFIRM": rel.CONFIRM, "ADR_MAIN_SHA": "b" * 40},
               {**base, "ADR_CONFIRM": rel.CONFIRM, "ADR_BUNDLE_SHA": "0" * 64,
                "ADR_HISTORY_SHA": "c" * 64, "ADR_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-ad-reel-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/ad_reel_dev_release.py --apply", job)
        self.assertIn("tests/security/ad_reel_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
