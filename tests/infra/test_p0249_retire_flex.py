"""Offline tests for the #249 Task 7 Flex retirement (no Azure calls)."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops" / "p0249-y1-cutover"))
sys.path.insert(0, str(ROOT / "ops"))
import retire_flex as m

SHA = "a" * 40
ENV = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI",
       "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
       "GITHUB_ENVIRONMENT": "dev", "RGAI_P0249_RETIRE_CONFIRM": m.CONFIRM,
       "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": SHA, "REVIEWED_MAIN_SHA": SHA}
PLAN_ID = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/serverfarms/" + m.FLEX_PLAN


class Azure:
    def __init__(self, flex_state="Running", extra_site_on_plan=False):
        self.state = flex_state
        self.sites = {m.FLEX: PLAN_ID, m.guard.SITE: "/y1plan"}
        if extra_site_on_plan:
            self.sites["other-app"] = PLAN_ID
        self.plans = {m.FLEX_PLAN: "FC1", m.guard.PLAN: "Y1"}
        self.calls = []

    def resource(self, name, rtype):
        if rtype == m.SITE_TYPE:
            if name not in self.sites:
                raise RuntimeError("Azure DEV read/preview command failed")
            st = self.state if name == m.FLEX else "Running"
            return {"name": name, "properties": {"state": st, "serverFarmId": self.sites[name]}}
        if name not in self.plans:
            raise RuntimeError("Azure DEV read/preview command failed")
        return {"name": name, "id": PLAN_ID if name == m.FLEX_PLAN else "/y1plan",
                "sku": {"name": self.plans[name]}}

    def command(self, *args):
        rtype = args[args.index("--resource-type") + 1]
        source = self.sites if rtype == m.SITE_TYPE else self.plans
        return [{"name": n} for n in source]

    def assert_absent(self, name, rtype):
        source = self.sites if rtype == m.SITE_TYPE else self.plans
        if name in source:
            raise RuntimeError("Refusing to overwrite existing canary resource")

    def az(self, *args, **kw):
        self.calls.append(args)
        if args[:2] == ("functionapp", "stop"):
            self.state = "Stopped"
        elif args[:2] == ("functionapp", "start"):
            self.state = "Running"
        elif args[:2] == ("functionapp", "delete"):
            self.sites.pop(m.FLEX)
        elif args[:3] == ("functionapp", "plan", "delete"):
            self.plans.pop(m.FLEX_PLAN)

    def patches(self, probe=None):
        return [patch.object(m.guard, "resource", self.resource),
                patch.object(m.guard, "command", self.command),
                patch.object(m.guard, "assert_absent", self.assert_absent),
                patch.object(m.guard, "group_scoped"), patch.object(m.guard, "verify"),
                patch.object(m.guard, "probe", probe or (lambda: None)),
                patch.object(m, "az", self.az)]


def run(fake, fn, *args, probe=None):
    ps = fake.patches(probe)
    for p in ps:
        p.start()
    try:
        return fn(*args)
    finally:
        for p in reversed(ps):
            p.stop()


class RetireTests(unittest.TestCase):
    def test_scope_requires_protected_confirm_and_reviewed_sha(self):
        m.trusted(ENV)
        for key, value in (("RGAI_P0249_RETIRE_CONFIRM", "NO"), ("GITHUB_SHA", "b" * 40),
                           ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_ENVIRONMENT", "prod")):
            with self.assertRaisesRegex(RuntimeError, "PROTECTED_SCOPE"):
                m.trusted({**ENV, key: value})

    def test_stop_then_delete_removes_only_flex_site_and_plan(self):
        fake = Azure()
        run(fake, m.stop, lambda s: None)
        self.assertEqual(fake.state, "Stopped")
        run(fake, m.delete)
        self.assertNotIn(m.FLEX, fake.sites)
        self.assertNotIn(m.FLEX_PLAN, fake.plans)
        self.assertIn(m.guard.SITE, fake.sites)
        self.assertIn(m.guard.PLAN, fake.plans)
        deletes = [c for c in fake.calls if "delete" in c]
        self.assertEqual(deletes, [("functionapp", "delete", "-g", m.RG, "-n", m.FLEX, "--keep-empty-plan"),
                                   ("functionapp", "plan", "delete", "-g", m.RG, "-n", m.FLEX_PLAN, "--yes")])

    def test_unhealthy_y1_after_stop_restarts_flex(self):
        fake = Azure()
        def bad_probe():
            raise RuntimeError("Y1 ingress cannot meet 20/20 canary acceptance")
        with self.assertRaisesRegex(RuntimeError, "Y1_UNHEALTHY_AFTER_FLEX_STOP"):
            run(fake, m.stop, lambda s: None, probe=bad_probe)
        self.assertEqual(fake.state, "Running")
        self.assertFalse(any("delete" in c for c in fake.calls))

    def test_delete_refuses_running_flex_or_shared_plan(self):
        with self.assertRaisesRegex(RuntimeError, "FLEX_NOT_STOPPED"):
            run(Azure(), m.delete)
        fake = Azure(flex_state="Stopped", extra_site_on_plan=True)
        with self.assertRaisesRegex(RuntimeError, "FLEX_PLAN_NOT_EXCLUSIVE"):
            run(fake, m.delete)
        self.assertEqual(fake.calls, [])

    def test_gate_requires_all_flex_workers_disabled(self):
        fake = Azure()
        flags = {w: "INDEXED_DISABLED_SETTING" for w in m.inventory.__globals__["WORKERS"]}
        with patch.object(m, "inventory", return_value={"flex_worker_flags": flags}), \
             patch.object(m, "validate_ownership"):
            run(fake, m.gate)
            flags["plan_campaign"] = "INDEXED_POTENTIAL_CONSUMER"
            with self.assertRaisesRegex(RuntimeError, "FLEX_WORKERS_NOT_ALL_DISABLED"):
                run(fake, m.gate)

    def test_workflow_is_manual_protected_and_task6_gated(self):
        text = (ROOT / ".github/workflows/p0249-retire-flex-protected.yml").read_text()
        self.assertIn("workflow_dispatch:", text)
        self.assertNotIn("\n  push:", text)
        self.assertIn("environment: dev", text)
        self.assertIn('default: "NO"', text)
        self.assertIn("p0249-task6-reliability-protected.yml", text)
        self.assertLess(text.index("retire_flex.py gate"), text.index("retire_flex.py stop"))
        self.assertLess(text.index("retire_flex.py stop"), text.index("retire_flex.py delete"))


if __name__ == "__main__":
    unittest.main()
