"""Offline checks for the one-click ad reel maker and its queue client (no network, no model)."""
from pathlib import Path
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
import ad_reel_make as mk  # noqa: E402
import ad_reel_queue as q  # noqa: E402

HAS_NUMPY = importlib.util.find_spec("numpy") is not None
HAS_PIL = importlib.util.find_spec("PIL") is not None
SHOP, REQ, LEASE = ("9c000000-0000-4000-8000-000000000001", "9c300000-0000-4000-8000-000000000001",
                    "9c400000-0000-4000-8000-000000000001")


def claim(**kw):
    c = {"claimed": True, "shop_id": SHOP, "request_id": REQ, "lease_token": LEASE,
         "line": "Festive silk saree sale", "voice": "female", "shop_name": "Shop",
         "source_object_path": SHOP + "/uploads/9c200000-0000-4000-8000-000000000001.png",
         "output_object_path": SHOP + "/renders/" + REQ + ".mp4"}
    c.update(kw)
    return c


class V1Writer:
    """These tests cover the v1 script writer, which stays the safety net
    behind Creative Director v2 (RGAI_AD_REEL_DIRECTOR=v1 selects it)."""

    def setUp(self):
        from unittest import mock
        patcher = mock.patch.dict("os.environ", {"RGAI_AD_REEL_DIRECTOR": "v1"})
        patcher.start()
        self.addCleanup(patcher.stop)


class ScriptTests(V1Writer, unittest.TestCase):
    def test_validate_cleans_and_bounds(self):
        s = mk.validate_script({**mk.PROBE_SCRIPT, "hook": "<b>Hi</b>\n" + "x" * 80,
                                "music_mood": "loud", "lines": [{"say": "Hello there friend", "caption": "", "shot": "spin"}] * 4})
        self.assertNotIn("<", s["hook"])
        self.assertLessEqual(len(s["hook"]), 36)
        self.assertEqual(s["music_mood"], "upbeat")
        self.assertTrue(all(x["shot"] in mk.SHOTS and x["caption"] for x in s["lines"]))

    def test_validate_rejects_bad_shapes(self):
        for bad in ({}, {"lines": []}, {"lines": [{"say": "a"}] * 3}, {"lines": [{"say": "word " * 30}] * 8}):
            with self.assertRaises(mk.MakeError):
                mk.validate_script(bad)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_script_call_sends_photo_and_line_only_and_prices_tokens(self):
        from PIL import Image
        seen, calls = {}, []

        def transport(url, headers, body):
            calls.append(json.loads(body))
            if len(calls) == 1:
                seen.update(url=url, headers=headers, body=json.loads(body))
            return {"choices": [{"message": {"content": json.dumps(mk.PROBE_SCRIPT)}}],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
        with tempfile.TemporaryDirectory() as d:
            Image.new("RGB", (800, 1200), (120, 0, 0)).save(d + "/p.png")
            usage = mk.write_script(d + "/p.png", "Festive sale\x00", d + "/s.json",
                                    endpoint="https://rgai.openai.azure.com", deployment="gpt-4.1-mini",
                                    api_key="k" * 20, transport=transport)
            script = json.loads(Path(d + "/s.json").read_text())
        self.assertEqual(seen["url"], "https://rgai.openai.azure.com/openai/v1/chat/completions")
        self.assertEqual(seen["headers"]["api-key"], "k" * 20)
        user = seen["body"]["messages"][1]["content"]
        self.assertEqual(json.loads(user[0]["text"]), {"retailer_line": "Festive sale"})
        self.assertTrue(user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertIn("Never invent prices", seen["body"]["messages"][0]["content"])
        self.assertEqual(user[1]["image_url"]["detail"], "high")
        # Second pass: a senior review of the draft with the same photo; tokens of both priced.
        self.assertEqual(len(calls), 2)
        self.assertIn("reviewing a junior's plan", calls[1]["messages"][0]["content"])
        self.assertIn('"draft"', calls[1]["messages"][1]["content"][0]["text"])
        self.assertTrue(usage["reviewed"])
        self.assertAlmostEqual(usage["usd"], 0.0024)
        self.assertEqual(len(script["lines"]), 5)
        # No GPU allowance: the planned ai_motion moment becomes a photo move; the poster stays.
        self.assertEqual([x["kind"] for x in script["lines"]], ["photo", "photo", "poster", "photo", "photo"])

    def test_wan_prompt_is_precise_and_guards_the_product(self):
        p = mk.wan_prompt({"subject": "Maroon silk saree, gold border", "action": "pallu sways gently",
                           "camera": "drone fly-through", "lighting": "warm light", "avoid": "colour shift"})
        self.assertIn("Maroon silk saree, gold border; pallu sways gently; camera slow push-in", p)
        self.assertIn("exactly as in the photo", p)
        self.assertIn("Avoid colour shift.", p)
        self.assertLessEqual(len(mk.wan_prompt({"subject": "x" * 500, "action": "y" * 500, "avoid": "z" * 500})), 300)
        self.assertIn("fabric moves", mk.wan_prompt(None))
        s = mk.validate_script(mk.PROBE_SCRIPT, max_motion=1)
        self.assertIn("camera slow push-in", s["lines"][1]["motion"])

    def test_plan_rules_cap_gpu_and_posters_and_keep_first_shot_full(self):
        raw = json.loads(json.dumps(mk.PROBE_SCRIPT))
        for ln in raw["lines"]:
            ln.update(kind="ai_motion", motion="fabric flows", poster_title="T")
        raw["lines"][0]["shot"] = "texture"
        s = mk.validate_script(raw, max_motion=1)
        kinds = [x["kind"] for x in s["lines"]]
        self.assertEqual(kinds[0], "photo")
        self.assertEqual(s["lines"][0]["shot"], "full")
        self.assertEqual(kinds.count("ai_motion"), 1)
        raw["lines"] = [dict(x, kind="poster") for x in raw["lines"]]
        self.assertEqual([x["kind"] for x in mk.validate_script(raw)["lines"]].count("poster"), mk.MAX_POSTERS)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_script_call_retries_rate_limit_then_succeeds(self):
        from PIL import Image
        calls, waits = [], []

        def transport(url, headers, body):
            calls.append(json.loads(body))
            if len(calls) < 3:
                raise mk.RateLimited(429, 7 if len(calls) == 1 else 0)
            return {"choices": [{"message": {"content": json.dumps(mk.PROBE_SCRIPT)}}], "usage": {}}
        with tempfile.TemporaryDirectory() as d:
            Image.new("RGB", (64, 64)).save(d + "/p.png")
            mk.write_script(d + "/p.png", "Sale", d + "/s.json", endpoint="https://rgai.openai.azure.com",
                            deployment="d", api_key="k" * 20, transport=transport, sleep=waits.append)
        self.assertEqual(len(calls), 4)  # draft after 2 retries, then the review
        self.assertEqual(waits, [7, 40.0])
        # Both passes together must fit the 10,000 tokens/minute DEV deployment.
        self.assertLessEqual(calls[0]["max_tokens"], 1000)
        per_call = len(calls[0]["messages"][0]["content"]) / 4 + 1100 + calls[0]["max_tokens"]
        self.assertLess(2 * per_call + len(calls[3]["messages"][0]["content"]) / 4, 10000)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_script_call_gives_up_after_bounded_retries(self):
        from PIL import Image
        waits = []

        def transport(url, headers, body):
            raise mk.RateLimited(429, 600)
        with tempfile.TemporaryDirectory() as d:
            Image.new("RGB", (64, 64)).save(d + "/p.png")
            with self.assertRaises(mk.MakeError) as ctx:
                mk.write_script(d + "/p.png", "Sale", d + "/s.json", endpoint="https://rgai.openai.azure.com",
                                deployment="d", api_key="k" * 20, transport=transport, sleep=waits.append)
        self.assertEqual(str(ctx.exception), "LLM_HTTP_429")
        self.assertEqual(waits, [65.0, 65.0, 65.0])

    @unittest.skipUnless(HAS_PIL and HAS_NUMPY, "Pillow/numpy not installed")
    def test_wide_photo_moves_stay_gentle(self):
        # A wide photo cropped to 9:16 used to whip-pan across its whole width.
        import numpy as np
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            grad = np.tile(np.linspace(0, 255, 1600, dtype=np.float32), (1067, 1)).astype(np.uint8)
            Image.fromarray(np.stack([grad] * 3, axis=-1)).save(d + "/wide.png")
            r = mk.Renderer(d + "/wide.png")
            for shot in ("texture", "zoom_detail", "pan_up", "pan_down"):
                a = np.asarray(r.shot_frame(shot, 0.5).convert("L"), dtype=np.float32)
                b = np.asarray(r.shot_frame(shot, 0.5 + 1 / 96).convert("L"), dtype=np.float32)
                self.assertLess(float(np.abs(a - b).mean()), 0.5, shot)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_phone_photo_rotation_is_honoured(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            im = Image.new("RGB", (1600, 900), (200, 30, 30))
            exif = im.getexif()
            exif[274] = 6  # stored sideways, shown upright by phones
            im.save(d + "/p.jpg", exif=exif)
            r = mk.Renderer(d + "/p.jpg")
            self.assertEqual(r.shot_frame("full", 0.0).size, (mk.W, mk.H))
            import base64, io
            data = base64.b64decode(mk.photo_data_url(d + "/p.jpg").split(",", 1)[1])
            w, h = Image.open(io.BytesIO(data)).size
            self.assertGreater(h, w)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_styles_grade_the_picture(self):
        from PIL import Image
        img = Image.new("RGB", (mk.W, mk.H), (120, 90, 60))
        for key, st in mk.RENDER_STYLES.items():
            g = mk.grade_fn(st)
            if key == "classic":
                self.assertIsNone(g)
            else:
                self.assertEqual(g(img).size, img.size)

    def test_fast_styles_cut_more_often(self):
        fast = {**mk.PROBE_SCRIPT, "style": "street_trend"}
        script = mk.validate_script(fast)
        self.assertEqual(script["style"], "street_trend")
        meta = {"lines": [{"seconds": 3.0} for _ in range(len(script["lines"]) + 1)]}
        tl = mk.timeline(script, meta)
        slow = mk.validate_script({**mk.PROBE_SCRIPT, "style": "luxury_editorial"})
        self.assertGreater(len(mk.shot_bounds(script, tl)), len(mk.shot_bounds(slow, mk.timeline(slow, meta))))
        self.assertNotIn("style", mk.validate_script({**mk.PROBE_SCRIPT, "style": "nope"}))

    def test_untrusted_endpoint_refused(self):
        for ep in ("http://x.openai.azure.com", "https://evil.example.com", "https://a.openai.azure.com/x"):
            with self.assertRaises(mk.MakeError):
                mk.write_script("p", "l", "o", endpoint=ep, deployment="d", api_key="k" * 20)

    def test_inr_uses_95_floor(self):
        self.assertEqual(mk.inr(0.01, 84), 0.95)
        self.assertEqual(mk.inr(0.01, 100), 1.0)


class LongVideoTabTests(V1Writer, unittest.TestCase):
    """Long video tab: the director writes the script first; the retailer's
    ticks become rules; the approved (edited) script is re-validated."""

    def test_ticks_become_director_rules_and_unknown_values_are_ignored(self):
        rules = mk.brief_rules({"video_type": "festival_special", "audience": ["women", "hackers"], "mood": "fun",
                                "style": "festive_glow", "language": "hinglish", "captions": False,
                                "notes": "Free alteration\u0000 this week"}, feedback="Make part 2 funnier")
        self.assertIn("festival special", rules)
        self.assertIn("AUDIENCE: women.", rules)
        self.assertNotIn("hackers", rules)
        self.assertIn("Hinglish", rules)
        self.assertIn("festive_glow", rules)
        self.assertIn("no on-screen captions", rules)
        self.assertIn("Free alteration this week", rules)
        self.assertIn("REWRITE", rules)
        self.assertIn("Make part 2 funnier", rules)
        self.assertEqual(mk.brief_rules({"style": "auto", "language": "english"}), "")
        self.assertEqual(mk.brief_rules({"style": "x; drop"}), "")

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_draft_is_one_script_per_part_with_scenes_and_the_rewrite_request(self):
        from PIL import Image
        calls = []

        def transport(url, headers, body):
            calls.append(json.loads(body))
            return {"choices": [{"message": {"content": json.dumps(mk.PROBE_SCRIPT)}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 50}}
        with tempfile.TemporaryDirectory() as d:
            Image.new("RGB", (600, 900), (120, 0, 0)).save(d + "/a.png")
            previous = {"parts": [{"lines": [{"say": "Old opening words"}]}, {"lines": [{"say": "Old part two"}]}]}
            draft = {"length_seconds": 60, "photos": [d + "/a.png"], "line": "Festive sale", "voice": "female",
                     "options": {"language": "hinglish", "mood": "fun"}, "feedback": "Shorter please",
                     "previous_script": previous}
            usage = mk.write_draft(draft, d + "/parts", d + "/out.json", endpoint="https://rgai.openai.azure.com",
                                   deployment="d", api_key="k" * 20, transport=transport, sleep=lambda s: None)
            doc = json.loads(Path(d + "/out.json").read_text())
        self.assertEqual(usage["parts"], 2)
        self.assertEqual(len(doc["parts"]), 2)
        self.assertEqual(doc["schema"], "retailgrowthai.long_video_script.v1")
        self.assertGreaterEqual(doc["scenes"], 2 * len(mk.PROBE_SCRIPT["lines"]))
        self.assertEqual(doc["parts"][1]["from_seconds"], 30)
        system = calls[0]["messages"][0]["content"]
        self.assertIn("Hinglish", system)
        self.assertIn("Shorter please", system)
        self.assertIn("Old opening words", system)
        self.assertIn("Old part two", calls[2]["messages"][0]["content"])
        self.assertFalse(any(x["kind"] == "ai_motion" for p in doc["parts"] for x in p["lines"]))  # CPU only

    def test_approved_script_is_revalidated_and_carries_caption_and_music_ticks(self):
        part = dict(mk.PROBE_SCRIPT)
        part["lines"] = [dict(x) for x in mk.PROBE_SCRIPT["lines"]]
        part["lines"][1]["say"] = "My own words for this line"
        part["lines"][1]["caption"] = ""
        part["lines"][2]["kind"] = "ai_motion"  # never GPU from an approved script
        with tempfile.TemporaryDirectory() as d:
            info = mk.approved_parts({"script": {"parts": [part, part]}, "options": {"music": False},
                                      "edited": True}, d)
            got = mk.part_scripts(d)
        self.assertEqual(info, {"parts": 2, "edited": True})
        self.assertEqual(got[0]["lines"][1]["caption"], "My own words for this line"[:28])
        self.assertEqual(got[0]["lines"][2]["kind"], "photo")
        self.assertFalse(got[0]["music"])
        self.assertTrue(got[0]["captions"])
        too_long = dict(part, lines=[dict(x, say="word " * 30) for x in part["lines"]])
        with tempfile.TemporaryDirectory() as d, self.assertRaises(mk.MakeError):
            mk.approved_parts({"script": {"parts": [too_long]}}, d)

    def test_queue_pins_draft_paths_and_job_uses_the_approved_script(self):
        ok = {"claimed": True, "shop_id": SHOP, "video_id": REQ, "lease_token": LEASE, "length_seconds": 120,
              "line": "Festive sale", "voice": "male", "options": {}, "feedback": None,
              "photo_object_paths": [SHOP + "/uploads/9c200000-0000-4000-8000-000000000001.jpg"]}
        self.assertIs(q.validate_draft(ok), ok)
        for bad in ({"photo_object_paths": ["9c000000-0000-4000-8000-000000000009/uploads/x.png"]},
                    {"length_seconds": 90}, {"length_seconds": 960}, {"voice": "robot"}, {"feedback": "x" * 501}):
            with self.assertRaises(q.QueueError):
                q.validate_draft({**ok, **bad})
        self.assertTrue(q.valid_seconds(420) and not q.valid_seconds(45) and not q.valid_seconds(930))
        job = (ROOT / "scripts/ops/ad_reel_job.py").read_text()
        self.assertIn('"approved", "--claim"', job)
        self.assertIn('"parts-approved"', job)
        self.assertIn("write_draft_once()", job)


class CartoonStoryTests(unittest.TestCase):
    """Long video "Cartoon story": story mode writes a Hindi cartoon the
    retailer reviews; the worker draws the approved story on CPU."""

    def transport(self, calls):
        lines = [
            ("sheru", "अरे मिष्टी, कैसी हो?"),
            ("mishti", "मैं ठीक हूँ, शेरू! आज मौसम कितना सुहाना है।"),
            ("sheru", "चलो साड़ी देखने चलें। वहाँ तुम्हारी पसंद के रंग मिलेंगे।"),
            ("mishti", "हाँ, चलो! मुझे नीले रंग की साड़ी बहुत पसंद है।"),
            ("sheru", "मुझे याद है पिछली बार तुमने वही रंग चुना था।"),
            ("mishti", "तुम्हें मेरी छोटी छोटी बातें भी याद रहती हैं।"),
            ("sheru", "तुम्हारे साथ घूमना मुझे अच्छा लगता है।"),
            ("mishti", "चलो दुकान के बाहर मिलते हैं, फिर साथ चलेंगे।"),
            ("sheru", "ठीक है, आज तुम्हारी पसंद की साड़ी देखेंगे।"),
            ("mishti", "पहले तुम भी अपनी पसंद बताना, फिर हम तय करेंगे।"),
            ("sheru", "देखो, दुकान सामने ही है।"),
            ("mishti", "अच्छा लगा आज तुम्हारे साथ आकर।"),
        ]
        beats = [{"speaker":sp,"line":line,"emotion":"happy","camera":"wide","move":"wave"} for sp,line in lines]
        def fake(url, headers, body):
            req = json.loads(body)
            calls.append(req)
            system = req["messages"][0]["content"]
            if "professional story architect" in system:
                obj = {"events":[{"id":"e1","event":"Two cats meet and visit the shop together."}],
                       "story_bible":"Two affectionate cats walk to the shop."}
            elif "Write the outline" in system:
                obj = {"title": "मिष्टी और शेरू", "logline": "x",
                       "characters":{"sheru":{"name":"शेरू","role":"friend","appearance":{"species":"cat","voice":"male"}},
                                     "mishti":{"name":"मिष्टी","role":"friend","appearance":{"species":"cat","voice":"female"}}},
                       "scenes":[{"title":"मुलाकात","set":"door","music":"theme","summary":"They meet.",
                                  "cast":["sheru","mishti"],"event_ids":["e1"],"target_seconds":60}]}
            elif "senior narrative editor" in system:
                from creative_director_v2 import STORY_DIMENSIONS
                obj = {"scores":{k:90 for k in STORY_DIMENSIONS},
                       "events":[{"id":"e1","scene":1,"quote":lines[2][1],"pass":True}],"issues":[],"pass":True}
            else:
                obj = {"beats": beats}
            return {"choices": [{"message": {"content": json.dumps(obj, ensure_ascii=False)}}],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
        return fake

    @mock.patch.dict(os.environ, {"RGAI_STORY_WRITER": "v2"})
    def test_story_draft_uses_ticked_cast_rewrite_and_saves_reviewable_scenes(self):
        sys.path.insert(0, str(ROOT / "scripts/ops/story_video"))
        import story_render
        calls = []
        draft = {"length_seconds": 60, "photos": [], "line": "Cats fall in love at our saree shop", "voice": "female",
                 "options": {"video_type": "cartoon_story", "cast": ["sheru", "mishti", "dragon"], "mood": "fun",
                             "language": "hindi", "notes": "end at the shop"},
                 "feedback": "make Mishti funnier", "previous_script": {"parts": [{"title": "पुराना सीन"}]}}
        with tempfile.TemporaryDirectory() as d:
            usage = mk.write_draft(draft, d + "/parts", d + "/out.json", endpoint="https://rgai.openai.azure.com",
                                   deployment="d", api_key="k" * 20, transport=self.transport(calls),
                                   sleep=lambda s: None)
            doc = json.loads(Path(d + "/out.json").read_text())
        self.assertEqual(doc["kind"], "story")
        self.assertEqual(usage["kind"], "story")
        self.assertEqual(len(doc["parts"]), 1)
        self.assertEqual(set(doc["cast"]), {"sheru", "mishti"})
        self.assertEqual(doc["cast"]["sheru"]["name"], "शेरू")
        self.assertEqual(doc["parts"][0]["lines"][0]["say"], "अरे मिष्टी, कैसी हो?")
        self.assertGreater(doc["usd"], 0)
        self.assertTrue(doc["quality"]["passed"])
        self.assertEqual(doc["quality"]["engine"], "creative_director_v2_narrative")
        user = calls[0]["messages"][1]["content"]
        self.assertIn("make Mishti funnier", user)
        self.assertIn("पुराना सीन", user)
        # The approved (edited) script goes back through the story checks: a
        # non-Hindi edit is dropped to a silent beat, never drawn as text.
        doc["parts"][0]["lines"][0]["say"] = "Buy now cheap cheap"
        story = story_render.from_review(doc)
        self.assertEqual(story["scenes"][0]["beats"][0]["line"], "")
        with self.assertRaises(mk.MakeError):
            mk.story_brief({**draft, "options": {"video_type": "cartoon_story", "cast": ["sheru"]}})

    def test_queue_and_job_route_stories_to_the_cpu_story_renderer(self):
        ok = {"claimed": True, "shop_id": SHOP, "video_id": REQ, "lease_token": LEASE, "length_seconds": 120,
              "line": "Cats", "voice": "female", "options": {"video_type": "cartoon_story", "cast": ["sheru", "mishti"]},
              "feedback": None, "photo_object_paths": [SHOP + "/uploads/9c200000-0000-4000-8000-000000000001.jpg"]}
        self.assertIs(q.validate_draft(ok), ok)
        job = (ROOT / "scripts/ops/ad_reel_job.py").read_text()
        self.assertIn('"story_video" / "story_render.py"', job)
        self.assertIn("return story_reel(", job)
        body = job.split("def story_reel(", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn("motion", body)
        queue = (ROOT / "scripts/ops/ad_reel_queue.py").read_text()
        self.assertIn('1 <= n <= 16 if story else n == d["length_seconds"] // 30', queue)


class StandaloneStoryTests(unittest.TestCase):
    def test_draft_accepts_empty_paths_only_for_story(self):
        d = {"claimed": True, "shop_id": SHOP, "video_id": REQ, "lease_token": LEASE,
             "length_seconds": 300, "line": "A schoolboy learns honesty. " * 20, "voice": "female",
             "options": {"video_type": "cartoon_story", "cast": ["sheru", "mishti"]},
             "photo_object_paths": []}
        self.assertIs(q.validate_draft(d), d)
        self.assertIn("learns honesty", mk.story_brief(d)["premise"])
        self.assertGreater(len(mk.story_brief(d)["premise"]), 300)
        with self.assertRaises(q.QueueError):
            q.validate_draft({**d, "options": {"video_type": "offer_sale"}})
        with self.assertRaises(q.QueueError):
            q.validate_draft({**d, "photo_object_paths": None})

    def test_null_source_requires_explicit_standalone_claim(self):
        c = claim(standalone_story=True, source_object_path=None)
        self.assertIs(q.validate_claim(c), c)
        with self.assertRaises(q.QueueError):
            q.validate_claim(claim(source_object_path=None))
        with self.assertRaises(q.QueueError):
            q.validate_claim(claim(standalone_story=True))
        with self.assertRaises(q.QueueError):
            q.validate_claim({**c, "output_object_path": REQ + ".mp4"})

    def test_story_render_does_not_pass_shop_photo(self):
        job = (ROOT / "scripts/ops/ad_reel_job.py").read_text()
        body = job.split("def story_reel(", 1)[1].split("\n\ndef ", 1)[0]
        self.assertNotIn('"--photo"', body)
        self.assertNotIn('"--shop-name"', body)
        render = (ROOT / "scripts/ops/story_video/story_render.py").read_text()
        self.assertIn("if photo is None:", render)
        self.assertIn('"-map", "0:v", "-map", "[a]"', render)


class LongReelTests(V1Writer, unittest.TestCase):
    def test_lengths_are_thirty_second_parts(self):
        self.assertEqual([mk.parts_for(x) for x in (30, 60, 180, 300, 600, 900)], [1, 2, 6, 10, 20, 30])
        self.assertEqual(mk.parts_for(420), 14)  # Long video slider: any whole minute
        with self.assertRaises(mk.MakeError):
            mk.parts_for(930)
        with self.assertRaises(mk.MakeError):
            mk.parts_for(45)
        self.assertEqual([mk.part_photo(["a", "b"], k) for k in (1, 2, 3)], ["a", "b", "a"])

    def test_part_rules_move_the_story_on_and_only_the_last_part_calls_to_action(self):
        self.assertEqual(mk.part_rule(None), "")
        first = mk.part_rule({"index": 1, "count": 3, "earlier": []})
        middle = mk.part_rule({"index": 2, "count": 3, "earlier": ["Festive silk", "Gold border"]})
        last = mk.part_rule({"index": 3, "count": 3, "earlier": []})
        self.assertIn("part 1 of 3", first)
        self.assertIn("NOT a call to action", first)
        self.assertIn("Never repeat", middle)
        self.assertIn("Gold border", middle)
        self.assertIn("final call to action", last)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_parts_get_their_own_photo_earlier_lines_and_one_gpu_allowance(self):
        from PIL import Image
        calls, waits = [], []

        def transport(url, headers, body):
            calls.append(json.loads(body))
            return {"choices": [{"message": {"content": json.dumps(mk.PROBE_SCRIPT)}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 50}}
        with tempfile.TemporaryDirectory() as d:
            Image.new("RGB", (600, 900), (120, 0, 0)).save(d + "/a.png")
            Image.new("RGB", (600, 900), (0, 0, 120)).save(d + "/b.png")
            usage = mk.write_parts([d + "/a.png", d + "/b.png"], "Festive sale", d + "/parts", 3,
                                   endpoint="https://rgai.openai.azure.com", deployment="d", api_key="k" * 20,
                                   transport=transport, sleep=waits.append, max_motion=1)
            scripts = mk.part_scripts(d + "/parts")
        self.assertEqual(usage["parts"], 3)
        self.assertEqual(len(scripts), 3)
        # Review on the first and last part only for a reel of 3+ parts: 3 drafts + 2 reviews.
        self.assertEqual(len(calls), 5)
        self.assertEqual(usage["reviewed"], 2)
        self.assertEqual(waits, [mk.PART_PACE, mk.PART_PACE])
        self.assertIn("part 2 of 3", calls[2]["messages"][0]["content"])
        self.assertIn("Festive silk is here", calls[2]["messages"][0]["content"])  # part 1's hook
        # Only part 1 may use the GPU shot.
        self.assertEqual([x["kind"] for x in scripts[0]["lines"]].count("ai_motion"), 1)
        self.assertEqual([x["kind"] for s in scripts[1:] for x in s["lines"]].count("ai_motion"), 0)

    def test_job_falls_back_to_thirty_seconds_and_queue_pins_extra_photos(self):
        job = (ROOT / "scripts/ops/ad_reel_job.py").read_text()
        self.assertIn('parts = {"parts": 1}', job)
        self.assertIn('"parts-render"', job)
        src = (ROOT / "scripts/ops/ad_reel_queue.py").read_text()
        self.assertIn('claim["shop_id"] + r"/uploads/" + UUID', src)
        self.assertIn("len(paths) > 19", src)


class LongReelBlobTests(unittest.TestCase):
    def test_long_reel_upload_goes_in_blocks_to_the_fixed_path_only(self):
        sent = []
        sas = "https://rgaireelsabc.blob.core.windows.net/ad-reels?sv=2022-11-02&sp=cw&sig=abc"
        with tempfile.TemporaryDirectory() as d:
            mp4 = Path(d) / "reel.mp4"
            mp4.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"x" * (q.BLOCK + 50_000))
            out = q.put_long_reel(claim(), mp4, sas, send=lambda m, u, b, h: sent.append((m, u, len(b), h)))
            self.assertEqual(out["blocks"], 2)
            path = "https://rgaireelsabc.blob.core.windows.net/ad-reels/" + SHOP + "/renders/" + REQ + ".mp4?"
            self.assertTrue(all(u.startswith(path) for _, u, _, _ in sent))
            self.assertIn("comp=blocklist", sent[-1][1])
            self.assertEqual(sent[-1][3]["x-ms-blob-content-type"], "video/mp4")
            for bad in ("", "https://evil.example/ad-reels?sig=x", "http://rgaireelsabc.blob.core.windows.net/ad-reels?sig=x"):
                with self.assertRaises(q.QueueError):
                    q.put_long_reel(claim(), mp4, bad, send=lambda *a: None)
            mp4.write_bytes(b"not an mp4" * 2000)
            with self.assertRaises(q.QueueError):
                q.put_long_reel(claim(), mp4, sas, send=lambda *a: None)

    def test_job_stores_only_reels_over_one_minute_in_blob(self):
        job = (ROOT / "scripts/ops/ad_reel_job.py").read_text()
        self.assertIn("if parts > 2:", job)
        self.assertIn('["--blob"] if blob else []', job)


@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class DirectorV2Tests(unittest.TestCase):
    """Default path: the v2 Creative Director plans the reel; a failure falls
    back to the v1 writer so no reel is lost."""

    def setUp(self):
        from PIL import Image
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.photo = self.tmp.name + "/p.png"
        Image.new("RGB", (600, 900), (120, 0, 30)).save(self.photo)
        sys.path.insert(0, str(ROOT / "ai-agents/src"))
        from ai_agents import feature2_creative_plan_v2 as v2
        self.v2 = v2
        garment = {"type": "saree", "colour": "deep maroon", "fabric": "silk", "work": "gold zari buttis",
                   "border": "gold border", "description": "deep maroon silk saree with gold zari buttis"}
        self.raw = v2.draft_raw(product="maroon silk saree", line="Diwali", garment=garment)

    def transport(self, replies, calls):
        def t(url, headers, body):
            calls.append(json.loads(body))
            r = replies[min(len(calls) - 1, len(replies) - 1)]
            return {"choices": [{"message": {"content": json.dumps(r)}}],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
        return t

    def write(self, transport, **kw):
        from unittest import mock
        with mock.patch.dict("os.environ", {"RGAI_AD_REEL_DIRECTOR": "v2"}):
            return mk.write_script(self.photo, "Diwali saree", self.tmp.name + "/part01.json",
                                   endpoint="https://rgai.openai.azure.com", deployment="gpt-4.1-mini",
                                   api_key="k" * 20, transport=transport, sleep=lambda s: None, **kw)

    def test_v2_plans_the_reel_and_keeps_the_plan(self):
        calls = []
        probe = self.v2.build_plan(self.raw, retailer={"business_name": "x"},
                                   options={"allow_gpu": True, "gpu_sources": ["ai_video"]})
        ok = {"checks": [{"shot_id": s["shot_id"], "ok": True} for s in probe["storyboard"]["shots"] if s["gpu"]]}
        usage = self.write(self.transport([self.raw, self.raw, ok], calls), max_motion=1)
        self.assertEqual(usage["director"], "v2")
        self.assertEqual(len(calls), 3)  # director, senior review, GPU prompt check
        self.assertNotIn("ai_image", usage["sources"])  # reel maker renders Wan clips only
        script = json.loads(Path(self.tmp.name + "/part01.json").read_text())
        mk.validate_script(script, max_motion=1)
        self.assertIn("ai_motion", [x["kind"] for x in script["lines"]])
        plan = json.loads(Path(self.tmp.name + "/part01.plan.json").read_text())
        self.assertEqual(plan["plan_sha256"], script["creative_plan_sha256"])
        # part_scripts() only reads partNN.json, never the plan beside it.
        self.assertEqual(len(mk.part_scripts(self.tmp.name)), 1)

    def test_silent_shots_become_cuts_not_long_holds(self):
        # Live reel 3b40442c (2026-12-06): one still ran 12.6 s and part 2 ended on a 10.7 s
        # end card because silent planned shots were dropped and the voice was short.
        from ai_agents.feature2_creative_plan_v2 import build_plan, to_ad_reel_script
        plan = build_plan(self.raw, retailer={"business_name": "x"}, options={})
        script = mk.validate_script(to_ad_reel_script(plan))
        self.assertEqual(script["director"], "v2")
        self.assertTrue(any(x.get("sub_shots") for x in script["lines"]))
        seq = [m for x in script["lines"] for m in [x["shot"]] + x.get("sub_shots", [])]
        self.assertTrue(all(a != b for a, b in zip(seq, seq[1:])), seq)
        # A short voice, like the live reel: about 2.2 s per line.
        meta = {"lines": [{"seconds": 2.2} for _ in range(len(script["lines"]) + 1)]}
        tl = mk.timeline(script, meta)
        bounds = mk.shot_bounds(script, tl)
        longest_photo = max(e - s0 for s0, e, shot, i in bounds if i is not None)
        self.assertLess(longest_photo, 6.5)
        self.assertLess(tl["total"] - tl["segments"][-1]["start"], 9.0)  # end card no longer swallows the slack
        plan_rows = mk.shot_plan(script, tl)
        self.assertEqual(sum(1 for r in plan_rows if r["kind"] == "end_card"), 1)

    def test_non_final_part_ends_on_a_bridge(self):
        calls = []
        self.write(self.transport([self.raw, self.raw], calls), part={"index": 1, "count": 2, "earlier": []})
        script = json.loads(Path(self.tmp.name + "/part01.json").read_text())
        self.assertEqual(script["cta"], mk.BRIDGE)
        self.assertIn("part 1 of 2", calls[0]["messages"][0]["content"])

    def test_v2_failure_falls_back_to_v1_writer(self):
        calls = []
        usage = self.write(self.transport([{"nonsense": True}, mk.PROBE_SCRIPT, mk.PROBE_SCRIPT], calls))
        self.assertNotIn("director", usage)
        script = json.loads(Path(self.tmp.name + "/part01.json").read_text())
        self.assertEqual(len(script["lines"]), len(mk.validate_script(mk.PROBE_SCRIPT)["lines"]))


class TimelineTests(unittest.TestCase):
    def test_reel_is_about_thirty_seconds_and_ordered(self):
        meta = {"rate": 24000, "lines": [{"seconds": 4.5}] * 5 + [{"seconds": 1.6}]}
        plan = mk.timeline(mk.PROBE_SCRIPT, meta)
        segs = plan["segments"]
        self.assertTrue(all(a["end"] <= b["start"] for a, b in zip(segs, segs[1:])))
        self.assertTrue(28 <= plan["total"] <= 35)

    def test_too_long_voice_fails(self):
        with self.assertRaises(mk.MakeError):
            mk.timeline(mk.PROBE_SCRIPT, {"rate": 24000, "lines": [{"seconds": 9}] * 6})

    @unittest.skipUnless(HAS_NUMPY, "numpy not installed")
    def test_music_is_generated_locally(self):
        with tempfile.TemporaryDirectory() as d:
            mk.make_music("festive", 6, d + "/m.wav")
            data, rate = mk.read_wav(d + "/m.wav")
        self.assertEqual(rate, mk.SR)
        self.assertGreater(float(abs(data).max()), 0.3)


class QueueClaimTests(unittest.TestCase):
    def test_claim_validation_pins_paths(self):
        q.validate_claim(claim())
        for bad in (claim(output_object_path=SHOP + "/renders/" + LEASE + ".mp4"),
                    claim(source_object_path="9c000000-0000-4000-8000-000000000002/uploads/x.png"),
                    claim(voice="robot"), claim(line="x"), claim(lease_token="nope")):
            with self.assertRaises(q.QueueError):
                q.validate_claim(bad)

    def test_workflow_never_prints_or_uploads_tenant_data(self):
        text = (ROOT / ".github/workflows/retail-dev-ad-reel.yml").read_text()
        reel = text.split("  reel:\n", 1)[1]
        self.assertNotIn("upload-artifact", reel)
        self.assertIn("::add-mask::$key", reel)
        self.assertIn("if: always() && env.CLAIMED == '1'", reel)
        self.assertNotIn("gpu", reel.lower().replace("no gpu", ""))
        probe = text.split("  probe:\n", 1)[1].split("  poll:\n", 1)[0]
        self.assertNotIn("secrets.", probe)


if __name__ == "__main__":
    unittest.main()
