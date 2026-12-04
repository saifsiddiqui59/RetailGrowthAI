"""Feature 5 premium motion reel (GPU) for the /reel page: offline checks only."""
import base64
import io
import os
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
sys.path.append(str(ROOT / "poster-engine"))
sys.path.insert(0, str(ROOT))

import f5_gpu_reel_queue as q  # noqa: E402
import f5_gpu_reel_run as run  # noqa: E402
import gpu_dev_session_run as s  # noqa: E402

WF = ROOT / ".github/workflows/retail-dev-f5-gpu-reel.yml"
SHOP = "9b000000-0000-4000-8000-000000000001"
REQ = "9b300000-0000-4000-8000-000000000001"


def claim(**kw):
    c = {"claimed": True, "request_id": REQ, "shop_id": SHOP,
         "lease_token": "9b400000-0000-4000-8000-000000000001", "prompt": "gentle shimmer",
         "source_object_path": f"{SHOP}/uploads/9b200000-0000-4000-8000-000000000001.png",
         "source_mime_type": "image/png", "output_object_path": f"{SHOP}/renders/{REQ}.mp4"}
    c.update(kw)
    return c


class F5GpuReel(unittest.TestCase):
    def test_claim_paths_are_pinned_to_the_shop(self):
        self.assertEqual(q.validate_claim(claim())["request_id"], REQ)
        bad = [claim(source_object_path="9b000000-0000-4000-8000-000000000002/uploads/9b200000-0000-4000-8000-000000000001.png"),
               claim(source_object_path=f"{SHOP}/renders/{REQ}.mp4"),
               claim(source_object_path=f"{SHOP}/uploads/../x.png"),
               claim(output_object_path=f"{SHOP}/renders/other.mp4"),
               claim(prompt="x"), claim(claimed=False), claim(lease_token="nope")]
        for c in bad:
            with self.subTest(c=c), self.assertRaises(q.QueueError):
                q.validate_claim(c)

    def test_service_key_header_forms(self):
        self.assertEqual(q.headers("sb_secret_abc"), {"apikey": "sb_secret_abc"})
        self.assertEqual(q.headers("eyJ.x.y")["Authorization"], "Bearer eyJ.x.y")
        with mock.patch.dict(os.environ, {"RGAI_SUPABASE_URL": "http://evil", "RGAI_SUPABASE_SERVICE_KEY": "k" * 30}):
            with self.assertRaises(q.QueueError):
                q.config()

    def test_source_is_normalised_to_portrait_png_without_metadata(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        buf = io.BytesIO()
        Image.new("RGB", (1200, 900), (10, 120, 40)).save(buf, "JPEG")
        out = q.normalise(buf.getvalue())
        with Image.open(io.BytesIO(out)) as im:
            self.assertEqual((im.format, im.size), ("PNG", (480, 832)))
        with self.assertRaises(Exception):
            q.normalise(b"not an image")

    def test_motion_prompt_frames_the_retailer_line(self):
        p = q.motion_prompt("  silk \n kurta   shimmer ")
        self.assertTrue(p.endswith("silk kurta shimmer"))
        self.assertLessEqual(len(q.motion_prompt("x" * 300)), 600)

    def test_container_reads_reel_input_and_prompt_but_keeps_session_defaults(self):
        try:
            import gpu_dev_session as g
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        self.assertEqual(g.f5_inputs({}), ("f3-poster.png", g.F5_PROMPT))
        enc = base64.b64encode("gentle shimmer on silk".encode()).decode()
        self.assertEqual(g.f5_inputs({"RGAI_F5_INPUT_NAME": "reel-source.png", "RGAI_F5_PROMPT_B64": enc}),
                         ("reel-source.png", "gentle shimmer on silk"))
        for env in ({"RGAI_F5_INPUT_NAME": "../x.png"}, {"RGAI_F5_INPUT_NAME": "a/b.png"},
                    {"RGAI_F5_PROMPT_B64": "%%%"},
                    {"RGAI_F5_PROMPT_B64": base64.b64encode(b"a\x00b c").decode()}):
            with self.subTest(env=env), self.assertRaises(g.SessionError):
                g.f5_inputs(env)

    def test_reel_job_is_the_shared_f5_job_with_extra_env_only(self):
        with mock.patch.dict(os.environ, {"RGAI_GHCR_TOKEN": "t", "RGAI_OUT_SAS": "https://a.blob.core.windows.net/c?sig"}):
            body = s.job_body(sub="sub", mode="f5", image="img", session=REQ, shop=SHOP, location="eastus",
                              env_id="envid", extra_env=(("RGAI_F5_INPUT_NAME", run.INPUT_NAME),))
        c = body["properties"]["configuration"]
        self.assertEqual((c["triggerType"], c["replicaTimeout"], c["replicaRetryLimit"]), ("Manual", 900, 0))
        env = {e["name"]: e for e in body["properties"]["template"]["containers"][0]["env"]}
        self.assertEqual(env["RGAI_F5_INPUT_NAME"]["value"], "reel-source.png")
        self.assertEqual(env["RGAI_SESSION_MODE"]["value"], "f5")
        self.assertNotIn("value", env["RGAI_OUT_SAS"])
        self.assertEqual(s.JOBS["f5"][0], "rgai-dev-f5-wan-t4")

    def test_runner_refuses_outside_the_teardown_wrapper(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(SystemExit) as cm:
            run.main(["--subscription", "s", "--image", "x", "--claim", "c", "--source", "p",
                      "--rate-usd-per-second", "0.001", "--out", "/tmp/x"])
        self.assertIn("gpu_run_guard", str(cm.exception))

    def test_workflow_polls_cheaply_runs_one_guarded_execution_and_always_releases(self):
        text = WF.read_text(encoding="utf-8")
        on = text.split("\non:", 1)[1].split("\npermissions:", 1)[0]
        self.assertNotRegex(on, r"\n  (push|pull_request|workflow_run):")
        self.assertIn("group: retailgrowth-dev-gpu-session", text)  # never overlaps the one-pass session
        poll = text.split("\n  poll:\n", 1)[1].split("\n  reel:\n", 1)[0]
        self.assertNotIn("azure/login", poll)
        self.assertIn("needs.poll.outputs.pending != '0'", text)
        self.assertRegex(text, r"gpu_run_guard\.py run --subscription \"\$SUB\" --limit-minutes 30 --")
        self.assertEqual(text.count("f5_gpu_reel_run.py"), 1)
        self.assertIn("uses: ./.github/workflows/retail-dev-gpu-watchdog.yml", text)
        self.assertIn("mode: teardown", text)
        self.assertIn("if: always() && needs.reel.result != 'skipped'", text)
        release = text.split("\n  release-gpu:", 1)[1].split("\n  verify-nothing-billing:", 1)[0]
        self.assertIn("id-token: write", release)
        self.assertIn("if [ \"${RUN_STARTED:-0}\" != 1 ]; then usd=0", text)
        # No artifacts: output goes only to the shop's private storage path.
        self.assertNotIn("upload-artifact", text)
        # Encoding uses the digest-pinned FFmpeg build, never the runner apt mirror.
        self.assertNotIn("apt-get", text)
        self.assertIn("sha256sum --check", text)
        self.assertIn("F5_REEL_GPU_IMAGE", text)

    def test_image_pin_is_unset_or_a_digest(self):
        pin = (ROOT / "infra/azure/feature3-comfyui/F5_REEL_GPU_IMAGE").read_text().strip()
        self.assertTrue(pin == "unset" or s.IMAGE.fullmatch(pin), pin)


if __name__ == "__main__":
    unittest.main()
