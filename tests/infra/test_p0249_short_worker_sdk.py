"""Exact offline short-worker binding checks."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ops/p0249-y1-cutover"))
import verify_short_worker_sdk as v


def rows():
    out = [{"name": n, "bindings": [{"type": "httpTrigger"}, {"type": "http"}]}
           for n in sorted(v.HTTP_NAMES)]
    out += [{"name": n, "bindings": [{"type": "queueTrigger", "queueName": q,
                                     "connection": "RETAIL_STORAGE"}]}
            for n, q in v.QUEUES.items()]
    out += [{"name": n, "bindings": [{"type": "timerTrigger", "schedule": s,
                                     "runOnStartup": False, "useMonitor": True}]}
            for n, s in v.TIMERS.items()]
    return out


class ShortWorkerSDKTests(unittest.TestCase):
    def test_exact_index(self):
        v.validate_metadata(rows())

    def test_long_renderer_and_missing_worker_rejected(self):
        for mode in ("long", "missing", "duplicate"):
            data = rows()
            if mode == "long":
                data[-1]["name"] = "render_campaign_reel"
            elif mode == "missing":
                data.pop()
            else:
                data[-1] = copy.deepcopy(data[-2])
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                v.validate_metadata(data)

    def test_queue_timer_and_http_drift(self):
        for name, change in (
            ("plan_campaign", {"queueName": "wrong"}),
            ("planning_poison", {"connection": "AzureWebJobsStorage"}),
            ("recover_stale_jobs", {"runOnStartup": True}),
            ("dispatch_pending_posters", {"useMonitor": False}),
            ("feature2_collect_india_trends", {"schedule": "* * * * * *"}),
            ("p0249_health", {"type": "queueTrigger"}),
        ):
            data = rows()
            row = next(x for x in data if x["name"] == name)
            row["bindings"][0].update(change)
            with self.subTest(name=name), self.assertRaises(ValueError):
                v.validate_metadata(data)
