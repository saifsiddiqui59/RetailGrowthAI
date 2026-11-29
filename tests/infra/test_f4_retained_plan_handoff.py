import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import UUID
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'e2e'))
from f4_retained_campaign_execution import Subject
from f4_retained_plan_handoff import prepare_draft_pair, expected_source, run_draft_handoff, CONFIRM
from f4_retained_campaign_adapters import signed_plan_api, DurableShopPermits
from test_f4_retained_campaign_adapters import bearer, response, ORIGIN


def uid(n):
    return str(UUID(int=n))


class DraftHandoff(unittest.TestCase):
    def setUp(self):
        self.subjects = [Subject({'session': slot}, {'id': uid(i), 'owner_user_id': uid(i+10)}, slot, '2026-11-29')
                         for i, slot in ((1,'a'),(2,'b'))]
        self.contract = Mock()
        self.fixtures = self.contract.fixtures
        self.fixtures.ACCOUNTS = [('a','a@example.invalid','A'), ('b','b@example.invalid','B')]
        self.fixtures.expected_shop.side_effect = lambda slot,name,owner: next(s.shop for s in self.subjects if s.slot == slot)
        self.fixtures.verify_account.side_effect = lambda user,email,owner: owner
        self.fixtures.user_call.side_effect = self.read
        self.saved = {}
        self.rows = {}
        self.claimed = set()
        self.posts = []
        self.pair = []
        for i,s in enumerate(self.subjects):
            cid,did = uid(21+i),uid(31+i)
            self.pair.append({'campaign_id':cid,'day_id':did})
            reel = {'duration_seconds':30,'aspect_ratio':'9:16','music_asset_id':None,'cta':'Visit today',
                    'storyboard':[{'duration_seconds':30,'start_seconds':0,'overlay_text':'Visit today','asset_id':uid(41+i)}]}
            self.saved[cid] = {'id':cid,'shop_id':s.shop['id'],'status':'DRAFT','days':[{'id':did,'shop_id':s.shop['id'],'campaign_id':cid,'review_status':'DRAFT','instagram':{'reel':reel}}]}
        self.contract.read_saved_pair.return_value = self.pair
        self.contract.prepare.side_effect = lambda b,s,k,d: {'shop_id':s['id']}
        self.contract.inspect_campaign.side_effect = lambda b,s,p: {'campaign_id':self.pair[0 if b['session']=='a' else 1]['campaign_id'],'status':'DRAFT','request':p}
        self.contract.verify_saved.side_effect = lambda saved,cid,p: saved['days'][0]['id']
        self.guard = Mock(return_value=True)
        self.api = Mock(side_effect=self.plan)

    def read(self,b,path):
        if path=='/auth/v1/user':return {'identity':b['session']}
        cid=parse_qs(urlsplit(path).query)['campaign_id'][0].removeprefix('eq.')
        row=self.rows.get(cid)
        return [row] if row and row['shop_id']==self.subjects[0 if b['session']=='a' else 1].shop['id'] else []

    def claim(self,sid):
        if sid in self.claimed:return False
        self.claimed.add(sid);return True

    def campaign(self,b,o,m,p,d):
        return 200,self.saved[p.rsplit('/',1)[1]]

    def plan(self,b,o,m,p,d):
        subject=self.subjects[0 if b['session']=='a' else 1]
        if m=='POST':
            cid=p.split('/')[3];self.posts.append(cid)
            source,digest=expected_source(self.saved[cid],subject.shop['id'],cid,d['day_id'])
            row={'id':uid(61+len(self.posts)), 'shop_id':subject.shop['id'],'campaign_id':cid,
                 'proposal':source,'proposal_sha256':digest,'state':'DRAFT'}
            self.rows[cid]=row
            return 201,{'plan_id':row['id'],'shop_id':row['shop_id'],'campaign_id':cid,'proposal_sha256':digest,'status':'DRAFT'}
        pid=p.rsplit('/',1)[1]
        for row in self.rows.values():
            if row['id']==pid and row['shop_id']==subject.shop['id']:
                return 200, {**row,'plan_id':pid,'status':row['state']}
        return 404,None

    def run_pair(self,**kw):
        args=dict(api_origin=ORIGIN,consent=CONFIRM,contract=self.contract,verify_live_readiness=self.guard,
                  claim_issue=self.claim,campaign_api=self.campaign,plan_api=self.api)
        args.update(kw)
        return prepare_draft_pair(self.subjects,**args)

    def test_both_drafts_issued_once_and_recovered(self):
        result=self.run_pair()
        self.assertEqual({x['status'] for x in result.values()},{'DRAFT'})
        self.assertEqual(self.run_pair(),result)
        self.assertEqual(len(self.posts),2)
        self.assertTrue(all(c.args[2]=='GET' or c.args[3].endswith('/feature4-plans') for c in self.api.call_args_list))

    def test_no_write_without_consent_guard_or_both_saved_sources(self):
        with self.assertRaisesRegex(RuntimeError,'DRAFT_ISSUE_CONSENT_REQUIRED'):self.run_pair(consent='no')
        self.guard.return_value=False
        with self.assertRaisesRegex(RuntimeError,'LIVE_PLAN_ISSUE_NOT_PROVEN'):self.run_pair()
        self.guard.return_value=True
        self.saved[self.pair[1]['campaign_id']]['days'][0]['review_status']='APPROVED'
        with self.assertRaisesRegex(RuntimeError,'SAVED_DAY_REQUIRED'):self.run_pair()
        self.assertEqual(self.posts,[])
        self.api.assert_not_called()

    def test_lost_ack_reconciles_exact_plan_without_replay(self):
        def lost(*args):
            result=self.plan(*args)
            if args[2]=='POST':raise TimeoutError()
            return result
        self.api.side_effect=lost
        result=self.run_pair()
        self.assertEqual(len(result),2)
        self.assertEqual(len(self.posts),2)

    def test_lost_ack_without_row_consumes_permit(self):
        self.api.side_effect=TimeoutError()
        with self.assertRaisesRegex(RuntimeError,'PLAN_ISSUE_UNCERTAIN_RECONCILE_ONLY'):self.run_pair()
        self.api.reset_mock();self.api.side_effect=self.plan
        with self.assertRaisesRegex(RuntimeError,'PLAN_ISSUE_ALREADY_ATTEMPTED'):self.run_pair()
        self.api.assert_not_called()

    def test_stale_plan_or_foreign_read_cannot_pass(self):
        self.run_pair()
        row=self.rows[self.pair[0]['campaign_id']];row['proposal_sha256']='f'*64
        with self.assertRaisesRegex(RuntimeError,'PLAN_SOURCE_CHANGED'):self.run_pair()
        row['proposal_sha256']=expected_source(self.saved[row['campaign_id']],row['shop_id'],row['campaign_id'],self.pair[0]['day_id'])[1]
        def leak(*args):
            result=self.plan(*args)
            return (200,{}) if result[0]==404 else result
        self.api.side_effect=leak
        with self.assertRaisesRegex(RuntimeError,'FOREIGN_PLAN_VISIBLE'):self.run_pair()
        self.assertEqual(len(self.posts),2)

    def test_draft_and_campaign_permits_have_separate_durable_namespaces(self):
        shops=[s.shop['id'] for s in self.subjects]
        with tempfile.TemporaryDirectory() as d:
            with DurableShopPermits(d, shops) as permits:
                self.assertTrue(permits.claim(shops[0]))
            with patch('f4_retained_plan_handoff.prepare_draft_pair') as run:
                def execute(subjects, **kw):
                    self.assertTrue(kw['claim_issue'](shops[0]))
                    self.assertFalse(kw['claim_issue'](shops[0]))
                    return {'a':'DRAFT'}
                run.side_effect=execute
                self.assertEqual(run_draft_handoff(self.subjects,api_origin=ORIGIN,consent=CONFIRM,
                    permit_directory=d,verify_live_readiness=self.guard,contract=self.contract), {'a':'DRAFT'})
            with DurableShopPermits(d, shops, kind='draft-plan') as permits:
                self.assertFalse(permits.claim(shops[0]))
                self.assertTrue(permits.claim(shops[1]))

    def test_signed_transport_allows_only_draft_issue_and_read(self):
        op=Mock();op.open.return_value=response(201,b'{"status":"DRAFT"}')
        code,_=signed_plan_api(bearer(),ORIGIN,'POST','/api/campaigns/'+uid(1)+'/feature4-plans',{'day_id':uid(2)},opener=op)
        self.assertEqual(code,201)
        op.open.return_value=response()
        signed_plan_api(bearer(),ORIGIN,'GET','/api/feature4-creative-plans/'+uid(3),None,opener=op)
        op.reset_mock()
        for method,path,body in [('POST','/api/feature4-creative-plans/'+uid(3)+'/review',{}),('POST','/api/campaigns/'+uid(1)+'/feature4-plans',{'day_id':uid(2),'approved':True}),('POST','/api/campaigns/'+uid(1)+'/feature4-renders',{}),('GET','/api/feature4-creative-plans/../admin',None)]:
            with self.assertRaises(RuntimeError):signed_plan_api(bearer(),ORIGIN,method,path,body,opener=op)
        op.open.assert_not_called()

if __name__=='__main__':unittest.main()
