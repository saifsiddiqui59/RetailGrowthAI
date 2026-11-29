"""Offline checks for consolidated Task 3 partial acceptance."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import p0249_task3_consolidated_readback as m

SHA = "a" * 40
ENV = {"RGAI_P0249_TASK3_TASK4_CONFIRM": m.CONFIRM,
       "RGAI_REVIEWED_MAIN_SHA": SHA, "GITHUB_SHA": SHA}
EXISTING = {email: str(i) for i, (_, email, _) in enumerate(m.fixtures.ACCOUNTS)}


class ConsolidatedTests(unittest.TestCase):
    def test_wrong_sha_stops_before_credentials(self):
        with patch.object(m.fixtures, "preflight") as preflight:
            with self.assertRaises(RuntimeError):
                m.run({**ENV, "GITHUB_SHA": "b" * 40})
            preflight.assert_not_called()

    def test_missing_campaign_blocks_and_other_checks_still_execute(self):
        reports = []
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.parity, "verify_auth_before_campaigns",
                          return_value={"signed_not_found": 4, "invalid_denied": 8}), \
             patch.object(m, "verify_media", return_value={"owned": 2, "foreign_denied": 2}), \
             patch.object(m.denials, "verify_denials",
                          return_value={"signed_missing_private": 8, "invalid_write_denied": 8}), \
             patch.object(m.parity, "verify_pair", side_effect=RuntimeError("secret response")), \
             patch.object(m.rendered_downloads, "verify", side_effect=RuntimeError("no output")):
            with self.assertRaises(RuntimeError):
                m.verify_checks([], reports.append)
        self.assertEqual(reports, ["P0249_TASK3_SIGNED_AUTH=PASS",
                                  "P0249_TASK3_PRIVATE_PNG=PASS",
                                  "P0249_TASK3_API_DENIALS=PASS",
                                  "P0249_TASK3_SAVED_CAMPAIGNS=FAILED_OR_BLOCKED",
                                  "P0249_TASK3_RENDERED_DOWNLOADS=FAILED_OR_BLOCKED"])

    def test_single_pair_rotation_and_logout_on_failed_probe(self):
        with patch.object(m.fixtures, "preflight", return_value="key"), \
             patch.object(m.fixtures, "inventory", return_value=EXISTING), \
             patch.object(m.fixtures, "admin") as admin, \
             patch.object(m.fixtures, "verify_account"), \
             patch.object(m.fixtures, "sign_in", side_effect=[{"a": 1}, {"b": 2}]), \
             patch.object(m.fixtures, "expected_shop", return_value={}), \
             patch.object(m, "verify_checks", side_effect=RuntimeError("failed")), \
             patch.object(m.fixtures, "user_call") as logout:
            with self.assertRaises(RuntimeError):
                m.run(ENV)
            self.assertEqual(sum(c.kwargs.get("method") == "PUT"
                                 for c in admin.call_args_list), 2)
            self.assertEqual(logout.call_count, 2)
