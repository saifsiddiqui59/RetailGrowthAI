import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts/ops"))
import credit_dev_test_pilot as p

SHOP="fc000000-0000-4000-8000-000000000011"
OWNER="fc000000-0000-4000-8000-000000000001"
class Pilot(unittest.TestCase):
    def test_gate_scope(self):
        e={"GITHUB_REPOSITORY":"saifsiddiqui59/RetailGrowthAI","GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch","CREDIT_PILOT_SHOP":SHOP,"CREDIT_PILOT_OWNER":OWNER}
        with self.assertRaises(ValueError): p.scope(e)
        e.update(CREDIT_APPROVED_SHOP=SHOP,CREDIT_APPROVED_OWNER=OWNER)
        self.assertEqual(p.scope(e),(SHOP,OWNER))
        with self.assertRaises(ValueError): p.activation_gate(e)
        e.update(CREDIT_PILOT_CONFIRM="YES-CREDIT-DEV-PILOT",CREDIT_REVIEWED_SHA="a"*40,GITHUB_SHA="a"*40,CREDIT_VERIFIED_RUNTIME_SHA="a"*40,CREDIT_RUNTIME_RECEIPT="reviewed-runtime-receipt")
        p.activation_gate(e)
    def test_sql_no_reset_no_global_change(self):
        sql=p.pilot_sql(SHOP,OWNER,"enable","-- receipt fence")
        self.assertIn("for update",sql)
        self.assertIn("1000,1000",sql)
        self.assertIn("no reset or reactivation",sql)
        self.assertIn("Native motion/edit must remain off",sql)
        self.assertNotIn("update retail_private.credit_wallets",sql)
        self.assertNotIn("credit_plan_allowances",sql)
        self.assertNotIn("insert into retail_private.feature57_controls",sql)
        self.assertIn("reconciles",p.pilot_sql(SHOP,OWNER,"status"))
        self.assertNotIn("delete",p.pilot_sql(SHOP,OWNER,"disable").lower().replace("deleted_at",""))
    def test_reject_bad_uuid(self):
        with self.assertRaises(ValueError): p.pilot_sql("evil",OWNER,"enable")
if __name__=="__main__": unittest.main()
