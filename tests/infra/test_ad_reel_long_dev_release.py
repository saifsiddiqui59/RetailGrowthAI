"""Offline guards for the long ad reels (Azure Blob) protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import ad_reel_long_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261206060000|ad_reel_length_release_bundle"]


class AdReelLongReleaseTests(unittest.TestCase):
    def test_plan_adds_blob_finish_member_link_and_sweep_only(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261206070000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertIn("grant execute on function public.ad_reel_finish_blob(uuid,uuid,numeric) to service_role;", low)
        self.assertIn("grant execute on function public.ad_reel_link(uuid,uuid) to authenticated;", low)
        # The blob path is fixed by the database; the link is for members of that shop only.
        self.assertIn("output_blob = r.shop_id::text || '/renders/' || r.id::text || '.mp4'", low)
        self.assertIn("r.id = p_reel and r.shop_id = p_shop and r.status = 'succeeded'", low)
        self.assertIn("if r.length_seconds <= 60 then", low)
        self.assertIn("as $fn$ select 900 $fn$;", low)
        # The claim is otherwise unchanged: same skip-locked pick and membership re-check.
        self.assertIn("for update skip locked", low)
        self.assertIn("m.role in ('owner','editor')", low)

    def test_candidate_guard_rejects_widened_grants_and_extra_writes(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("ad_reel_finish_blob(uuid,uuid,numeric) to service_role;",
                          "ad_reel_finish_blob(uuid,uuid,numeric) to authenticated;")
        bad2 = sql.replace("begin;\n", "begin;\ninsert into retail_private.credit_wallets values (1);\n", 1)
        bad3 = sql.replace("array['OWNER','EDITOR','VIEWER']", "array['OWNER','EDITOR','VIEWER','GUEST']")
        bad4 = sql.replace("begin;\n", "begin;\ndrop function public.ad_reels(uuid,integer);\n", 1)
        for text in (bad, bad2, bad3, bad4):
            self.assertNotEqual(text, sql)
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_the_length_stage(self):
        import ad_reel_length_dev_release as adl
        self.assertGreater(rel.VERSION, adl.VERSION)
        self.assertEqual(rel.LEDGER_ROW, adl.VERSION + "|" + adl.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("alter table retail_private.ad_reels")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Long ad reels prerequisite absent"), first)
        self.assertLess(out.index("Long ad reels ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertTrue(out.rstrip().endswith("'ADB_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "ADR_MAIN_SHA": "a" * 40}
        for env in ({**base, "GITHUB_REF": "refs/heads/feature"}, {**base, "ADR_CONFIRM": "yes"},
                    {**base, "ADR_CONFIRM": rel.CONFIRM, "ADR_MAIN_SHA": "b" * 40}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-ad-reel-long-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/ad_reel_long_dev_release.py --apply", job)
        self.assertIn("tests/security/ad_reel_long_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
