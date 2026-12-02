"""Offline guards for the Trial quota auto-refund protected DEV release (no database)."""
from pathlib import Path
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import trial_quota_refund_dev_release as cap  # noqa: E402

ROWS = ["20261022085124|p1_foundation", "20261023134701|p1_subscription_quota",
        "20261122183402|feature4_cpu_six_candidate_atomic_dev_20261123",
        "20261202160000|feature7_attach_draft_fix_release_bundle"]


class TrialQuotaRefundReleaseTests(unittest.TestCase):
    def test_plan_only_adds_the_audited_refund_path(self):
        sql, plan = cap.build_bundle()
        self.assertEqual(plan["bundle_sha256"], cap.digest(sql))
        self.assertEqual(plan["migration_version"], "20261202170000")
        low = sql.lower()
        self.assertNotIn(" to authenticated;", low)
        self.assertNotIn(" to anon", low)
        self.assertNotIn("create or replace", low)
        # One decision per job: idempotent refund keyed by operation + job.
        self.assertIn("primary key (operation,job_id)", low)
        # User-caused failures keep their slot; automatic refunds are capped.
        self.assertIn("('access_revoked',", low)
        self.assertIn("cap constant integer := 3;", low)
        for trig in ("quota_refund_campaign", "quota_refund_render", "quota_refund_cpu_render"):
            self.assertIn("create trigger " + trig + " after update of status", low)
        self.assertIn("raise exception 'quota-refunded job cannot restart'", low)
        self.assertIn("if (select auth.role()) is distinct from 'service_role' then", low)

    def test_candidate_guard_rejects_widened_grants(self):
        sql, _ = cap.build_bundle()
        bad = sql.replace("to service_role;\n\n-- Backfill", "to service_role,authenticated;\n\n-- Backfill")
        self.assertNotEqual(bad, sql)
        with mock.patch.object(Path, "read_text", return_value=bad), self.assertRaises(ValueError):
            cap.build_bundle()

    def test_version_follows_existing_stages(self):
        import feature7_attach_draft_fix_dev_release as f7att
        self.assertGreater(cap.VERSION, f7att.VERSION)
        self.assertIn(cap.LEDGER_ROW, ROWS)

    def test_release_sql_guards_history_prereq_acl_and_ledger_in_one_transaction(self):
        sql, plan = cap.build_bundle()
        out = cap.release_sql(sql, ROWS, plan["bundle_sha256"])
        self.assertEqual(out.count("\nbegin;\n"), 1)
        self.assertEqual(out.count("\ncommit;\n"), 1)
        first = out.index("create table retail_private.quota_refund_user_error_codes")
        self.assertLess(out.index("Reviewed history changed"), first)
        self.assertLess(out.index("Quota refund prerequisite absent"), first)
        self.assertLess(out.index("Quota refund ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertLess(out.index("insert into supabase_migrations"), out.index("\ncommit;\n"))
        self.assertTrue(out.rstrip().endswith("'QREF_COMMITTED:" + plan["bundle_sha256"] + "';"))

    def test_hosted_modes_require_protected_exact_main(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": "a" * 40, "QREF_MAIN_SHA": "a" * 40}
        bad = [{**base, "GITHUB_REF": "refs/heads/feature"},
               {**base, "QREF_CONFIRM": "yes"},
               {**base, "QREF_CONFIRM": cap.CONFIRM, "QREF_MAIN_SHA": "b" * 40},
               {**base, "QREF_CONFIRM": cap.CONFIRM, "QREF_BUNDLE_SHA": "0" * 64,
                "QREF_HISTORY_SHA": "c" * 64, "QREF_BACKUP_REF": "feature3/1-1-x.dump"}]
        for env in bad:
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                cap.main(["--apply"])

    def test_workflow_apply_is_protected_main_dispatch_only(self):
        text = (ROOT / ".github/workflows/retail-dev-quota-refund-release.yml").read_text()
        job = text.split("  protected-db-release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("group: rgai-dev-supabase-migration", job)
        self.assertIn(cap.CONFIRM, text)
        self.assertIn("scripts/deploy/trial_quota_refund_dev_release.py --apply", job)
        self.assertIn("tests/security/trial_quota_refund_negative.sql", text)


if __name__ == "__main__":
    unittest.main()
