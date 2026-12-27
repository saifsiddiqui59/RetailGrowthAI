"""OSS-06 face-aware framing: plan logic, safe filter expression, actual FFmpeg crop
and pinned YuNet refusal on face-free media. Synthetic media only; no faces stored."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "video-engine"))
import face_framing as ff  # noqa: E402


def samples(xs):
    return [{"t_ms": i * 250, "cx": x} for i, x in enumerate(xs)]


class PlanTests(unittest.TestCase):
    def test_centres_face_and_clamps_to_frame(self):
        p = ff.plan_crop(1920, 1080, samples([0.5] * 8))
        self.assertEqual(p["crop_w"], 606)
        self.assertEqual(p["keyframes"][0][1], (960 - 303) // 2 * 2)
        edge = ff.plan_crop(1920, 1080, samples([0.99] * 4))
        self.assertEqual(edge["keyframes"][0][1], 1920 - 606)
        self.assertFalse(p["identity_inference"])

    def test_pan_speed_limited_and_dead_zone_holds(self):
        p = ff.plan_crop(1920, 1080, samples([0.2] + [0.8] * 12))
        xs = [x for _, x in p["keyframes"]]
        self.assertTrue(all(abs(b - a) <= 0.25 * 1920 / 4 + 2 for a, b in zip(xs, xs[1:])))
        still = ff.plan_crop(1920, 1080, samples([0.5, 0.52, 0.49, 0.51]))
        self.assertEqual(len({x for _, x in still["keyframes"]}), 1)

    def test_refuses_weak_coverage_and_portrait_without_fallback(self):
        with self.assertRaises(ff.NoReliableFace):
            ff.plan_crop(1920, 1080, samples([0.5, None, None, None]))
        with self.assertRaises(ff.FramingError):
            ff.plan_crop(1080, 1920, samples([0.5]))

    def test_short_misses_hold_last_face(self):
        p = ff.plan_crop(1920, 1080, samples([None, 0.3, 0.3, None, 0.3]))
        self.assertEqual(len({x for _, x in p["keyframes"]}), 1)

    def test_expression_is_numeric_and_plan_tamper_refused(self):
        expr = ff.crop_x_expr([[0, 10], [500, 20], [1000, 30]])
        self.assertRegex(expr, r"^[0-9a-z(),.+\-*/]+$")
        with self.assertRaises(ff.FramingError):
            ff.crop_x_expr([[500, 1], [0, 2]])
        p = ff.plan_crop(1920, 1080, samples([0.5] * 4))
        p["keyframes"][0][1] = 0
        with self.assertRaises(ff.FramingError):
            ff.render_framed("x", 0, 1000, p, "y")

    def test_model_digest_pinned(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "m.onnx"
            fake.write_bytes(b"not the model")
            with self.assertRaises(ff.FramingError):
                ff.load_detector(str(fake))


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], check=True, timeout=120)


def mean_rgb(video, t, x0, x1):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1", "-vf",
                          f"scale=108:192,crop={x1-x0}:192:{x0}:0,scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo",
                          "-"], capture_output=True, check=True).stdout
    return raw[0], raw[1], raw[2]


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required")
class RenderTests(unittest.TestCase):
    def test_crop_follows_planned_track_with_original_audio(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "src.mp4", Path(d) / "out.mp4"
            # Red 300px block moving left->right over grey: a stand-in for a tracked subject.
            ffmpeg("-f", "lavfi", "-i", "color=gray:s=1920x1080:r=24:d=4", "-f", "lavfi", "-i",
                   "color=red:s=300x1080:r=24:d=4", "-f", "lavfi", "-i", "sine=frequency=660:duration=4",
                   "-filter_complex", "[0:v][1:v]overlay=x='200+t*300':y=0[v]", "-map", "[v]", "-map", "2:a",
                   "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src))
            centres = [(200 + (i * .25) * 300 + 150) / 1920 for i in range(16)]
            plan = ff.plan_crop(1920, 1080, samples(centres), max_pan_per_s=1.0)
            size, digest = ff.render_framed(src, 0, 4000, plan, out)
            self.assertGreater(size, 0)
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_name",
                                    "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True).stdout
            self.assertIn("h264,1080,1920", probe)
            self.assertIn("aac", probe)
            for t in (0.5, 2.0, 3.5):
                r, g, b = mean_rgb(out, t, 44, 64)
                self.assertTrue(r > 180 and g < 80 and b < 80, f"subject left centre at {t}s: {(r, g, b)}")


@unittest.skipUnless(os.environ.get("RG_FACE_MODEL"), "pinned YuNet model provided by qualification runner")
class DetectorTests(unittest.TestCase):
    def test_face_free_media_is_refused_not_centre_cropped(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "noface.mp4"
            ffmpeg("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=2", "-f", "lavfi", "-i",
                   "sine=duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src))
            with self.assertRaises(ff.NoReliableFace):
                ff.frame_reviewed_clip(source=src, start_ms=0, end_ms=2000, model_path=os.environ["RG_FACE_MODEL"],
                                       out=Path(d) / "out.mp4")
            self.assertFalse((Path(d) / "out.mp4").exists())


if __name__ == "__main__":
    unittest.main()
