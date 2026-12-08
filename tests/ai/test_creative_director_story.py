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


if __name__ == "__main__":
    unittest.main()
