"""Bounded parallel worker inventory refresh; no cloud writes."""
from pathlib import Path
import unittest
import hashlib
import re
ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / ".github/workflows/p0249-y1-worker-inventory-owner-refresh-once.yml"
TARGET = ROOT / ".github/workflows/p0249-y1-worker-ownership-readonly.yml"

class InventoryRefreshContract(unittest.TestCase):
    def test_dispatch_is_readonly_target_exact_source_and_single_prior_run(self):
        v = BRIDGE.read_text()
        for x in ("startsWith(github.event.head_commit.message, 'audit(dev): #249 CPU infrastructure discovery and release preflight')",
                  "github.ref == 'refs/heads/main'", ".total_count == 2",
                  ".id == 46237445568", ".id == 46244543579",
                  "3b117a2649e04d201c8b85c0db7ba1407bb4bb5d",
                  "1012235d415ca11a256c8c519f6567d8f45954d0",
                  "f01c557f34d7113eff511cd963170145fb12b966", '.conclusion == "success"',
                  "ef8a9795b1ac8c7c11342fe1fd6860325e5956b8",
                  "P0249_WORKER_INVENTORY_EXACT_MAIN_CI=PASS_4_OF_4",
                  "P0249_PRIOR_WORKER_INVENTORY=VERIFIED",
                  "target=p0249-y1-worker-ownership-readonly.yml",
                  "Main advanced; refuse dispatch"):
            self.assertIn(x, v)
        self.assertEqual(v.count("gh api -X POST"), 1)
        self.assertLess(v.index("P0249_PRIOR_WORKER_INVENTORY=VERIFIED"), v.index("gh api -X POST"))
        for bad in ("azure/login", "id-token: write", "secrets.", "schedule:", "pull_request:", "functionapp stop"):
            self.assertNotIn(bad, v)
    def test_protected_target_unmodified(self):
        v = TARGET.read_text()
        self.assertIn("environment: dev", v)
        self.assertIn("workflow_dispatch:", v)
        self.assertIn("Inspect exact DEV sites and nine worker registrations (read only)", v)
        self.assertNotIn("\n  push:", v)

        self.assertIn("github.event_name == 'workflow_dispatch'", v)
        self.assertIn("REVIEWED_MAIN_SHA: ${{ inputs.reviewed_main_sha }}", v)
        self.assertIn("release_long_cpu.py --inventory-only", v)
        self.assertNotIn("actions: write", v)
        self.assertNotIn("pull_request:", v)
        self.assertNotIn("schedule:", v)

    def test_every_bridge_pin_matches_current_source_bytes(self):
        pins = re.findall(r"(?m)^\s+pin (\S+) ([0-9a-f]{40})$", BRIDGE.read_text())
        self.assertEqual(len(pins), 7)
        for path, expected in pins:
            with self.subTest(path=path):
                data = (ROOT / path).read_bytes()
                self.assertEqual(hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest(), expected)
