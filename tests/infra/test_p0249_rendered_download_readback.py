"""Synthetic private output fences; no real storage requests."""
import hashlib
import io
import json
import sys
from types import SimpleNamespace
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

    def test_exact_legacy_mp4_codec_contract_and_no_network_probe(self):
        video = {"codec_type":"video","codec_name":"h264","width":1080,"height":1920}
        audio = {"codec_type":"audio","codec_name":"aac"}
        def probe(streams, duration="30.0", code=0):
            return Mock(return_value=SimpleNamespace(returncode=code,
                stdout=json.dumps({"streams":streams,"format":{"duration":duration}})))
        runner = probe([video,audio])
        m.verify_mp4_codec(Path("/tmp/private.mp4"), runner)
        argv = runner.call_args.args[0]
        self.assertEqual(argv[argv.index("-protocol_whitelist")+1], "file")
        self.assertEqual(argv[-1], "/tmp/private.mp4")
        for invalid in (probe([video]), probe([video,audio,audio]),
                        probe([{**video,"width":1920},audio]),
                        probe([video,{**audio,"codec_name":"mp3"}]),
                        probe([video,audio],"NaN"), probe([video,audio],"29.0"),
                        probe([video,audio],code=1)):
            with self.assertRaises(RuntimeError):
                m.verify_mp4_codec(Path("/tmp/private.mp4"), invalid)

    def test_actual_readback_checks_png_and_probes_exact_mp4_bytes(self):
        class Response(io.BytesIO):
            status = 200
            def geturl(self):
                return "https://example.invalid/private"
        png = b"\x89PNG\r\n\x1a\n" + b"x"*128
        mp4 = b"\x00\x00\x00\x18ftyp" + b"y"*128
        url = "https://example.invalid/private"
        opener = m.fixtures.helper.NO_REDIRECT_OPENER
        with patch.object(opener, "open", return_value=Response(png)), \
             patch.object(m, "verify_mp4_codec") as codec:
            self.assertEqual(m.read_bytes(url, "image/png"), (len(png),hashlib.sha256(png).hexdigest()))
            codec.assert_not_called()
        seen = []
        def probe(path):
            seen.append(path)
            self.assertEqual(path.read_bytes(), mp4)
        with patch.object(opener, "open", return_value=Response(mp4)), \
             patch.object(m, "verify_mp4_codec", side_effect=probe):
            self.assertEqual(m.read_bytes(url, "video/mp4"), (len(mp4),hashlib.sha256(mp4).hexdigest()))
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0].exists())

    def test_no_download_without_saved_pair(self):
        fetch = Mock()
        with patch.object(m.denials, "validate_subjects"), \
             patch.object(m.campaign, "read_saved_pair", side_effect=RuntimeError("missing")):
            with self.assertRaises(RuntimeError):
                m.verify([], fetch=fetch)
        fetch.assert_not_called()
