"""Offline guards for the long video Look stage; no network."""
from pathlib import Path
import sys
import unittest
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import long_video_look_dev_release as rel


class LookReleaseTests(unittest.TestCase):
    def test_atomic_candidate_scope(self):
        sql, plan = rel.build_bundle()
        out = rel.release_sql(sql, [rel.LEDGER_ROW], plan["bundle_sha256"])
        self.assertLess(out.index("Reviewed history changed"), out.index("create function public.long_video_looks"))
        self.assertLess(out.index("Long video look ACL mismatch"), out.index("insert into supabase_migrations"))
        self.assertIn("LVK_COMMITTED:", out)
        for bad in (sql.replace("to authenticated;", "to anon;"),
                    sql.replace("v.discarded_at is not null", "false"),
                    sql.replace("v.status <> 'READY'", "false"),
                    sql.replace("not public.long_video_looks(v.shop_id) ? p_look", "false"),
                    sql.replace("not retail_private.has_role(v.shop_id, array['OWNER','EDITOR'])", "false"),
                    sql.replace(rel.TEST_SHOP, "00000000-0000-0000-0000-000000000000")):
            with mock.patch.object(Path, "read_text", return_value=bad), self.assertRaises(ValueError):
                rel.build_bundle()

    def test_release_requires_worker_deployment_and_disposable_sql(self):
        c = (ROOT / ".github/workflows/retail-dev-long-video-look-release.yml").read_text()
        for part in ("environment: dev", "group: rgai-dev-supabase-migration", rel.CONFIRM,
                     "retail-dev-ad-reel-azure-release.yml/runs?branch=main&head_sha=$GITHUB_SHA",
                     "tests/security/long_video_look_negative.sql"):
            self.assertIn(part, c)


if __name__ == "__main__":
    unittest.main()
