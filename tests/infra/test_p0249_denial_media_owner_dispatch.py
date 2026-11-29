"""Source guard for the one-shot delegated test dispatch. No network."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / ".github/workflows/p0249-y1-denial-media-owner-dispatch-once.yml"
TARGET = ROOT / ".github/workflows/p0249-y1-denial-media-protected.yml"


class DelegatedDenialMediaTests(unittest.TestCase):
    def test_one_exact_main_push_can_dispatch(self):
        value = BRIDGE.read_text()
        self.assertIn("github.event.head_commit.message == 'ops(#249): owner-delegated Y1 denial media dispatch'", value)
        self.assertIn("github.ref == 'refs/heads/main'", value)
        self.assertIn("actions: write", value)
        self.assertIn("persist-credentials: false", value)
        self.assertIn(".total_count == 0", value)
        self.assertIn("P0249_DENIAL_MEDIA_EXACT_MAIN_CI=PASS_4_OF_4", value)
        self.assertLess(value.index("P0249_DENIAL_MEDIA_EXACT_MAIN_CI=PASS_4_OF_4"), value.index("gh api -X POST"))
        self.assertEqual(value.count("gh api -X POST"), 1)
        self.assertIn("reviewed_main_sha:$sha", value)
        self.assertIn("YES-P0249-DEV-Y1-API-DENIALS-AND-MEDIA", value)
        self.assertIn("pin .github/workflows/p0249-y1-denial-media-protected.yml b0078360593ee6f07b176865d82682c54155989b", value)
        for forbidden in ("azure/login", "id-token: write", "secrets.", "schedule:", "pull_request:", "workflow_dispatch:"):
            self.assertNotIn(forbidden, value)

    def test_original_protected_target_keeps_environment_and_manual_event(self):
        value = TARGET.read_text()
        self.assertIn("environment: dev", value)
        self.assertIn("github.event_name == 'workflow_dispatch'", value)
        self.assertIn("rgai-dev-live-canary", value)
        self.assertIn('test "$REVIEWED_MAIN_SHA" = "$GITHUB_SHA"', value)
        self.assertNotIn("\n  push:", value)
