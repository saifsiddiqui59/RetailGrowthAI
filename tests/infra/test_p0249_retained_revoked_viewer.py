"""Offline tests for the temporary signed viewer revoke contract."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / "e2e"), str(ROOT / "ai-agents" / "src")]
import p0249_retained_revoked_viewer as m

AID = "00000000-0000-4000-8000-0000000000aa"


class RevokedViewerTests(unittest.TestCase):
    def test_no_grant_without_consent(self):
        with patch.object(m.fixtures, "user_call") as request:
            with self.assertRaises(RuntimeError):
                m.verify([], consent="NO")
            request.assert_not_called()

    def test_missing_pair_prevents_membership_write(self):
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.campaign, "read_saved_pair", side_effect=RuntimeError("missing")), \
             patch.object(m.fixtures, "user_call") as request:
            with self.assertRaises(RuntimeError):
                m.verify([({}, {}, "a", ""), ({}, {}, "b", "")], consent=m.CONFIRM)
            request.assert_not_called()

    def test_signed_grant_revoke_cleanup_and_same_token(self):
        sid = "00000000-0000-4000-8000-000000000001"
        uid = "00000000-0000-4000-8000-000000000002"
        cid = "00000000-0000-4000-8000-000000000003"
        shop, other = {"id": sid}, {"owner_user_id": uid}
        owner, viewer = {"Authorization": "a"}, {"Authorization": "b"}
        subjects = [(owner, shop, "a", ""), (viewer, other, "b", "")]
        state = []
        methods = []
        def user_call(bearer, url, method="GET", data=None, expected=(200,)):
            self.assertEqual(bearer["Authorization"], "a")
            if method == "POST":
                state.append({**data, "created_at": "2026-11-29T00:00:00+00:00"})
            elif method == "PATCH":
                state[0]["active"] = False
            elif method == "DELETE":
                state.clear()
            methods.append(method)
            return [dict(x) for x in state] if method == "GET" else None
        def active():
            return bool(state and state[0]["active"])
        def read_campaign(origin, campaign_id, token):
            self.assertEqual(campaign_id, cid)
            return (200, {"draft": True}) if active() or token == "a" else m.denials.NOT_FOUND
        with patch.object(m.denials, "validate_subjects", return_value=["a", "b"]), \
             patch.object(m.campaign, "read_saved_pair", return_value=[{"campaign_id": cid}, {}]), \
             patch.object(m.campaign, "prepare", return_value={}), \
             patch.object(m.campaign, "inspect_campaign", return_value={"campaign_id": cid, "status": "DRAFT", "request": {}}), \
             patch.object(m.campaign.CampaignBrief, "from_dict"), \
             patch.object(m.campaign, "generate_campaign", return_value={"draft": True}), \
             patch.object(m.fixtures, "user_call", side_effect=user_call), \
             patch.object(m.fixtures, "read_shop", side_effect=lambda *a: [shop] if active() else []), \
             patch.object(m.media, "expected_metadata", return_value={}), \
             patch.object(m.media, "metadata", side_effect=lambda b, e: [{"id": AID}] if b is owner else []), \
             patch.object(m.media, "png", return_value=b"png"), \
             patch.object(m.media, "storage", side_effect=lambda *a: (200, b"png") if active() else (404, b"")), \
             patch.object(m.media, "gateway", side_effect=lambda b, s_, a: (200, b"png") if active() and a == AID else (404, b"")) as gate, \
             patch.object(m.parity, "read_campaign", side_effect=read_campaign) as reads:
            self.assertEqual(m.verify(subjects, consent=m.CONFIRM),
                             {"active_viewer": 1, "same_jwt_revoked_denial": 1, "cleaned": 1})
        self.assertEqual([x for x in methods if x != "GET"], ["POST", "PATCH", "DELETE"])
        self.assertTrue(gate.call_args_list and all(c.args == (viewer, sid, AID) for c in gate.call_args_list))
        self.assertEqual([c.args[2] for c in reads.call_args_list], ["b", "b", "b", "a"])
        self.assertEqual(state, [])

    def _revoke_run(self, stale_storage=False, stale_gateway=False):
        sid = "00000000-0000-4000-8000-000000000001"
        uid = "00000000-0000-4000-8000-000000000002"
        cid = "00000000-0000-4000-8000-000000000003"
        shop, other = {"id": sid}, {"owner_user_id": uid}
        owner, viewer = {"Authorization": "a"}, {"Authorization": "b"}
        subjects = [(owner, shop, "a", ""), (viewer, other, "b", "")]
        state, reports = [], []
        revoked = {"v": False}
        def user_call(bearer, url, method="GET", data=None, expected=(200,)):
            if method == "POST":
                state.append({**data, "created_at": "2026-11-29T00:00:00+00:00"})
            elif method == "PATCH":
                state[0]["active"] = False
                revoked["v"] = True
            elif method == "DELETE":
                state.clear()
            return [dict(x) for x in state] if method == "GET" else None
        def active():
            return bool(state and state[0]["active"])
        def storage(*a):
            if active() or (revoked["v"] and stale_storage):
                return 200, b"png"
            return 400, b""
        def gateway(*a):
            if active() or (revoked["v"] and stale_gateway):
                return 200, b"png"
            return 404, b'{"error":"NOT_FOUND"}'
        with patch.object(m.denials, "validate_subjects", return_value=["a", "b"]), \
             patch.object(m.campaign, "read_saved_pair", return_value=[{"campaign_id": cid}, {}]), \
             patch.object(m.campaign, "prepare", return_value={}), \
             patch.object(m.campaign, "inspect_campaign", return_value={"campaign_id": cid, "status": "DRAFT", "request": {}}), \
             patch.object(m.campaign.CampaignBrief, "from_dict"), \
             patch.object(m.campaign, "generate_campaign", return_value={"draft": True}), \
             patch.object(m.fixtures, "user_call", side_effect=user_call), \
             patch.object(m.fixtures, "read_shop", side_effect=lambda *a: [shop] if active() else []), \
             patch.object(m.media, "expected_metadata", return_value={}), \
             patch.object(m.media, "metadata", side_effect=lambda b, e: [{"id": AID}] if b is owner else []), \
             patch.object(m.media, "png", return_value=b"png"), \
             patch.object(m.media, "storage", side_effect=storage), \
             patch.object(m.media, "gateway", side_effect=gateway), \
             patch.object(m.parity, "read_campaign", side_effect=lambda o, c, t:
                          (200, {"draft": True}) if active() or t == "a" else m.denials.NOT_FOUND):
            try:
                return m.verify(subjects, consent=m.CONFIRM, report=reports.append), reports, state
            finally:
                self.assertEqual(state, [])  # temporary relation always cleaned

    def test_revoked_bytes_denied_immediately_by_gateway_and_direct_read(self):
        result, reports, state = self._revoke_run()
        self.assertEqual(result["same_jwt_revoked_denial"], 1)
        self.assertIn("P0249_REVOKED_MEDIA_BYTES_DENIED_IMMEDIATELY=GATEWAY_AND_DIRECT", reports)
        self.assertFalse(any("CDN_RESIDUAL" in r for r in reports))

    def test_cached_direct_bytes_after_revoke_now_hard_fail(self):
        with self.assertRaisesRegex(RuntimeError, "REVOKED_OR_FOREIGN_MEDIA_BYTES_VISIBLE"):
            self._revoke_run(stale_storage=True)

    def test_gateway_bytes_after_revoke_hard_fail(self):
        with self.assertRaisesRegex(RuntimeError, "REVOKED_OR_FOREIGN_MEDIA_BYTES_VISIBLE"):
            self._revoke_run(stale_gateway=True)

    def test_no_residual_window_left_in_source(self):
        src = (ROOT / "tests" / "e2e" / "p0249_retained_revoked_viewer.py").read_text()
        self.assertNotIn("CDN_RESIDUAL", src)
        self.assertNotIn("MEDIA_REVOKE_WINDOW_SECONDS", src)


if __name__ == "__main__":
    unittest.main()
