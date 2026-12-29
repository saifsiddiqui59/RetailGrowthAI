"""3D cartoon look: every word the story writer may use has a 3D answer."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
STORY = ROOT / "scripts/ops/story_video"
sys.path.insert(0, str(STORY))
sys.path.insert(0, str(ROOT / "scripts/ops"))
import creative_director_story as cds
import story_render
import three_render


class VocabularyTest(unittest.TestCase):
    def test_sets_moves_and_appearance_are_all_covered(self):
        js = {p.stem: p.read_text() for p in (STORY / "three_d").glob("*.js")}
        table = js["sets"].split("export const SETS = {", 1)[1]
        for key in cds.SETS:
            self.assertRegex(table, rf"\b{key}\b", key)
        for move in cds.MOVES:
            if move not in ("none", "approach", "back_away"):  # plain walking, done by position
                self.assertIn(f'"{move}"', js["stage"], move)
        for field in ("skin", "color", "hair_color", "age"):
            for value in cds.APPEARANCE_VALUES[field]:
                self.assertRegex(js["people"], rf"\b{value}: ", (field, value))
        for value in (*cds.APPEARANCE_VALUES["hair"], "school_uniform", "traditional", "formal"):
            self.assertIn(f'"{value}"', js["people"], value)
        for slot in cds.CAST_LIBRARY:
            self.assertRegex(js["people"], rf"\b{slot}: \[", slot)


class StagingTest(unittest.TestCase):
    def test_nobody_overlaps_and_a_hug_comes_closer(self):
        pos = {"a": (500, 0, 1), "b": (560, 0, 1), "c": (-450, 0, 1)}
        bt = {"set": "room", "unit": 200, "pose": {}}
        x = three_render.places(bt, pos)
        self.assertAlmostEqual(x["b"] - x["a"], three_render.GAP)
        self.assertLess(x["c"], -4)  # off stage stays off stage
        x = three_render.places({**bt, "pose": {"a": {"act": "hug"}}}, pos)
        self.assertAlmostEqual(x["b"] - x["a"], three_render.HUG_GAP)
        self.assertEqual(three_render.places({**bt, "set": "mwindow"}, {"mishti": (490, 720, 1)})["mishti"], -0.5)


class LookChoiceTest(unittest.TestCase):
    def test_2d_stays_the_default_and_the_saved_look_is_used(self):
        for saved, flag, want in (({}, [], "2d"), ({"look": "3d"}, [], "3d"), ({"look": "4d"}, [], "2d"),
                                  ({"look": "3d"}, ["--look", "2d"], "2d"), (None, [], "2d")):
            with tempfile.TemporaryDirectory() as d, mock.patch.object(story_render, "render", return_value={}) as r, \
                    mock.patch("builtins.print"):
                doc = Path(d) / "a.json"
                doc.write_text(json.dumps({"script": {"kind": "story"}, "options": saved}))
                story_render.main(["render", "--script", str(doc), "--out", "x.mp4", *flag])
                self.assertEqual(r.call_args.kwargs["look"], want)
                self.assertEqual(r.call_args.args[0], {"kind": "story"})

    def test_worker_image_pins_the_3d_engine_and_self_tests_it(self):
        text = (ROOT / "infra/azure/ad-reel-worker/Dockerfile").read_text()
        self.assertRegex(text, r"[0-9a-f]{64}  /tmp/three\.tgz")
        self.assertIn("render --look 3d", text)
        self.assertIn("package/LICENSE", text)
        self.assertTrue(re.search(r"^playwright==", (STORY / "requirements.txt").read_text(), re.M))


if __name__ == "__main__":
    unittest.main()
