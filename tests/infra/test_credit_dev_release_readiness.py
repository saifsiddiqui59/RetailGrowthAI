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
if __name__=="__main__": unittest.main()
