"""Offline integration of the local signed campaign runner wiring."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import UUID
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'e2e'))
import f4_retained_campaign_runner as r
from f4_retained_campaign_adapters import PUBLIC

class Runner(unittest.TestCase):
    def setUp(self):
        self.contract = Mock()
        f = self.contract.fixtures
        f.ACCOUNTS = [('a','a@example.invalid','A'), ('b','b@example.invalid','B')]
        f.helper.PUBLIC = PUBLIC
        def shop(slot,name,owner):
            return {'id':str(UUID(int=1 if slot=='a' else 2)), 'owner_user_id':owner,'name':name}
        f.expected_shop.side_effect = shop
        self.subjects = [r.Subject({'apikey':PUBLIC,'Authorization':'Bearer mock-'+slot},
            shop(slot,name,str(UUID(int=i+10))),slot,'2026-11-29')
            for i,(slot,email,name) in enumerate(f.ACCOUNTS)]
        f.verify_account.side_effect = lambda user,email,owner:owner
        f.read_shop.return_value = []
    def test_real_adapter_and_durable_permit_are_bound(self):
        with tempfile.TemporaryDirectory() as d, patch.object(r,'execute_pair') as run:
            def execute(subjects, **kw):
                self.assertEqual(kw['signed_api'],r.signed_api)
                self.assertTrue(kw['claim_submission'](subjects[0].shop['id']))
                self.assertFalse(kw['claim_submission'](subjects[0].shop['id']))
                return {'a':'verified','b':'verified'}
            run.side_effect = execute
            out = r.run_retained_campaigns(self.subjects, api_origin='fixture',permit_directory=d,
                verify_live_readiness=lambda _:False,contract=self.contract)
            self.assertEqual(out,{'a':'verified','b':'verified'})
            self.assertEqual(self.contract.fixtures.user_call.call_count,2)
    def test_reject_cross_tenant_read_before_execution(self):
        self.contract.fixtures.read_shop.return_value = [{'id':'foreign'}]
        with tempfile.TemporaryDirectory() as d, patch.object(r,'execute_pair') as run:
            with self.assertRaisesRegex(RuntimeError,'FOREIGN_SHOP_VISIBLE'):
                r.run_retained_campaigns(self.subjects,api_origin='fixture',permit_directory=d,
                    verify_live_readiness=lambda _:True,contract=self.contract)
            run.assert_not_called()
    def test_wrong_owner_refused(self):
        self.contract.fixtures.verify_account.side_effect = None
        self.contract.fixtures.verify_account.return_value = 'wrong'
        with tempfile.TemporaryDirectory() as d, patch.object(r,'execute_pair') as run:
            with self.assertRaisesRegex(RuntimeError,'RETAINED_OWNER_MISMATCH'):
                r.run_retained_campaigns(self.subjects,api_origin='fixture',permit_directory=d,
                    verify_live_readiness=lambda _:True,contract=self.contract)
            run.assert_not_called()
