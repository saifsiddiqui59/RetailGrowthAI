"""Regression checks for credential-free Y1 baseline."""
import contextlib
import importlib.util
import io
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("public_baseline", ROOT / "ops/p0249-y1-cutover/public_five_get_baseline.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class PublicFiveGetBaseline(unittest.TestCase):
    def test_exact_paths_two_windows_and_bounded_gets(self):
        calls, sleeps = [], []
        def read(path, timeout):
            calls.append((path, timeout))
            return (200 if path == "/api/p0249/health" else 401, True, .25)
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertTrue(tool.observe(read, sleeps.append))
        self.assertEqual(sleeps, [240])
        self.assertEqual(len(calls), 40)
        self.assertEqual(set(calls), {(path, 18) for _, path, _ in tool.ROUTES})
        self.assertIn("P0249_FULL_HOSTED_ACCEPTANCE=false", log.getvalue())

    def test_failure_still_reports_both_windows(self):
        for bad in ((503, True, .2), (401, False, .2), (302, True, .2),
                    (0, False, .2), (401, True, 18)):
            with self.subTest(bad=bad), contextlib.redirect_stdout(io.StringIO()) as log:
                self.assertFalse(tool.observe(lambda path, timeout: (200, True, .2)
                    if path.endswith("/health") else bad, lambda seconds: None))
                self.assertEqual(log.getvalue().count("P0249_PUBLIC_BASELINE_WINDOW="), 2)

    def test_nearest_rank(self):
        self.assertEqual(tool.percentile(list(range(1, 21)), .95), 19)
        self.assertEqual(tool.percentile(list(range(1, 21)), .99), 20)
