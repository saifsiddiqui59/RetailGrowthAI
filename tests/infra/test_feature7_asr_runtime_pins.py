"""Feature7 CPU speech-to-text runtime pins (offline; no download, no model)."""
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "video-engine/feature7/asr_runtime"
sys.path.insert(0, str(RUNTIME))
sys.path.insert(0, str(ROOT / "video-engine/feature7"))
sys.path.insert(0, str(ROOT / "scripts/deploy"))


class Feature7AsrRuntimePins(unittest.TestCase):
    def test_requirements_are_hash_locked_cpu_only(self):
        text = (RUNTIME / "requirements.txt").read_text()
        blocks = re.split(r"\n(?=[a-z])", text.split("\n", 5)[-1])
        pins = {}
        for block in blocks:
            head = block.split()[0] if block.strip() and not block.startswith("#") else None
            if head and "==" in head:
                name, version = head.split("==")
                self.assertIn("--hash=sha256:", block, name)
                pins[name] = version
        self.assertEqual(pins.get("faster-whisper"), "1.2.1")
        self.assertIn("ctranslate2", pins)
        for banned in ("torch", "onnxruntime", "nvidia", "cuda", "triton", "openai"):
            self.assertFalse(any(banned in name for name in pins), banned)

    def test_manifest_matches_the_driver_pin(self):
        import faster_whisper_cpu
        import fetch_model
        data = json.loads((RUNTIME / "model_manifest.json").read_text())
        self.assertEqual(data["model_revision"], faster_whisper_cpu._APPROVED_MODEL_REVISION)
        self.assertEqual(data["model_revision"], fetch_model.REVISION)
        self.assertEqual(data["model_project"], "Systran/faster-whisper-small")
        self.assertEqual(sorted(data["files"]), sorted(fetch_model.FILES))
        self.assertTrue(set(faster_whisper_cpu._MODEL_FILES) <= set(data["files"]))

    def test_redirects_only_to_hugging_face(self):
        import fetch_model
        guard = fetch_model._HostGuard()
        with self.assertRaises(fetch_model.FetchError):
            guard.redirect_request(None, None, 302, "", {}, "https://evil.example/model.bin")
        with self.assertRaises(fetch_model.FetchError):
            guard.redirect_request(None, None, 302, "", {}, "http://cdn-lfs.huggingface.co/x")

    def test_image_installs_runtime_offline_and_packages_pins(self):
        docker = (ROOT / "infra/azure/feature4-cpu-container/Dockerfile").read_text()
        for term in ("--require-hashes", "--no-deps", "--only-binary=:all:",
                     "fetch_model.py --dest /opt/rgai/asr-model", "validate_local_model",
                     "FEATURE7_ASR_PYTHON=/opt/rgai/asr-env/bin/python",
                     "FEATURE7_ASR_MODEL_DIR=/opt/rgai/asr-model"):
            self.assertIn(term, docker)
        self.assertNotIn("cuda", docker.lower())
        import package_feature4_cpu
        mapping = package_feature4_cpu.sources()
        for rel in ("faster_whisper_cpu.py", "asr_runtime/requirements.txt",
                    "asr_runtime/model_manifest.json", "asr_runtime/fetch_model.py"):
            self.assertIn(rel, mapping)


if __name__ == "__main__":
    unittest.main()
