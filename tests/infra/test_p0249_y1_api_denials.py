"""Offline only: no hosted credentials, writes, or deployment."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import p0249_y1_api_denials as m


class DenialTests(unittest.TestCase):
    def setUp(self):
        owners = ["11111111-1111-4111-8111-111111111111",
                  "22222222-2222-4222-8222-222222222222"]
        self.shops = [m.fixtures.expected_shop(slot, name, uid)
                      for (slot, _, name), uid in zip(m.fixtures.ACCOUNTS, owners)]
        self.subjects = [({"slot": i}, shop, slot, None)
                         for i, (shop, (slot, _, _)) in enumerate(zip(self.shops, m.fixtures.ACCOUNTS))]

    def run_cases(self, request, foreign=False, report=lambda _: None):
        def read(bearer, sid):
            own = self.shops[bearer["slot"]]
            return [own] if sid == own["id"] or foreign else []
        with patch.object(m.parity, "bearer_token", side_effect=["a.payload.ZZ", "b.payload.ZZ"]), \
             patch.object(m.fixtures, "validate_memberships", return_value=True), \
             patch.object(m.fixtures, "read_shop", side_effect=read):
            return m.verify_denials(self.subjects, request, report)

    def test_signed_private_and_invalid_write_only(self):
        request = Mock(side_effect=lambda method, path, token:
                       m.NOT_FOUND if method == "GET" else m.UNAUTHORIZED)
        self.assertEqual(self.run_cases(request), {"signed_missing_private": 8, "invalid_write_denied": 8})
        self.assertEqual(request.call_count, 16)
        for method, path, token in [c.args for c in request.call_args_list]:
            if method == "GET":
                self.assertIn(token, ("a.payload.ZZ", "b.payload.ZZ"))
            else:
                self.assertIn(method, ("POST", "PATCH"))
                self.assertIn(token, (None, "a.payload.AZ", "b.payload.AZ"))

    def test_no_probe_on_foreign_visible(self):
        request = Mock()
        with self.assertRaises(RuntimeError):
            self.run_cases(request, foreign=True)
        request.assert_not_called()

    def test_unexpected_response_fails_without_retry(self):
        request = Mock(return_value=(200, {}))
        with self.assertRaises(RuntimeError):
            self.run_cases(request)
        self.assertEqual(request.call_count, 1)

    def test_private_absence_is_not_positive_download(self):
        request = Mock(side_effect=lambda method, path, token:
                       m.UNAUTHORIZED if method != "GET" else
                       (503, {"error": "POSTER_RENDER_NOT_CONFIGURED"}) if "/poster-jobs/" in path else m.NOT_FOUND)
        reports = []
        with self.assertRaises(RuntimeError):
            self.run_cases(request, report=reports.append)
        self.assertEqual(request.call_count, 11)
        self.assertIn("P0249_Y1_INVALID_WRITE_SUBCHECK=PASS_8", reports)
        self.assertEqual(reports[-1], "P0249_Y1_DENIAL_PROBE=A:POSTER_STATUS:FAIL:HTTP_503:POSTER_RENDER_NOT_CONFIGURED")

    def test_untrusted_response_body_and_exception_redacted(self):
        for response, expected in (
                ((500, {"error": "secret-token"}), "HTTP_500:OTHER"),
                (RuntimeError("secret-token"), "UNCLASSIFIED")):
            reports = []
            request = Mock(side_effect=response if isinstance(response, Exception) else None,
                           return_value=response)
            with self.assertRaises(RuntimeError):
                self.run_cases(request, report=reports.append)
            self.assertTrue(reports[-1].endswith(expected))
            self.assertNotIn("secret-token", str(reports))
            self.assertEqual(request.call_count, 1)
