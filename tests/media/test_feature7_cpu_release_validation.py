"""Offline regression for the release wrapper; mocks are not speech evidence."""
import importlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "video-engine" / "feature7"))
release = importlib.import_module("faster_whisper_release_validation")

class Feature7CPUReleaseValidationTests(unittest.TestCase):
    def setUp(self):
        self.identity = {
            "model_project": "Systran/faster-whisper-small",
            "model_revision": "revision",
            "model_bin_sha256": "a" * 64,
            "model_manifest_sha256": "b" * 64,
            "model_inventory_sha256": "c" * 64,
        }
        self.receipt = {
            "model": dict(self.identity),
            "actual_cpu_cohort_executed": True,
            "all_samples_meet_engineering_wer_target": True,
        }
    def run_wrapper(self, receipt, after=None):
        with patch.object(release, "preflight_real_cpu_model",
                          side_effect=[self.identity, self.identity if after is None else after]), \
             patch.object(release, "run_cohort", return_value=receipt):
            return release.execute(root="fixture", manifest="fixture",
                                   model_dir="fixture", model_manifest="fixture")
    def test_exact_identity_and_quality(self):
        result = self.run_wrapper(self.receipt)
        self.assertTrue(result["actual_cpu_validation_passed"])
        self.assertFalse(result["hosted_release_approved"])
        self.assertFalse(self.run_wrapper(dict(self.receipt,
            all_samples_meet_engineering_wer_target=False))["actual_cpu_validation_passed"])
    def test_same_binary_different_manifest_or_inventory_denied(self):
        for key in release.MODEL_IDENTITY:
            with self.subTest(key=key):
                for model in (dict(self.identity, **{key: "changed"}),
                              {k:v for k,v in self.identity.items() if k != key}):
                    with self.assertRaises(release.LocalFasterWhisperError):
                        self.run_wrapper(dict(self.receipt, model=model))
    def test_changed_preflight_and_missing_execution_denied(self):
        with self.assertRaises(release.LocalFasterWhisperError):
            self.run_wrapper(self.receipt, dict(self.identity, model_inventory_sha256="d"*64))
        with self.assertRaises(release.LocalFasterWhisperError):
            self.run_wrapper(dict(self.receipt, actual_cpu_cohort_executed=False))
