"""Offline regression for the HNS response variants; no Azure calls."""
import unittest
from upload_adls import storage_mode

class StorageModeTests(unittest.TestCase):
    def test_hns_true(self):
        self.assertEqual(storage_mode(True,False),"ADLS_GEN2")
        self.assertEqual(storage_mode(True,True),"ADLS_GEN2")
    def test_hns_false(self):
        self.assertEqual(storage_mode(False,True),"STANDARD_BLOB")
    def test_hns_missing_or_null(self):
        self.assertEqual(storage_mode({}.get("isHnsEnabled"),True),"BLOB_HNS_UNREPORTED")
        self.assertEqual(storage_mode(None,True),"BLOB_HNS_UNREPORTED")
    def test_blob_requires_explicit_permission(self):
        for value in (False,None):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                storage_mode(value,False)
    def test_malformed_values_fail_closed(self):
        for value in ("false","true",0,1,[],{}):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                storage_mode(value,True)

if __name__=="__main__":
    unittest.main()
