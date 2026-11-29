"""No-network tests for local cutover/rollback build verification."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "deploy"))
import verify_p0249_swa_build as m


class LocalBuildTests(unittest.TestCase):
    def fixture(self, root, origin):
        (root / "assets").mkdir()
        (root / "index.html").write_text(
            '<div id="root"></div><script type="module" src="/assets/index-abcd.js"></script>')
        (root / "assets/index-abcd.js").write_text('const api="' + origin + '";')
        (root / "staticwebapp.config.json").write_text(json.dumps({
            "navigationFallback": {"rewrite": "/index.html"}}))

    def test_both_origins_and_wrong_origin(self):
        for origin in (m.Y1, m.FLEX):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.fixture(root, origin)
                self.assertEqual(m.verify_build(root, origin), {"reachable_js": 1, "all_js": 1})
                with self.assertRaises(RuntimeError):
                    m.verify_build(root, m.FLEX if origin == m.Y1 else m.Y1)

    def test_unreachable_stale_chunk_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root, m.Y1)
            (root / "assets/old-stale.js").write_text('const old="' + m.FLEX + '";')
            with self.assertRaisesRegex(ValueError, "MIXED"):
                m.verify_build(root, m.Y1)

    def test_symlink_and_missing_fallback_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root, m.Y1)
            (root / "staticwebapp.config.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "FALLBACK"):
                m.verify_build(root, m.Y1)
            (root / "staticwebapp.config.json").write_text(
                '{"navigationFallback":{"rewrite":"/index.html"}}')
            (root / "assets/index-abcd.js").unlink()
            (root / "assets/index-abcd.js").symlink_to(root / "index.html")
            with self.assertRaisesRegex(ValueError, "UNSAFE"):
                m.verify_build(root, m.Y1)
