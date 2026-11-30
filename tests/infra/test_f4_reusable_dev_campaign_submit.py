"""Offline tests for the one-shot retained campaign submission contract."""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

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

    def test_serial_settlement_precedes_next_guard_and_post(self):
        drafts = [{**row, "status": "DRAFT"} for row in self.rows]
        self.read.side_effect = [None, None, None, self.rows[0], drafts[0],
                                 None, self.rows[1], drafts[1]]
        self.authorize.side_effect = lambda slot, *_: (
            self.assertEqual(self.read.call_count, 5) if slot == "b" else None)
        result = s.submit_pair_once(self.subjects, authorize_new=self.authorize,
                                    post_campaign=self.post, serial_settlement=True)
        self.assertEqual(result, drafts)
        self.assertEqual(self.post.call_count, 2)

    def test_serial_settlement_failure_prevents_second_post(self):
        self.read.side_effect = [None, None, None, self.rows[0], None]
        with self.assertRaisesRegex(RuntimeError, "SUBMITTED_CAMPAIGN_CHANGED"):
            s.submit_pair_once(self.subjects, authorize_new=self.authorize,
                               post_campaign=self.post, serial_settlement=True)
        self.post.assert_called_once()
        self.authorize.assert_called_once()

    def test_serial_settles_existing_planning_before_missing_shop(self):
        drafts = [{**row, "status": "DRAFT"} for row in self.rows]
        self.read.side_effect = [self.rows[0], None, drafts[0],
                                 None, self.rows[1], drafts[1]]
        self.authorize.side_effect = lambda *_: self.assertEqual(self.read.call_count, 3)
        result = s.submit_pair_once(self.subjects, authorize_new=self.authorize,
                                    post_campaign=self.post, serial_settlement=True)
        self.assertEqual(result, drafts)
        self.post.assert_called_once_with(self.subjects[1][0], self.payloads[1])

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


class SignedY1Acceptance(unittest.TestCase):
    def setUp(self):
        self.shops = [s.campaign.fixtures.expected_shop(slot, name, uid)
                      for (slot, _, name), uid in zip(s.campaign.fixtures.ACCOUNTS, [
                          "11111111-1111-4111-8111-111111111111",
                          "22222222-2222-4222-8222-222222222222"])]
        self.subjects = [({"session": i}, shop, slot, "2026-11-29")
                         for i, (shop, slot) in enumerate(zip(self.shops, "ab"))]
        self.ids = ["33333333-3333-4333-8333-333333333333",
                    "44444444-4444-4444-8444-444444444444"]
        self.payloads = [{"shop_id": shop["id"], "brief": s.campaign.BRIEF,
                          "duration_days": 7, "start_date": "2026-11-29",
                          "timezone": "Asia/Kolkata", "language": "en-IN",
                          "platforms": ["linkedin", "instagram"],
                          "media_asset_ids": ["55555555-5555-4555-8555-555555555555"],
                          "offer": None} for shop in self.shops]
        self.submitted = [{"campaign_id": cid, "status": "PLANNING", "request": payload}
                          for cid, payload in zip(self.ids, self.payloads)]
        self.drafts = [{**row, "status": "DRAFT"} for row in self.submitted]
        self.expected = [s.campaign.generate_campaign(
            s.campaign.CampaignBrief.from_dict(p), campaign_id=cid)
            for p, cid in zip(self.payloads, self.ids)]
        self.pair = [{"campaign_id": row["id"], "day_id": row["days"][0]["id"]}
                     for row in self.expected]
        self.tokens = ["aaa.bbb.ccc", "ddd.eee.fff"]

    def response(self, *, url=None, marked=True, body=b'{"status":"PLANNING"}'):
        res = MagicMock()
        res.__enter__.return_value = res
        res.geturl.return_value = url or s.parity.ORIGINS[1] + "/api/campaigns"
        res.headers = {"X-Request-ID": "test"} if marked else {}
        res.code = 202
        res.read.return_value = body
        return res

    def test_transport_fixed_signed_post_and_no_retry(self):
        with patch.object(s.campaign.fixtures.helper.NO_REDIRECT_OPENER, "open",
                          return_value=self.response()) as send:
            self.assertEqual(s.post_y1_once(self.tokens[0], self.payloads[0]),
                             (202, {"status": "PLANNING"}))
            send.assert_called_once()
            req = send.call_args.args[0]
            self.assertEqual(req.full_url, s.parity.ORIGINS[1] + "/api/campaigns")
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Authorization"), "Bearer " + self.tokens[0])
            self.assertIsNone(req.get_header("Apikey"))

    def test_transport_rejects_redirect_unmarked_and_oversize(self):
        for response, error in (
            (self.response(url="https://example.invalid/api/campaigns"), "HOSTED_REDIRECT_REFUSED"),
            (self.response(marked=False), "HOSTED_REQUEST_MARKER_MISSING"),
            (self.response(body=b"x" * (s.parity.MAX_BODY + 1)), "HOSTED_RESPONSE_BOUND_EXCEEDED"),
        ):
            with patch.object(s.campaign.fixtures.helper.NO_REDIRECT_OPENER, "open",
                              return_value=response) as send:
                with self.assertRaisesRegex(RuntimeError, error):
                    s.post_y1_once(self.tokens[0], self.payloads[0])
                send.assert_called_once()

    def test_transport_lost_ack_not_retried(self):
        with patch.object(s.campaign.fixtures.helper.NO_REDIRECT_OPENER, "open",
                          side_effect=TimeoutError) as send:
            with self.assertRaises(TimeoutError):
                s.post_y1_once(self.tokens[0], self.payloads[0])
            send.assert_called_once()

    def signed_reads(self):
        result = []
        for expected in self.expected:
            result.extend([(200, expected), (404, {"error": "NOT_FOUND"}),
                           (401, {"error": "UNAUTHORIZED"}),
                           (401, {"error": "UNAUTHORIZED"})])
        return result

    def test_polls_without_reposting_and_accepts_eight_signed_checks(self):
        clock = Mock(return_value=0)
        sleep = Mock()
        with patch.object(s.campaign, "inspect_campaign",
                          side_effect=self.submitted + self.drafts) as inspect, \
             patch.object(s.campaign, "read_saved_pair", return_value=self.pair), \
             patch.object(s.parity, "bearer_token", side_effect=self.tokens), \
             patch.object(s.parity, "read_campaign", side_effect=self.signed_reads()) as read, \
             patch.object(s, "post_y1_once") as post:
            self.assertEqual(s.accept_y1_pair(self.subjects, self.submitted,
                             now=clock, sleep=sleep), self.pair)
            self.assertEqual(inspect.call_count, 4)
            sleep.assert_called_once_with(3)
            self.assertEqual(read.call_count, 8)
            for call in read.call_args_list:
                self.assertEqual(call.args[0], s.parity.ORIGINS[1])
            post.assert_not_called()

    def test_foreign_y1_leak_fails(self):
        replies = self.signed_reads()
        replies[1] = (200, self.expected[1])
        with patch.object(s.campaign, "inspect_campaign", side_effect=self.drafts), \
             patch.object(s.campaign, "read_saved_pair", return_value=self.pair), \
             patch.object(s.parity, "bearer_token", side_effect=self.tokens), \
             patch.object(s.parity, "read_campaign", side_effect=replies):
            with self.assertRaisesRegex(RuntimeError, "SIGNED_Y1_CAMPAIGN_ACCEPTANCE_FAILED"):
                s.accept_y1_pair(self.subjects, self.submitted)

    def test_deadline_fails_without_write(self):
        with patch.object(s.campaign, "inspect_campaign") as read, \
             patch.object(s, "post_y1_once") as post:
            with self.assertRaisesRegex(RuntimeError, "SAVED_CAMPAIGN_POLL_TIMEOUT"):
                s.accept_y1_pair(self.subjects, self.submitted, timeout_seconds=1,
                                 now=Mock(side_effect=[0, 1]))
            read.assert_not_called()
            post.assert_not_called()

    def test_signed_runner_uses_existing_submit_and_acceptance(self):
        grant = Mock()
        def submit(subjects, *, authorize_new, post_campaign, serial_settlement=False):
            self.assertTrue(serial_settlement)
            self.assertIs(authorize_new, grant)
            self.assertEqual(subjects, self.subjects)
            post_campaign(subjects[0][0], self.payloads[0])
            return self.submitted
        with patch.object(s.parity, "bearer_token", side_effect=self.tokens + self.tokens[:1]), \
             patch.object(s, "post_y1_once") as post, \
             patch.object(s, "submit_pair_once", side_effect=submit), \
             patch.object(s, "accept_y1_pair", return_value=self.pair) as accept:
            self.assertEqual(s.run_signed_pair(self.subjects, authorize_new=grant), self.pair)
            post.assert_called_once_with(self.tokens[0], self.payloads[0])
            accept.assert_called_once_with(self.subjects, self.submitted)
