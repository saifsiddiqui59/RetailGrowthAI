"""Try-on on My model (owner request 2026-12-06): offline checks of the
queue helper, the GPU run script and the guarded workflow."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
sys.path.insert(0, str(ROOT))

import self_tryon_queue as q  # noqa: E402
import self_tryon_run as run  # noqa: E402
import gpu_dev_session_run as s  # noqa: E402

SHOP = "0753c503-ce7f-4544-b8fe-609444ebf068"
REQ = "9e400000-0000-4000-8000-000000000001"
LEASE = "9e400000-0000-4000-8000-000000000002"
UP = SHOP + "/uploads/9e200000-0000-4000-8000-00000000000%d.jpg"
WF = ROOT / ".github/workflows/retail-dev-self-tryon.yml"


def claim(**over):
    c = {"claimed": True, "request_id": REQ, "shop_id": SHOP, "lease_token": LEASE,
         "garment_text": "navy polo with orange buttons", "garment_object_path": UP % 9,
         "model_photos": [{"role": "face", "object_path": UP % 1}, {"role": "body", "object_path": UP % 2},
                          {"role": "face", "object_path": UP % 3}],
         "output_prefix": f"{SHOP}/posters/{REQ}/"}
    c.update(over)
    return c


class SelfTryOnQueue(unittest.TestCase):
    def test_claim_validation_keeps_paths_inside_the_shop(self):
        self.assertEqual(q.validate_claim(claim())["request_id"], REQ)
        other = "9e000000-0000-4000-8000-000000000002/uploads/9e200000-0000-4000-8000-000000000001.jpg"
        for bad in (claim(claimed=False), claim(garment_object_path=other),
                    claim(model_photos=[{"role": "body", "object_path": UP % 1}]),
                    claim(model_photos=[{"role": "face", "object_path": other}]),
                    claim(output_prefix=f"{SHOP}/renders/{REQ}/"), claim(garment_text="x"),
                    claim(lease_token="nope")):
            with self.subTest(bad=str(bad)[:80]), self.assertRaises(q.QueueError):
                q.validate_claim(bad)

    def test_person_is_the_first_face_photo_and_face_the_second(self):
        self.assertEqual(q.pick_refs(claim()["model_photos"]), (UP % 1, UP % 3))
        self.assertEqual(q.pick_refs([{"role": "face", "object_path": UP % 1}]), (UP % 1, UP % 1))

    def test_normalise_strips_metadata_and_bounds_size(self):
        try:
            from PIL import Image
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        buf = io.BytesIO()
        Image.new("RGB", (2000, 3000), (10, 20, 30)).save(buf, "PNG")
        out = q.normalise(buf.getvalue(), q.SIZES["person.jpg"])
        with Image.open(io.BytesIO(out)) as im:
            self.assertEqual(im.format, "JPEG")
            self.assertLessEqual(im.width, 768)
            self.assertLessEqual(im.height, 1024)
        self.assertEqual(sorted(q.SIZES), sorted(s.SELF_TRYON_FILES))

    def test_run_refuses_outside_the_teardown_wrapper(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(SystemExit) as cm:
            run.main(["--subscription", "s", "--image", "x", "--claim", "c", "--inputs", "i",
                      "--rate-usd-per-second", "0.001", "--out", "/tmp/x"])
        self.assertIn("gpu_run_guard", str(cm.exception))
        self.assertEqual(s.JOBS["self_tryon"][0], "rgai-dev-f3-flux-t4")


class SelfTryOnWorkflow(unittest.TestCase):
    def test_workflow_is_guarded_capped_and_always_released(self):
        text = WF.read_text(encoding="utf-8")
        self.assertIn("group: retailgrowth-dev-gpu-session", text)
        self.assertRegex(text, r"gpu_run_guard\.py run --subscription \"\$SUB\" --limit-minutes \d+ --")
        self.assertIn("scripts/ops/self_tryon_run.py", text)
        self.assertIn("uses: ./.github/workflows/retail-dev-gpu-watchdog.yml", text)
        self.assertIn("mode: teardown", text)
        release = text.split("\n  release-gpu:", 1)[1].split("\n  verify-nothing-billing:", 1)[0]
        self.assertIn("id-token: write", release)
        self.assertIn("if: always() && needs.tryon.result != 'skipped'", release)
        self.assertIn("SELF_TRYON_GPU_IMAGE", text)
        self.assertNotIn("upload-artifact", text)
        self.assertIn('rm -rf "$RUNNER_TEMP/inputs"', text)

    def test_image_pin_is_digest_pinned(self):
        pin = (ROOT / "infra/azure/feature3-comfyui/SELF_TRYON_GPU_IMAGE").read_text().strip()
        self.assertTrue(pin == "unset" or s.IMAGE.fullmatch(pin))

    def test_timer_wakes_the_try_on_workflow_too(self):
        wake = (ROOT / "scripts/ops/ad_reel_wake.py").read_text(encoding="utf-8")
        self.assertIn("retail-dev-self-tryon.yml", wake)
        self.assertIn('pending_rpc="self_tryon_pending"', wake)


if __name__ == "__main__":
    unittest.main()
