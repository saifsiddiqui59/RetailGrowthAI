"""Offline tests; no hosted credentials or connections."""
import sys
from io import BytesIO
from urllib.error import HTTPError, URLError
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import p0249_retained_y1_campaign_parity as m


class ParityTests(unittest.TestCase):
    def test_foreign_origin_rejected_before_network(self):
        with patch.object(m.fixtures.helper.NO_REDIRECT_OPENER, "open") as request:
            with self.assertRaises(RuntimeError):
                m.read_campaign("https://example.invalid", "not-an-id", None)
            request.assert_not_called()

    def test_transport_rejects_redirect_and_missing_marker(self):
        from unittest.mock import MagicMock
        cid = "11111111-1111-4111-8111-111111111111"
        origin = m.ORIGINS[1]
        url = origin + "/api/campaigns/" + cid
        for actual_url, headers in (
                ("https://example.invalid/other", {"X-Request-ID": "test"}),
                (url, {})):
            response = MagicMock()
            response.__enter__.return_value = response
            response.code = 200
            response.headers = headers
            response.geturl.return_value = actual_url
            response.read.return_value = b'{}'
            with patch.object(m.fixtures.helper.NO_REDIRECT_OPENER, "open",
                              return_value=response):
                with self.assertRaises(RuntimeError):
                    m.read_campaign(origin, cid, None)

    def test_http_denial_is_parsed_without_logging_token(self):
        cid = "11111111-1111-4111-8111-111111111111"
        origin = m.ORIGINS[1]
        url = origin + "/api/campaigns/" + cid
        error = HTTPError(url, 401, "Unauthorized",
                          {"X-Request-ID": "test"}, BytesIO(b'{"error":"UNAUTHORIZED"}'))
        with patch.object(m.fixtures.helper.NO_REDIRECT_OPENER, "open",
                          side_effect=error) as request:
            self.assertEqual(m.read_campaign(origin, cid, "synthetic.jwt.token"),
                             (401, {"error": "UNAUTHORIZED"}))
            req = request.call_args.args[0]
            self.assertEqual(req.full_url, url)
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.get_header("Authorization"), "Bearer synthetic.jwt.token")

    def test_safe_per_host_probe_does_not_echo_body_or_transport_exception(self):
        reports = []
        with patch.object(m, "read_campaign", return_value=(503, {"error": "private"})):
            self.assertFalse(m.auth_probe(m.ORIGINS[1], "id", "token", (404, {}),
                                          "SIGNED", reports.append))
        with patch.object(m, "read_campaign", side_effect=RuntimeError("private token")):
            self.assertFalse(m.auth_probe(m.ORIGINS[0], "id", "token", (404, {}),
                                          "SIGNED", reports.append))
        self.assertEqual(reports, ["P0249_AUTH_PROBE=Y1:SIGNED:FAIL:HTTP_503",
                                   "P0249_AUTH_PROBE=FLEX:SIGNED:UNCLASSIFIED_FAILURE"])

    def test_changed_signature(self):
        self.assertEqual(m.changed_signature("abc.def.ABC"), "abc.def.BBC")
        self.assertEqual(m.changed_signature("abc.def.BBC"), "abc.def.ABC")

    def test_service_credential_rejected(self):
        with self.assertRaises(RuntimeError):
            m.bearer_token({"apikey": "service-role", "Authorization": "Bearer x"},
                           {"owner_user_id": "fixture"})

    def test_pair_requires_two_subjects(self):
        with patch.object(m.campaign, "read_saved_pair") as saved:
            with self.assertRaises(RuntimeError):
                m.verify_pair([])
            saved.assert_not_called()

    def test_auth_before_campaigns_does_not_require_saved_draft(self):
        owners = ["11111111-1111-4111-8111-111111111111",
                  "22222222-2222-4222-8222-222222222222"]
        shops = [m.fixtures.expected_shop(slot, name, uid)
                 for (slot, _, name), uid in zip(m.fixtures.ACCOUNTS, owners)]
        subjects = [({}, shop, slot, "2026-11-29")
                    for shop, (slot, _, _) in zip(shops, m.fixtures.ACCOUNTS)]
        def read_shop(bearer, sid):
            # Each subject receives its own bearer object below.
            return [shops[bearer["slot"]]] if sid == shops[bearer["slot"]]["id"] else []
        subjects = [({"slot": i}, shop, slot, date)
                    for i, (_, shop, slot, date) in enumerate(subjects)]
        def response(origin, cid, token):
            if token in ("a.payload.ZZ", "b.payload.ZZ"):
                return 404, {"error": "NOT_FOUND"}
            return 401, {"error": "UNAUTHORIZED"}
        with patch.object(m, "bearer_token", side_effect=["a.payload.ZZ", "b.payload.ZZ"]), \
             patch.object(m.fixtures, "validate_memberships", return_value=True), \
             patch.object(m.fixtures, "read_shop", side_effect=read_shop), \
             patch.object(m.campaign, "read_saved_pair") as saved, \
             patch.object(m, "read_campaign", side_effect=response) as call:
            self.assertEqual(m.verify_auth_before_campaigns(subjects),
                             {"signed_not_found": 4, "invalid_denied": 8})
            self.assertEqual(call.call_count, 12)
            saved.assert_not_called()
            self.assertEqual(call.call_args_list[0].args[0], m.ORIGINS[1])

    def test_reciprocal_parity_and_denial(self):
        subjects = [({"session": "a"}, {"owner_user_id": "a"}, "a", "2026-11-29"),
                    ({"session": "b"}, {"owner_user_id": "b"}, "b", "2026-11-29")]
        pair = [{"campaign_id": "a"}, {"campaign_id": "b"}]
        current = [{"campaign_id": "a", "status": "DRAFT", "request": {}},
                   {"campaign_id": "b", "status": "DRAFT", "request": {}}]
        with patch.object(m, "bearer_token", side_effect=["a.payload.ZZ", "b.payload.ZZ"]), \
             patch.object(m.campaign, "read_saved_pair", return_value=pair), \
             patch.object(m.campaign, "prepare", return_value={}), \
             patch.object(m.campaign, "inspect_campaign", side_effect=[current[0], current[0], current[1], current[1]]), \
             patch.object(m.campaign.CampaignBrief, "from_dict", return_value={}), \
             patch.object(m.campaign, "generate_campaign", side_effect=lambda _, campaign_id: {"id": campaign_id}), \
             patch.object(m, "read_campaign", side_effect=lambda origin, cid, token:
                          (401, {"error": "UNAUTHORIZED"}) if token is None or token.endswith(".AZ")
                          else (200, {"id": cid}) if token == cid + ".payload.ZZ"
                          else (404, {"error": "NOT_FOUND"})) as call:
            self.assertEqual(m.verify_pair(subjects),
                             {"own": 4, "foreign_denied": 4, "invalid_denied": 8})
            self.assertEqual(call.call_count, 16)


    def _auth_subjects(self):
        owners = ["11111111-1111-4111-8111-111111111111",
                  "22222222-2222-4222-8222-222222222222"]
        shops = [m.fixtures.expected_shop(slot, name, uid)
                 for (slot, _, name), uid in zip(m.fixtures.ACCOUNTS, owners)]
        subjects = [({"slot": i}, shop, slot, "2026-11-29")
                    for i, (shop, (slot, _, _)) in enumerate(zip(shops, m.fixtures.ACCOUNTS))]
        def read_shop(bearer, sid):
            return [shops[bearer["slot"]]] if sid == shops[bearer["slot"]]["id"] else []
        return subjects, read_shop

    def _run_auth(self, response):
        subjects, read_shop = self._auth_subjects()
        with patch.object(m, "bearer_token", side_effect=["a.payload.ZZ", "b.payload.ZZ"]), \
             patch.object(m.fixtures, "validate_memberships", return_value=True), \
             patch.object(m.fixtures, "read_shop", side_effect=read_shop), \
             patch.object(m, "read_campaign", side_effect=response):
            return m.verify_auth_before_campaigns(subjects)

    def test_unreachable_flex_tolerated_but_wrong_flex_or_any_y1_failure_is_not(self):
        def good(origin, cid, token):
            return ((404, {"error": "NOT_FOUND"}) if token in ("a.payload.ZZ", "b.payload.ZZ")
                    else (401, {"error": "UNAUTHORIZED"}))
        def flex_down(origin, cid, token):
            if origin == m.ORIGINS[0]:
                raise URLError("timed out")
            return good(origin, cid, token)
        self.assertEqual(self._run_auth(flex_down), {"signed_not_found": 4, "invalid_denied": 8})
        def flex_wrong(origin, cid, token):
            if origin == m.ORIGINS[0] and token is None:
                return 200, {"id": cid}
            return good(origin, cid, token)
        with self.assertRaisesRegex(RuntimeError, "SIGNED_AUTH_PARITY_FAILED"):
            self._run_auth(flex_wrong)
        def y1_down(origin, cid, token):
            if origin == m.ORIGINS[1]:
                raise URLError("timed out")
            return good(origin, cid, token)
        with self.assertRaisesRegex(RuntimeError, "SIGNED_AUTH_PARITY_FAILED"):
            self._run_auth(y1_down)

    def _run_pair(self, read):
        subjects = [({"session": "a"}, {"owner_user_id": "a"}, "a", "2026-11-29"),
                    ({"session": "b"}, {"owner_user_id": "b"}, "b", "2026-11-29")]
        pair = [{"campaign_id": "a"}, {"campaign_id": "b"}]
        current = [{"campaign_id": "a", "status": "DRAFT", "request": {}},
                   {"campaign_id": "b", "status": "DRAFT", "request": {}}]
        with patch.object(m, "bearer_token", side_effect=["a.payload.ZZ", "b.payload.ZZ"]), \
             patch.object(m.campaign, "read_saved_pair", return_value=pair), \
             patch.object(m.campaign, "prepare", return_value={}), \
             patch.object(m.campaign, "inspect_campaign", side_effect=[current[0], current[0], current[1], current[1]]), \
             patch.object(m.campaign.CampaignBrief, "from_dict", return_value={}), \
             patch.object(m.campaign, "generate_campaign", side_effect=lambda _, campaign_id: {"id": campaign_id}), \
             patch.object(m, "read_campaign", side_effect=read):
            return m.verify_pair(subjects)

    def test_pair_tolerates_only_unreachable_flex(self):
        def good(origin, cid, token):
            return ((401, {"error": "UNAUTHORIZED"}) if token is None or token.endswith(".AZ")
                    else (200, {"id": cid}) if token == cid + ".payload.ZZ"
                    else (404, {"error": "NOT_FOUND"}))
        def flex_down(origin, cid, token):
            if origin == m.ORIGINS[0]:
                raise URLError("timed out")
            return good(origin, cid, token)
        self.assertEqual(self._run_pair(flex_down), {"own": 4, "foreign_denied": 4, "invalid_denied": 8})
        def y1_down(origin, cid, token):
            if origin == m.ORIGINS[1]:
                raise URLError("timed out")
            return good(origin, cid, token)
        with self.assertRaises(RuntimeError):
            self._run_pair(y1_down)
        def flex_leaks(origin, cid, token):
            if origin == m.ORIGINS[0] and token == "a.payload.ZZ" and cid == "b":
                return 200, {"id": cid}
            return good(origin, cid, token)
        with self.assertRaisesRegex(RuntimeError, "FOREIGN_CAMPAIGN_DENIAL_FAILED"):
            self._run_pair(flex_leaks)

if __name__ == "__main__":
    unittest.main()
