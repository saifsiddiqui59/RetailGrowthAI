"""Worker status lines reach App Insights; story text never does."""
from pathlib import Path
import json
import subprocess
import sys
import unittest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
import worker_trace as wt

CONN = ("InstrumentationKey=00000000-0000-4000-8000-000000000001;"
        "IngestionEndpoint=https://centralindia-0.in.applicationinsights.azure.com/")


class WorkerTraceTests(unittest.TestCase):
    def test_status_lines_are_sent_as_messages(self):
        sent = []
        ok = wt.trace('narrative review: {"attempt": 3, "missing_events": 1, "passed": false}', {"video": "fb5343bb"},
                      conn=CONN, send=lambda url, body: sent.append((url, json.loads(body))))
        self.assertTrue(ok)
        url, env = sent[0]
        self.assertEqual(url, "https://centralindia-0.in.applicationinsights.azure.com/v2/track")
        self.assertEqual(env["data"]["baseData"]["properties"], {"source": "long_video", "video": "fb5343bb"})
        self.assertEqual(env["tags"]["ai.cloud.role"], wt.ROLE)

    def test_story_text_bad_config_and_network_errors_send_nothing(self):
        sent = []
        send = lambda url, body: sent.append(body)
        self.assertFalse(wt.trace("आरव: मैं सच बोलूँगा", conn=CONN, send=send))
        self.assertFalse(wt.trace("script failed: X", conn="", send=send))
        self.assertFalse(wt.trace("script failed: X", conn="InstrumentationKey=x;IngestionEndpoint=ftp://y", send=send))
        self.assertEqual(sent, [])
        def boom(url, body):
            raise OSError("offline")
        self.assertFalse(wt.trace("script failed: STORY_QUALITY_REJECTED_PLOT", conn=CONN, send=boom))

    def test_job_tees_the_writer_stderr(self):
        import ad_reel_job as job
        out = job.run_traced([sys.executable, "-c", "import sys; print('narrative review: {}', file=sys.stderr); print('{\"usd\": 1}')"], {})
        self.assertEqual(json.loads(out), {"usd": 1})
        with self.assertRaises(subprocess.CalledProcessError):
            job.run_traced([sys.executable, "-c", "import sys; sys.exit(22)"], {})
        docker = (ROOT / "infra/azure/ad-reel-worker/Dockerfile").read_text()
        self.assertIn("scripts/ops/worker_trace.py", docker)
        self.assertIn("scripts/ops/long_video_log_filter.py", docker)


if __name__ == "__main__":
    unittest.main()
