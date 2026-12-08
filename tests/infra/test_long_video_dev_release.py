"""Offline guards for the Long video tab protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import long_video_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261206080000|self_tryon_release_bundle"]


class LongVideoReleaseTests(unittest.TestCase):
    def test_plan_is_editor_only_capped_and_service_role_worker(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261208080000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertIn("revoke all on " + rel.TABLE + " from public, anon, authenticated, service_role;", low)
        for fn in rel.WORKER:
            self.assertIn("grant execute on function " + fn + " to service_role;", low)
            self.assertIn("revoke all on function " + fn + " from public, anon, authenticated;", low)
        for fn in rel.BROWSER:
            self.assertIn("grant execute on function " + fn + " to authenticated;", low)
        self.assertIn("create unique index long_videos_one_writing_per_shop", low)
        approve = low.split("create function public.long_video_approve(", 1)[1].split("$fn$;", 1)[0]
        # The video is only queued (and credits reserved) through the normal ad reel request.
        self.assertIn("public.ad_reel_request(v.shop_id", approve)
        self.assertIn("v.status <> 'ready'", approve)
        draft = low.split("create function public.long_video_draft(", 1)[1].split("$fn$;", 1)[0]
        self.assertNotIn("credit_reserve", draft)
        self.assertIn("long_video_options_ok", draft)
        listing = low.split("create function public.long_videos(", 1)[1].split("$fn$;", 1)[0]
        self.assertNotIn("object_path", listing)
        self.assertNotIn("lease_token", listing)

    def test_candidate_guard_rejects_widened_grants_scope_and_extra_writes(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("long_video_claim() to service_role;", "long_video_claim() to authenticated;")
        bad2 = sql.replace("begin;\n", "begin;\nupdate public.shops set name='x';\n", 1)
        bad3 = sql.replace("has_role(p_shop, array['OWNER','EDITOR'])", "has_role(p_shop, array['OWNER','EDITOR','VIEWER'])")
        bad4 = sql.replace("begin;\n", "begin;\ncreate table retail_private.x(id int);\n", 1)
        bad5 = sql.replace("rewrites >= 3", "rewrites >= 30")
        bad6 = sql.replace("begin;\n", "begin;\ndrop table retail_private.ad_reels;\n", 1)
        for text in (bad, bad2, bad3, bad4, bad5, bad6):
            self.assertNotEqual(text, sql)
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_the_last_stage(self):
        import self_tryon_dev_release as last
        self.assertGreater(rel.VERSION, last.VERSION)
        self.assertEqual(rel.LEDGER_ROW, last.VERSION + "|" + last.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("alter table retail_private.ad_reels")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Long video prerequisite absent"), first)
        self.assertLess(out.index("Long video ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertTrue(out.rstrip().endswith("'SLV_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "SLV_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "SLV_CONFIRM": "yes"},
               {**base, "SLV_CONFIRM": rel.CONFIRM, "SLV_MAIN_SHA": "b" * 40}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-long-video-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/long_video_dev_release.py --apply", job)
        self.assertIn("tests/security/long_video_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
