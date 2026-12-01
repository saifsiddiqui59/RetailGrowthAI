"""Feature7 approved-edit execution orchestration (claim -> compile -> render -> settle).

Uses the REAL Feature4 execute_approved_edit on the existing approved fixture and
the REAL verify_mp4 on an FFmpeg-encoded H.264/AAC file. The renderer, database
and storage are injected fakes; no hosted call, model, GPU or credit change.
"""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
for extra in ("video-engine", "video-engine/feature7", "tests/media"):
    if str(ROOT / extra) not in sys.path:
        sys.path.insert(0, str(ROOT / extra))

from edit_execution import (  # noqa: E402
    QUEUE_NAME, Feature7ExecutionError, output_object_path, process_feature7_edit)

JOB = "f7300000-0000-4000-8000-000000000001"
TOKEN = "f7400000-0000-4000-8000-000000000001"
ASSET = "f7300000-0000-4000-8000-000000000002"


def encode(path, seconds=15):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c=green:s=1080x1920:r=24:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=880:sample_rate=48000:duration={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(path)],
                   check=True, capture_output=True, timeout=120)


class Deps:
    def __init__(self, approved, *, claim=True, dispatch=True, finish=True, stage_error=None):
        self.approved, self.calls = approved, []
        self._claim, self._dispatch, self._finish, self._stage_error = claim, dispatch, finish, stage_error
        self.stored = None

    def claim(self, shop, job):
        self.calls.append("claim")
        return {"attempt_token": TOKEN} if self._claim else None

    def load_approved_edit(self, shop, job, token):
        self.calls.append("load")
        return self.approved

    def record_dispatch(self, shop, job, token):
        self.calls.append("dispatch")
        return self._dispatch

    def stage_sources(self, manifest, dest):
        self.calls.append("stage")
        if self._stage_error:
            raise self._stage_error

    def store_output(self, shop, job, token, movie, path, sha, size):
        self.calls.append("store")
        self.stored = (path, sha, size, hashlib.sha256(Path(movie).read_bytes()).hexdigest())
        return ASSET

    def finish(self, shop, job, token, asset, size, sha):
        self.calls.append(("finish", asset, size, sha))
        return self._finish

    def finish_error(self, shop, job, token, outcome, evidence):
        self.calls.append(("error", outcome, len(evidence)))
        return True


@unittest.skipUnless(shutil.which("node") and shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "Node and FFmpeg required")
class Feature7EditExecutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from feature7_native_render_acceptance import approved_fixture
        from test_feature7_feature4_native_review_bridge import video_pair
        _, trusted, edits = approved_fixture()
        # Same original draft approved_fixture() builds (the server-held F4 draft).
        draft, _ = video_pair()
        draft["music_asset_id"] = None
        draft["scenes"][0]["transition"] = "cut"
        cls.approved = {"draft": draft, "snapshot": trusted, "approved_edits": edits}
        cls.shop = trusted["shop_id"]

    def render(self, request, manifest, media, out, *, timeout_seconds):
        movie = Path(out) / "render.mp4"
        encode(movie)
        return {"file_path": str(movie), "output_probe": {"sha256": hashlib.sha256(movie.read_bytes()).hexdigest()}}

    def run_job(self, deps, **kw):
        return process_feature7_edit(self.shop, JOB, deps=deps, render=kw.pop("render", self.render), **kw)

    def test_success_renders_verifies_stores_and_settles_once(self):
        deps = Deps(self.approved)
        out = self.run_job(deps)
        self.assertEqual(out["status"], "SUCCEEDED")
        path, sha, size, actual = deps.stored
        self.assertEqual(path, output_object_path(self.shop, JOB, TOKEN))
        self.assertEqual(sha, actual)
        self.assertEqual(deps.calls[:5], ["claim", "load", "dispatch", "stage", "store"])
        self.assertEqual(deps.calls[5], ("finish", ASSET, size, sha))
        self.assertEqual(len(deps.calls), 6)
        self.assertNotIn("url", out)
        self.assertEqual(QUEUE_NAME, "retail-feature7-edit-render")

    def test_unclaimed_job_does_nothing(self):
        deps = Deps(self.approved, claim=False)
        self.assertEqual(self.run_job(deps)["status"], "NOT_CLAIMED")
        self.assertEqual(deps.calls, ["claim"])

    def test_tampered_edit_fails_before_dispatch(self):
        bad = {**self.approved, "approved_edits": {**self.approved["approved_edits"], "draft_sha256": "0" * 64}}
        deps = Deps(bad)
        out = self.run_job(deps)
        self.assertEqual((out["status"], out["stage"]), ("FAILED", "compile"))
        self.assertNotIn("dispatch", deps.calls)
        self.assertEqual(deps.calls[-1], ("error", "FAILED", 64))

    def test_foreign_shop_snapshot_fails_before_dispatch(self):
        deps = Deps(self.approved)
        out = process_feature7_edit("f7000000-0000-4000-8000-00000000abcd", JOB, deps=deps, render=self.render)
        self.assertEqual((out["status"], out["stage"]), ("FAILED", "compile"))
        self.assertNotIn("dispatch", deps.calls)

    def test_dispatch_denied_is_definitive_failure(self):
        deps = Deps(self.approved, dispatch=False)
        out = self.run_job(deps)
        self.assertEqual((out["status"], out["stage"]), ("FAILED", "dispatch"))
        self.assertNotIn("stage", deps.calls)

    def test_post_dispatch_failures_are_unknown_never_refunded(self):
        def wrong_size(request, manifest, media, out, *, timeout_seconds):
            movie = Path(out) / "render.mp4"
            encode(movie, seconds=3)
            return {"file_path": str(movie)}

        def escape(request, manifest, media, out, *, timeout_seconds):
            return {"file_path": "/etc/hostname"}

        cases = [(Deps(self.approved, stage_error=OSError("download")), {}),
                 (Deps(self.approved), {"render": wrong_size}),
                 (Deps(self.approved), {"render": escape})]
        for deps, kw in cases:
            with self.subTest(calls=kw):
                out = self.run_job(deps, **kw)
                self.assertEqual(out["status"], "UNKNOWN")
                self.assertEqual(deps.calls[-1], ("error", "UNKNOWN", 64))
                self.assertFalse(any(isinstance(c, tuple) and c[0] == "finish" for c in deps.calls))

    def test_finish_denied_is_unknown(self):
        deps = Deps(self.approved, finish=False)
        out = self.run_job(deps)
        self.assertEqual((out["status"], out["stage"]), ("UNKNOWN", "finish"))

    def test_missing_dependency_or_bad_ids_refused(self):
        class Partial:
            def claim(self, *a):
                return None
        with self.assertRaises(Feature7ExecutionError):
            process_feature7_edit(self.shop, JOB, deps=Partial())
        with self.assertRaises(Feature7ExecutionError):
            process_feature7_edit("not-a-uuid", JOB, deps=Deps(self.approved))


@unittest.skipUnless(shutil.which("node"), "Node required")
class Feature7PersistedEditMappingTests(unittest.TestCase):
    """The SQL row (feature7_worker_approved_edit) maps to the same inputs the
    verified F4 fixture compiles, and the bridge's persisted draft text hashes
    to canonical_draft_sha256."""

    def test_row_maps_to_compilable_approved_edit(self):
        import json
        from edit_execution import approved_edit_from_worker_row
        from feature4_edit_execution import execute_approved_edit
        from feature4_review_bridge import build_feature7_review_view
        from feature7_native_render_acceptance import approved_fixture
        from test_feature7_feature4_native_review_bridge import video_pair
        _, trusted, edits = approved_fixture()
        draft, _ = video_pair()
        draft["music_asset_id"] = None
        draft["scenes"][0]["transition"] = "cut"
        view = build_feature7_review_view(draft, {k: v for k, v in trusted.items()
                                                  if k not in ("edit_plan", "edit_decision_sha256")})
        text = view["canonical_draft_text"]
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), view["canonical_draft_sha256"])
        plan = trusted["edit_plan"]
        row = {"shop_id": trusted["shop_id"], "draft_canonical": text, "edit_plan": plan,
               "approved_edits": json.loads(json.dumps(edits))}
        f4 = {k: v for k, v in trusted.items() if k not in ("edit_plan", "edit_decision_sha256")}
        loaded = approved_edit_from_worker_row(row, f4, shop_id=trusted["shop_id"])
        self.assertEqual(loaded["snapshot"]["edit_decision_sha256"], trusted["edit_decision_sha256"])
        execute_approved_edit(loaded["draft"], loaded["snapshot"], loaded["approved_edits"])
        for bad in ({**row, "draft_canonical": text.replace("Diwali", "Diwalj")},
                    {**row, "shop_id": "f7000000-0000-4000-8000-00000000abcd"},
                    {**row, "edit_plan": {**plan, "approval_id": "other"}}):
            with self.subTest(), self.assertRaises(Exception):
                approved_edit_from_worker_row(bad, f4, shop_id=trusted["shop_id"])


class Feature7WorkerRpcTests(unittest.TestCase):
    def test_rpc_names_and_strict_booleans(self):
        from edit_execution import Feature7WorkerRpc
        calls = []

        def rpc(name, body):
            calls.append((name, sorted(body)))
            return {"feature7_worker_record_dispatch": "true", "feature7_worker_finish": True}.get(name, None)
        w = Feature7WorkerRpc(rpc)
        self.assertIsNone(w.claim("s", "j"))
        self.assertFalse(w.record_dispatch("s", "j", "t"))  # a non-boolean never counts as success
        self.assertTrue(w.finish("s", "j", "t", "a", 200, "f" * 64))
        self.assertFalse(w.finish_error("s", "j", "t", "FAILED", "e" * 64))
        self.assertEqual([c[0] for c in calls], ["feature7_worker_claim", "feature7_worker_record_dispatch",
                                                 "feature7_worker_finish", "feature7_worker_finish_error"])
        self.assertEqual(calls[2][1], ["p_asset", "p_bytes", "p_job", "p_sha256", "p_shop", "p_token"])
        with self.assertRaises(Feature7ExecutionError):
            Feature7WorkerRpc(None)
        reg = Feature7WorkerRpc(lambda n, b: (calls.append((n, sorted(b))), "not-a-uuid")[1])
        self.assertIsNone(reg.register_output("s", "j", "t", 200, "f" * 64))
        self.assertEqual(calls[-1], ("feature7_worker_register_output",
                                     ["p_bytes", "p_job", "p_sha256", "p_shop", "p_token"]))



class Feature7QueueTests(unittest.TestCase):
    def test_pending_jobs_become_canonical_messages(self):
        from edit_execution import enqueue_pending_feature7_edits, parse_queue_message
        shop, job = "f7000000-0000-4000-8000-000000000001", JOB
        sent = []
        n = enqueue_pending_feature7_edits(lambda name, body: [{"shop_id": shop, "job_id": job}], sent.append)
        self.assertEqual((n, sent), (1, [shop + ":" + job]))
        self.assertEqual(parse_queue_message(sent[0]), (shop, job))
        for bad in (shop, shop + ":" + job + "x", shop.upper() + ":" + job, "x" * 36 + ":" + job, None):
            with self.subTest(bad=bad), self.assertRaises(Feature7ExecutionError):
                parse_queue_message(bad)
        with self.assertRaises(Feature7ExecutionError):
            enqueue_pending_feature7_edits(lambda n, b: [{"shop_id": "x", "job_id": job}], sent.append)
        with self.assertRaises(Feature7ExecutionError):
            enqueue_pending_feature7_edits(lambda n, b: None, sent.append)


if __name__ == "__main__":
    unittest.main()
