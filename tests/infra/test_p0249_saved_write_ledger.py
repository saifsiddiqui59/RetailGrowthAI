"""Offline test of exact saved-write gate; no network."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / "e2e"), str(ROOT / "ai-agents" / "src")]
import p0249_saved_write_ledger as m


class SavedWriteTests(unittest.TestCase):
    def check(self, consent, foreign_denied=True):
        subjects = [("bearer-a", {"id": "shop-a"}, "a", "2026-11-29"),
                    ("bearer-b", {"id": "shop-b"}, "b", "2026-11-29")]
        pair = [{"campaign_id": "campaign-a", "day_id": "day-a"},
                {"campaign_id": "campaign-b", "day_id": "day-b"}]
        days = [{"id": p["day_id"], "topic": "fixture", "linkedin": {}, "instagram": {}}
                for p in pair]
        records = [{"id": p["campaign_id"], "days": [day]} for p, day in zip(pair, days)]
        ledger = Mock(side_effect=["a", "b", "a", "b"])
        write = Mock(side_effect=[(404, {"error": "NOT_FOUND"}),
                                  (404 if foreign_denied else 200, {"error": "NOT_FOUND"}),
                                  (200, {"day": days[0]}), (200, {"day": days[1]})])
        with patch.object(m.denials, "validate_subjects", return_value=["a", "b"]), \
             patch.object(m.campaign, "read_saved_pair", return_value=pair), \
             patch.object(m.campaign, "prepare", return_value={}), \
             patch.object(m.campaign, "inspect_campaign", side_effect=[
                 {"campaign_id": p["campaign_id"], "status": "DRAFT", "request": {}}
                 for p in pair]), \
             patch.object(m.campaign.CampaignBrief, "from_dict"), \
             patch.object(m.campaign, "generate_campaign", side_effect=records), \
             patch.object(m.parity, "read_campaign", side_effect=[
                 (200, records[0]), (200, records[1]), (200, records[0]), (200, records[1])]):
            if consent and not foreign_denied:
                with self.assertRaises(RuntimeError):
                    m.verify(subjects, "key", allow_patch=consent, patch_request=write, ledger=ledger)
                self.assertEqual([c.args[2] for c in write.call_args_list], ["b", "a"])
                return
            result = m.verify(subjects, "key", allow_patch=consent, patch_request=write, ledger=ledger)
        self.assertEqual(result, {"own_patch": 2 if consent else 0,
                                  "foreign_patch_denied": 2 if consent else 0, "reservation_outbox": 2})
        self.assertEqual([c.args[2] for c in write.call_args_list], ["b", "a", "a", "b"] if consent else [])
        self.assertEqual(ledger.call_count, 4 if consent else 2)

    def test_explicit_patch(self):
        self.check(True)

    def test_readonly(self):
        self.check(False)

    def test_foreign_denial_before_own_patch(self):
        self.check(True, False)

    def test_missing_pair_stops_write(self):
        write = Mock()
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.campaign, "read_saved_pair", side_effect=RuntimeError("missing")):
            with self.assertRaises(RuntimeError):
                m.verify([], "key", allow_patch=True, patch_request=write)
        write.assert_not_called()
