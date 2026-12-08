"""Lip-sync presenter for the flat sales ad (owner request 2026-12-06): offline checks."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
sys.path.insert(0, str(ROOT / "poster-engine"))
sys.path.insert(0, str(ROOT / "lipsync"))
sys.path.insert(0, str(ROOT))

import gpu_dev_session_run as run  # noqa: E402
import lipsync_inputs as li  # noqa: E402
import lipsync_session as ls  # noqa: E402

ONCE = ROOT / ".github/workflows/retail-dev-gpu-session-once.yml"
U1 = "0a1b2c3d-1111-4222-8333-444455556666"
U2 = "9f8e7d6c-1111-4222-8333-444455556666"


ONCE_AD = ROOT / ".github/workflows/retail-dev-flat-ad-once.yml"


class Spec(unittest.TestCase):
    def good(self):
        return {"segments": [{"name": "seg01", "face": U1 + "/presenter-hall-1.png",
                              "audio": "voice/" + U2 + "/seg01.wav"}]}

    def test_good_spec_makes_manifest(self):
        segs = li.parse_spec(json.dumps(self.good()))
        self.assertEqual(li.manifest(segs), {"segments": [
            {"name": "seg01", "face": "seg01.png", "audio": "seg01.wav", "steps": 20}]})

    def test_rejects_paths_outside_session_outputs(self):
        for face in ("../x.png", U1 + "/inputs/person.jpg", "staged-inputs/" + U1 + "/key.pem",
                     U1 + "/presenter-hall-1.png?x"):
            spec = self.good()
            spec["segments"][0]["face"] = face
            with self.subTest(face=face), self.assertRaises(li.SpecError):
                li.parse_spec(json.dumps(spec))
        spec = self.good()
        spec["segments"][0]["audio"] = U1 + "/seg01.wav"
        with self.assertRaises(li.SpecError):
            li.parse_spec(json.dumps(spec))

    def test_rejects_duplicates_and_too_many(self):
        spec = self.good()
        spec["segments"].append(dict(spec["segments"][0]))
        with self.assertRaises(li.SpecError):
            li.parse_spec(json.dumps(spec))
        spec = {"segments": [dict(self.good()["segments"][0], name="seg%02d" % i) for i in range(9)]}
        with self.assertRaises(li.SpecError):
            li.parse_spec(json.dumps(spec))


class Session(unittest.TestCase):
    def test_manifest_validation(self):
        ok = {"segments": [{"name": "seg01", "face": "seg01.png", "audio": "seg01.wav"}]}
        self.assertEqual(ls.parse_manifest(json.dumps(ok).encode())[0]["steps"], 20)
        bad = {"segments": [{"name": "seg01", "face": "../seg01.png", "audio": "seg01.wav"}]}
        with self.assertRaises(ls.SessionError):
            ls.parse_manifest(json.dumps(bad).encode())

    def test_time_budget(self):
        self.assertTrue(ls.should_start(100, 8, None))
        self.assertFalse(ls.should_start(700, 8, 20))
        self.assertTrue(ls.should_start(300, 8, 20))


class Runner(unittest.TestCase):
    def test_lipsync_mode_uses_its_own_image_job_and_command(self):
        self.assertEqual(run.MODE_SETS["lipsync"], ("lipsync",))
        self.assertEqual(run.JOBS["lipsync"][0], "rgai-dev-lipsync-t4")
        self.assertTrue(run.LIPSYNC_IMAGE.fullmatch("ghcr.io/saifsiddiqui59/retailgrowthai-lipsync@sha256:" + "a" * 64))
        self.assertFalse(run.IMAGE.fullmatch("ghcr.io/saifsiddiqui59/retailgrowthai-lipsync@sha256:" + "a" * 64))
        self.assertEqual(run.COMMANDS["lipsync"], "/opt/retailgrowthai/lipsync/lipsync_session.py")

    def test_input_names(self):
        run.check_input_names("lipsync", ["manifest.json", "seg01.png", "seg01.wav"])
        run.check_input_names("presenter", sorted(run.PRESENTER_FILES))
        for mode, names in (("lipsync", ["seg01.png"]), ("lipsync", ["manifest.json", "key.pem"]),
                            ("presenter", ["person.jpg"]), ("self_tryon", ["manifest.json"])):
            with self.subTest(mode=mode, names=names), self.assertRaises(run.SessionDenied):
                run.check_input_names(mode, names)

    def test_workflow_offers_modes_and_checks_lipsync_image(self):
        text = ONCE.read_text()
        self.assertIn('options: ["f3,f5", self_tryon, presenter, lipsync, walk, talk]', text)
        self.assertIn("retailgrowthai-lipsync@sha256:[0-9a-f]{64}$", text)
        self.assertIn("scripts/ops/lipsync_inputs.py", text)
        self.assertIn("scripts/ops/walk_inputs.py", text)


class Presenter(unittest.TestCase):
    def setUp(self):
        try:
            import gpu_dev_session as g
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        self.g = g

    def test_variants_use_room_face_outfit_and_name_hands(self):
        rooms = {r for _, r, _ in self.g.PRESENTER_VARIANTS}
        self.assertEqual(rooms, {"hall", "bedroom", "kitchen"})
        for name, room, head in self.g.PRESENTER_VARIANTS:
            self.assertTrue(name.startswith("presenter-"))
            self.assertIn("hand", head)
        self.assertIn("lips relaxed", self.g.PRESENTER_KEEP)
        self.assertNotIn("logo", self.g.PRESENTER_KEEP.replace("no logos", ""))


class FacePoints(unittest.TestCase):
    def test_maps_brows_and_nose_into_latentsync_slots(self):
        try:
            import numpy as np
            import face_points as fp
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        mesh = np.zeros((478, 2))
        for i in fp.MP_BROW_IMAGE_LEFT:
            mesh[i] = (100, 50)
        for i in fp.MP_BROW_IMAGE_RIGHT:
            mesh[i] = (200, 50)
        for i in fp.MP_NOSE_CENTRE:
            mesh[i] = (150, 110)
        lmk = fp.points_to_106(mesh)
        # Exactly the points LatentSync's ImageProcessor.affine_transform reads.
        left = lmk[[43, 48, 49, 51, 50]].mean(0)
        right = lmk[101:106].mean(0)
        nose = lmk[[74, 77, 83, 86]].mean(0)
        self.assertEqual(tuple(left), (100, 50))
        self.assertEqual(tuple(right), (200, 50))
        self.assertEqual(tuple(nose), (150, 110))


    def test_midshot_crop_is_3_by_4_around_the_face_and_inside_the_frame(self):
        try:
            import numpy as np
            import face_points as fp
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        mesh = np.array([[370.0, 230.0], [430.0, 300.0]])  # a 60 px face in a 768x1024 still
        x, y, w, h = fp.presenter_crop_box(mesh, 768, 1024)
        self.assertAlmostEqual(h / w, 4 / 3, places=2)
        self.assertTrue(0 <= x and x + w <= 768 and 0 <= y and y + h <= 1024)
        self.assertTrue(x < 370 and x + w > 430 and y < 230)
        x, y, w, h = fp.presenter_crop_box(np.array([[5.0, 5.0], [65.0, 75.0]]), 768, 1024)
        self.assertEqual((x, y), (0, 0))


if __name__ == "__main__":
    unittest.main()


class PresenterSets(unittest.TestCase):
    def setUp(self):
        try:
            import gpu_dev_session as g
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        self.g = g

    def test_close_set_is_head_and_shoulders_and_selected_by_env(self):
        self.assertIs(self.g.presenter_variants({}), self.g.PRESENTER_VARIANTS)
        close = self.g.presenter_variants({"RGAI_PRESENTER_SET": "close"})
        self.assertEqual({r for _, r, _ in close}, {"hall", "bedroom", "kitchen"})
        for name, _, head in close:
            self.assertTrue(name.startswith("presenter-close-"))
            self.assertIn("head-and-shoulders", head)
            self.assertIn("looking straight into the camera", head)
            self.assertTrue(head.startswith("Image 1 is a real photo of a man"))
        for word in ("shoes", "chinos", "khaki"):
            self.assertNotIn(word, self.g.PRESENTER_CLOSE_KEEP)
        with self.assertRaises(self.g.SessionError):
            self.g.presenter_variants({"RGAI_PRESENTER_SET": "full"})


class FlatAdV2(unittest.TestCase):
    def test_v2_scripts_compile_and_voices_are_licensed(self):
        import py_compile
        for f in ("flat_ad_assemble_v2.py", "flat_ad_voice.py"):
            py_compile.compile(str(ROOT / "scripts/ops" / f), doraise=True)
        src = (ROOT / "scripts/ops/flat_ad_voice.py").read_text()
        self.assertIn('"parler": "Apache-2.0"', src)
        self.assertIn('"kokoro": "Apache-2.0"', src)
        wf = (ROOT / ".github/workflows/retail-dev-flat-ad-once.yml").read_text()
        self.assertIn("flat_ad_assemble_v2.py", wf)
        self.assertIn("options: [v3, v2, v1]", wf)


class Walk(unittest.TestCase):
    def test_walk_spec_and_manifest_are_bounded(self):
        import walk_inputs as w
        u = "3bcd7833-621c-45b5-8621-ca059c489aa2"
        good = {"clips": [{"name": "walk-hall", "image": u + "/presenter-hall-2.png", "prompt": "He walks."},
                          {"name": "walk-bedroom", "image": u + "/room-bedroom.png", "prompt": "Dolly in."}]}
        clips = w.parse_spec(json.dumps(good))
        self.assertEqual([c["image"] for c in clips], ["walk-01.png", "walk-02.png"])
        for bad in ({"clips": []}, {"clips": [{"name": "x", "image": u + "/presenter-a.png", "prompt": "abc"}]},
                    {"clips": [{"name": "walk-a", "image": "../x.png", "prompt": "abc"}]},
                    {"clips": [{"name": "walk-a", "image": u + "/person.jpg", "prompt": "abc"}]},
                    {"clips": [{"name": "walk-a", "image": u + "/room-a.png", "prompt": "a\nb"}]}):
            with self.assertRaises(w.SpecError):
                w.parse_spec(json.dumps(bad))
        run.check_input_names("walk", ["walk-01.png", "walk.json"])
        with self.assertRaises(run.SessionDenied):
            run.check_input_names("walk", ["walk-01.png", "person.jpg", "walk.json"])
        try:
            import gpu_dev_session as g
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        m = g.walk_manifest(json.dumps({"clips": [{"name": "walk-hall", "image": "walk-01.png", "prompt": "He walks."}]}))
        self.assertEqual(m[0]["name"], "walk-hall")
        with self.assertRaises(g.SessionError):
            g.walk_manifest(json.dumps({"clips": [{"name": "walk-hall", "image": "../walk-01.png", "prompt": "x y"}]}))
        self.assertEqual(run.JOBS["walk"][0], "rgai-dev-f5-wan-t4")


class FlatAdV3(unittest.TestCase):
    def test_spec_timeline_has_walks_between_the_four_talking_shots(self):
        import flat_ad_assemble_v3 as v3
        spec = json.loads((ROOT / "scripts/ops/flat_ad_spec.json").read_text())
        tl = v3.check_spec(spec)
        self.assertTrue(tl[0].get("title") and tl[0]["walk"] == "walk-hall")
        self.assertGreaterEqual(sum(1 for p in tl if "walk" in p), 3)
        self.assertEqual(len(spec["lines"]), 6)
        self.assertLess(sum(len(x) for x in spec["lines"]), 760)  # ~60 s at Kokoro 1.1x with walks


class FlatAdV5(unittest.TestCase):
    def test_walk_start_set_and_two_camera_cut(self):
        try:
            import gpu_dev_session as g
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        walk = g.presenter_variants({"RGAI_PRESENTER_SET": "walk"})
        self.assertTrue(all(r == "bedroom" and "not on or touching the bed" in h for _, r, h in walk))
        import flat_ad_assemble_v2 as v2
        import inspect
        self.assertIn("stop_mode=clone", inspect.getsource(v2.xfade_chain))
        import flat_ad_assemble_v3 as v3
        self.assertIn("seg%02db.mp4", inspect.getsource(v3.assemble))


class TalkS2V(unittest.TestCase):
    """Owner 2026-12-07 "Lets start on A100": Wan 2.2 S2V-14B talking clips."""

    def test_talk_spec_cuts_voice_and_is_bounded(self):
        import tempfile
        import wave
        import talk_inputs as t
        good = {"clips": [{"name": "talk-hall", "image": U1 + "/presenter-close-hall-2.png",
                           "audio": "voice/" + U2 + "/seg01.wav", "start": 0.5, "seconds": 3.8,
                           "prompt": "He talks warmly.", "steps": 20}]}
        clip = t.parse_spec(json.dumps(good))[0]
        self.assertEqual((clip["image"], clip["audio"], clip["frames"]), ("talk-01.png", "talk-01.wav", 61))
        for bad in ({"clips": []},
                    {"clips": [dict(good["clips"][0], audio="../seg01.wav")]},
                    {"clips": [dict(good["clips"][0], image=U1 + "/person.jpg")]},
                    {"clips": [dict(good["clips"][0], seconds=15)]},
                    {"clips": [dict(good["clips"][0], width=500)]},
                    {"clips": [dict(good["clips"][0], name="walk-x")]}):
            with self.assertRaises(t.SpecError):
                t.parse_spec(json.dumps(bad))
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "a.wav", Path(d) / "b.wav"
            with wave.open(str(src), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
                w.writeframes(b"\1\0" * 24000 * 2)
            t.cut_wav(src, dst, 1.5, 61 / 16)
            with wave.open(str(dst), "rb") as r:
                self.assertEqual(r.getnframes(), int(61 / 16 * 24000))

    def test_talk_runs_on_its_own_a100_job_and_profile(self):
        self.assertEqual(run.JOBS["talk"][0], "rgai-dev-s2v-a100")
        self.assertEqual(run.PROFILES[run.MODE_GPU["talk"]][:2], ("gpu-a100", "Consumption-GPU-NC24-A100"))
        self.assertEqual(run.PROFILES["t4"][:2], (run.PROFILE_NAME, run.PROFILE_TYPE))
        run.check_input_names("talk", ["talk-01.png", "talk-01.wav", "talk.json"])
        with self.assertRaises(run.SessionDenied):
            run.check_input_names("talk", ["talk-01.png", "person.jpg", "talk.json"])
        text = ONCE.read_text()
        self.assertIn("talk_inputs.py", text)
        self.assertIn('("A100", 24, 220)', text)

    def test_s2v_graph_uses_native_nodes_and_bounds(self):
        from feature5_motion.infra.feature35_comfy_api_graphs import (
            WorkflowError, offline_graph_validate, wan22_s2v_14b)
        g = wan22_s2v_14b(prompt="He talks.", seed=3, image_file="talk-01.png", audio_file="talk-01.wav",
                          frames=61, steps=20)
        self.assertEqual(offline_graph_validate(g), 14)
        kinds = {n["class_type"] for n in g["prompt"].values()}
        self.assertTrue({"WanSoundImageToVideo", "AudioEncoderEncode", "LoadAudio", "SaveImage"} <= kinds)
        for kw in ({"frames": 60}, {"frames": 241}, {"steps": 2}, {"audio_file": "../a.wav"}, {"width": 500}):
            args = dict(prompt="x y", seed=1, image_file="talk-01.png", audio_file="talk-01.wav")
            args.update(kw)
            with self.assertRaises(WorkflowError):
                wan22_s2v_14b(**args)
        self.assertEqual(wan22_s2v_14b(prompt="x y", seed=1, image_file="talk-01.png",
                                       audio_file="talk-01.wav", frames=77)["prompt"]["14"]["inputs"]["images"],
                         ["13", 0])
        try:
            import gpu_dev_session as gs
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        m = gs.talk_manifest(json.dumps({"clips": [{"name": "talk-hall", "image": "talk-01.png",
                                                    "audio": "talk-01.wav", "prompt": "He talks.", "frames": 61}]}))
        self.assertEqual(m[0]["frames"], 61)
        with self.assertRaises(gs.SessionError):
            gs.talk_manifest(json.dumps({"clips": [{"name": "talk-hall", "image": "talk-01.png",
                                                    "audio": "x.mp3", "prompt": "He talks."}]}))


class TalkContinuous(unittest.TestCase):
    """Owner 2026-12-07: one voice line = one continued S2V clip, no resets."""

    def test_line_is_split_into_continued_chunks(self):
        from feature5_motion.infra.feature35_comfy_api_graphs import (
            WAN_NEGATIVE, offline_graph_validate, s2v_chunks, wan22_s2v_14b)
        import talk_inputs as t
        self.assertEqual(s2v_chunks(77), [77])
        self.assertEqual(s2v_chunks(89), [45, 41])
        self.assertEqual(s2v_chunks(237), [77, 77, 77])
        self.assertEqual(t.frames_for(9.88), 161)  # whole line 1 is covered
        self.assertGreaterEqual(t.frames_for(5.44) / 16, 5.44)
        g = wan22_s2v_14b(prompt="He talks.", seed=3, image_file="talk-01.png", audio_file="talk-01.wav",
                          frames=161, steps=14)
        offline_graph_validate(g)
        nodes = g["prompt"]
        ext = [k for k, n in nodes.items() if n["class_type"] == "WanSoundImageToVideoExtend"]
        self.assertEqual(len(ext), 2)
        # each chunk continues from the latents before it and keeps the same voice + photo
        self.assertEqual(nodes["20"]["inputs"]["video_latent"], ["12", 0])
        self.assertEqual(nodes["23"]["inputs"]["video_latent"], ["22", 0])
        self.assertEqual(nodes["23"]["inputs"]["audio_encoder_output"], ["6", 0])
        self.assertEqual(nodes["17"]["inputs"]["batch_index"], 3)
        self.assertEqual(nodes["14"]["inputs"]["images"], ["17", 0])
        self.assertEqual(nodes["9"]["inputs"]["text"], WAN_NEGATIVE)
        self.assertIn("静态", WAN_NEGATIVE)

    def test_talk_shots_and_smoothing(self):
        spec = json.loads((ROOT / "scripts/ops/flat_ad_spec.json").read_text())
        shots = spec["talk_shots"]
        self.assertEqual([s["say"] for s in shots], [1, 2, 3, 4])
        for s in shots:
            self.assertLessEqual(len(s["prompt"]), 600)
            self.assertIn("same man as in the photo", s["prompt"])
        import flat_ad_talk_concat as c
        self.assertIn("minterpolate=fps=30", c.SMOOTH)
        import flat_ad_assemble_v3 as v3
        self.assertTrue(callable(v3.part_talk_full))

    def test_joins_are_covered_by_room_cutaways(self):
        import flat_ad_assemble_v3 as v3
        lead = v3.v2.LEAD
        wins = v3.cut_windows([3.313, 6.626], 10.5)
        self.assertEqual(len(wins), 2)
        for (a, b), j in zip(wins, (3.313, 6.626)):
            self.assertLess(a, lead + j)
            self.assertGreater(b, lead + j)
        self.assertEqual(v3.cut_windows([0.3, 10.0], 10.5), [])  # never at the very start/end
        self.assertEqual(sorted(set(v3.CUTAWAY_ROOM.values())), ["bedroom", "hall", "kitchen"])
        self.assertIn('seg$i.joins', ONCE_AD.read_text())

    def test_filmed_look_cpu_only(self):
        import flat_ad_assemble_v3 as v3
        self.assertIn("noise=", v3.GRAIN)
        self.assertIn("sin(", v3.DRIFT_X)
        self.assertIn("aecho", v3.v2.ROOM_VOICE)
        import inspect
        self.assertIn("room=True", inspect.getsource(v3.assemble))


class TalkConcat(unittest.TestCase):
    def test_chunks_group_per_line_and_gaps_refuse(self):
        import tempfile
        import flat_ad_talk_concat as tc
        with tempfile.TemporaryDirectory() as d:
            for n in ("talk-s01-a.mp4", "talk-s01-b.mp4", "talk-s03-a.mp4", "walk-hall.mp4"):
                (Path(d) / n).write_bytes(b"x")
            g = tc.groups(d)
            self.assertEqual({k: [p.name for p in v] for k, v in g.items()},
                             {"01": ["talk-s01-a.mp4", "talk-s01-b.mp4"], "03": ["talk-s03-a.mp4"]})
            (Path(d) / "talk-s03-c.mp4").write_bytes(b"x")
            with self.assertRaises(SystemExit):
                tc.groups(d)
        self.assertIn("flat_ad_talk_concat.py", (ROOT / ".github/workflows/retail-dev-flat-ad-once.yml").read_text())


class TalkRealPhoto(unittest.TestCase):
    def test_staged_person_photo_becomes_the_talk_still(self):
        import tempfile
        import talk_inputs as t
        spec = {"clips": [{"name": "talk-real", "image": "staged:person.jpg",
                           "audio": "voice/" + U2 + "/seg01.wav", "prompt": "He talks."}]}
        self.assertEqual(t.parse_spec(json.dumps(spec))[0]["blob"], "staged:person.jpg")
        with self.assertRaises(t.SpecError):
            t.parse_spec(json.dumps({"clips": [dict(spec["clips"][0], image="staged:face.jpg")]}))
        text = ONCE.read_text()
        self.assertIn("(inputs.mode == 'talk' && inputs.inputs_ticket != '')", text)
        self.assertIn('want_files="person.jpg "', text)
