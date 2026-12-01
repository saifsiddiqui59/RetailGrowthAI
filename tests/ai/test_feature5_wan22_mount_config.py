"""Offline integration check: static Comfy paths must match the existing mount contract."""
from pathlib import Path
import unittest

from feature5_motion.shared_model_mount import comfy_extra_paths


class WanSharedMountConfigTests(unittest.TestCase):
    def test_static_runtime_paths_match_authoritative_mount_generator(self):
        root = Path(__file__).resolve().parents[2]
        config = root / "feature5_motion" / "infra" / "extra_model_paths.feature35.yaml"
        def semantic_lines(value):
            return [line.rstrip() for line in value.splitlines()
                    if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(semantic_lines(config.read_text(encoding="utf-8")),
                         semantic_lines(comfy_extra_paths()))
