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

    def test_failure_reports_only_fixed_reason_codes(self):
        reports = []
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.parity, "verify_auth_before_campaigns",
                          side_effect=RuntimeError("SIGNED_AUTH_PARITY_FAILED")), \
             patch.object(m, "verify_media", side_effect=RuntimeError("token=abc secret body")), \
             patch.object(m.denials, "verify_denials",
                          return_value={"signed_missing_private": 8, "invalid_write_denied": 8}), \
             patch.object(m.parity, "verify_pair",
                          return_value={"own": 4, "foreign_denied": 4, "invalid_denied": 8}), \
             patch.object(m.rendered_downloads, "verify", side_effect=RuntimeError("Bearer eyJ")):
            with self.assertRaises(RuntimeError):
                m.verify_checks([], reports.append)
        self.assertIn("P0249_TASK3_SIGNED_AUTH_REASON=SIGNED_AUTH_PARITY_FAILED", reports)
        self.assertFalse(any("abc" in r or "eyJ" in r or "secret" in r for r in reports))
        self.assertIn("P0249_TASK3_PRIVATE_PNG=FAILED_OR_BLOCKED", reports)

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

    def test_combined_mutations_block_on_failed_security_but_download_readback_runs(self):
        reports = []
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.parity, "verify_auth_before_campaigns", side_effect=RuntimeError("deny")), \
             patch.object(m, "verify_media", return_value={"owned": 2, "foreign_denied": 2}), \
             patch.object(m.denials, "verify_denials", return_value={"signed_missing_private": 8, "invalid_write_denied": 8}), \
             patch.object(m.parity, "verify_pair", return_value={"own": 4, "foreign_denied": 4, "invalid_denied": 8}), \
             patch.object(m.saved_writes, "verify") as writes, \
             patch.object(m.revoked_viewer, "verify") as revoke, \
             patch.object(m.rendered_downloads, "verify", return_value={"own_status": 4, "own_download": 4, "foreign_or_invalid_denials": 24}) as downloads:
            with self.assertRaises(RuntimeError):
                m.verify_checks([], reports.append, key="test", allow_patch=True, allow_revoke=True)
            writes.assert_not_called()
            revoke.assert_not_called()
            downloads.assert_called_once()
        self.assertIn("P0249_TASK3_REVOKED_VIEWER=BLOCKED_SECURITY_PREFLIGHT", reports)

    def test_missing_render_does_not_skip_prior_safe_revoke(self):
        reports = []
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.parity, "verify_auth_before_campaigns", return_value={"signed_not_found": 4, "invalid_denied": 8}), \
             patch.object(m, "verify_media", return_value={"owned": 2, "foreign_denied": 2}), \
             patch.object(m.denials, "verify_denials", return_value={"signed_missing_private": 8, "invalid_write_denied": 8}), \
             patch.object(m.parity, "verify_pair", return_value={"own": 4, "foreign_denied": 4, "invalid_denied": 8}), \
             patch.object(m.saved_writes, "verify", return_value={"reservation_outbox": 2, "own_patch": 2, "foreign_patch_denied": 2}), \
             patch.object(m.revoked_viewer, "verify", return_value={"active_viewer": 1, "same_jwt_revoked_denial": 1, "cleaned": 1}) as revoke, \
             patch.object(m.rendered_downloads, "verify", side_effect=RuntimeError("no output")):
            with self.assertRaises(RuntimeError):
                m.verify_checks([], reports.append, key="test", allow_patch=True, allow_revoke=True)
            revoke.assert_called_once()
        self.assertLess(reports.index("P0249_TASK3_REVOKED_VIEWER=PASS"), reports.index("P0249_TASK3_RENDERED_DOWNLOADS=FAILED_OR_BLOCKED"))

    def test_mutating_readback_does_not_replay(self):
        with patch.object(m.fixtures, "preflight") as preflight:
            with self.assertRaisesRegex(RuntimeError, "MUTATING_READBACK_NO_REPLAY"):
                m.run({**ENV, "GITHUB_RUN_ATTEMPT": "2", "RGAI_P0249_SAVED_WRITE_CONFIRM": "YES-P0249-DEV-VERIFY-SAVED-WRITES"})
            preflight.assert_not_called()
