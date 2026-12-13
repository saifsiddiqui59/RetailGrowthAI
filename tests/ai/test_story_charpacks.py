"""Free character packs for the cartoon story renderer (CPU only)."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
STORY = ROOT / "scripts/ops/story_video"
ASSETS = STORY / "assets/characters"
sys.path.insert(0, str(STORY))
sys.path.insert(0, str(ROOT / "scripts/ops"))


class CharacterAssetsTest(unittest.TestCase):
    def test_licences_and_every_sprite_the_renderer_asks_for_exist(self):
        lic = (ASSETS / "LICENSES.md").read_text()
        self.assertIn("CC0 1.0", lic)
        self.assertIn("Copyright (c) Microsoft Corporation.", lic)
        for hair in ("short", "long", "bun", "curly", "bald"):
            for colour in ("black", "grey"):
                for skin in ("light", "medium", "deep"):
                    self.assertTrue((ASSETS / f"people/head_{hair}_{colour}_{skin}.png").is_file(), (hair, colour, skin))
        for face in ("calm", "smile", "smileBig", "explaining", "awe", "concerned", "rage", "eyesClosed",
                     "cheeky", "solemn", "cute", "smileLOL", "suspicious"):
            self.assertTrue((ASSETS / f"people/face_{face}.png").is_file(), face)
        for cat in ("cat_face", "happy", "angry", "crying", "love", "smug"):
            self.assertTrue((ASSETS / f"cats/{cat}_nomouth.png").is_file(), cat)
        for cat in ("shocked", "laughing"):
            self.assertTrue((ASSETS / f"cats/{cat}.png").is_file(), cat)
        total = sum(p.stat().st_size for p in ASSETS.rglob("*.png"))
        self.assertLess(total, 8_000_000)


class CharpacksTest(unittest.TestCase):
    def setUp(self):
        try:
            import cairo  # noqa: F401
        except ImportError:
            self.skipTest("Cairo is installed in the CPU worker image")
        import charpacks
        self.cp = charpacks

    def test_mode_defaults_to_people_and_unknown_values_fall_back(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RGAI_STORY_CHARACTERS", None)
            self.assertEqual(self.cp.mode(), "people")
            self.assertTrue(self.cp.people_enabled())
            self.assertFalse(self.cp.cats_enabled())
        with mock.patch.dict(os.environ, {"RGAI_STORY_CHARACTERS": "all"}):
            self.assertTrue(self.cp.cats_enabled())
        with mock.patch.dict(os.environ, {"RGAI_STORY_CHARACTERS": "vector"}):
            self.assertFalse(self.cp.people_enabled())
        with mock.patch.dict(os.environ, {"RGAI_STORY_CHARACTERS": "../../etc"}):
            self.assertEqual(self.cp.mode(), "people")

    def test_talking_swaps_faces_by_voice_loudness(self):
        self.assertEqual(self.cp.human_face({}), "smile")
        self.assertEqual(self.cp.human_face({"talk": 0.2}), "cheeky")
        self.assertEqual(self.cp.human_face({"talk": 0.8}), "explaining")
        self.assertEqual(self.cp.human_face({"brows": "angry", "talk": 0.8}), "rage")
        self.assertEqual(self.cp.human_face({"eyes": "happy", "mouth": "giggle"}), "smileLOL")
        self.assertEqual(self.cp.cat_expression({"talk": 0.5}), ("cat_face", False))
        self.assertEqual(self.cp.cat_expression({"eyes": "wide", "mouth": "o"}), ("shocked", True))

    def test_unknown_appearance_values_use_a_safe_head(self):
        import cairo
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 300, 300)
        ctx = cairo.Context(surface)
        ctx.translate(150, 150)
        self.assertTrue(self.cp.draw_human_head(ctx, {"hair": "../x", "skin": "medium"}, {}))

    def test_people_look_differs_from_vector_and_cats_recolour(self):
        import cairo
        import catlib

        def draw(species, env):
            with mock.patch.dict(os.environ, {"RGAI_STORY_CHARACTERS": env}):
                surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 400, 560)
                ctx = cairo.Context(surface)
                ctx.translate(200, 170)
                st = {"talk": 0.6}
                if species == "human":
                    st["appearance"] = {"species": "human", "hair": "long", "skin": "deep"}
                catlib.draw_cat(ctx, "black", st)
                surface.flush()
                return bytes(surface.get_data())

        self.assertNotEqual(draw("human", "people"), draw("human", "vector"))
        self.assertEqual(draw("cat", "people"), draw("cat", "vector"))
        self.assertNotEqual(draw("cat", "all"), draw("cat", "vector"))


if __name__ == "__main__":
    unittest.main()
