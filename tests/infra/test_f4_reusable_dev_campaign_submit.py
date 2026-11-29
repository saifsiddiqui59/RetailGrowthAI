"""Offline tests for the one-shot retained campaign submission contract."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import f4_reusable_dev_campaign_submit as s


class SubmitPair(unittest.TestCase):
    def setUp(self):
        self.shops = [
            s.campaign.fixtures.expected_shop("a", "Synthetic Boutique A",
                "11111111-1111-4111-8111-111111111111"),
            s.campaign.fixtures.expected_shop("b", "Synthetic Boutique B",
                "22222222-2222-4222-8222-222222222222"),
        ]
        self.ids = ["33333333-3333-4333-8333-333333333333",
                    "44444444-4444-4444-8444-444444444444"]
        self.subjects = [({"session": i}, shop, slot, "2026-11-29")
                         for i, (shop, slot) in enumerate(zip(self.shops, "ab"))]
        self.payloads = [{"shop_id": shop["id"], "start_date": "2026-11-29"}
                         for shop in self.shops]
        self.rows = [{"campaign_id": cid, "status": "PLANNING", "request": payload}
                     for cid, payload in zip(self.ids, self.payloads)]
        self.authorize = Mock()
        self.post = Mock(side_effect=lambda bearer, _: (
            202, {"campaign_id": self.ids[bearer["session"]], "status": "PLANNING"}))
        self.prepare = patch.object(s.campaign, "prepare", side_effect=self.payloads).start()
        self.read = patch.object(s.campaign, "inspect_campaign").start()
        self.foreign = patch.object(s.campaign.fixtures, "read_shop", return_value=[]).start()
        self.addCleanup(patch.stopall)

    def run_batch(self):
        return s.submit_pair_once(self.subjects, authorize_new=self.authorize,
                                  post_campaign=self.post)

    def test_both_missing_then_exact_persisted_ack(self):
        self.read.side_effect = [None, None, None, self.rows[0], None, self.rows[1]]
        self.assertEqual(self.run_batch(), self.rows)
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(self.authorize.call_count, 2)
        self.assertEqual(self.foreign.call_count, 2)

    def test_existing_pair_never_posts_or_requires_new_grant(self):
        self.read.side_effect = self.rows
        self.assertEqual(self.run_batch(), self.rows)
        self.post.assert_not_called()
        self.authorize.assert_not_called()

    def test_recover_a_submit_only_b(self):
        self.read.side_effect = [self.rows[0], None, None, self.rows[1]]
        self.assertEqual(self.run_batch(), self.rows)
        self.post.assert_called_once_with(self.subjects[1][0], self.payloads[1])
        self.authorize.assert_called_once_with("b", self.shops[1], self.payloads[1])

    def test_missing_readiness_aborts_without_post(self):
        self.read.side_effect = [None, None]
        self.authorize.side_effect = RuntimeError("NOT_READY")
        with self.assertRaisesRegex(RuntimeError, "NOT_READY"):
            self.run_batch()
        self.post.assert_not_called()

    def test_foreign_scope_aborts_both(self):
        self.read.side_effect = [None, None]
        self.foreign.return_value = [self.shops[1]]
        with self.assertRaisesRegex(RuntimeError, "FOREIGN_SHOP_VISIBLE"):
            self.run_batch()
        self.post.assert_not_called()
        self.authorize.assert_not_called()

    def test_inventory_race_aborts_without_post(self):
        self.read.side_effect = [None, None, self.rows[0]]
        with self.assertRaisesRegex(RuntimeError, "CAMPAIGN_INVENTORY_CHANGED"):
            self.run_batch()
        self.post.assert_not_called()

    def test_uncertain_post_aborts_before_second_shop(self):
        self.read.side_effect = [None, None, None]
        self.post.side_effect = TimeoutError("uncertain")
        with self.assertRaises(TimeoutError):
            self.run_batch()
        self.post.assert_called_once()
        self.authorize.assert_called_once()

    def test_bad_ack_aborts_before_second_shop(self):
        self.read.side_effect = [None, None, None]
        self.post.side_effect = None
        self.post.return_value = (503, {"error": "QUEUE_UNAVAILABLE"})
        with self.assertRaisesRegex(RuntimeError, "CAMPAIGN_ACK_UNVERIFIED"):
            self.run_batch()
        self.post.assert_called_once()

    def test_unpersisted_ack_aborts_before_second_shop(self):
        self.read.side_effect = [None, None, None, None]
        with self.assertRaisesRegex(RuntimeError, "CAMPAIGN_ACK_NOT_PERSISTED"):
            self.run_batch()
        self.post.assert_called_once()

    def test_distinct_subjects_required(self):
        self.subjects[1] = (self.subjects[0][0], *self.subjects[1][1:])
        with self.assertRaisesRegex(RuntimeError, "DISTINCT_SIGNED_SESSIONS_REQUIRED"):
            self.run_batch()
        self.prepare.assert_not_called()
        self.post.assert_not_called()
