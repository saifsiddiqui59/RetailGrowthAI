"""One bounded retry of actual failed DEV denial/media run, no cloud calls."""
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / ".github/workflows/p0249-y1-denial-media-owner-retry-once.yml"
TARGET = ROOT / ".github/workflows/p0249-y1-denial-media-protected.yml"

class RetryTests(unittest.TestCase):
    def test_exact_prior_failed_run_and_new_main_required(self):
        value = BRIDGE.read_text()
        for item in ("github.event.head_commit.message == 'ops(#249): owner-delegated Y1 denial media retry'",
                     "github.ref == 'refs/heads/main'", ".total_count == 1",
                     ".id == 46242612980", ".run_attempt == 1",
                     "7a2277e2dc35d2c36d56fb00dd0b6ee35b99e672",
                     '.conclusion == "failure"', "P0249_EXACT_PRIOR_LIVE_FAILURE=VERIFIED",
                     "P0249_DENIAL_MEDIA_EXACT_MAIN_CI=PASS_4_OF_4",
                     "Main advanced; refuse dispatch", "d0b16c5986c6bcf2e70be3e343f2ab4029111ed1",
                     "1a24aadb7e1868158a7615c2128c1ec145a272d8"):
            self.assertIn(item, value)
        self.assertEqual(value.count("gh api -X POST"), 1)
        self.assertLess(value.index("P0249_EXACT_PRIOR_LIVE_FAILURE=VERIFIED"), value.index("gh api -X POST"))
        self.assertLess(value.index("P0249_DENIAL_MEDIA_EXACT_MAIN_CI=PASS_4_OF_4"), value.index("gh api -X POST"))
        for bad in ("azure/login", "id-token: write", "secrets.", "schedule:", "pull_request:"):
            self.assertNotIn(bad, value)
    def test_existing_target_remains_protected(self):
        value = TARGET.read_text()
        self.assertIn("environment: dev", value)
        self.assertIn("github.event_name == 'workflow_dispatch'", value)
        self.assertIn("rgai-dev-live-canary", value)
        self.assertNotIn("\n  push:", value)
