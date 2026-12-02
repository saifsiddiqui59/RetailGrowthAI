"""Offline guards for the Feature 2 real AI DEV enable workflow and budget script."""
from pathlib import Path
import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
sys.path.insert(0, str(ROOT / "ops/p0249-y1-cutover"))
import f2_real_ai_dev_budget as budget  # noqa: E402
import f2_real_ai_profile as profile  # noqa: E402

WORKFLOW = (ROOT / ".github/workflows/f2-real-ai-dev-enable-protected.yml").read_text()
SHOP = "88ae93a2-96b8-5165-afda-cd05cfe52add"


class BudgetScriptTests(unittest.TestCase):
    def test_shop_and_cap_validation(self):
        self.assertEqual(budget.parse_shops(SHOP.upper() + ", d32fb8af-e50a-5c7f-a1d4-36c1b14b5d4c"),
                         [SHOP, "d32fb8af-e50a-5c7f-a1d4-36c1b14b5d4c"])
        for raw in ("", "x", SHOP + "," + SHOP, "'; drop table x;--"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                budget.parse_shops(raw)
        self.assertEqual(budget.parse_cap("1"), Decimal("1.000000"))
        for raw in ("0", "0.01", "5.01", "nan", "abc"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                budget.parse_cap(raw)

    def test_enable_sql_requires_released_cap_and_stays_inside_headroom(self):
        sql = budget.enable_sql([SHOP], Decimal("1.000000"))
        self.assertEqual(sql.count("begin;"), 1)
        self.assertTrue(sql.rstrip().endswith("commit;"))
        self.assertLess(sql.index("F2_GLOBAL_CAP_NOT_RELEASED"), sql.index("insert into public.shop_ai_budget_controls"))
        self.assertIn("least(1.000000, headroom)", sql)
        self.assertIn("interval '30 days'", sql)
        self.assertIn("for update", sql)
        self.assertNotIn("update retail_private.feature2_ai_global_cap", sql)

    def test_hosted_modes_require_protected_main_dispatch_and_exact_confirm(self):
        base = {"GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI", "GITHUB_REF": "refs/heads/main",
                "GITHUB_EVENT_NAME": "workflow_dispatch"}
        for env, args in (({**base, "F2AI_CONFIRM": "yes"}, ["enable", "--shops", SHOP]),
                          ({**base, "GITHUB_REF": "refs/heads/x", "F2AI_CONFIRM": budget.CONFIRM},
                           ["enable", "--shops", SHOP]),
                          ({**base, "F2AI_CONFIRM": budget.CONFIRM}, ["disable"])):
            with self.subTest(args=args), mock.patch.dict(os.environ, env, clear=True), \
                    self.assertRaises(ValueError):
                budget.main(args)


class ProfileTests(unittest.TestCase):
    def test_profile_is_exact(self):
        ok = {profile.REAL_AI_FLAG: "true", profile.METERED_FLAG: "true",
              profile.FOUNDRY[0]: profile.PROVIDER_ORIGIN, profile.FOUNDRY[1]: profile.PROVIDER_DEPLOYMENT,
              profile.FOUNDRY[2]: "synthetic-key-value", profile.REAL_AI_ENABLE_OWNER: "4677000001",
              **profile.APPROVED_REAL_AI_RATES}
        self.assertTrue(profile.approved_real_ai_profile(ok))
        self.assertFalse(profile.approved_real_ai_profile({**ok, profile.FOUNDRY[2]: "short"}))
        self.assertFalse(profile.approved_real_ai_profile({**ok, "RETAIL_FEATURE2_MAX_CALL_USD": "1"}))
        self.assertTrue(profile.zero_paid_profile({}))


class WorkflowTests(unittest.TestCase):
    def test_release_is_protected_main_dispatch_with_rollback(self):
        job = WORKFLOW.split("  release:\n", 1)[1]
        self.assertIn("environment: dev", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("YES-F2-REAL-AI-DEV-ENABLE", job)
        self.assertIn("Switch real AI back off", job)
        self.assertIn("::add-mask::$key", job)
        # Budget grant (which needs the SQL cap) runs before any Y1 switch.
        self.assertLess(job.index("f2_real_ai_dev_budget.py enable"), job.index("RETAIL_FEATURE2_REAL_AI_ENABLED=true"))
        self.assertIn("RETAIL_FEATURE2_MAX_CALL_USD=0.05", job)
        self.assertNotIn("static-web-apps-deploy", WORKFLOW)
        self.assertNotIn("echo \"$key\"", WORKFLOW)


if __name__ == "__main__":
    unittest.main()


class CreditPlannerFlag(unittest.TestCase):
    def test_enable_switches_planner_to_typed_credit_reservation(self):
        import pathlib
        text = (pathlib.Path(__file__).resolve().parents[2] /
                ".github/workflows/f2-real-ai-dev-enable-protected.yml").read_text()
        self.assertIn("RETAIL_CREDIT_LEDGER_ENABLED=true", text)
        self.assertIn("CREDIT_PLANNER_FLAG_OFF", text)
