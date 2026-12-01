"""No-network regression tests for both local frontend build variants."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "deploy"))
import verify_p0249_local_swa_build as m


class LocalBuildTests(unittest.TestCase):
    def make(self, root, origin):
        (root / "assets").mkdir()
        (root / "index.html").write_text('<div id="root"></div><script src="/assets/index-abcd.js"></script>')
        (root / "staticwebapp.config.json").write_text(json.dumps({"navigationFallback": {"rewrite": "/index.html"}}))
        (root / "assets/index-abcd.js").write_text('const api="' + origin + '";')

    def test_failure_diagnostics_only_emit_allowlisted_codes(self):
        self.assertEqual(m.safe_reason(RuntimeError("SWA_ENTRY_INVALID")), "SWA_ENTRY_INVALID")
        self.assertEqual(m.safe_reason(ValueError("LOCAL_MIXED_OR_FOREIGN_ORIGIN")), "LOCAL_MIXED_OR_FOREIGN_ORIGIN")
        self.assertEqual(m.safe_reason(RuntimeError("synthetic-secret")), "UNCLASSIFIED_VERIFIER_FAILURE")
        self.assertEqual(m.safe_reason(OSError("synthetic-private-path")), "LOCAL_ASSET_IO_FAILED")

    def test_both_origins_and_stable_manifest(self):
        for origin in (m.Y1, m.FLEX):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.make(root, origin)
                first = m.inspect(root, origin)
                self.assertEqual(first, m.inspect(root, origin))
                self.assertEqual(first["reachable_js"], 1)
                self.assertEqual(first["files"], 3)

    def test_foreign_unused_chunk_or_privileged_marker_rejected(self):
        for text in ('const api="' + m.FLEX + '";', "sb_secret_synthetic"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.make(root, m.Y1)
                (root / "assets/unused-abcd.js").write_text(text)
                with self.assertRaises(ValueError):
                    m.inspect(root, m.Y1)

    def test_missing_fallback_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make(root, m.Y1)
            (root / "staticwebapp.config.json").write_text("{}")
            with self.assertRaises(ValueError):
                m.inspect(root, m.Y1)
            (root / "staticwebapp.config.json").write_text(json.dumps({"navigationFallback": {"rewrite": "/index.html"}}))
            (root / "assets/other-abcd.js").symlink_to(root / "assets/index-abcd.js")
            with self.assertRaises(ValueError):
                m.inspect(root, m.Y1)
