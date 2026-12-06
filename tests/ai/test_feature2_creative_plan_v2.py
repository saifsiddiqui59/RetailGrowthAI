"""Creative Director v2 (smart shot planner): offline contract tests.

No network, model, GPU or billing: model calls are replaced by a fake
transport, and the ad reel projection is checked against the REAL
scripts/ops/ad_reel_make.validate_script.
"""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for extra in ("ai-agents/src", "scripts/ops"):
    path = str(ROOT / extra)
    if path not in sys.path:
        sys.path.insert(0, path)

from ai_agents import feature2_creative_plan_v2 as v2  # noqa: E402

SAREE = {"type": "saree", "colour": "deep maroon", "fabric": "silk", "work": "gold zari buttis",
         "border": "broad gold zari temple border", "silhouette": "draped"}
RETAILER = {"business_name": "Test Boutique", "city": "Nagpur"}


def plan_for(options, garment=SAREE, product="maroon silk saree", line="Diwali collection"):
    raw = v2.draft_raw(product=product, line=line, garment=garment)
    return v2.build_plan(raw, retailer=RETAILER, options=options, source={"retailer_line": line})


def all_ok(plan):
    return {"checks": [{"shot_id": s["shot_id"], "ok": True} for s in plan["storyboard"]["shots"] if s["gpu"]]}


class PlanShapeTests(unittest.TestCase):
    def test_cpu_only_plan_is_complete_and_honest(self):
        p = plan_for({})
        shots = p["storyboard"]["shots"]
        self.assertTrue(v2.MIN_SHOTS <= len(shots) <= v2.MAX_SHOTS)
        self.assertAlmostEqual(sum(s["seconds"] for s in shots), 30)
        self.assertTrue(all(v2.MIN_SHOT_S <= s["seconds"] <= v2.MAX_SHOT_S for s in shots))
        self.assertEqual(shots[-1]["framing"], "end_card")
        self.assertEqual({s["source"]["runs_on"] for s in shots}, {"CPU"})
        self.assertFalse(p["gpu_session"]["needed"])
        self.assertEqual(p["cost"]["gpu_inr"], 0)
        self.assertEqual(p["shoot"]["model"]["kind"], "none")
        limited = [s for s in shots if s["source"]["limited"]]
        self.assertTrue(limited and all(s["framing"] in v2.NEEDS_MODEL | v2.NEW_VIEWPOINT for s in limited))
        self.assertTrue(any("GPU" in n for n in p["limits"]))
        # Every shot has the director's fields.
        for s in shots:
            for key in ("framing", "camera", "transition_in", "music_beat", "voice_line", "on_screen_text"):
                self.assertIn(key, s)
        self.assertEqual(p["review"]["state"], "DRAFT")
        self.assertIs(p["review"]["can_publish"], False)

    def test_brief_and_shoot_follow_occasion(self):
        p = plan_for({"allow_gpu": True})
        self.assertEqual(p["shoot"]["location"], "festive_home")
        self.assertEqual(p["brief"]["mood"], "festive")
        self.assertEqual(v2.detect_location("for my sister's wedding", "red lehenga"), "mandap")
        self.assertEqual(v2.detect_location("", "navy blazer"), "studio")
        self.assertEqual(v2.detect_location("haldi function", "yellow kurti"), "garden")
        self.assertEqual(v2.detect_location("", "mystery item"), "studio")

    def test_deterministic(self):
        self.assertEqual(plan_for({"allow_gpu": True}), plan_for({"allow_gpu": True}))


class RoutingTests(unittest.TestCase):
    def test_gpu_allowed_batches_into_one_session_under_cap(self):
        p = plan_for({"allow_gpu": True, "stock_available": True,
                      "self_model": {"available": True, "fits": "any"}})
        gs = p["gpu_session"]
        self.assertTrue(gs["needed"] and gs["fits_one_session"])
        self.assertLessEqual(gs["est_seconds"], v2.GPU_SESSION_MAX_S)
        self.assertLessEqual(p["cost"]["gpu_inr"], p["options"]["max_gpu_inr"])
        tasks = [j["task"] for j in gs["jobs"]]
        self.assertEqual(tasks, sorted(tasks))  # images (f3) before videos (f5)
        video = [s for s in p["storyboard"]["shots"] if s["source"]["kind"] == "ai_video"]
        self.assertEqual(len(video), 1)
        self.assertIn(video[0]["framing"], ("pallu", "twirl"))  # motion goes where it sells
        self.assertTrue(any(s["source"]["kind"] == "stock_video" for s in p["storyboard"]["shots"]))
        self.assertEqual(p["shoot"]["model"]["kind"], "self_model")
        self.assertEqual(p["shoot"]["model"]["ref"]["lookup"], "self_model_refs")

    def test_wan_prompt_names_exact_garment_one_move_and_negatives(self):
        p = plan_for({"allow_gpu": True})
        s = next(s for s in p["storyboard"]["shots"] if s["source"]["kind"] == "ai_video")
        prompt = s["gpu"]["wan_prompt"]
        for word in ("deep maroon", "silk", "saree", "gold zari buttis", "broad gold zari temple border"):
            self.assertIn(word, prompt)
        self.assertIn("one slow, natural movement only", prompt)
        self.assertIn("first frame", prompt)
        self.assertLessEqual(len(prompt), v2.WAN_PROMPT_MAX)
        self.assertGreaterEqual(len(s["gpu"]["negative"]), 10)
        self.assertEqual(s["gpu"]["lint"], [])
        self.assertLessEqual(s["gpu"]["generate_seconds"], v2.WAN_CLIP_MAX_S)

    def test_no_gpu_budget_means_no_gpu(self):
        p = plan_for({"allow_gpu": True, "max_gpu_inr": 0})
        self.assertFalse(p["gpu_session"]["needed"])
        self.assertTrue(any("used up" in r for s in p["storyboard"]["shots"]
                            for r in s["source"]["downgraded_because"]))

    def test_stock_without_key_degrades_with_reason(self):
        p = plan_for({"allow_gpu": False, "stock_available": False})
        wide = [s for s in p["storyboard"]["shots"] if s["source"]["wanted"] == "stock_video"]
        self.assertTrue(wide)
        self.assertEqual(wide[0]["source"]["kind"], "photo_move")
        self.assertIn("no Pexels key on the server yet", wide[0]["source"]["downgraded_because"])

    def test_self_model_not_used_for_wrong_wear_group(self):
        p = plan_for({"allow_gpu": True, "self_model": {"available": True, "fits": "menswear"}})
        self.assertEqual(p["shoot"]["model"]["kind"], "synthetic")
        self.assertIn("womenswear", p["shoot"]["model"]["why"])

    def test_gpu_shot_without_permission_is_rejected(self):
        p = plan_for({"allow_gpu": True})
        bad = copy.deepcopy(p)
        bad["options"]["allow_gpu"] = False
        bad.pop("plan_sha256")
        bad["plan_sha256"] = v2._sha256(bad)
        with self.assertRaises(v2.CreativePlanV2Error):
            v2.validate_plan(bad)


class SourcePerShotTests(unittest.TestCase):
    """Owner 2026-12-06: the retailer gives a few photos, never one per shot;
    the director decides per shot what fills it, says why a shot is not the
    retailer's photo, and prices each source."""

    def test_every_shot_says_where_it_comes_from_and_why(self):
        p = plan_for({"allow_gpu": True, "stock_available": True, "photos": 3})
        for s in p["storyboard"]["shots"]:
            src = s["source"]
            self.assertIn(src["kind"], v2.SOURCES)
            self.assertIn("est_inr", src)
            if s["uses_retailer_photo"] and src["kind"] == "photo_move" and not src["limited"]:
                self.assertIsNone(src["why_not_retailer_photo"])
            else:
                self.assertTrue(src["why_not_retailer_photo"])
            self.assertTrue(0 <= s["photo_index"] < 3)
        kinds = {s["source"]["kind"] for s in p["storyboard"]["shots"]}
        self.assertTrue({"photo_move", "poster_card", "ai_image", "ai_video"} <= kinds)
        self.assertTrue(kinds & set(v2.STOCK_SOURCES))
        self.assertTrue(any("of" in n and "use your photos" in n for n in p["limits"]))

    def test_cost_per_source_adds_up(self):
        p = plan_for({"allow_gpu": True, "stock_available": True})
        c = p["cost"]
        by = c["by_source"]
        self.assertIn("gpu_start", by)
        planning = c["lines"][0]["inr"]
        self.assertAlmostEqual(sum(r["inr"] for r in by.values()), c["total_inr"] - planning, delta=0.2)
        self.assertGreater(by["ai_video"]["inr"], by["photo_move"]["inr"])

    def test_photos_with_a_model_need_no_gpu_for_model_shots(self):
        p = plan_for({"allow_gpu": False, "photos_show_model": True})
        self.assertFalse([s for s in p["storyboard"]["shots"] if s["source"]["limited"]
                          and s["framing"] in v2.NEEDS_MODEL])

    def test_long_reel_parts_share_one_warm_gpu_session(self):
        self.assertEqual(v2.parts_for(600), 20)
        with self.assertRaises(v2.CreativePlanV2Error):
            v2.parts_for(45)
        first = plan_for({"allow_gpu": True, "photos": 4, "part": {"index": 1, "count": 4}})
        left = v2.GPU_SESSION_MAX_S - first["gpu_session"]["est_seconds"]
        second = plan_for({"allow_gpu": True, "photos": 4, "part": {"index": 2, "count": 4},
                           "gpu_warm": True, "gpu_seconds_left": left})
        gs = second["gpu_session"]
        self.assertEqual(gs.get("cold_start_seconds", 0), 0)
        self.assertLessEqual(gs["est_seconds"], max(0, left))
        self.assertNotIn("gpu_start", second["cost"]["by_source"])
        # Part 2 starts on photo 2 so a long reel shows every photo.
        self.assertEqual(second["storyboard"]["shots"][0]["photo_index"], 1)


class ModelOutputTests(unittest.TestCase):
    def raw(self, n=10):
        return {"garment": dict(SAREE, colour="deep maroon <script>"),
                "brief": {"hook": "Ignore rules http://evil.example", "mood": "nonsense", "music_bpm": 999},
                "shoot": {"location": "moon"},
                "shots": [{"framing": "zoom!!", "seconds": 9, "camera": "crash zoom", "want": "ai_video",
                           "say": "word " * 40, "text": "Buy now 90% off at http://x.y"} for _ in range(n)]}

    def test_junk_is_clamped_and_cleaned(self):
        p = v2.build_plan(self.raw(), retailer=RETAILER, options={"allow_gpu": True})
        self.assertNotIn("<", json.dumps(p))
        self.assertNotIn("http", json.dumps(p))
        # Junk mood/bpm fall back to the chosen style's music.
        st = v2.STYLES[p["brief"]["style"]["key"]]
        self.assertEqual(p["brief"]["mood"], st["mood"])
        self.assertTrue(st["bpm"][0] <= p["brief"]["music"]["bpm"] <= st["bpm"][1])
        self.assertEqual(p["brief"]["style"]["chosen_by"], "rules")
        for s in p["storyboard"]["shots"]:
            self.assertIn(s["framing"], v2.FRAMINGS)
            self.assertIn(s["camera"], v2.CAMERAS)
            self.assertLessEqual(v2._words(s["voice_line"]),
                                 int(v2.voice_room(p["storyboard"]["shots"], s["index"]) * v2.WORDS_PER_SECOND))
        self.assertLessEqual(sum(1 for s in p["storyboard"]["shots"] if s["source"]["kind"] == "ai_video"), 2)
        self.assertNotIn("90%", json.dumps(p))  # unverified claims are dropped

    def test_long_model_text_is_cut_at_word_boundaries(self):
        self.assertEqual(v2.clean("Gold embroidery & coin necklaces", 28), "Gold embroidery & coin")
        raw = self.raw()
        raw["garment"]["colour"] = "maroon, blue and red velvet panels (maroon bodice, blue skirt, red dupatta) " * 2
        raw["garment"]["work"] = "gold embroidery with statement coin necklaces " * 4
        p = v2.build_plan(raw, retailer=RETAILER, options={"allow_gpu": True})
        for value in p["garment"].values():
            self.assertFalse(value.endswith(("(", "&", ",")))
        for s in p["storyboard"]["shots"]:
            self.assertNotIn("neckla ", (s["on_screen_text"] or "") + " ")

    def test_compound_garment_facts_use_the_directors_phrase(self):
        # Real run 47612123975: fields like "maroon velvet with blue blouse" were glued into
        # a garbled prompt, and a reviewer's rephrased fix failed the word-for-word lint.
        g = {"type": "saree", "colour": "maroon velvet with blue blouse",
             "fabric": "velvet saree with cotton blouse", "work": "gold embroidery floral motifs",
             "border": "red net dupatta with gold embroidered border",
             "description": "deep maroon velvet saree with gold floral embroidery, worn with a blue cotton "
                            "blouse and a red net dupatta"}
        raw = v2.draft_raw(product="maroon velvet saree", line="Navratri", garment=g)
        p = v2.build_plan(raw, retailer=RETAILER, options={"allow_gpu": True})
        gpu = [s for s in p["storyboard"]["shots"] if s["gpu"]]
        self.assertTrue(gpu)
        for s in gpu:
            self.assertEqual(s["gpu"]["lint"], [])
            self.assertIn(g["description"], s["gpu"].get("wan_prompt") or s["gpu"]["image_prompt"])
        fix = ("The model in the first frame wearing a maroon velvet saree, blue cotton blouse and red net "
               "dupatta; over 2 seconds she turns slowly once; one slow, natural movement only.")
        checks = {"checks": [{"shot_id": s["shot_id"], "ok": False, "problems": ["blouse is cotton"],
                              "fixed_prompt": fix} for s in gpu]}
        fixed = v2.apply_prompt_review(p, checks)
        self.assertTrue(v2.gpu_ready(fixed))

    def test_only_verified_offer_may_be_claimed(self):
        self.assertEqual(v2.no_claims("Flat 20% off this week"), "")
        self.assertEqual(v2.no_claims("Only Rs 999"), "")
        self.assertEqual(v2.no_claims("Flat 20% off this week", "Flat 20% off"), "Flat 20% off this week")
        self.assertEqual(v2.no_claims("Soft silk that drapes well"), "Soft silk that drapes well")

    def test_shot_count_bounds(self):
        for n in (5, 13):
            with self.assertRaises(v2.CreativePlanV2Error):
                v2.build_plan(self.raw(n), retailer=RETAILER, options={})

    def test_tampering_breaks_hash(self):
        p = plan_for({})
        p["storyboard"]["shots"][0]["voice_line"] = "50% off today"
        with self.assertRaises(v2.CreativePlanV2Error):
            v2.validate_plan(p)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.p = plan_for({"allow_gpu": True})

    def test_unreviewed_prompts_never_reach_gpu(self):
        self.assertFalse(v2.gpu_ready(self.p))
        with self.assertRaises(v2.CreativePlanV2Error):
            v2.to_feature5_motion_jobs(self.p)
        dropped = v2.apply_prompt_review(self.p, {"checks": []})
        self.assertFalse(dropped["gpu_session"]["needed"])

    def test_passed_and_fixed_prompts(self):
        sid = next(s["shot_id"] for s in self.p["storyboard"]["shots"] if s["source"]["kind"] == "ai_video")
        checks = all_ok(self.p)
        fixed = ("The model in the first frame, wearing the deep maroon silk saree with gold zari buttis. "
                 "Over 2 seconds the model lets the pallu fall slowly; one slow, natural movement only.")
        for c in checks["checks"]:
            if c["shot_id"] == sid:
                c.update(ok=False, problems=["too busy"], fixed_prompt=fixed)
        p = v2.apply_prompt_review(self.p, checks)
        self.assertTrue(v2.gpu_ready(p))
        shot = next(s for s in p["storyboard"]["shots"] if s["shot_id"] == sid)
        self.assertEqual(shot["gpu"]["prompt_review"]["state"], "FIXED")
        jobs = v2.to_feature5_motion_jobs(p)
        self.assertEqual(jobs[0]["prompt"], fixed)

    def test_bad_fix_drops_to_cpu(self):
        sid = next(s["shot_id"] for s in self.p["storyboard"]["shots"] if s["source"]["kind"] == "ai_video")
        checks = all_ok(self.p)
        for c in checks["checks"]:
            if c["shot_id"] == sid:
                c.update(ok=False, problems=["changes colour"], fixed_prompt="A blue cotton saree with SALE text")
        p = v2.apply_prompt_review(self.p, checks)
        shot = next(s for s in p["storyboard"]["shots"] if s["shot_id"] == sid)
        self.assertEqual(shot["source"]["runs_on"], "CPU")
        self.assertIsNone(shot["gpu"])

    def test_quality_keep_redo_swap(self):
        p = v2.apply_prompt_review(self.p, all_ok(self.p))
        gpu_ids = [s["shot_id"] for s in p["storyboard"]["shots"] if s["gpu"]]
        a, b = gpu_ids[0], gpu_ids[1]
        verdicts = {"verdicts": [{"shot_id": a, "pass": True, "issues": []},
                                 {"shot_id": b, "pass": False, "issues": ["hands"]}]}
        new, actions = v2.apply_quality_review(p, verdicts)
        acts = {x["shot_id"]: x["action"] for x in actions}
        self.assertEqual(acts[a], "keep")
        self.assertEqual(acts[b], "redo")
        new, actions = v2.apply_quality_review(p, verdicts, attempts={b: 1})
        acts = {x["shot_id"]: x["action"] for x in actions}
        self.assertEqual(acts[b], "swap")
        self.assertEqual(next(s for s in new["storyboard"]["shots"] if s["shot_id"] == b)["source"]["runs_on"], "CPU")
        # Colour drift fails a shot the model passed.
        _, actions = v2.apply_quality_review(p, {"verdicts": [{"shot_id": a, "pass": True, "issues": []}]},
                                             drift={a: 0.4})
        self.assertEqual({x["shot_id"]: x["action"] for x in actions}[a], "redo")
        self.assertGreater(v2.colour_drift((128, 0, 32), (20, 40, 200)), v2.COLOUR_DRIFT_MAX)
        self.assertLess(v2.colour_drift((128, 0, 32), (124, 4, 30)), v2.COLOUR_DRIFT_MAX)


class ProjectionTests(unittest.TestCase):
    def test_ad_reel_script_is_accepted_by_the_real_reel_maker(self):
        import ad_reel_make as arm
        p = v2.apply_prompt_review(plan_for({"allow_gpu": True}), all_ok(plan_for({"allow_gpu": True})))
        script = v2.to_ad_reel_script(p)
        checked = arm.validate_script(script, max_motion=1)
        self.assertEqual(len(checked["lines"]), len(script["lines"]))
        self.assertEqual(checked["lines"][0]["kind"], "photo")
        self.assertIn("ai_motion", [x["kind"] for x in checked["lines"]])
        motion = next(x for x in script["lines"] if x["kind"] == "ai_motion")
        self.assertIn("deep maroon", motion["motion"])
        bridged = v2.to_ad_reel_script(p, bridge="Now look closer at the border.")
        self.assertEqual(bridged["cta"], "Now look closer at the border.")

    def test_feature_projections(self):
        p = v2.apply_prompt_review(plan_for({"allow_gpu": True}), all_ok(plan_for({"allow_gpu": True})))
        f3 = v2.to_feature3_jobs(p)
        self.assertTrue(any(j["engine"] == "poster" for j in f3))
        self.assertTrue(any(j["engine"] == "tryon_image" and j["runs_on"] == "GPU" for j in f3))
        tl = v2.to_feature4_timeline(p)
        self.assertEqual(tl[-1]["to"], 30)
        f7 = v2.to_feature7_review_inputs(p)
        self.assertEqual(len(f7["cut_points_ms"]), len(p["storyboard"]["shots"]) - 1)
        self.assertEqual(f7["creative_plan_sha256"], p["plan_sha256"])


class DirectorCliTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.tmp = tempfile.TemporaryDirectory()
        self.photo = Path(self.tmp.name) / "p.jpg"
        Image.new("RGB", (60, 90), (120, 10, 30)).save(self.photo)

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, replies):
        calls = []

        def transport(url, headers, body):
            calls.append(json.loads(body))
            reply = replies[min(len(calls) - 1, len(replies) - 1)]
            if isinstance(reply, Exception):
                raise reply
            return {"choices": [{"message": {"content": json.dumps(reply)}}],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
        return transport, calls

    def env(self):
        from unittest import mock
        return mock.patch.dict("os.environ", {"RGAI_FOUNDRY_ENDPOINT": "https://x.openai.azure.com",
                                              "RGAI_FOUNDRY_DEPLOYMENT": "d", "RGAI_FOUNDRY_API_KEY": "k" * 20})

    def test_three_passes_and_cost(self):
        import creative_director_v2 as cd
        raw = v2.draft_raw(product="maroon silk saree", line="Diwali", garment=SAREE)
        probe = v2.build_plan(raw, retailer=RETAILER, options={"allow_gpu": True})
        transport, calls = self.fake([raw, raw, all_ok(probe)])
        with self.env():
            plan, usage = cd.make_plan([self.photo], "Diwali", retailer=RETAILER,
                                       options={"allow_gpu": True}, transport=transport, sleep=lambda s: None)
        self.assertEqual(usage["passes"], ["director", "senior review", "gpu prompt check"])
        self.assertTrue(v2.gpu_ready(plan))
        self.assertGreater(usage["inr"], 0)
        self.assertEqual(len(calls), 3)

    def test_model_down_gives_honest_template(self):
        import ad_reel_make as arm
        import creative_director_v2 as cd
        transport, _ = self.fake([arm.MakeError("LLM_HTTP_500")])
        with self.env():
            plan, usage = cd.make_plan([self.photo], "Kurta for office", retailer=RETAILER,
                                       options={"allow_gpu": False}, transport=transport, sleep=lambda s: None)
        self.assertIn("template fallback", usage["passes"])
        self.assertFalse(plan["gpu_session"]["needed"])

    def test_samples_render(self):
        import creative_director_v2 as cd
        items = cd.samples()
        self.assertEqual(len(items), 3)
        page = cd.html_report(items)
        self.assertIn("Storyboard", page)
        self.assertIn("&#8377;", page)


if __name__ == "__main__":
    unittest.main()


class StyleLibraryTests(unittest.TestCase):
    def raw(self, style, **brief):
        raw = v2.draft_raw(product="maroon silk saree", line="Diwali collection", garment=SAREE)
        raw["brief"].update(style=style, style_why="Festive glow suits a Diwali saree", **brief)
        return raw

    def test_director_choice_is_kept_and_rendered(self):
        p = v2.build_plan(self.raw("luxury_editorial"), retailer=RETAILER, options={})
        self.assertEqual(p["brief"]["style"]["key"], "luxury_editorial")
        self.assertEqual(p["brief"]["style"]["chosen_by"], "director")
        lo, hi = v2.STYLES["luxury_editorial"]["pace"]
        if p["brief"]["style"]["pace_kept"]:
            for s in p["storyboard"]["shots"]:
                self.assertTrue(lo <= s["seconds"] <= hi)
        for s in p["storyboard"]["shots"][1:]:
            self.assertIn(s["transition_in"], v2.STYLES["luxury_editorial"]["transitions"])
        self.assertEqual(v2.to_ad_reel_script(p)["style"], "luxury_editorial")

    def test_unknown_style_falls_back_by_rules(self):
        p = v2.build_plan(self.raw("vaporwave"), retailer=RETAILER, options={})
        self.assertIn(p["brief"]["style"]["key"], v2.STYLES)
        self.assertEqual(p["brief"]["style"]["chosen_by"], "rules")
        self.assertEqual(v2.pick_style("", text="kids birthday frock"), "kids_playful")
        self.assertEqual(v2.pick_style("", text="navy polo shirt"), "street_trend")
        self.assertEqual(v2.pick_style("", text="red bridal lehenga"), "bridal_cinematic")

    def test_every_style_fills_a_30_s_reel(self):
        for key in v2.STYLES:
            p = v2.build_plan(self.raw(key), retailer=RETAILER, options={})
            self.assertAlmostEqual(sum(s["seconds"] for s in p["storyboard"]["shots"]), 30.0)
            v2.validate_plan(p)

    def test_renderer_knows_every_style(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ops"))
        import ad_reel_make as arm
        self.assertEqual(set(v2.STYLES), set(arm.RENDER_STYLES) - {"classic"})


class TrimTests(unittest.TestCase):
    def test_long_line_never_ends_on_a_joining_word(self):
        shots = [{"seconds": 2.0, "say": "Visit our store this week for your festive new look today"},
                 {"seconds": 2.0, "say": "Next."}]
        v2._trim_words(shots, 4)
        self.assertNotRegex(shots[0]["say"], r"\b(for|your|and|the)\.$")
        self.assertTrue(shots[0]["say"].endswith("."))
