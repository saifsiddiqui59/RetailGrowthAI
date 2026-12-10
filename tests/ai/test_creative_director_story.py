"""Creative Director story mode: offline tests (no network, model or billing)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ops"))

import creative_director_story as cds  # noqa: E402

BRIEF = json.loads((ROOT / "scripts/ops/story_briefs/cats_mishti_mode.json").read_text(encoding="utf-8"))


def reply(obj, pin=100, pout=200):
    return {"choices": [{"message": {"content": json.dumps(obj, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": pin, "completion_tokens": pout}}


class FakeTransport:
    def __init__(self, n_scenes):
        self.n = n_scenes
        self.calls = []

    def __call__(self, url, headers, body):
        req = json.loads(body)
        self.calls.append(req)
        system = req["messages"][0]["content"]
        if "Write the outline" in system:
            return reply({"title": "मिष्टी मोड", "logline": "x", "scenes": [
                {"title": "डेडलाइन", "set": "room", "music": "theme", "summary": "s", "cast": ["sheru", "mishti", "ghost"]}
                for _ in range(self.n)] + [{"title": "बुरा", "set": "moon", "music": "jazz", "cast": []}]})
        return reply({"beats": [
            {"speaker": "sheru", "line": "तीन दिन, मिष्टी!", "emotion": "busy_typing", "camera": "cu:sheru"},
            {"speaker": "mishti", "line": "मैं बग हूँ?", "emotion": "angry", "camera": "two:sheru,mishti",
             "fx": ["anger", "laser"], "sfx": ["record", "explosion"]},
            {"speaker": "ghost", "line": "बू!", "emotion": "angry"},
            {"speaker": "sheru", "line": "English only line here", "emotion": "happy"},
            {"speaker": "", "line": "", "action": "she sits on the keyboard", "seconds": 30, "camera": "cu:moon"},
            {"speaker": "mishti", "line": "हुंह!", "emotion": "weird", "camera": "cu:tux"},
        ]})


class StoryTests(unittest.TestCase):
    def test_silent_dots_and_letter_runs_are_never_voiced(self):
        for bad in ("...", "!!", "jjjjjj", "जजजजज", "अरे jjjjjj", "हा"[:1]):
            self.assertFalse(cds.speakable(bad), bad)
        for ok in ("अरे मिष्टी!", "हाँ", "हम्म....", "चलो, लैपटॉप बंद करो!"):
            self.assertTrue(cds.speakable(ok), ok)
        good = [{"speaker": "tux", "line": "अरे भाई, सुनो तो!"}] * 3
        beats = cds.build_beats({"beats": good + [{"speaker": "tux", "line": "..."}, {"speaker": "tux", "line": "jjjjjj"}]},
                                {"cast": ["tux"]})
        self.assertEqual([(b["speaker"], b["line"]) for b in beats[3:]], [("", ""), ("", "")])

    def test_moves_are_validated(self):
        scene = {"cast": ["sheru", "mishti"]}
        raw = {"beats": [{"speaker": "mishti", "line": "सुनो ना, एक मिनट!", "move": "approach"},
                         {"speaker": "", "line": "", "move": "facepalm", "subject": "sheru"},
                         {"speaker": "sheru", "line": "बस दो मिनट और.", "move": "moonwalk"},
                         {"speaker": "mishti", "line": "फिर से दो मिनट?", "subject": "tux"}]}
        beats = cds.build_beats(raw, scene)
        self.assertEqual([b["move"] for b in beats], ["approach", "facepalm", "none", "none"])
        self.assertEqual([b["subject"] for b in beats], ["mishti", "sheru", "sheru", "mishti"])
        self.assertIn("move", cds.scene_prompt(cds.validate_brief(BRIEF), {"scenes": [{"title": "x", "cast": ["sheru"]}]}, 0))

    def test_brief_and_scene_count(self):
        b = cds.validate_brief(BRIEF)
        self.assertEqual(cds.scene_count(b["minutes"]), 9)
        with self.assertRaises(cds.StoryError):
            cds.validate_brief({**BRIEF, "minutes": 40})
        with self.assertRaises(cds.StoryError):
            cds.validate_brief({**BRIEF, "cast": {"dragon": {"name": "x"}}})

    def test_write_story_sanitises_model_output(self):
        fake = FakeTransport(3)
        story = cds.write_story({**BRIEF, "minutes": 3}, transport=fake, sleep=lambda s: None,
                                creds=("https://rgai-x.openai.azure.com", "gpt-5.4-mini", "k" * 20), log=lambda m: None)
        self.assertEqual(story["schema"], cds.SCHEMA)
        self.assertEqual(len(story["scenes"]), 4)
        bad = story["scenes"][-1]
        self.assertEqual((bad["set"], bad["music"]), ("room", "theme"))
        for sc in story["scenes"]:
            self.assertNotIn("ghost", sc["cast"])
            for bt in sc["beats"]:
                self.assertNotEqual(bt["speaker"], "ghost")
                self.assertTrue(all(f in cds.FX for f in bt["fx"]))
                self.assertTrue(all(s in cds.SFX for s in bt["sfx"]))
                self.assertIn(bt["emotion"], cds.EMOTIONS)
                self.assertTrue(cds.CAMERA.match(bt["camera"]))
                self.assertLessEqual(bt["seconds"], 6)
                if bt["line"]:
                    self.assertGreaterEqual(cds.devanagari_ratio(bt["line"]), 0.6)
        # outline + (draft, one longer retry because the fake scene is short, review) per scene
        self.assertEqual(len(fake.calls), 1 + 3 * 4)
        retry = json.loads(fake.calls[2]["messages"][1]["content"])
        self.assertIn("too short", retry["note"])
        self.assertGreater(story["usage"]["est_inr"], 0)
        self.assertIn("मिष्टी", cds.to_markdown(story))

    def test_prompts_keep_it_kind_and_hindi(self):
        b = cds.validate_brief(BRIEF)
        p = cds.outline_prompt(b)
        self.assertIn("age-appropriate", p)
        self.assertIn("Devanagari", p)
        self.assertIn("exactly 9 scenes", p)

    def test_sample_is_offline(self):
        s = cds.sample_story()
        self.assertEqual(len(s["scenes"][0]["beats"]), 3)


class DynamicCastTests(unittest.TestCase):
    def test_model_designs_new_human_and_cat_characters(self):
        b = cds.validate_brief({**BRIEF, "minutes": 1, "premise": "Shopkeeper helps customer choose a festive outfit",
                                "auto_cast": True})
        model = {"characters": {
            "sheru": {"name": "रवि", "role": "shopkeeper",
                       "appearance": {"species": "human", "hair": "curly", "skin": "deep",
                                      "outfit": "traditional", "color": "gold", "voice": "male",
                                      "accessory": "glasses", "file": "/tmp/not-an-asset"}},
            "mishti": {"name": "चांदनी", "role": "friendly cat",
                        "appearance": {"species": "cat", "color": "purple", "voice": "female"}},
            "ghost": {"name": "Not an allowed slot", "appearance": {"species": "human"}},
        }}
        cast = cds.design_cast(model, b)
        self.assertEqual(set(cast), set(b["cast"]))
        self.assertEqual(cast["sheru"]["name"], "रवि")
        self.assertEqual(cast["sheru"]["appearance"]["hair"], "curly")
        self.assertEqual(cast["sheru"]["appearance"]["outfit"], "traditional")
        self.assertEqual(cast["mishti"]["appearance"]["species"], "cat")
        self.assertNotIn("file", cast["sheru"]["appearance"])
        self.assertNotIn("ghost", cast)
        self.assertIn("internal actor slots", cds.outline_prompt(b))

    def test_custom_story_respects_plot_and_ending(self):
        b = cds.validate_brief({**BRIEF, "premise": "Two friends part ways at a railway station. End on a quiet farewell.", "auto_cast": True})
        prompt = cds.outline_prompt(b)
        self.assertIn("Follow the user's actual premise", prompt)
        self.assertIn("Do not force a joke, romance or happy ending", prompt)
        self.assertIn("age-appropriate", prompt)
        self.assertIn("without changing", cds.CUSTOM_REVIEW)
        self.assertNotIn("funny middle with escalating failures", prompt)
        legacy = cds.outline_prompt(cds.validate_brief({**BRIEF, "auto_cast": False}))
        self.assertIn("funny middle with escalating failures", legacy)

    def test_school_story_keeps_nested_plot_and_child_design(self):
        premise = "A schoolboy lies to mock his friends. " * 12 + "His teacher narrates a village story about dishonesty, then he apologizes."
        b = cds.validate_brief({**BRIEF, "premise": premise, "auto_cast": True})
        self.assertEqual(b["premise"], premise)
        prompt = cds.outline_prompt(b)
        self.assertIn("classroom", prompt)
        self.assertIn("village", prompt)
        self.assertIn("story within a story", prompt)
        a = cds.character_appearance({"species": "human", "age": "child", "outfit": "school_uniform"}, "sheru")
        self.assertEqual(a["age"], "child")
        self.assertEqual(a["outfit"], "school_uniform")

    def test_cast_fallback_is_bounded_and_preserves_explicit_cat_story(self):
        b = cds.validate_brief({**BRIEF, "premise": "A shopkeeper and customer", "auto_cast": True})
        human = cds.design_cast({}, b)
        self.assertTrue(all(v["appearance"]["species"] == "human" for v in human.values()))
        cat = cds.design_cast({}, {**b, "premise": "Two cats visit a shop"})
        self.assertTrue(all("appearance" not in v for v in cat.values()))
        a = cds.character_appearance({"species": "human", "color": ["bad"], "hair": "unsupported"}, "sheru")
        self.assertEqual(a["color"], "blue")
        self.assertEqual(a["hair"], "short")

    def test_review_round_trip_preserves_designs_and_legacy_cast(self):
        sys.path.insert(0, str(ROOT / "scripts/ops/story_video"))
        import story_render
        story = cds.sample_story()
        b = story["brief"]
        b["cast"]["sheru"]["name"] = "रवि"
        b["cast"]["sheru"]["appearance"] = cds.character_appearance(
            {"species": "human", "outfit": "formal", "hair": "bun", "voice": "female"}, "sheru")
        doc = story_render.to_review(story)
        restored = story_render.from_review(doc)
        self.assertEqual(restored["brief"]["cast"]["sheru"]["name"], "रवि")
        self.assertEqual(restored["brief"]["cast"]["sheru"]["appearance"], doc["cast"]["sheru"]["appearance"])
        self.assertNotIn("appearance", restored["brief"]["cast"]["mishti"])
        doc["cast"]["sheru"]["appearance"]["species"] = "unknown"
        with self.assertRaises(story_render.RenderError):
            story_render.from_review(doc)

    def test_cpu_puppet_draws_human_and_cat_if_cairo_available(self):
        try:
            import cairo
        except ImportError:
            self.skipTest("Cairo is installed in the CPU worker image")
        sys.path.insert(0, str(ROOT / "scripts/ops/story_video"))
        import catlib
        def pixels(species, hair, color):
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 400, 560)
            context = cairo.Context(surface)
            context.translate(200, 170)
            design = cds.character_appearance({"species": species, "hair": hair, "color": color}, "sheru")
            catlib.draw_cat(context, "sheru", {"appearance": design, "talk": .6})
            surface.flush()
            return bytes(surface.get_data())
        human = pixels("human", "short", "blue")
        self.assertNotEqual(human, pixels("human", "long", "gold"))
        self.assertNotEqual(human, pixels("cat", "short", "blue"))


if __name__ == "__main__":
    unittest.main()
