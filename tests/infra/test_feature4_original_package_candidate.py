"""Offline tests for ETag-bound candidate package evidence; no Azure calls."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature4_original_package_candidate as c
from feature4_original_package_inventory import DEV_SITE, DEV_RG, STORAGE, Denied

SUB = "11111111-2222-3333-4444-555555555555"

def site():
    return {"id": f"/subscriptions/{SUB}/resourceGroups/{DEV_RG}/providers/Microsoft.Web/sites/{DEV_SITE}",
            "name": DEV_SITE, "tags": {"app": "retailgrowthai", "environment": "dev"},
            "properties": {"functionAppConfig": {"deployment": {"storage": {
                "type": "blobContainer", "value": f"https://{STORAGE}.blob.core.windows.net/app-package-test"}}}}}

class CandidatePackage(unittest.TestCase):
    def test_exact_container_and_blob_identity(self):
        self.assertEqual(c.container(site(), SUB), "app-package-test")
        for value in ("https://foreign.example/app-package-test",
                      f"https://{STORAGE}.blob.core.windows.net/other/path",
                      f"https://{STORAGE}.blob.core.windows.net/app-package-test?sas=secret"):
            s = site()
            s["properties"]["functionAppConfig"]["deployment"]["storage"]["value"] = value
            with self.assertRaises(Denied):
                c.container(s, SUB)
        self.assertEqual(c.identity({"name": c.BLOB, "properties": {
            "contentLength": 1024, "etag": '"0xABC"'}}), (1024, '"0xABC"'))
        for size in (0, c.MAX_ZIP + 1, True):
            with self.assertRaises(Denied):
                c.identity({"name": c.BLOB, "properties": {"contentLength": size, "etag": "0xABC"}})

    def test_candidate_hash_and_no_restore_grant(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "package.zip"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("host.json", "{}")
                z.writestr("function_app.py", "@app.route(route='one')\ndef handler(req): pass\n")
                z.writestr("planning_worker.py", "retained_fixture_enabled = False")
            got = c.inspect_zip(p, [{"name": DEV_SITE + "/handler"}])
            self.assertTrue(got["candidate_index_matches_live"])
            self.assertTrue(got["candidate_retained_planner_source_marker"])
            self.assertFalse(got["candidate_legacy_bindings_match"])
            self.assertRegex(got["candidate_sha256"], r"^[0-9a-f]{64}$")
            for k in ("active_package_proved", "restore_proved", "mutation_permitted"):
                self.assertFalse(got[k])
            self.assertFalse(c.inspect_zip(p, [{"name": DEV_SITE + "/other"}])["candidate_index_matches_live"])

    def test_conditional_download_and_changed_etag_fail(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "original.json").write_text(json.dumps(site()))
            calls = []
            def cli(*args):
                calls.append(args)
                self.assertIn("--auth-mode", args)
                self.assertIn("login", args)
                if args[:3] == ("storage", "blob", "download"):
                    self.assertEqual(args[args.index("--if-match")+1], "0xABC")
                    Path(args[args.index("--file")+1]).write_bytes(b"abc")
                    return None
                return {"name": c.BLOB, "properties": {"contentLength": 3,
                        "etag": "0xABC" if len(calls) == 1 else "0xDEF"}}
            with self.assertRaisesRegex(Denied, "blob-changed"):
                c.run(root, SUB, cli=cli)
            self.assertEqual(len(calls), 3)
            self.assertEqual(list(root.glob("f4-package-*")), [])

if __name__ == "__main__":
    unittest.main()
