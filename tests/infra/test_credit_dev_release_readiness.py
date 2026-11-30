import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts/ops"))
import credit_dev_release_readiness as release
import credit_dev_protected_release as protected

class Readiness(unittest.TestCase):
    def test_manifest_order_and_missing_f5(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in release.BASE:
                p=root/name; p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text("begin; select 1; commit;")
            a,items=release.bundle(root)
            self.assertFalse(a["complete"])
            self.assertEqual(a["missing"],[release.F5])
            self.assertEqual([x["path"] for x in items],list(release.BASE))
            (root/release.F5).write_text("begin; select 2; commit;")
            b,_=release.bundle(root)
            self.assertTrue(b["complete"])
            self.assertNotEqual(a["bundle_sha256"],b["bundle_sha256"])
            self.assertFalse(b["authorized"])
    def test_bad_preflight_and_destructive_candidate(self):
        with self.assertRaises(ValueError): release.assert_precheck('{"exists":false}')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=root/release.BASE[0]; p.parent.mkdir(parents=True)
            p.write_text("begin; drop table public.shops; commit;")
            with self.assertRaises(ValueError): release.bundle(root)
    def test_local_guard(self):
        with patch.dict(os.environ,{"PGHOST":"foreign","RETAIL_DISPOSABLE_POSTGRES":"1"},clear=True):
            with self.assertRaises(ValueError): release.local_env()
    def test_hostile_target_denied(self):
        with self.assertRaises(ValueError): release.pg_environment("postgresql://postgres:fake@db.foreign.supabase.co:5432/postgres")
    def test_protected_gate(self):
        e={"GITHUB_REPOSITORY":"saifsiddiqui59/RetailGrowthAI","GITHUB_REF":"refs/heads/main",
           "GITHUB_EVENT_NAME":"workflow_dispatch","CREDIT_CONFIRM":"YES-CREDIT-DEV-SCHEMA",
           "CREDIT_MAIN_SHA":"a"*40,"GITHUB_SHA":"a"*40,"CREDIT_BUNDLE_SHA":"b"*64,
           "CREDIT_HISTORY_SHA":"c"*64,"CREDIT_BACKUP_REF":"verified-backup-reference"}
        with self.assertRaises(ValueError): protected.gate(e,"b"*64)
        e["CREDIT_VERIFIED_BACKUP_REF"]=e["CREDIT_BACKUP_REF"]
        protected.gate(e,"b"*64)
        with self.assertRaises(ValueError): protected.gate(e,"d"*64)
    def test_atomic_history_receipt_and_f7_predecessor(self):
        entries=[{"path":"fixture","sha256":"a"*64,"body":"select 1;"}]
        sql=protected.release_sql(entries,["20261022000000|base"],True,"select 2;")
        self.assertLess(sql.index("Reviewed history changed"),sql.index("select 1;"))
        self.assertLess(sql.index("F7 predecessor receipt differs"),sql.index("select 1;"))
        self.assertLess(sql.index("Install must not opt in"),sql.index("insert into supabase_migrations.schema_migrations"))
        self.assertIn("required public.feature7_private_reviews",sql)
        self.assertNotIn("absent public.feature7_private_reviews",sql)
if __name__=="__main__": unittest.main()
