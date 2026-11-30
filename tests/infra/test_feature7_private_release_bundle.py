"""Validate the real F7 release bundle without applying hosted SQL."""
import importlib.util
from pathlib import Path
import hashlib
import re
import unittest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("f7_release",ROOT/"scripts/deploy/feature7_private_release_bundle.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
class Feature7ReleaseBundleTests(unittest.TestCase):
    def test_exact_pair_single_transaction(self):
        sql,manifest=m.build_bundle(ROOT)
        self.assertEqual(len(manifest["files"]),2)
        self.assertFalse(manifest["hosted_deployed"])
        self.assertEqual(manifest["expected_dev_project"],"jeearzffnjbvghwjjjrf")
        self.assertEqual(hashlib.sha256(sql.encode()).hexdigest(),manifest["bundle_sha256"])
        self.assertEqual(len(re.findall(r"(?im)^begin;\s*$",sql)),1)
        self.assertEqual(len(re.findall(r"(?im)^commit;\s*$",sql)),1)
        self.assertLess(sql.index("pg_advisory_xact_lock"),sql.index("create table retail_private.feature7_video_sources"))
        self.assertLess(sql.index("create table retail_private.feature7_video_sources"),sql.index("create table retail_private.feature7_upload_rights"))
        self.assertIn("already/partially installed",sql)
        for entry in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT/entry["path"]).read_bytes()).hexdigest(),entry["sha256"])
    def test_reject_wrong_project(self):
        with self.assertRaises(SystemExit):
            m.main(["--project-ref","wrong"])
