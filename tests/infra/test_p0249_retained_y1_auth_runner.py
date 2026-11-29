"""Offline guards for the retained auth runner."""
import sys
from io import StringIO
from contextlib import redirect_stdout
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import p0249_retained_y1_auth_runner as m

SHA = "a" * 40
ENV = {"RGAI_P0249_AUTH_CONFIRM": m.CONFIRM, "RGAI_REVIEWED_MAIN_SHA": SHA,
       "GITHUB_SHA": SHA}
EXISTING = {email: str(i) for i, (_, email, _) in enumerate(m.fixtures.ACCOUNTS)}


class RunnerTests(unittest.TestCase):
    def test_missing_review_or_confirmation_never_reads_admin(self):
        for env in ({}, {**ENV, "RGAI_REVIEWED_MAIN_SHA": "b" * 40}):
            with patch.object(m.fixtures, "preflight") as preflight:
                with self.assertRaises(RuntimeError):
                    m.run(env)
                preflight.assert_not_called()

    def test_incomplete_pair_never_rotates_or_creates(self):
        with patch.object(m.fixtures, "preflight", return_value="key"), \
             patch.object(m.fixtures, "inventory", return_value={}), \
             patch.object(m.fixtures, "admin") as admin:
            with self.assertRaises(RuntimeError):
                m.run(ENV)
            admin.assert_not_called()

    def test_only_two_existing_password_updates_and_both_sessions_logout(self):
        for failure in (False, True):
            with patch.object(m.fixtures, "preflight", return_value="key"), \
                 patch.object(m.fixtures, "inventory", return_value=EXISTING), \
                 patch.object(m.fixtures, "admin") as admin, \
                 patch.object(m.fixtures, "verify_account"), \
                 patch.object(m.fixtures, "sign_in", side_effect=[{"a": 1}, {"b": 2}]), \
                 patch.object(m.fixtures, "expected_shop", return_value={}), \
                 patch.object(m.fixtures, "user_call") as logout, \
                 patch.object(m.parity, "verify_auth_before_campaigns",
                              side_effect=RuntimeError("test") if failure else None,
                              return_value={"signed_not_found": 4, "invalid_denied": 8}):
                if failure:
                    with self.assertRaises(RuntimeError):
                        m.run(ENV)
                else:
                    with redirect_stdout(StringIO()) as out:
                        self.assertEqual(m.run(ENV), {"signed_not_found": 4, "invalid_denied": 8})
                    self.assertEqual(out.getvalue(), "")
                writes = [c for c in admin.call_args_list if "method" in c.kwargs]
                self.assertEqual(len(writes), 2)
                self.assertEqual({c.args[1] for c in writes}, {"/" + uid for uid in EXISTING.values()})
                self.assertTrue(all(c.kwargs["method"] == "PUT" for c in writes))
                self.assertEqual(logout.call_count, 2)
                self.assertTrue(all(c.args[1] == "/auth/v1/logout?scope=local"
                                    for c in logout.call_args_list))

    def test_stage_redacts_arbitrary_exception_and_preserves_failure(self):
        reports = []
        with patch.object(m.fixtures, "preflight", side_effect=RuntimeError("secret example")):
            with self.assertRaises(RuntimeError):
                m.run(ENV, report=reports.append)
        self.assertEqual(reports, ["P0249_AUTH_STAGE=PREFLIGHT:FAIL:UNCLASSIFIED_FAILURE"])
        self.assertNotIn("secret", str(reports))
        self.assertEqual(m.safe_reason(RuntimeError("DEV_TEST_UNEXPECTED_HTTP_403_ON_GET")),
                         "DEV_TEST_UNEXPECTED_HTTP_403_ON_GET")
