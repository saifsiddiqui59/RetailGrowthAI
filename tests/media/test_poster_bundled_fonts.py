"""The Functions Linux host has no system fonts: posters must use bundled ones."""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "retailgrowth_poster_render_fonts_test", ROOT / "poster-engine" / "render.py")
render = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = render
_spec.loader.exec_module(render)


class BundledFontTests(unittest.TestCase):
    def test_fonts_and_license_are_bundled(self):
        for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "LICENSE-DejaVu.txt"):
            path = render.FONT_DIR / name
            self.assertTrue(path.is_file() and not path.is_symlink(), name)
        self.assertIn("Bitstream", (render.FONT_DIR / "LICENSE-DejaVu.txt").read_text())

    def test_font_loads_without_system_fonts(self):
        real = render.ImageFont.truetype
        def no_system_fonts(font, *a, **k):
            if not str(font).startswith(str(render.FONT_DIR)):
                raise OSError("cannot open resource")
            return real(font, *a, **k)
        with patch.object(render.ImageFont, "truetype", side_effect=no_system_fonts):
            self.assertEqual(render._font(30).size, 30)
            self.assertEqual(render._font(30, bold=True).size, 30)

    def test_missing_everywhere_is_a_poster_error(self):
        with patch.object(render.ImageFont, "truetype", side_effect=OSError("missing")):
            with self.assertRaises(render.PosterError):
                render._font(30)


if __name__ == "__main__":
    unittest.main()
