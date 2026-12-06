"""Offline guards for the ad reel lengths protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import ad_reel_length_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261204220000|ad_reel_release_bundle",
        "20261206040000|ad_reel_motion_release_bundle"]


class AdReelLengthReleaseTests(unittest.TestCase):
    def test_plan_adds_lengths_photos_and_per_part_credits_only(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261206060000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertNotIn("create table", low)
        self.assertIn("grant execute on function public.ad_reel_parts(uuid,uuid) to service_role;", low)
        self.assertIn("revoke all on function public.ad_reel_parts(uuid,uuid) from public, anon, authenticated;", low)
        self.assertIn("grant execute on function public.ad_reel_request_length(uuid,uuid[],text,text,integer,boolean)"
                      " to authenticated;", low)
        # Every ad reel check and cap runs first; extra parts top up the same reservations.
        self.assertIn("public.ad_reel_request(p_shop, p_photos[1], p_line, p_voice)", low)
        self.assertIn("public.ad_reel_request_motion(p_shop, p_photos[1], p_line, p_voice)", low)
        self.assertIn("array['campaign_copy','voiceover','feature4_cpu_render']", low)
        self.assertIn("retail_private.ad_reel_extend(p_shop, v_reel, op, v_parts - 1)", low)
        self.assertIn("raise exception 'credits_exhausted' using errcode = 'rg002'", low)
        # Only the shop's own uploads; lengths over 1 minute refused for now.
        self.assertIn("a.object_path like p_shop::text || '/uploads/%'", low)
        self.assertIn("as $fn$ select 60 $fn$;", low)
        self.assertEqual(low.count("r.lease_token is distinct from p_lease"), 2)

    def test_candidate_guard_rejects_widened_grants_and_extra_writes(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("ad_reel_parts(uuid,uuid) to service_role;", "ad_reel_parts(uuid,uuid) to authenticated;")
        bad2 = sql.replace("begin;\n", "begin;\ninsert into retail_private.credit_wallets values (1);\n", 1)
        bad3 = sql.replace("begin;\n", "begin;\ncreate table retail_private.x(id int);\n", 1)
        bad4 = sql.replace("select 60 $fn$", "select 900 $fn$")
        bad5 = sql.replace("begin;\n", "begin;\ndrop function public.ad_reels(uuid,integer);\n", 1)
        for text in (bad, bad2, bad3, bad4, bad5):
            self.assertNotEqual(text, sql)
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_the_motion_stage(self):
        import ad_reel_motion_dev_release as adm
        self.assertGreater(rel.VERSION, adm.VERSION)
        self.assertEqual(rel.LEDGER_ROW, adm.VERSION + "|" + adm.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("alter table retail_private.ad_reels")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Ad reel lengths prerequisite absent"), first)
        self.assertLess(out.index("Ad reel lengths ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertTrue(out.rstrip().endswith("'ADL_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "ADR_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "ADR_CONFIRM": "yes"},
               {**base, "ADR_CONFIRM": rel.CONFIRM, "ADR_MAIN_SHA": "b" * 40}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-ad-reel-length-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/ad_reel_length_dev_release.py --apply", job)
        self.assertIn("tests/security/ad_reel_length_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
