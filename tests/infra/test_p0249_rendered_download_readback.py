"""Synthetic private output fences; no real storage requests."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / "e2e"), str(ROOT / "ai-agents" / "src")]
import p0249_rendered_download_readback as m

SID = "00000000-0000-4000-8000-000000000001"
JID = "00000000-0000-4000-8000-000000000002"
LEASE = "00000000-0000-4000-8000-000000000003"
PATH = SID + "/renders/" + JID + "/" + LEASE + ".mp4"

class RenderedDownloadTests(unittest.TestCase):
    def test_exact_fenced_asset(self):
        asset = {"shop_id": SID, "storage_bucket": m.BUCKET, "mime_type": "video/mp4",
                 "source": "GENERATED", "license_name": "owned", "object_path": PATH}
        self.assertEqual(m.asset_path(asset, SID, JID, "render"), (PATH, "video/mp4"))
        for value in (SID + "/renders/" + JID + ".mp4", PATH.replace(SID, LEASE),
                      PATH.replace(LEASE, "..")):
            with self.assertRaises((RuntimeError, ValueError)):
                m.asset_path({**asset, "object_path": value}, SID, JID, "render")
        with self.assertRaises(RuntimeError):
            m.asset_path({**asset, "source": "UPLOAD"}, SID, JID, "render")

    def test_link_scope(self):
        good = m.ORIGIN + "/storage/v1/object/sign/" + m.BUCKET + "/" + PATH + "?token=" + "a"*32
        self.assertEqual(m.validate_signed_url(good, PATH), good)
        for bad in (good.replace(m.ORIGIN, "https://foreign.example"), good + "&token=second",
                    good.replace("/sign/", "/public/"), good.replace(LEASE, SID), good + "#fragment"):
            with self.assertRaises(RuntimeError):
                m.validate_signed_url(bad, PATH)

    def test_no_download_without_saved_pair(self):
        fetch = Mock()
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.campaign, "read_saved_pair", side_effect=RuntimeError("missing")):
            with self.assertRaises(RuntimeError):
                m.verify([], fetch=fetch)
        fetch.assert_not_called()
