"""Offline tests for the protected retained Y1 denial/media runner."""
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import p0249_y1_denial_media_runner as m

SHA = "a" * 40
ENV = {"RGAI_P0249_DENIAL_MEDIA_CONFIRM": m.CONFIRM,
       "RGAI_REVIEWED_MAIN_SHA": SHA, "GITHUB_SHA": SHA}
EXISTING = {email: str(i) for i, (_, email, _) in enumerate(m.fixtures.ACCOUNTS)}
API = {"signed_missing_private": 8, "invalid_write_denied": 8}
MEDIA = {"owned": 2, "foreign_denied": 2}


class RunnerTests(unittest.TestCase):
    def test_wrong_confirm_or_sha_no_admin_access(self):
        for env in ({}, {**ENV, "RGAI_REVIEWED_MAIN_SHA": "b" * 40},
                    {**ENV, "RGAI_P0249_DENIAL_MEDIA_CONFIRM": "YES-P0249-DEV-RETAINED-AUTH-ONLY"}):
            with patch.object(m.fixtures, "preflight") as pre:
                with self.assertRaises(RuntimeError):
                    m.run(env)
                pre.assert_not_called()

    def test_incomplete_pair_does_not_rotate(self):
        with patch.object(m.fixtures, "preflight", return_value="key"), \
             patch.object(m.fixtures, "inventory", return_value={}), \
             patch.object(m.fixtures, "admin") as admin:
            with self.assertRaises(RuntimeError):
                m.run(ENV)
            admin.assert_not_called()

    def test_two_rotations_only_and_cleanup_on_failure(self):
        for failure in (False, True):
            with patch.object(m.fixtures, "preflight", return_value="key"), \
                 patch.object(m.fixtures, "inventory", return_value=EXISTING), \
                 patch.object(m.fixtures, "admin") as admin, \
                 patch.object(m.fixtures, "verify_account"), \
                 patch.object(m.fixtures, "sign_in", side_effect=[{"a": 1}, {"b": 2}]), \
                 patch.object(m.fixtures, "expected_shop", return_value={}), \
                 patch.object(m.denials, "validate_subjects"), \
                 patch.object(m.denials, "verify_denials", return_value=API), \
                 patch.object(m, "verify_media", return_value=MEDIA,
                              side_effect=RuntimeError("test") if failure else None), \
                 patch.object(m.fixtures, "user_call") as logout:
                if failure:
                    with self.assertRaises(RuntimeError):
                        m.run(ENV)
                else:
                    with redirect_stdout(StringIO()) as out:
                        self.assertEqual(m.run(ENV), {"api": API, "storage": MEDIA})
                    self.assertEqual(out.getvalue(), "")
                writes = [c for c in admin.call_args_list if "method" in c.kwargs]
                self.assertEqual(len(writes), 2)
                self.assertEqual({c.args[1] for c in writes}, {"/" + uid for uid in EXISTING.values()})
                self.assertTrue(all(c.kwargs["method"] == "PUT" for c in writes))
                self.assertEqual(logout.call_count, 2)

    def test_media_readback_and_foreign_denial(self):
        owners = ["11111111-1111-4111-8111-111111111111",
                  "22222222-2222-4222-8222-222222222222"]
        shops = [m.fixtures.expected_shop(slot, name, uid)
                 for (slot, _, name), uid in zip(m.fixtures.ACCOUNTS, owners)]
        subjects = [({"slot": i}, shop, slot, None)
                    for i, (shop, (slot, _, _)) in enumerate(zip(shops, m.fixtures.ACCOUNTS))]
        expected = [m.media.expected_metadata(shop) for shop in shops]
        def metadata(bearer, row):
            return [{"id": owners[bearer["slot"]], **row}] if row == expected[bearer["slot"]] else []
        def storage(bearer, path):
            i = bearer["slot"]
            return (200, m.media.png("ab"[i])) if path == expected[i]["object_path"] else (403, b"")
        with patch.object(m.media, "metadata", side_effect=metadata), \
             patch.object(m.media, "storage", side_effect=storage) as read:
            self.assertEqual(m.verify_media(subjects), MEDIA)
            self.assertEqual(read.call_count, 4)
            self.assertTrue(all(len(c.args) == 2 and not c.kwargs for c in read.call_args_list))
        with patch.object(m.media, "metadata", side_effect=metadata), \
             patch.object(m.media, "storage", return_value=(200, b"foreign")):
            with self.assertRaises(RuntimeError):
                m.verify_media(subjects)
