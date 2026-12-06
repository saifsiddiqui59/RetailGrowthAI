"""Offline guards for the try-on on My model protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import self_tryon_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261206050000|self_model_release_bundle"]


class SelfTryOnReleaseTests(unittest.TestCase):
    def test_plan_is_owner_only_capped_and_service_role_worker(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261206080000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertIn("revoke all on " + rel.TABLE + " from public, anon, authenticated, service_role;", low)
        for fn in rel.WORKER:
            self.assertIn("grant execute on function " + fn + " to service_role;", low)
            self.assertIn("revoke all on function " + fn + " from public, anon, authenticated;", low)
        self.assertEqual(low.count("has_role(p_shop, array['owner'])"), 2)
        self.assertIn("monthly_usd constant numeric := 3.00;", low)
        self.assertIn("monthly_runs constant integer := 30;", low)
        self.assertIn(">= 5 then", low)
        self.assertIn("create unique index self_tryons_one_open_per_shop", low)
        claim = low.split("create function public.self_tryon_claim(", 1)[1].split("$fn$;", 1)[0]
        self.assertIn("m.status = 'active'", claim)
        self.assertIn("'try_on' = any(m.approved_uses)", claim)
        finish = low.split("create function public.self_tryon_finish(", 1)[1].split("$fn$;", 1)[0]
        self.assertIn("storage.objects", finish)
        self.assertIn("'/posters/'", finish)
        listing = low.split("create function public.self_tryons(", 1)[1].split("$fn$;", 1)[0]
        self.assertNotIn("object_path", listing)

    def test_candidate_guard_rejects_widened_grants_scope_and_extra_writes(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("self_tryon_claim(numeric) to service_role;", "self_tryon_claim(numeric) to authenticated;")
        bad2 = sql.replace("begin;\n", "begin;\nupdate public.shops set name='x';\n", 1)
        bad3 = sql.replace("has_role(p_shop, array['OWNER'])", "has_role(p_shop, array['OWNER','EDITOR'])")
        bad4 = sql.replace("begin;\n", "begin;\ncreate table retail_private.x(id int);\n", 1)
        bad5 = sql.replace("m.status = 'ACTIVE'", "true")
        for text in (bad, bad2, bad3, bad4, bad5):
            self.assertNotEqual(text, sql)
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_the_last_stage_and_needs_my_model(self):
        import ad_reel_long_dev_release as last
        import self_model_dev_release as selfm
        self.assertGreater(rel.VERSION, last.VERSION)
        self.assertEqual(rel.LEDGER_ROW, selfm.VERSION + "|" + selfm.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create table retail_private.self_tryons")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Try-on prerequisite absent"), first)
        self.assertLess(out.index("Try-on ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertTrue(out.rstrip().endswith("'STO_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "STO_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "STO_CONFIRM": "yes"},
               {**base, "STO_CONFIRM": rel.CONFIRM, "STO_MAIN_SHA": "b" * 40}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-self-tryon-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/self_tryon_dev_release.py --apply", job)
        self.assertIn("tests/security/self_tryon_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
