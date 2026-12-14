"""The public log reader prints only the writer's own status lines."""
from pathlib import Path
import sys
import unittest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
import long_video_log_filter as f


class LogFilterTests(unittest.TestCase):
    def test_only_status_lines_pass(self):
        self.assertTrue(f.keep('narrative review: {"attempt": 1, "missing_events": 2, "passed": false}'))
        self.assertTrue(f.keep("script failed: STORY_QUALITY_REJECTED_PLOT"))
        self.assertTrue(f.keep("outline: 9 scenes"))
        for bad in ("आरव: मैं सच बोलूँगा", "random line", "script failed: see https://x.invalid",
                    "narrative review: api_key=abc", "outline: " + "x" * 700):
            self.assertFalse(f.keep(bad), bad)

    def test_workflow_is_read_only_and_main_only(self):
        c = (ROOT / ".github/workflows/retail-dev-long-video-log-read.yml").read_text()
        self.assertIn("github.ref == 'refs/heads/main'", c)
        self.assertIn("long_video_log_filter.py", c)
        for verb in (" create ", " update ", " delete ", " start ", " stop ", "set-secret"):
            self.assertNotIn("containerapp" + verb, c)


if __name__ == "__main__":
    unittest.main()
