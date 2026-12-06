"""Offline guards for the "My model" (own consented try-on model) protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import self_model_dev_release as rel  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261206040000|ad_reel_motion_release_bundle"]


class SelfModelReleaseTests(unittest.TestCase):
    def test_plan_is_shop_private_owner_consented_and_service_role_read_only(self):
        sql, plan = rel.build_bundle()
        self.assertEqual(plan["bundle_sha256"], rel.digest(sql))
        self.assertEqual(plan["migration_version"], "20261206050000")
        low = sql.lower()
        self.assertNotIn(" to anon", low)
        self.assertNotIn("feature3_models", low)
        self.assertNotIn("alter table", low)
        for table in rel.TABLES:
            self.assertIn("revoke all on " + table + " from public, anon, authenticated, service_role;", low)
        for fn in rel.WORKER:
            self.assertIn("grant execute on function " + fn + " to service_role;", low)
            self.assertIn("revoke all on function " + fn + " from public, anon, authenticated;", low)
        # Save/revoke/default are OWNER only; listing never returns object paths.
        self.assertEqual(low.count("has_role(p_shop, array['owner'])"), 3)
        self.assertIn("create unique index self_models_one_default on retail_private.self_models(shop_id) where is_default;", low)
        listing = low.split("create function public.self_models(", 1)[1].split("$fn$;", 1)[0]
        self.assertNotIn("object_path", listing)
        # Only the owner's own uploads declared as owned; consent must be ticked; a face is required.
        self.assertIn("a.created_by = v_uid and a.license_name = 'owned'", low)
        self.assertIn("p_consent is distinct from true", low)
        self.assertIn("p.role = 'face'", low)
        # Revoked models are never handed to a worker.
        refs = low.split("create function public.self_model_refs(", 1)[1]
        self.assertIn("status = 'active'", refs)

    def test_candidate_guard_rejects_widened_grants_scope_and_extra_writes(self):
        sql, _ = rel.build_bundle()
        bad = sql.replace("self_model_refs(uuid,uuid,text) to service_role;",
                          "self_model_refs(uuid,uuid,text) to authenticated;")
        bad2 = sql.replace("begin;\n", "begin;\nupdate public.shops set name='x';\n", 1)
        bad3 = sql.replace("has_role(p_shop, array['OWNER'])", "has_role(p_shop, array['OWNER','EDITOR'])")
        bad4 = sql.replace("begin;\n", "begin;\ncreate table retail_private.x(id int);\n", 1)
        bad5 = sql.replace("and a.created_by = v_uid ", "")
        for text in (bad, bad2, bad3, bad4, bad5):
            self.assertNotEqual(text, sql)
            with mock.patch.object(Path, "read_text", return_value=text), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_version_follows_the_ad_reel_motion_stage(self):
        import ad_reel_motion_dev_release as adm
        self.assertGreater(rel.VERSION, adm.VERSION)
        self.assertEqual(rel.LEDGER_ROW, adm.VERSION + "|" + adm.NAME)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create table retail_private.self_models")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Own model prerequisite absent"), first)
        self.assertLess(out.index("Own model ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertTrue(out.rstrip().endswith("'SLF_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "SLF_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "SLF_CONFIRM": "yes"},
               {**base, "SLF_CONFIRM": rel.CONFIRM, "SLF_MAIN_SHA": "b" * 40}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                rel.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-self-model-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(rel.CONFIRM, text)
        self.assertIn("scripts/deploy/self_model_dev_release.py --apply", job)
        self.assertIn("tests/security/self_model_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
