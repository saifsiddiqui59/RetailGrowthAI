"""Owner-approved single DEV GPU session (2026-12-02): offline checks only."""
from decimal import Decimal
from pathlib import Path
import json
import os
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
sys.path.insert(0, str(ROOT))

import gpu_dev_session_run as s  # noqa: E402

WF = ROOT / ".github/workflows/retail-dev-gpu-session-once.yml"


class GpuDevSession(unittest.TestCase):
    def test_refuses_outside_the_teardown_wrapper(self):
        env = dict(os.environ)
        os.environ.pop("RETAIL_GPU_RUN_GUARD_ACTIVE", None)
        try:
            with self.assertRaises(SystemExit) as cm:
                s.main(["--subscription", "00000000-0000-0000-0000-000000000000", "--image", "x",
                        "--session", "s", "--shop", "s", "--rate-usd-per-second", "0.001",
                        "--out", "/tmp/x"])
            self.assertIn("gpu_run_guard", str(cm.exception))
        finally:
            os.environ.clear()
            os.environ.update(env)

    def test_cost_cap(self):
        self.assertEqual(s.check_cost("0.001", "2.50"), Decimal("0.900"))
        with self.assertRaises(s.SessionDenied):
            s.check_cost("0.003", "2.50")  # 2.70 worst case
        with self.assertRaises(s.SessionDenied):
            s.check_cost("0.001", "3.00")  # cap above $2.50

    def test_job_is_manual_single_replica_no_retry_timeout_900_t4(self):
        os.environ.update(RGAI_GHCR_TOKEN="t", RGAI_OUT_SAS="https://a.blob.core.windows.net/c?sig")
        for mode in ("f3", "f5"):
            body = s.job_body(sub="sub", mode=mode, image="img", session="sess", shop="shop",
                              location="eastus", env_id="envid")
            p = body["properties"]
            c = p["configuration"]
            self.assertEqual(p["workloadProfileName"], "gpu-t4")
            self.assertEqual(c["triggerType"], "Manual")
            self.assertEqual(c["replicaTimeout"], 900)
            self.assertEqual(c["replicaRetryLimit"], 0)
            self.assertEqual(c["manualTriggerConfig"], {"parallelism": 1, "replicaCompletionCount": 1})
            self.assertEqual(body["tags"]["feature"], {"f3": "feature3", "f5": "feature5"}[mode])
            container = p["template"]["containers"][0]
            self.assertTrue(all("value" not in e for e in container["env"] if e["name"] == "RGAI_OUT_SAS"))
            self.assertEqual(p["template"]["volumes"][0]["storageName"], "rgai-models-readonly")
        self.assertNotEqual(s.JOBS["f3"][0], s.JOBS["f5"][0])

    def test_profile_add_is_polled_not_blocking(self):
        states = iter([("Updating", False), ("Updating", True), ("Succeeded", True)])
        calls = []

        def fake_az(args, **kw):
            calls.append((args, kw))
            state, has = next(states)
            profiles = [{"name": "gpu-t4", "workloadProfileType": s.PROFILE_TYPE}] if has else []
            return {"properties": {"provisioningState": state, "workloadProfiles": profiles}}

        orig = s.az
        s.az = fake_az
        try:
            env = s.wait_for_profile("sub", sleep=lambda _: None)
            self.assertEqual(env["properties"]["provisioningState"], "Succeeded")
            self.assertEqual(len(calls), 3)
            clock = iter([0, 0, 5000])
            states = iter([("Updating", False)] * 3)
            with self.assertRaises(s.SessionDenied):
                s.wait_for_profile("sub", limit_s=60, sleep=lambda _: None, now=lambda: next(clock))
        finally:
            s.az = orig

    def test_quality_print_drops_urls_and_tokens(self):
        import tempfile, io, contextlib
        import gpu_session_quality as q
        with tempfile.TemporaryDirectory() as d:
            Path(d, "f3-receipt.json").write_text(json.dumps({
                "ok": True, "out_sas": "https://x?sig=1", "execution_seconds": 812.5,
                "outputs": {"f3-poster": {"seconds": 99.1, "sha256": "ab" * 32,
                                          "quality": {"contrast": 0.4}}},
                "quality": {"note": "https://leak?sig=2", "contrast": 0.4}}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                q.main(d)
            text = buf.getvalue()
        self.assertIn("contrast", text)
        self.assertIn("812.5", text)
        self.assertIn("99.1", text)
        self.assertNotIn("abab", text)
        self.assertNotIn("sig=", text)
        self.assertNotIn("out_sas", text)

    def test_image_must_be_digest_pinned_private_package(self):
        self.assertIsNone(s.IMAGE.fullmatch("ghcr.io/saifsiddiqui59/retailgrowthai-feature3-comfyui:latest"))
        self.assertIsNotNone(s.IMAGE.fullmatch(
            "ghcr.io/saifsiddiqui59/retailgrowthai-feature3-comfyui@sha256:" + "a" * 64))

    def test_wan_t4_preview_graph(self):
        from feature5_motion.infra.feature35_comfy_api_graphs import (
            wan22_ti2v_5b_t4_preview, offline_graph_validate, T4_PREVIEW)
        g = wan22_ti2v_5b_t4_preview(prompt="motion", seed=3, approved_input_file="start.png")
        self.assertEqual(offline_graph_validate(g), 11)
        latent = g["prompt"]["7"]["inputs"]
        self.assertEqual((latent["width"], latent["height"], latent["length"]),
                         (T4_PREVIEW["width"], T4_PREVIEW["height"], T4_PREVIEW["frames"]))
        self.assertEqual(latent["width"] % 32 + latent["height"] % 32, 0)
        self.assertEqual((latent["length"] - 1) % 4, 0)
        self.assertEqual(g["prompt"]["11"]["class_type"], "SaveImage")

    def test_workflow_is_dispatch_only_guarded_and_always_released(self):
        text = WF.read_text(encoding="utf-8")
        on = text.split("\non:", 1)[1].split("\npermissions:", 1)[0]
        self.assertIn("workflow_dispatch:", on)
        self.assertNotRegex(on, r"\n  (push|schedule|pull_request|workflow_run):")
        self.assertIn("inputs.confirm == 'YES-RGAI-DEV-ONE-GPU-SESSION'", text)
        self.assertRegex(text, r"gpu_run_guard\.py run --subscription \"\$SUB\" --limit-minutes \d+ --")
        self.assertIn("uses: ./.github/workflows/retail-dev-gpu-watchdog.yml", text)
        self.assertIn("mode: teardown", text)
        # A reusable call can only get id-token if the caller job grants it;
        # without it GitHub refuses the whole run at startup.
        release = text.split("\n  release-gpu:", 1)[1].split("\n  verify-nothing-billing:", 1)[0]
        self.assertIn("id-token: write", release)
        self.assertEqual(text.count("if: always()") >= 2, True)
        # Outputs leave the runner only encrypted (public repository).
        self.assertIn("gpu_session_package.sh", text)
        self.assertNotRegex(text, r"upload-artifact[\s\S]{0,200}runner\.temp \}\}/out\b")

    def test_packaging_encrypts_and_fetch_never_starts_gpu(self):
        pkg = (ROOT / "scripts/ops/gpu_session_package.sh").read_text(encoding="utf-8")
        self.assertIn("openssl pkeyutl -encrypt", pkg)
        self.assertIn("apt-get update", pkg)
        fetch = (ROOT / ".github/workflows/retail-dev-gpu-session-fetch.yml").read_text(encoding="utf-8")
        self.assertIn("gpu_session_package.sh", fetch)
        self.assertNotRegex(fetch, r"gpu_run_guard|gpu_dev_session_run|containerapp|workload-profile")
        self.assertNotRegex(fetch, r"upload-artifact[\s\S]{0,200}runner\.temp \}\}/out\b")


if __name__ == "__main__":
    unittest.main()
