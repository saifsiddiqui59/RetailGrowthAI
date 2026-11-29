"""Offline tests for retained signed campaign acceptance preparation."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import f4_reusable_dev_campaign as c

UID = "11111111-1111-4111-8111-111111111111"
CID = "22222222-2222-4222-8222-222222222222"
ASSET = "33333333-3333-4333-8333-333333333333"
SHOP = c.fixtures.expected_shop("a", "Synthetic Boutique A", UID)
PAYLOAD = {"shop_id": SHOP["id"], "brief": c.BRIEF, "duration_days": 7,
           "start_date": "2026-11-29", "timezone": "Asia/Kolkata",
           "language": "en-IN", "platforms": ["linkedin", "instagram"],
           "media_asset_ids": [ASSET], "offer": None}
ROW = {"id": CID, "created_by": UID, "status": "PLANNING", **PAYLOAD}


class CampaignContract(unittest.TestCase):
    def test_prepare_is_read_only_and_uses_registered_asset_id(self):
        expected = c.media.expected_metadata(SHOP)
        with patch.object(c.fixtures, "validate_memberships", return_value=True), \
             patch.object(c.fixtures, "read_shop", return_value=[SHOP]), \
             patch.object(c.media, "metadata", return_value=[{"id": ASSET, **expected}]), \
             patch.object(c.media, "storage", return_value=(200, c.media.png("a"))) as storage, \
             patch.object(c.media, "own_media") as write:
            self.assertEqual(c.prepare({}, SHOP, "a", "2026-11-29"), PAYLOAD)
            storage.assert_called_once_with({}, expected["object_path"])
            write.assert_not_called()

    def test_existing_campaign_is_recovered_not_replaced(self):
        with patch.object(c.fixtures, "user_call", return_value=[ROW]) as call:
            result = c.inspect_campaign({}, SHOP, {**PAYLOAD, "start_date": "2026-12-01"})
            self.assertEqual(result, {"campaign_id": CID, "status": "PLANNING",
                                      "request": PAYLOAD})
            self.assertIn("shop_id=eq.", call.call_args.args[1])
            self.assertNotIn("method", call.call_args.kwargs)

    def test_only_exact_empty_inventory_is_absent(self):
        with patch.object(c.fixtures, "user_call", return_value=[]):
            self.assertIsNone(c.inspect_campaign({}, SHOP, PAYLOAD))
        for rows in (None, [ROW, ROW], [{**ROW, "brief": "other"}],
                     [{**ROW, "status": "FAILED"}], [{**ROW, "created_by": ASSET}],
                     [{**ROW, "media_asset_ids": [CID]}]):
            with patch.object(c.fixtures, "user_call", return_value=rows):
                with self.assertRaises(Exception):
                    c.inspect_campaign({}, SHOP, PAYLOAD)

    def test_exact_saved_campaign_and_tenant_bound_days(self):
        saved = c.generate_campaign(c.CampaignBrief.from_dict(PAYLOAD), campaign_id=CID)
        self.assertEqual(c.verify_saved(saved, CID, PAYLOAD), saved["days"][0]["id"])
        for kind in ("shop", "scene", "copy", "status", "days"):
            broken = copy.deepcopy(saved)
            if kind == "shop": broken["shop_id"] = ASSET
            if kind == "scene": broken["days"][0]["instagram"]["reel"]["storyboard"][0]["asset_id"] = CID
            if kind == "copy": broken["days"][0]["topic"] = "Changed copy"
            if kind == "status": broken["status"] = "FAILED"
            if kind == "days": broken["days"].pop()
            with self.assertRaisesRegex(RuntimeError, "DETERMINISTIC_SAVED_CAMPAIGN_MISMATCH"):
                c.verify_saved(broken, CID, PAYLOAD)

class SavedPairContract(unittest.TestCase):
    def setUp(self):
        self.shop_b = c.fixtures.expected_shop("b", "Synthetic Boutique B",
                                                "44444444-4444-4444-8444-444444444444")
        self.cid_b = "55555555-5555-4555-8555-555555555555"
        self.payload_b = {**PAYLOAD, "shop_id": self.shop_b["id"]}
        self.subjects = [({"session": "a"}, SHOP, "a", PAYLOAD["start_date"]),
                         ({"session": "b"}, self.shop_b, "b", PAYLOAD["start_date"])]
        self.requests = [PAYLOAD, self.payload_b]
        self.ids = [CID, self.cid_b]
        self.saved = [c.generate_campaign(c.CampaignBrief.from_dict(p), campaign_id=cid)
                      for p, cid in zip(self.requests, self.ids)]

    def run_pair(self, *, foreign=None, broken=False, changed=False, pending=False):
        calls = []
        def inspect(bearer, shop, payload):
            i = int(bearer["session"] == "b")
            calls.append(i)
            state = "PLANNING" if pending or (changed and calls.count(i) > 1) else "DRAFT"
            return {"campaign_id": self.ids[i], "status": state, "request": self.requests[i]}
        def get(bearer, path, **kwargs):
            self.assertNotIn("method", kwargs)
            i = int(bearer["session"] == "b")
            if "order=day_index.asc" in path:
                result = copy.deepcopy(self.saved[i]["days"])
                if broken:
                    result.pop()
                return result
            self.assertIn(self.ids[1-i] if "campaign_days?id=" not in path
                          else self.saved[1-i]["days"][0]["id"], path)
            return [{"id": ASSET}] if foreign == i else []
        with patch.object(c, "prepare", side_effect=self.requests), \
             patch.object(c, "inspect_campaign", side_effect=inspect), \
             patch.object(c.fixtures, "user_call", side_effect=get) as read:
            result = c.read_saved_pair(self.subjects)
            self.assertEqual(read.call_count, 8)
            return result

    def test_exact_pair_and_reciprocal_rls(self):
        self.assertEqual(self.run_pair(), [
            {"campaign_id": campaign["id"], "day_id": campaign["days"][0]["id"]}
            for campaign in self.saved])

    def test_foreign_rows_in_either_direction_fail(self):
        for slot in (0, 1):
            with self.assertRaisesRegex(RuntimeError, "FOREIGN_CAMPAIGN_OR_DAY_VISIBLE"):
                self.run_pair(foreign=slot)

    def test_incomplete_or_changed_draft_fails(self):
        for flags, reason in (
            ({"broken": True}, "DETERMINISTIC_SAVED_CAMPAIGN_MISMATCH"),
            ({"changed": True}, "CAMPAIGN_CHANGED_DURING_READ"),
            ({"pending": True}, "SAVED_DRAFT_REQUIRED"),
        ):
            with self.assertRaisesRegex(RuntimeError, reason):
                self.run_pair(**flags)

    def test_duplicate_session_fails_before_any_read(self):
        self.subjects[1] = (self.subjects[0][0], *self.subjects[1][1:])
        with patch.object(c, "prepare") as prep:
            with self.assertRaisesRegex(RuntimeError, "DISTINCT_SIGNED_SESSIONS_REQUIRED"):
                c.read_saved_pair(self.subjects)
            prep.assert_not_called()

