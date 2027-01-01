import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STORY = ROOT / "scripts/ops/story_video"
sys.path.insert(0, str(STORY))
sys.path.insert(0, str(ROOT / "scripts/ops"))

import story_library as lib  # noqa: E402


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", head[16:24])


class StoryLibraryTest(unittest.TestCase):
    def test_catalog_is_valid(self):
        self.assertEqual(lib.validate(), [])

    def test_ready_backgrounds_have_full_size_images(self):
        sets = lib.library_sets()
        self.assertGreaterEqual(len(sets), 10)
        for key, b in sets.items():
            self.assertTrue(key.startswith("lib_"), key)
            self.assertEqual(png_size(STORY / b["file"]), (lib.FRAME_W + 2 * lib.MARGIN, 1920), key)

    def test_every_recipe_is_catalogued(self):
        rec = json.loads((STORY / "library/recipes.json").read_text())
        files = {b.get("file") for b in lib.backgrounds(None)}
        for sid in rec["scenes"]:
            self.assertIn(f"library/backgrounds/{sid}.png", files, sid)

    def test_find_by_tags(self):
        night = {b["id"] for b in lib.find(time="night")}
        self.assertIn("lib_meadow_night", night)
        self.assertNotIn("lib_meadow_day", night)
        village = {b["id"] for b in lib.find(location="village")}
        self.assertTrue({"village", "lib_village_outskirts"} <= village)
        # planned art is listed but never offered as ready
        self.assertFalse(any(b["id"].startswith("art_") for b in lib.find()))
        self.assertTrue(lib.find(status="planned"))

    def test_writer_and_renderer_see_the_same_sets(self):
        import creative_director_story as cds
        for key in lib.library_sets():
            self.assertIn(key, cds.SETS)
        for key in ("classroom", "village", "room", "roof_party"):
            self.assertIn(key, cds.SETS)
        smap = lib.set_map()
        self.assertEqual(smap["lib_meadow_night"][1], {"night": True})
        self.assertEqual(smap["lib_meadow_day"][1], {})

    def test_owner_cast_is_sorted(self):
        cast = {c["id"]: c for c in lib.characters("ready") if c["source"] == "owner_chatgpt"}
        self.assertEqual(set(cast), {"art_raju", "art_meera", "art_arjun", "art_pooja", "art_rohit"})
        for c in cast.values():
            self.assertTrue({"everyday", "festive", "night"} <= set(c["outfits"]), c["id"])
        self.assertEqual([c["id"] for c in lib.characters() if c.get("role") == "guest"], ["guest_kabir"])
        self.assertEqual(len(lib.stored_art()), 63)

    def test_licences_kept(self):
        lic = (STORY / "library/kenney_bg_redux/License.txt").read_text()
        self.assertIn("CC0", lic)
        self.assertIn("Kenney", (STORY / "library/LICENSES.md").read_text())

    def test_library_stays_small(self):
        total = sum(p.stat().st_size for p in (STORY / "library").rglob("*.png"))
        self.assertLess(total, 4 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
