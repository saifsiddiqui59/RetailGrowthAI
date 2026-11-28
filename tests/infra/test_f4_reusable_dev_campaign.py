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
