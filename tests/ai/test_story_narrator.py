"""Narrator writer (owner 2026-12-14): one model call per script, narrator-led
story, code-only checks, and the free renderer fixes. Offline: no network,
no model, no paid call."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
sys.path.insert(0, str(ROOT / "scripts/ops/story_video"))
import creative_director_story as cds  # noqa: E402
import ad_reel_make as arm  # noqa: E402
import story_render  # noqa: E402

HAS_CAIRO = importlib.util.find_spec("cairo") is not None
REFRAIN = "बचाओ बचाओ! भेड़िया आया!"
MORAL = "झूठ बोलने वाले पर कोई भरोसा नहीं करता।"


def kid(name, vt, voice):
    return {"name": name, "role": "village kid",
            "appearance": {"species": "human", "age": "child", "skin": "medium", "hair": "short",
                           "hair_color": "black", "outfit": "traditional", "color": "blue", "accessory": "none",
                           "voice": voice, "voice_type": vt},
            "sheet": {"personality": "cheeky", "want": "fun", "flaw": "tells lies", "speech": "fast", "arc": "learns"}}


def reply(moral_line=True):
    s1 = [
        {"s": "narrator", "t": "एक गाँव में राजू नाम का लड़का रहता था।", "c": "wide"},
        {"s": "narrator", "t": "राजू को मज़ाक करना बहुत पसंद था।", "w": "sheru"},
        {"s": "sheru", "t": REFRAIN, "e": "surprised"},
        {"s": "", "t": "", "m": "run_across", "w": "grey", "d": 6},
        {"s": "", "t": "", "m": "shrug", "w": "sheru", "d": 5},
        {"s": "", "t": "", "m": "jump", "w": "sheru", "d": 4},
        {"s": "grey", "t": "कहाँ है भेड़िया?", "e": "worried"},
        {"s": "sheru", "t": "हा हा! मैंने तो मज़ाक किया!", "e": "laughing"},
        {"s": "narrator", "t": "सब लोग गुस्से में वापस चले गए और राजू देर तक हँसता रहा, उसे लगा यह बहुत मज़ेदार है।"},
        {"s": "mishti", "t": "मैम ने कहा था झूठ मत बोलो!", "e": "angry"},
    ]
    s2 = [
        {"s": "narrator", "t": "अगले दिन राजू ने फिर शोर मचाया।", "c": "wide"},
        {"s": "sheru", "t": REFRAIN},
        {"s": "narrator", "t": "सब फिर दौड़े, पर कुछ नहीं था।", "w": "grey"},
        {"s": "grey", "t": "तुमने फिर झूठ बोला!"},
    ]
    s3 = [
        {"s": "narrator", "t": "तीसरे दिन सच में भेड़िया आ गया।", "c": "wide"},
        {"s": "sheru", "t": REFRAIN, "e": "crying"},
        {"s": "narrator", "t": "इस बार कोई नहीं आया।", "w": "sheru", "e": "sad"},
        {"s": "narrator", "t": "राजू की सारी भेड़ें भाग गईं।", "w": "sheru", "e": "crying"},
    ]
    if moral_line:
        s3.append({"s": "narrator", "t": MORAL})
    return {"title": "झूठा राजू", "logline": "A boy who lies loses his sheep.", "refrain": REFRAIN, "moral": MORAL,
            "narrator": {"voice_type": "old_woman"},
            "characters": {"sheru": kid("राजू", "boy", "male"), "grey": kid("मोहन", "teen_boy", "male"),
                           "mishti": kid("सीमा", "girl", "female")},
            "scenes": [{"title": "मज़ाक", "set": "village", "music": "theme", "summary": "a", "cast": ["sheru", "grey"],
                        "beats": s1},
                       {"title": "फिर से", "set": "village", "music": "sneak", "summary": "b", "cast": ["sheru", "grey"],
                        "beats": s2},
                       {"title": "सच", "set": "village", "music": "drop", "summary": "c", "cast": ["sheru"],
                        "beats": s3}]}


def brief(minutes=1.0):
    return cds.validate_brief({"minutes": minutes, "auto_cast": True, "premise": "a boy who cries wolf",
                               "audience": "kids", "tone": "warm",
                               "cast": {k: {"name": "", "role": ""} for k in ("sheru", "mishti", "grey", "chiku")}})


def transport(calls, replies):
    def fake(url, headers, body):
        req = json.loads(body)
        calls.append(req)
        obj = replies[min(len(calls), len(replies)) - 1]
        return {"choices": [{"message": {"content": obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 3000, "completion_tokens": 5000}, "model": "gpt-5.2"}
    return fake


class NarratorStoryTests(unittest.TestCase):
    def test_reply_becomes_a_reviewable_narrator_story(self):
        b = brief()
        out = cds.build_narrator_story(reply(), b)
        spoken = [bt for sc in out["scenes"] for bt in sc["beats"] if bt["line"]]
        self.assertEqual(out["writer"], "narrator")
        self.assertEqual(out["narrator"], {"voice_type": "old_woman"})
        self.assertEqual(spoken[-1], {**spoken[-1], "speaker": "narrator", "line": MORAL})
        q = out["quality"]
        self.assertEqual(q["engine"], "narrator_v1")
        self.assertEqual(q["checks"]["refrain_times"], 3)
        self.assertTrue(q["checks"]["moral_last"])
        self.assertTrue(0.4 <= q["checks"]["narrator_share"] <= 0.7)
        # A character who speaks joins the scene cast (Seema was not listed).
        self.assertIn("mishti", out["scenes"][0]["cast"])
        self.assertEqual(set(b["cast"]), {"sheru", "grey", "mishti"})
        # Long narrator lines become two short turns; no line keeps over 10 words.
        self.assertTrue(all(len(bt["line"].split()) <= cds.NARRATOR_SPLIT_WORDS for bt in spoken))

    def test_silent_shots_are_short_and_never_pile_up(self):
        out = cds.build_narrator_story(reply(), brief())
        run, worst = 0.0, 0.0
        for bt in out["scenes"][0]["beats"]:
            if bt["line"]:
                run = 0.0
                continue
            self.assertLessEqual(bt["seconds"], cds.SILENT_MAX)
            run += bt["seconds"]
            worst = max(worst, run)
        self.assertLessEqual(worst, cds.SILENT_RUN_MAX)

    def test_missing_moral_line_is_added_from_the_reply(self):
        out = cds.build_narrator_story(reply(moral_line=False), brief())
        last = [bt for bt in out["scenes"][-1]["beats"] if bt["line"]][-1]
        self.assertEqual((last["speaker"], last["line"]), ("narrator", MORAL))

    def test_checks_leave_notes_instead_of_failing(self):
        raw = reply()
        for sc in raw["scenes"]:
            for bt in sc["beats"]:
                if bt["s"] == "narrator":
                    bt["s"] = "sheru"
        out = cds.build_narrator_story(raw, brief(2))
        q = out["quality"]
        self.assertFalse(q["passed"])
        self.assertTrue(q["needs_check"])
        fixes = " ".join(n["fix"] for n in q["notes"])
        self.assertIn("narrator says", fixes)
        self.assertIn("reads as about", fixes)

    def test_write_story_makes_one_call_on_the_plan_model(self):
        calls = []
        with mock.patch.dict(os.environ, {"RGAI_STORY_PLAN_DEPLOYMENT": "rgai-cd-gpt-5-2"}):
            story = cds.write_story({"minutes": 1, "auto_cast": True, "premise": "a boy who cries wolf",
                                     "cast": {"sheru": {"name": "", "role": ""}, "grey": {"name": "", "role": ""},
                                              "mishti": {"name": "", "role": ""}}},
                                    transport=transport(calls, [reply()]), sleep=lambda s: None,
                                    creds=("https://x.openai.azure.com", "base", "k" * 20), log=lambda m: None)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["model"], "rgai-cd-gpt-5-2")
        self.assertIn("NARRATOR", calls[0]["messages"][0]["content"])
        self.assertEqual(story["usage"]["calls"], 1)
        self.assertEqual(story["quality"]["writer"], "narrator")
        # 3k in + 5k out on GPT-5.2 at INR 95/USD: about INR 7.
        self.assertLess(story["usage"]["est_inr"], 10)

    def test_second_call_only_when_the_first_reply_is_unusable(self):
        calls, logs = [], []
        story = cds.write_story({"minutes": 1, "auto_cast": True, "premise": "a boy who cries wolf",
                                 "cast": {"sheru": {"name": "", "role": ""}, "grey": {"name": "", "role": ""}}},
                                transport=transport(calls, [{"scenes": "no"}, reply()]), sleep=lambda s: None,
                                creds=("https://x.openai.azure.com", "base", "k" * 20), log=logs.append)
        self.assertEqual(len(calls), 2)
        self.assertIn("unusable", calls[1]["messages"][1]["content"])
        self.assertEqual(story["quality"]["writer"], "narrator")
        calls.clear()
        with self.assertRaises(cds.StoryError):
            cds.write_story({"minutes": 1, "auto_cast": True, "premise": "x",
                             "cast": {"sheru": {"name": "", "role": ""}, "grey": {"name": "", "role": ""}}},
                            transport=transport(calls, [{"scenes": []}]), sleep=lambda s: None,
                            creds=("https://x.openai.azure.com", "base", "k" * 20), log=lambda m: None)
        self.assertEqual(len(calls), cds.MAX_NARRATOR_CALLS)

    def test_v2_switch_keeps_the_old_writer(self):
        with mock.patch.dict(os.environ, {"RGAI_STORY_WRITER": "v2"}):
            self.assertFalse(cds.narrator_writer_enabled())
        with mock.patch.dict(os.environ, {"RGAI_STORY_WRITER": ""}):
            self.assertTrue(cds.narrator_writer_enabled())


def saved_doc():
    b = brief()
    out = cds.build_narrator_story(reply(), b)
    return story_render.to_review({"schema": cds.SCHEMA, "brief": b, **out, "usage": {"usd": 0.07}})


class NarratorScriptTests(unittest.TestCase):
    def test_saved_script_keeps_the_narrator_for_render(self):
        doc = saved_doc()
        self.assertEqual(doc["writer"], "narrator")
        self.assertEqual(doc["refrain"], REFRAIN)
        self.assertNotIn("narrator", doc["cast"])
        back = story_render.from_review(doc)
        self.assertEqual(back["narrator"], {"voice_type": "old_woman"})
        lines = [bt for sc in back["scenes"] for bt in sc["beats"] if bt["speaker"] == "narrator"]
        self.assertTrue(lines and all(bt["line"] for bt in lines))

    def test_hindi_only_rewrite_keeps_every_shot(self):
        doc = saved_doc()
        spoken = [[ln["say"] for ln in p["lines"] if ln["say"]] for p in doc["parts"]]
        better = [[s.replace("राजू", "राजू भैया") for s in sc] for sc in spoken]
        calls = []
        story = cds.write_story({"minutes": 1, "auto_cast": True, "premise": "x",
                                 "cast": {"sheru": {"name": "", "role": ""}, "grey": {"name": "", "role": ""}}},
                                transport=transport(calls, [{"scenes": better}]), sleep=lambda s: None,
                                creds=("https://x.openai.azure.com", "base", "k" * 20), log=lambda m: None,
                                previous=copy.deepcopy(doc), revision_mode="hindi")
        self.assertEqual(len(calls), 1)
        new = story_render.to_review(story)
        self.assertEqual([len(p["lines"]) for p in new["parts"]], [len(p["lines"]) for p in doc["parts"]])
        self.assertIn("राजू भैया", new["parts"][0]["lines"][0]["say"])

    def test_scene_rewrite_changes_only_that_scene(self):
        doc = saved_doc()
        beats = [{"s": "narrator", "t": "दूसरे दिन राजू ने नया मज़ाक सोचा।"}, {"s": "sheru", "t": REFRAIN},
                 {"s": "grey", "t": "अब हम नहीं आएँगे!"}]
        calls = []
        story = cds.write_story({"minutes": 1, "auto_cast": True, "premise": "x",
                                 "cast": {"sheru": {"name": "", "role": ""}, "grey": {"name": "", "role": ""}}},
                                transport=transport(calls, [{"beats": beats}]), sleep=lambda s: None,
                                creds=("https://x.openai.azure.com", "base", "k" * 20), log=lambda m: None,
                                previous=copy.deepcopy(doc), revision_mode=2)
        self.assertEqual(len(calls), 1)
        self.assertEqual(story["scenes"][1]["beats"][0]["line"], "दूसरे दिन राजू ने नया मज़ाक सोचा।")
        self.assertEqual(story["scenes"][0]["beats"][0]["line"], doc["parts"][0]["lines"][0]["say"])

    def test_plain_rewrite_shows_the_writer_the_earlier_draft(self):
        doc = saved_doc()
        calls = []
        draft = {"length_seconds": 60, "photos": [], "line": "A boy who cries wolf", "voice": "female",
                 "options": {"video_type": "cartoon_story", "cast": ["sheru", "grey", "mishti"], "mood": "fun",
                             "language": "hindi"},
                 "feedback": "make the ending happier", "previous_script": doc}
        with tempfile.TemporaryDirectory() as d:
            arm.write_draft(draft, d + "/parts", d + "/out.json", endpoint="https://rgai.openai.azure.com",
                            deployment="d", api_key="k" * 20, transport=transport(calls, [reply()]),
                            sleep=lambda s: None)
            out = json.loads(Path(d + "/out.json").read_text())
        self.assertEqual(len(calls), 1)
        user = calls[0]["messages"][1]["content"]
        self.assertIn("make the ending happier", user)
        self.assertIn("earlier_draft", user)
        self.assertEqual(out["writer"], "narrator")
        self.assertTrue(out["quality"]["passed"])


class FreeVideoFixTests(unittest.TestCase):
    def test_madam_is_spoken_right_and_main_is_left_alone(self):
        self.assertEqual(story_render.speech_text("मैम, मुझे माफ़ कीजिए"), "मैडम, मुझे माफ़ कीजिए")
        self.assertEqual(story_render.speech_text("मैं घर जाऊँगा"), "मैं घर जाऊँगा")

    def test_narrator_voice_is_planned_apart_from_the_cast(self):
        plan = story_render.voice_plan({"narrator": {"species": "human", "voice_type": "woman_warm"},
                                        "mishti": {"species": "human", "voice_type": "woman_warm"}})
        self.assertNotEqual(plan["narrator"], plan["mishti"])

    def test_old_scripts_get_silent_shots_capped_too(self):
        sc = {"cast": ["sheru", "grey"]}
        beats = cds.build_beats({"beats": [{"speaker": "", "line": "", "move": "jump", "seconds": 6},
                                           {"speaker": "sheru", "line": "चलो घर चलें।"},
                                           {"speaker": "grey", "line": "हाँ, चलो।"},
                                           {"speaker": "sheru", "line": "अभी चलते हैं।"}]}, sc)
        self.assertEqual(beats[0]["seconds"], cds.SILENT_MAX)

    @unittest.skipUnless(HAS_CAIRO, "Cairo is installed in the CPU worker image")
    def test_director_comes_closer_and_cuts_dead_air(self):
        import director
        b = brief()
        out = cds.build_narrator_story(reply(), b)
        story = story_render.from_review(story_render.to_review({"schema": cds.SCHEMA, "brief": b, **out, "usage": {}}))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "story.json"
            path.write_text(json.dumps(story, ensure_ascii=False))
            scenes, _ = director.build(str(path))
        first = scenes[0].beats
        self.assertEqual(first[0].cam, "wide")                 # one establishing shot
        spoken = [bt for bt in first[1:] if bt.say and bt.say[0] != "narrator"]
        self.assertTrue(spoken and all(bt.cam.startswith("mcu:") for bt in spoken))
        self.assertTrue(all(bt.cam != "wide" for sc in scenes for bt in sc.beats[1:]))
        silent = [bt.dur for bt in first if not bt.say and not bt.chorus]
        self.assertLessEqual(sum(silent), director.SILENT_RUN_MAX)
        self.assertTrue(all(bt.gap == director.LINE_GAP for bt in first if bt.say))

    def test_director_two_shot_rules(self):
        if not HAS_CAIRO:
            self.skipTest("Cairo is installed in the CPU worker image")
        import director
        placed = {"sheru": {"x": 405, "layer": 1}, "grey": {"x": 675, "layer": 1}, "mishti": {"x": -400, "layer": 1}}
        self.assertEqual(director.closer_shot("grey", "", placed), "mcu:grey")
        self.assertEqual(director.closer_shot("narrator", "sheru", placed), "two:sheru,grey")
        self.assertEqual(director.closer_shot("narrator", "", placed), "two:sheru,grey")
        far = {"sheru": {"x": 100, "layer": 1}, "grey": {"x": 1000, "layer": 1}}
        self.assertEqual(director.closer_shot("narrator", "sheru", far), "mcu:sheru")


if __name__ == "__main__":
    unittest.main()
