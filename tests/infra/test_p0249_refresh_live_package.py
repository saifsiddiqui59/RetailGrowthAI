"""Offline tests for the protected live Y1 package refresh (no Azure calls)."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops" / "p0249-y1-cutover"))
sys.path.insert(0, str(ROOT / "ops"))
import refresh_live_package as m

OLD = "https://" + m.guard.STORAGE + ".blob.core.windows.net/function-releases/old-package-0001.zip"
NEW = "https://" + m.guard.STORAGE + ".blob.core.windows.net/function-releases/new-package-0002.zip"
SHA = "a" * 40
ENV = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI",
       "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
       "GITHUB_ENVIRONMENT": "dev", "RGAI_P0249_REFRESH_CONFIRM": m.CONFIRM,
       "GITHUB_RUN_ID": "777", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": SHA,
       "REVIEWED_MAIN_SHA": SHA}


class Fake:
    def __init__(self):
        flags = {k: "false" for k in m.FLAGS}
        flags["AzureWebJobs.render_campaign_reel.Disabled"] = "true"
        self.state = {m.POINTER: OLD, "SCM_DO_BUILD_DURING_DEPLOYMENT": "true",
                      "ENABLE_ORYX_BUILD": "true", **flags}
        self.names = set(m.EXPECTED_FULL_Y1_INDEX)
        self.writes = []

    def settings(self, *a, **k):
        return dict(self.state)

    def index(self, *a, **k):
        return set(self.names)

    def write(self, values, runner=None):
        self.writes.append(dict(values))
        self.state.update(values)

    def mutate(self, args, runner=None):
        if args[0] == "delete":
            for name in args[2:]:
                self.state.pop(name, None)
        else:
            raise AssertionError("unexpected mutate")

    def patches(self):
        return [patch.object(m, "settings", self.settings), patch.object(m, "index", self.index),
                patch.object(m, "write", self.write), patch.object(m, "mutate", self.mutate),
                patch.object(m, "scoped"), patch.object(m.guard, "probe")]


def run(fake, fn, *args):
    ps = fake.patches()
    for p in ps:
        p.start()
    try:
        return fn(*args)
    finally:
        for p in reversed(ps):
            p.stop()


class RefreshTests(unittest.TestCase):
    def test_scope_requires_protected_dispatch_and_reviewed_sha(self):
        self.assertEqual(m.trusted(ENV), "777")
        for key, value in (("GITHUB_SHA", "b" * 40), ("RGAI_P0249_REFRESH_CONFIRM", "NO"),
                           ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_REF", "refs/heads/x")):
            with self.assertRaisesRegex(RuntimeError, "PROTECTED_SCOPE"):
                m.trusted({**ENV, key: value})

    def test_prepare_pins_backup_keeps_flags_and_removes_pointer(self):
        fake = Fake()
        before = {k: fake.state[k] for k in m.FLAGS}
        snapshot = run(fake, m.prepare, "777")
        self.assertEqual(snapshot, before)
        self.assertEqual(fake.writes, [{m.OWNER: "777", m.BACKUP: OLD}])
        self.assertNotIn(m.POINTER, fake.state)
        self.assertEqual({k: fake.state[k] for k in m.FLAGS}, before)

    def test_prepare_blocks_without_live_46_index_or_pinned_pointer(self):
        fake = Fake()
        fake.names = set(m.EXPECTED_FULL_Y1_INDEX) - {"p0249_health"}
        with self.assertRaisesRegex(RuntimeError, "LIVE_46_INDEX_REQUIRED"):
            run(fake, m.prepare, "777")
        fake = Fake()
        fake.state[m.POINTER] = "1"
        with self.assertRaisesRegex(RuntimeError, "POINTER_UNPINNED"):
            run(fake, m.prepare, "777")
        self.assertEqual(fake.writes, [])

    def test_verify_requires_new_package_and_identical_flags(self):
        fake = Fake()
        snapshot = run(fake, m.prepare, "777")
        fake.state[m.POINTER] = NEW
        run(fake, m.verify, "777", snapshot)
        fake.state["AzureWebJobs.render_campaign_reel.Disabled"] = "false"
        with self.assertRaisesRegex(RuntimeError, "FLAGS_NOT_VERIFIED"):
            run(fake, m.verify, "777", snapshot)
        fake = Fake()
        snapshot = run(fake, m.prepare, "777")
        fake.state[m.POINTER] = OLD  # unchanged package is not a refresh
        with self.assertRaisesRegex(RuntimeError, "FLAGS_NOT_VERIFIED"):
            run(fake, m.verify, "777", snapshot)

    def test_rollback_restores_pinned_pointer_and_removes_markers(self):
        fake = Fake()
        run(fake, m.prepare, "777")
        with patch.object(m.subprocess, "run") as az:
            az.return_value.returncode = 0
            run(fake, m.rollback, "777", lambda s: None)
        self.assertEqual(fake.state[m.POINTER], OLD)
        self.assertFalse(any(k in fake.state for k in m.MARKERS))

    def test_rollback_of_unowned_state_is_no_write(self):
        fake = Fake()
        run(fake, m.rollback, "777")
        self.assertEqual(fake.writes, [])

    def test_added_functions_mode_accepts_only_main_growth(self):
        new = sorted(m.EXPECTED_FULL_Y1_INDEX - {"p0249_health"})[0]
        with patch.dict(m.os.environ, {"RGAI_P0249_ADDED_FUNCTIONS": " " + new + " ,"}):
            self.assertEqual(m.added_functions(), {new})
            fake = Fake()
            fake.names = set(m.EXPECTED_FULL_Y1_INDEX) - {new}
            run(fake, m.prepare, "777")  # live lacks only the added name
            fake.names = set(m.EXPECTED_FULL_Y1_INDEX)
            fake.state[m.POINTER] = NEW
            run(fake, m.verify, "777", {k: fake.state[k] for k in m.FLAGS})
        for bad in ("not_a_function", "p0249_health", "render_campaign_reel"):
            with patch.dict(m.os.environ, {"RGAI_P0249_ADDED_FUNCTIONS": bad}):
                with self.assertRaisesRegex(RuntimeError, "ADDED_FUNCTIONS_NOT_ON_MAIN"):
                    m.added_functions()

    def test_worker_state_requires_enabled_short_workers_and_no_long_render(self):
        names = set(m.EXPECTED_FULL_Y1_INDEX)
        m.live_owner_state(names, {})
        with self.assertRaisesRegex(RuntimeError, "LEGACY_LONG"):
            m.live_owner_state(names | {m.LONG}, {})
        short = sorted(m.WORKERS - {m.LONG})[0]
        with self.assertRaisesRegex(RuntimeError, "EIGHT_SHORT"):
            m.live_owner_state(names, {"AzureWebJobs." + short + ".Disabled": "true"})
        with self.assertRaisesRegex(RuntimeError, "WORKER_INVENTORY_INCOMPLETE"):
            m.live_owner_state(names - {short}, {})

    def test_workflow_is_manual_protected_and_restores(self):
        text = (ROOT / ".github/workflows/p0249-y1-live-refresh-protected.yml").read_text()
        self.assertIn("workflow_dispatch:", text)
        self.assertNotIn("\n  push:", text)
        self.assertIn('default: "NO"', text)
        self.assertIn("environment: dev", text)
        self.assertIn("refresh_live_package.py rollback", text)
        self.assertIn("group: rgai-p0249-y1-five-get-release", text)
        self.assertNotIn("len(methods) == 38", text)
        self.assertIn("RGAI_P0249_ADDED_FUNCTIONS: ${{ inputs.added_functions }}", text)


if __name__ == "__main__":
    unittest.main()
