"""Offline-only orchestration tests, no Azure/Supabase requests."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
from uuid import UUID
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'e2e'))
import f4_retained_campaign_execution as runner


def uid(i):
    return str(UUID(int=i))


class ExecutionContract(unittest.TestCase):
    def setUp(self):
        self.subjects = [runner.Subject({'session': str(i)}, {'id':uid(i), 'owner_user_id':uid(i+2)}, slot, '2026-11-29')
                         for i, slot in ((1,'a'), (2,'b'))]
        self.rows = {}
        self.claimed = set()
        self.posts = []
        self.now = 0
        self.guard = Mock(return_value=True)
        self.contract = Mock()
        self.contract.prepare.side_effect = lambda b,s,k,d: {'shop_id':s['id'], 'start_date':d}
        self.contract.inspect_campaign.side_effect = lambda b,s,p: self.rows.get(s['id'])
        self.contract.read_saved_pair.side_effect = lambda subjects: [
            {'campaign_id':self.rows[s['id']]['campaign_id'], 'day_id':uid(i+30)}
            for i, (_,s,_,_) in enumerate(subjects)]
        self.api = Mock(side_effect=self.api_call)
        self.claim = Mock(side_effect=self.claim_once)

    def claim_once(self, sid):
        if sid in self.claimed:
            return False
        self.claimed.add(sid)
        return True

    def api_call(self, bearer, origin, method, path, payload):
        if method == 'POST':
            self.posts.append(payload['shop_id'])
            cid = uid(10 + len(self.posts))
            self.rows[payload['shop_id']] = {'campaign_id':cid, 'status':'DRAFT', 'request':payload}
            return 202, {'campaign_id':cid, 'status':'PLANNING'}
        return 200, {'id':path.rsplit('/',1)[1], 'status':'DRAFT'}

    def run_pair(self, **kw):
        def wait(seconds): self.now += seconds
        args = dict(api_origin='https://rgai-dev-functions-d4e5ddbd.azurewebsites.net', contract=self.contract,
                    verify_live_readiness=self.guard, claim_submission=self.claim, signed_api=self.api,
                    timeout=10, interval=1, clock=lambda:self.now, wait=wait)
        args.update(kw)
        return runner.execute_pair(self.subjects, **args)

    def test_two_shop_drafts_and_handoff(self):
        result = self.run_pair()
        self.assertEqual(set(result), {'a','b'})
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(self.contract.verify_saved.call_count, 2)
        self.assertEqual(self.contract.read_saved_pair.call_count, 1)
        self.assertEqual(self.run_pair(), result)
        self.assertEqual(len(self.posts), 2)

    def test_proof_denied_before_any_post(self):
        self.guard.return_value = False
        with self.assertRaisesRegex(RuntimeError, 'LIVE_RELEASE_NOT_PROVEN'):
            self.run_pair()
        self.api.assert_not_called()
        self.claim.assert_not_called()

    def test_lost_ack_not_retried(self):
        self.api.side_effect = TimeoutError('private response')
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCERTAIN_RECONCILE_ONLY'):
            self.run_pair()
        self.api.assert_called_once()
        self.api.reset_mock()
        self.api.side_effect = self.api_call
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_ALREADY_ATTEMPTED'):
            self.run_pair()
        self.api.assert_not_called()

    def test_recover_after_ack_lost_but_row_persisted(self):
        def uncertain(*args):
            self.api_call(*args)
            raise TimeoutError()
        self.api.side_effect = uncertain
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCERTAIN'):
            self.run_pair()
        self.api.side_effect = self.api_call
        self.run_pair()
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(len(set(self.posts)), 2)

    def test_foreign_origin_denied(self):
        with self.assertRaisesRegex(RuntimeError, 'UNTRUSTED_DEV_API'):
            self.run_pair(api_origin='https://foreign.example')
        self.api.assert_not_called()

    def test_both_preflight_before_submit(self):
        self.contract.prepare.side_effect = [ {'shop_id':uid(1)}, RuntimeError('OWNED_MEDIA_MISMATCH') ]
        with self.assertRaisesRegex(RuntimeError, 'OWNED_MEDIA_MISMATCH'):
            self.run_pair()
        self.api.assert_not_called()

    def test_planning_timeout_without_resubmit(self):
        def planning(*args):
            result = self.api_call(*args)
            if args[2]=='POST': self.rows[args[4]['shop_id']]['status']='PLANNING'
            return result
        self.api.side_effect = planning
        with self.assertRaisesRegex(RuntimeError, 'CAMPAIGN_POLL_TIMEOUT'):
            self.run_pair()
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(self.now, 10)

    def test_foreign_rls_denial_required(self):
        self.contract.read_saved_pair.side_effect = RuntimeError('FOREIGN_CAMPAIGN_OR_DAY_VISIBLE')
        with self.assertRaisesRegex(RuntimeError, 'FOREIGN_CAMPAIGN_OR_DAY_VISIBLE'):
            self.run_pair()

if __name__ == '__main__':
    unittest.main()
