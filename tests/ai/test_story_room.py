"""Story room (top-down story writer): offline tests, no network, model or billing."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ops"))

import creative_director_story as cds  # noqa: E402
import story_room as sr  # noqa: E402

BRIEF = json.loads((ROOT / "scripts/ops/story_briefs/cats_mishti_mode.json").read_text(encoding="utf-8"))
CREDS = ("https://rgai-x.openai.azure.com", "rgai-cd-gpt-5-4-mini", "k" * 20)


def reply(obj, pin=1000, pout=500):
    return {"choices": [{"message": {"content": json.dumps(obj, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": pin, "completion_tokens": pout}}


def scene(i, role="rising"):
    return {"title": f"सीन {i}", "role": role, "set": "room", "music": "theme", "cast": ["sheru", "mishti", "ghost"],
            "because": "b", "goal": "g", "obstacle": "o", "turn": "t", "outcome": "u", "beat": "what happens",
            "jokes": ["j1", "j2"], "button": "aww"}


class Fake:
    def __init__(self, n, scores=(6, 9)):
        self.n, self.scores, self.calls = n, list(scores), []

    def __call__(self, url, headers, body):
        req = json.loads(body)
        self.calls.append((url, req))
        sys_ = req["messages"][0]["content"]
        if "Step 1, the idea" in sys_:
            return reply({"title": "दो मिनट", "logline": "He wants to finish, she wants him.", "theme": "time is love",
                          "ending": "e", "characters": [{"key": "sheru", "want": "w", "flaw": "f", "arc": "a",
                                                         "voice": "v"}, {"key": "dragon", "want": "x"}]})
        if "Step 2, the plot" in sys_:
            return reply({"spine": {"once_upon_a_time": "x", "because_of_that": ["a", "b", "c"]},
                          "running_gag": {"setup": "do minute"},
                          "scenes": [scene(i, "bogus" if i == 0 else "rising") for i in range(self.n)]})
        if "You are the script editor" in sys_:
            return reply({"score": self.scores.pop(0), "issues": ["scene 2 is and-then"],
                          "plot": {"spine": {}, "scenes": [scene(i) for i in range(self.n)]}})
        return reply({"beats": [
            {"speaker": "mishti", "line": "शेरू, सुनो ना!", "emotion": "happy", "camera": "cu:mishti", "move": "approach"},
            {"speaker": "sheru", "line": "बस दो मिनट।", "emotion": "busy_typing", "camera": "cu:sheru"},
            {"speaker": "ghost", "line": "बू!", "emotion": "angry"},
            {"speaker": "mishti", "line": "ये तुम्हारा सातवाँ दो मिनट है।", "emotion": "smug", "camera": "two:sheru,mishti"},
        ]})


class StoryRoomTests(unittest.TestCase):
    def test_categories_have_structure_and_references(self):
        cats = sr.load_categories()
        self.assertGreaterEqual(len(cats), 7)
        for c in cats.values():
            self.assertGreaterEqual(len(c["beat_sheet"]), 5)
            self.assertTrue(c["reference"]["scenes"])
            self.assertTrue(any("BECAUSE" in s for s in c["reference"]["scenes"]))

    def test_scene_target_is_small(self):
        self.assertEqual(sr.scene_target(10), 6)
        self.assertEqual(sr.scene_target(1), 3)
        self.assertEqual(sr.scene_target(15), 7)

    def test_plot_stage_checks_and_uses_plot_model(self):
        fake = Fake(6)
        room = sr.Room(transport=fake, sleep=lambda s: None, creds=CREDS, plot_deployment="rgai-cd-gpt-5-2",
                       log=lambda m: None)
        doc = room.plot(BRIEF, "busy_vs_love")
        self.assertEqual(doc["schema"], sr.PLOT_SCHEMA)
        self.assertEqual([c["score"] for c in doc["checks"]], [6, 9])   # retried once, stopped at >= 8
        self.assertEqual(len(doc["scenes"]), 6)
        self.assertEqual([c["key"] for c in doc["idea"]["characters"]], ["sheru"])
        for sc in doc["scenes"]:
            self.assertIn(sc["role"], sr.ROLES)
            self.assertNotIn("ghost", sc["cast"])
            self.assertTrue(sc["summary"])
        self.assertTrue(all(req["model"] == "rgai-cd-gpt-5-2" for _, req in fake.calls))
        self.assertGreater(doc["usage"]["est_inr"], 0)
        self.assertIn("Story spine", sr.plot_markdown(doc))
        sys_ = fake.calls[0][1]["messages"][0]["content"]
        self.assertIn("STRUCTURE ONLY", sys_)
        self.assertIn("BECAUSE", sys_)

    def test_dialogue_stage_gives_story_so_far_and_keeps_schema(self):
        fake = Fake(3, scores=(9,))
        room = sr.Room(transport=fake, sleep=lambda s: None, creds=CREDS, log=lambda m: None)
        doc = room.plot({**BRIEF, "minutes": 3}, "rooth_manana")
        story = sr.Room(transport=fake, sleep=lambda s: None, creds=CREDS, log=lambda m: None).dialogue(doc)
        self.assertEqual(story["schema"], cds.SCHEMA)
        self.assertEqual(len(story["scenes"]), 3)
        for sc in story["scenes"]:
            self.assertTrue(all(b["speaker"] != "ghost" for b in sc["beats"]))
        user_last = json.loads(fake.calls[-2][1]["messages"][1]["content"])
        self.assertIn("previous_scene_last_lines", user_last)
        self.assertTrue(user_last["previous_scene_last_lines"])
        self.assertIn("lines_already_used", user_last)
        self.assertIn("## 1.", cds.to_markdown(story))

    def test_unknown_category_is_refused(self):
        room = sr.Room(transport=Fake(3), sleep=lambda s: None, creds=CREDS, log=lambda m: None)
        with self.assertRaises(cds.StoryError):
            room.plot(BRIEF, "horror")


if __name__ == "__main__":
    unittest.main()
