"""No credentials or network: protected Feature3 retained runner boundaries."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch, call
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import feature3_retained_source_runner as runner


class RetainedRunnerTests(unittest.TestCase):
    def setUp(self):
        self.env = {"RGAI_F3_RETAINED_CONFIRM": runner.CONFIRM,
                    "GITHUB_SHA": "a"*40, "RGAI_REVIEWED_MAIN_SHA": "a"*40}
        self.rows = {email: str(uuid4()) for _, email, _ in runner.fixtures.ACCOUNTS}

    def exercise(self, *, env=None, proof=None, cleanup=None, inventory=None):
        f = runner.fixtures
        with patch.object(f, "preflight", return_value="mock") as pre, \
             patch.object(f, "inventory", return_value=self.rows if inventory is None else inventory), \
             patch.object(f, "admin", return_value={}) as admin, \
             patch.object(f, "verify_account"), \
             patch.object(f, "sign_in", side_effect=[{"slot": 1}, {"slot": 2}]), \
             patch.object(f, "user_call", side_effect=cleanup) as logout, \
             patch.object(runner.source, "verify_retained_feature3_sources",
                          side_effect=proof, return_value=runner.EXPECTED) as verify:
            try:
                return runner.run(self.env if env is None else env)
            finally:
                self.admin, self.pre, self.logout, self.verify = admin, pre, logout, verify

    def test_exact_confirm_and_source_sha_before_credentials(self):
        for key, value in (("RGAI_F3_RETAINED_CONFIRM", "NO"),
                           ("RGAI_REVIEWED_MAIN_SHA", "b"*40)):
            with self.assertRaises(RuntimeError):
                self.exercise(env={**self.env, key: value})
            self.pre.assert_not_called()
            self.admin.assert_not_called()
            self.verify.assert_not_called()

    def test_existing_two_marked_accounts_only(self):
        with self.assertRaises(RuntimeError):
            self.exercise(inventory={})
        self.admin.assert_not_called()
        self.verify.assert_not_called()

    def test_exact_receipt_and_both_logouts(self):
        self.assertEqual(self.exercise(), runner.EXPECTED)
        self.verify.assert_called_once()
        self.assertEqual(len(self.verify.call_args.args[0]), 2)
        mutations = [c for c in self.admin.call_args_list if c.kwargs.get("method") == "PUT"]
        self.assertEqual(len(mutations), 2)
        self.assertEqual({c.args[1] for c in mutations}, {"/"+v for v in self.rows.values()})
        self.assertEqual(self.logout.call_count, 2)

    def test_incomplete_proof_logs_out_both_without_pass(self):
        with self.assertRaisesRegex(RuntimeError, "INCOMPLETE_F3_SOURCE_PROOF"):
            self.exercise(proof=lambda _: {})
        self.assertEqual(self.logout.call_count, 2)

    def test_logout_failure_does_not_create_success(self):
        with self.assertRaisesRegex(RuntimeError, "FIXTURE_SESSION_LOGOUT_FAILED"):
            self.exercise(cleanup=RuntimeError("mock logout failure"))
        self.assertEqual(self.logout.call_count, 2)


if __name__ == "__main__":
    unittest.main()
