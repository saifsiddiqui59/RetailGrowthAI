"""Source-only tests for the protected DEV entry point; no database connection."""
import importlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts/deploy"))
m=importlib.import_module("feature7_protected_dev_release")
class Feature7ProtectedReleaseTests(unittest.TestCase):
    def test_transaction_history_and_acl(self):
        sql,plan=m.build_bundle()
        release=m.release_sql(sql,["20261022000000|base"],plan["bundle_sha256"])
        self.assertEqual(release.count("\nbegin;\n"),1)
        self.assertEqual(release.count("\ncommit;\n"),1)
        self.assertLess(release.index("Reviewed history changed"),release.index("create table retail_private.feature7_video_sources"))
        self.assertLess(release.index("F7 actor RPC ACL mismatch"),release.index("insert into supabase_migrations.schema_migrations(version,name,statements)"))
        self.assertLess(release.index("\ncommit;\n"),release.index("F7_COMMITTED:"))
    def test_target_denials(self):
        for url in ("postgresql://postgres:x@db.foreign.supabase.co:5432/postgres",
                    "postgresql://postgres:x@db."+m.DEV_PROJECT+".supabase.co:6543/postgres",
                    "postgresql://postgres:x@db."+m.DEV_PROJECT+".supabase.co:5432/postgres?sslmode=disable"):
            with self.subTest(url=url),self.assertRaises(ValueError):
                m.pg_environment(url)
        env=m.pg_environment("postgresql://postgres:x@db."+m.DEV_PROJECT+".supabase.co:5432/postgres")
        self.assertEqual(env["PGSSLMODE"],"verify-full")
        self.assertEqual(env["PGPASSWORD"],"x")
    def test_unreviewed_apply_never_connects(self):
        with patch.dict(m.os.environ,{},clear=True),patch.object(m,"psql") as call:
            with self.assertRaises(ValueError):
                m.main(["--apply"])
            call.assert_not_called()
    def test_history_validation(self):
        self.assertEqual(m.parse_history("20261022000000|base\n"),["20261022000000|base"])
        for raw in ("","20261022000000|base\n20261022000000|duplicate","20261022000000|bad name"):
            with self.assertRaises(ValueError):
                m.parse_history(raw)
