"""Owner's consented self try-on in the DEV GPU session (2026-12-06): offline checks."""
import base64
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
sys.path.insert(0, str(ROOT / "poster-engine"))
sys.path.insert(0, str(ROOT))

import gpu_dev_session_run as s  # noqa: E402

ONCE = ROOT / ".github/workflows/retail-dev-gpu-session-once.yml"
STAGE = ROOT / ".github/workflows/retail-dev-gpu-inputs-stage.yml"


class SelfTryOn(unittest.TestCase):
    def setUp(self):
        try:
            import gpu_dev_session as g
        except ImportError as exc:  # pragma: no cover
            self.skipTest(str(exc))
        self.g = g

    def test_graph_chains_every_reference_on_both_conditionings(self):
        g = self.g.build_self_tryon_graph("p", ["person.png", "face.png", "garment.png"], seed=7)
        loads = [n["inputs"]["image"] for n in g.values() if n["class_type"] == "LoadImage"]
        self.assertEqual(loads, ["person.png", "face.png", "garment.png"])
        refs = [k for k, n in g.items() if n["class_type"] == "ReferenceLatent"]
        self.assertEqual(len(refs), 6)
        guider = g["10"]["inputs"]
        self.assertEqual((guider["positive"], guider["negative"]), (["30", 0], ["31", 0]))
        # Walk the positive chain back to the text encoder through all three refs.
        node, seen = guider["positive"][0], 0
        while g[node]["class_type"] == "ReferenceLatent":
            seen += 1
            node = g[node]["inputs"]["conditioning"][0]
        self.assertEqual((seen, node), (3, "4"))
        self.assertEqual((g["8"]["inputs"]["width"], g["8"]["inputs"]["height"]), (768, 1024))
        self.assertEqual(g["13"]["class_type"], "SaveImage")
        for bad in ([], ["a.png"], ["a", "b", "c", "d"]):
            with self.assertRaises(self.g.SessionError):
                self.g.build_self_tryon_graph("p", bad, seed=1)

    def test_model_files_match_the_reviewed_worker(self):
        src = (ROOT / "poster-engine/gpu_worker_v2.py").read_text(encoding="utf-8")
        import ast, re
        line = re.search(r"^COMFY_MODELS = (\(.*\))$", src, re.M).group(1)
        self.assertEqual(ast.literal_eval(line), self.g.COMFY_MODELS)

    def test_garment_text_is_validated(self):
        enc = base64.b64encode(b"navy polo with orange buttons").decode()
        self.assertEqual(self.g.self_tryon_garment({self.g.SELF_TRYON_GARMENT_B64_ENV: enc}),
                         "navy polo with orange buttons")
        for env in ({}, {self.g.SELF_TRYON_GARMENT_B64_ENV: "%%%"},
                    {self.g.SELF_TRYON_GARMENT_B64_ENV: base64.b64encode(b"a\x00bcd").decode()}):
            with self.subTest(env=env), self.assertRaises(self.g.SessionError):
                self.g.self_tryon_garment(env)

    def test_variants_keep_identity_instruction_and_known_inputs(self):
        self.assertIn("same real person", self.g.SELF_TRYON_KEEP)
        for name, roles, head in self.g.SELF_TRYON_VARIANTS:
            self.assertTrue(set(roles) <= set(self.g.SELF_TRYON_INPUTS))
            self.assertEqual(roles[0], "person")
            self.assertIn("{garment}", head)
            # Owner feedback 2026-12-06: every variant says where the hands are.
            self.assertRegex(head, r"hand")
        self.assertIn("no hand in front of", self.g.SELF_TRYON_KEEP)

    def test_runner_mode_needs_inputs_and_reuses_the_f3_job(self):
        self.assertEqual(s.JOBS["self_tryon"][0], s.JOBS["f3"][0])
        self.assertEqual(s.MODE_SETS["f3,f5"], ("f3", "f5"))
        env = dict(os.environ)
        os.environ["RETAIL_GPU_RUN_GUARD_ACTIVE"] = "1"
        os.environ["RGAI_GHCR_TOKEN"] = "t"
        try:
            with self.assertRaises(SystemExit) as cm:
                s.main(["--subscription", "x", "--image",
                        "ghcr.io/saifsiddiqui59/retailgrowthai-feature3-comfyui@sha256:" + "a" * 64,
                        "--session", "s", "--shop", "s", "--rate-usd-per-second", "0.001",
                        "--out", "/tmp/x", "--modes", "self_tryon"])
            self.assertIn("self_tryon needs", str(cm.exception))
        finally:
            os.environ.clear()
            os.environ.update(env)

    def test_workflows_keep_inputs_encrypted_and_single_use(self):
        once = ONCE.read_text(encoding="utf-8")
        self.assertIn("sha256sum -c", once)
        self.assertIn('delete-batch --account-name rgaimodelseastus26', once)
        self.assertIn("openssl pkeyutl -encrypt -pubin", once)
        self.assertNotRegex(once, r"upload-artifact[\s\S]{0,200}self-inputs")
        stage = STAGE.read_text(encoding="utf-8")
        on = stage.split("\non:", 1)[1].split("\npermissions:", 1)[0]
        self.assertIn("workflow_dispatch:", on)
        self.assertNotRegex(on, r"\n  (push|schedule|pull_request|workflow_run):")
        self.assertNotRegex(stage, r"containerapp|gpu_run_guard|gpu_dev_session_run|workload-profile")
        self.assertIn("shred -u", stage)


if __name__ == "__main__":
    unittest.main()
