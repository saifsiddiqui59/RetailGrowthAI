"""Offline tests for the temporary signed viewer revoke contract."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / "e2e"), str(ROOT / "ai-agents" / "src")]
import p0249_retained_revoked_viewer as m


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
             patch.object(m.media, "metadata", return_value=[]), \
             patch.object(m.media, "png", return_value=b"png"), \
             patch.object(m.media, "storage", side_effect=lambda *a: (200, b"png") if active() else (404, b"")), \
             patch.object(m.parity, "read_campaign", side_effect=read_campaign) as reads:
            self.assertEqual(m.verify(subjects, consent=m.CONFIRM),
                             {"active_viewer": 1, "same_jwt_revoked_denial": 1, "cleaned": 1})
        self.assertEqual([x for x in methods if x != "GET"], ["POST", "PATCH", "DELETE"])
        self.assertEqual([c.args[2] for c in reads.call_args_list], ["b", "b", "b", "a"])
        self.assertEqual(state, [])

    def _cdn_run(self, stale_reads, stale_body=b"png"):
        sid = "00000000-0000-4000-8000-000000000001"
        uid = "00000000-0000-4000-8000-000000000002"
        cid = "00000000-0000-4000-8000-000000000003"
        shop, other = {"id": sid}, {"owner_user_id": uid}
        subjects = [({"Authorization": "a"}, shop, "a", ""), ({"Authorization": "b"}, other, "b", "")]
        state, reports = [], []
        stale = {"left": stale_reads, "revoked": False}
        def user_call(bearer, url, method="GET", data=None, expected=(200,)):
            if method == "POST":
                state.append({**data, "created_at": "2026-11-29T00:00:00+00:00"})
            elif method == "PATCH":
                state[0]["active"] = False
                stale["revoked"] = True
            elif method == "DELETE":
                state.clear()
            return [dict(x) for x in state] if method == "GET" else None
        def active():
            return bool(state and state[0]["active"])
        def storage(*a):
            if active():
                return 200, b"png"
            if stale["revoked"] and stale["left"] > 0:
                stale["left"] -= 1
                return 200, stale_body  # cached edge response after revoke
            return 400, b""
        clock = {"t": 0.0}
        with patch.object(m.denials, "validate_subjects", return_value=["a", "b"]), \
             patch.object(m.campaign, "read_saved_pair", return_value=[{"campaign_id": cid}, {}]), \
             patch.object(m.campaign, "prepare", return_value={}), \
             patch.object(m.campaign, "inspect_campaign", return_value={"campaign_id": cid, "status": "DRAFT", "request": {}}), \
             patch.object(m.campaign.CampaignBrief, "from_dict"), \
             patch.object(m.campaign, "generate_campaign", return_value={"draft": True}), \
             patch.object(m.fixtures, "user_call", side_effect=user_call), \
             patch.object(m.fixtures, "read_shop", side_effect=lambda *a: [shop] if active() else []), \
             patch.object(m.media, "expected_metadata", return_value={}), \
             patch.object(m.media, "metadata", return_value=[]), \
             patch.object(m.media, "png", return_value=b"png"), \
             patch.object(m.media, "storage", side_effect=storage), \
             patch.object(m.time, "monotonic", side_effect=lambda: clock["t"]), \
             patch.object(m.parity, "read_campaign", side_effect=lambda o, c, t:
                          (200, {"draft": True}) if active() or t == "a" else m.denials.NOT_FOUND):
            result = m.verify(subjects, consent=m.CONFIRM, report=reports.append,
                              sleep=lambda s: clock.__setitem__("t", clock["t"] + s))
        return result, reports, state

    def test_cdn_cached_bytes_after_revoke_bounded_and_reported(self):
        result, reports, state = self._cdn_run(stale_reads=3)
        self.assertEqual(result["same_jwt_revoked_denial"], 1)
        self.assertIn("P0249_REVOKED_MEDIA_BYTES_DENIED_AFTER_SECONDS=15", reports)
        self.assertEqual(state, [])

    def test_same_jwt_cdn_residual_reported_and_cleaned(self):
        result, reports, state = self._cdn_run(stale_reads=1000)
        self.assertEqual(result["same_jwt_revoked_denial"], 1)
        self.assertIn("P0249_REVOKED_MEDIA_BYTES_CDN_RESIDUAL="
                      "SAME_JWT_PREVIOUSLY_READ_OBJECT_TRACKED_FOLLOWUP", reports)
        self.assertFalse(any("DENIED_AFTER_SECONDS" in r for r in reports))
        self.assertEqual(state, [])

    def test_residual_with_different_bytes_fails_and_cleans_up(self):
        with self.assertRaisesRegex(RuntimeError, "REVOKED_OR_FOREIGN_MEDIA_BYTES_VISIBLE"):
            self._cdn_run(stale_reads=1000, stale_body=b"other")
