"""Offline guards for the Long video "Cartoon story" protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import long_video_story_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261208080000|long_video_release_bundle"]


class LongVideoStoryReleaseTests(unittest.TestCase):
    def test_plan_replaces_only_two_functions_and_keeps_worker_service_role(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261208150000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertNotIn(" to authenticated", low)
        self.assertNotIn("create table", low)
        self.assertEqual(low.count("create or replace function "), 2)
        self.assertIn("grant execute on function public.long_video_save(uuid,uuid,jsonb,text) to service_role;", low)
        save = low.split("create or replace function public.long_video_save(", 1)[1].split("$fn$;", 1)[0]
        self.assertIn("between 1 and 16", save)
        self.assertIn("v.length_seconds / 30", save)
        self.assertIn("'story'", save)
        opts = low.split("create or replace function retail_private.long_video_options_ok(", 1)[1].split("$fn$;", 1)[0]
        self.assertIn("'cartoon_story'", opts)
        self.assertIn("'hindi'", opts)
        self.assertNotIn("allow_gpu", opts)

    def test_candidate_guard_rejects_widened_grants_scope_and_extra_writes(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("long_video_save(uuid,uuid,jsonb,text) to service_role;",
                          "long_video_save(uuid,uuid,jsonb,text) to authenticated;")
        bad2 = sql.replace("begin;\n", "begin;\nupdate public.shops set name='x';\n", 1)
        bad3 = sql.replace("between 1 and 16", "between 1 and 99")
        bad4 = sql.replace("begin;\n", "begin;\ncreate table retail_private.x(id int);\n", 1)
        bad5 = sql.replace("'aunty','host')", "'aunty','host','gpu_actor')")
        bad6 = sql.replace("begin;\n", "begin;\ndrop table retail_private.ad_reels;\n", 1)
        for text in (bad, bad2, bad3, bad4, bad5, bad6):
            self.assertNotEqual(text, sql)
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_the_long_video_stage(self):
        import long_video_dev_release as last
        self.assertGreater(rel.VERSION, last.VERSION)
        self.assertEqual(rel.LEDGER_ROW, last.VERSION + "|" + last.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create or replace function retail_private.long_video_options_ok")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Long video story prerequisite absent"), first)
        self.assertLess(out.index("Long video story ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertTrue(out.rstrip().endswith("'SLS_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "SLS_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "SLS_CONFIRM": "yes"},
               {**base, "SLS_CONFIRM": rel.CONFIRM, "SLS_MAIN_SHA": "b" * 40}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-long-video-story-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/long_video_story_dev_release.py --apply", job)
        self.assertIn("tests/security/long_video_story_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
