"""Bounded parallel worker inventory refresh; no cloud writes."""
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / ".github/workflows/p0249-y1-worker-inventory-owner-refresh-once.yml"
TARGET = ROOT / ".github/workflows/p0249-y1-worker-ownership-readonly.yml"

class InventoryRefreshContract(unittest.TestCase):
    def test_dispatch_is_readonly_target_exact_source_and_single_prior_run(self):
        v = BRIDGE.read_text()
        for x in ("github.event.head_commit.message == 'ops(#249): owner-delegated Y1 denial media retry'",
                  "github.ref == 'refs/heads/main'", ".total_count == 1",
                  ".id == 46237445568", '.conclusion == "success"',
                  "2071f20040971adedbf9686a8be3405a021b75a8",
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
