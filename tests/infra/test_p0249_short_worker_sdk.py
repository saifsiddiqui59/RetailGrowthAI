"""Exact offline short-worker binding checks."""
import copy
import sys
import tempfile
from zipfile import ZipFile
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


class ShortWorkerLocalPackageTests(unittest.TestCase):
    def make_inputs(self, root, *, drift=False, deps=True):
        http = root / "http.zip"
        short = root / "short.zip"
        with ZipFile(http, "w") as z:
            z.writestr(v.MEMBER, b"http source")
            z.writestr("host.json", b"http host")
            z.writestr("function_app.py", b"wrapper")
            if deps:
                z.writestr(v.PREFIX + "dependency.py", b"pinned dependency")
        with ZipFile(short, "w") as z:
            z.writestr(v.MEMBER, v.strip_only_long_render_trigger(v.ORIGINAL.read_bytes()))
            z.writestr("host.json", v.SHORT_HOST.read_bytes())
            z.writestr("function_app.py", b"changed" if drift else b"wrapper")
        return http, short

    def test_final_zip_preserves_dependencies_and_wrapper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            http, short = self.make_inputs(root)
            out = root / "local.zip"
            v.build_local_package(http, short, out)
            with ZipFile(out) as z:
                self.assertEqual(z.read(v.PREFIX + "dependency.py"), b"pinned dependency")
                self.assertEqual(z.read("function_app.py"), b"wrapper")
                self.assertEqual(z.read("host.json"), v.SHORT_HOST.read_bytes())
                self.assertEqual(z.read(v.MEMBER), v.strip_only_long_render_trigger(v.ORIGINAL.read_bytes()))
                self.assertIsNone(z.testzip())
            before = out.read_bytes()
            with self.assertRaisesRegex(ValueError, "OUTPUT_EXISTS"):
                v.build_local_package(http, short, out)
            self.assertEqual(out.read_bytes(), before)

    def test_drift_and_missing_dependencies_never_leave_candidate(self):
        for drift, deps in ((True, True), (False, False)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                http, short = self.make_inputs(root, drift=drift, deps=deps)
                out = root / "local.zip"
                with self.assertRaises(ValueError):
                    v.build_local_package(http, short, out)
                self.assertFalse(out.exists())
