"""F7 approved-edit wiring into the isolated F4 CPU worker (offline, no cloud).

Covers the service-role RPC allowlist, the trusted F4 snapshot for an F7 job,
the always-ready enqueue path, the strict default-OFF flags, the worker deps
(staging by snapshot keys only, attempt-path upload, read-back, register) and
packaging of the worker modules.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
for extra in ("azure-functions/campaign-api", "azure-functions/feature4-cpu-worker",
              "video-engine", "video-engine/feature7", "scripts/deploy"):
    if str(ROOT / extra) not in sys.path:
        sys.path.insert(0, str(ROOT / extra))

from admin_store import FEATURE7_WORKER_RPCS, AdminStore  # noqa: E402
from creative_contract import CreativeContractError  # noqa: E402
from edit_execution import Feature7ExecutionError  # noqa: E402
import feature7_edit_worker  # noqa: E402
from feature7_edit_worker import Feature7EditDeps  # noqa: E402
import recovery_runtime  # noqa: E402
from tenant_store import StorageUnavailable  # noqa: E402

ORIGIN = "https://fictionalproject.supabase.co"
KEY = "sb_secret_OFFLINE_TEST_ONLY"


class Response:
    def __init__(self, data):
        self.data = json.dumps(data).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, *_):
        return self.data


class StoreWireTests(unittest.TestCase):
    def setUp(self):
        self.shop, self.campaign, self.job, self.plan, self.asset = (str(uuid4()) for _ in range(5))
        self.requests = []
        self.plans = [{"id": self.plan, "shop_id": self.shop, "campaign_id": self.campaign,
                       "state": "APPROVED",
                       "approved_direction": {"script": {"approved": True, "approval_id": self.plan,
                                                         "approved_text": ["Sale"], "cta": "Visit"}}}]
        self.store = AdminStore(ORIGIN, KEY, transport=self.transport)

    def transport(self, request, *, timeout):
        self.requests.append(request)
        url = request.full_url
        if "/rest/v1/rpc/feature7_worker_pending" in url:
            return Response([{"shop_id": self.shop, "job_id": self.job}])
        if "/rest/v1/rpc/feature7_worker_" in url:
            return Response(True)
        if "/rest/v1/feature4_creative_plans?" in url:
            self.assertEqual(request.get_method(), "GET")
            self.assertIn("state=eq.APPROVED", url)
            self.assertIn("campaign_id=eq." + self.campaign, url)
            return Response(self.plans)
        if "/rest/v1/shops?" in url:
            return Response([{"name": "Corner Shop"}])
        raise AssertionError("unexpected request " + url)

    def media(self, **changes):
        row = {"asset_id": self.asset, "shop_id": self.shop,
               "object_path": f"{self.shop}/uploads/{self.asset}.mp4",
               "storage_bucket": "retailgrowth-media", "mime_type": "video/mp4",
               "source": "UPLOAD", "license_name": "owned", "created_by": str(uuid4())}
        row.update(changes)
        return [row]

    def test_only_reviewed_f7_rpcs_and_only_post(self):
        self.assertTrue(self.store.feature7_worker_rpc("feature7_worker_claim",
                                                       {"p_shop": self.shop, "p_job": self.job}))
        self.assertEqual(self.requests[-1].get_method(), "POST")
        with self.assertRaises(ValueError):
            self.store.feature7_worker_rpc("feature7_request_edit_render", {})
        with self.assertRaises(ValueError):
            self.store.request("rpc/feature7_worker_claim", method="GET")
        self.assertIn("feature7_worker_register_output", FEATURE7_WORKER_RPCS)
        self.assertNotIn("feature7_attach_review_draft", FEATURE7_WORKER_RPCS)

    def test_pending_edits_are_canonical_pairs(self):
        self.assertEqual(self.store.feature7_pending_edits(), [(self.shop, self.job)])

    def test_snapshot_uses_approved_campaign_script_and_owned_private_mp4(self):
        snap = self.store.feature7_edit_snapshot(self.shop, self.campaign, self.job, self.media())
        self.assertEqual(snap["approval_id"], self.plan)
        self.assertEqual(snap["video_job_id"], self.job)
        self.assertEqual(snap["script"]["approval_id"], self.plan)
        asset = snap["assets"][self.asset]
        self.assertEqual((asset["kind"], asset["source_feature"], asset["license_name"]),
                         ("video", "retailer", "owned"))
        self.assertEqual(asset["rights_source"], "retailer-owned-upload")

    def test_snapshot_refuses_untrusted_media(self):
        other = str(uuid4())
        bad = [
            {"shop_id": other},
            {"object_path": f"{other}/uploads/{self.asset}.mp4"},
            {"object_path": f"{self.shop}/../{other}/x.mp4"},
            {"mime_type": "video/quicktime"},
            {"source": "GENERATED"},
            {"license_name": "royalty_free"},
            {"storage_bucket": "public"},
        ]
        for change in bad:
            with self.subTest(change=change), self.assertRaises((StorageUnavailable, ValueError)):
                self.store.feature7_edit_snapshot(self.shop, self.campaign, self.job, self.media(**change))
        with self.assertRaises(StorageUnavailable):
            self.store.feature7_edit_snapshot(self.shop, self.campaign, self.job, [])

    def test_snapshot_refuses_missing_or_unbound_script(self):
        self.plans = []
        with self.assertRaises(StorageUnavailable):
            self.store.feature7_edit_snapshot(self.shop, self.campaign, self.job, self.media())
        self.plans = [{**self.store_plan(), "approved_direction": {"script": {
            "approved": True, "approval_id": str(uuid4())}}}]
        with self.assertRaises(StorageUnavailable):
            self.store.feature7_edit_snapshot(self.shop, self.campaign, self.job, self.media())

    def store_plan(self):
        return {"id": self.plan, "shop_id": self.shop, "campaign_id": self.campaign,
                "state": "APPROVED"}


class DispatchTests(unittest.TestCase):
    def test_flags_are_strict_and_default_off(self):
        self.assertFalse(recovery_runtime.feature7_edit_dispatch_enabled({}))
        self.assertFalse(recovery_runtime.feature7_edit_worker_enabled({}))
        self.assertTrue(recovery_runtime.feature7_edit_dispatch_enabled(
            {"RETAIL_FEATURE7_EDIT_DISPATCH_ENABLED": "true"}))
        for value in ("1", "TRUE", "yes", ""):
            with self.assertRaises(ValueError):
                recovery_runtime.feature7_edit_worker_enabled(
                    {"RETAIL_FEATURE7_EDIT_WORKER_ENABLED": value})

    def test_pending_jobs_become_shop_job_messages(self):
        shop, job = str(uuid4()), str(uuid4())

        class Admin:
            def feature7_pending_edits(self, limit):
                return [(shop, job)]

        class Queue:
            sent = []

            def enqueue_edit(self, s, j):
                self.sent.append(s + ":" + j)

        queue = Queue()
        self.assertEqual(recovery_runtime.dispatch_feature7_edits(Admin(), queue), 1)
        self.assertEqual(queue.sent, [shop + ":" + job])

    def test_queue_adapter_rejects_noncanonical_identity(self):
        import types
        stub = types.ModuleType("azure.storage.queue")
        stub.QueueClient = object
        with patch.dict(sys.modules, {"azure.storage.queue": stub}):
            sys.modules.pop("queue_adapter", None)
            from queue_adapter import AzureFeature7EditQueue
        sys.modules.pop("queue_adapter", None)
        queue = AzureFeature7EditQueue.__new__(AzureFeature7EditQueue)
        sent = []
        queue.client = type("C", (), {"send_message": lambda _self, m: sent.append(m)})()
        shop, job = str(uuid4()), str(uuid4())
        queue.enqueue_edit(shop, job)
        self.assertEqual(sent, [shop + ":" + job])
        for bad in (shop.upper(), "x" * 36, shop + ":"):
            with self.assertRaises(ValueError):
                queue.enqueue_edit(bad, job)

    def test_recover_stale_jobs_runs_f7_after_f4_even_if_f4_fails(self):
        source = (ROOT / "azure-functions/campaign-api/function_app.py").read_text()
        body = source[source.index("def recover_stale_jobs"):source.index("def planning_poison")]
        self.assertLess(body.index("reconcile_feature4_cpu"), body.index("dispatch_feature7_edits"))
        self.assertEqual(body.count("finally:"), 3)
        self.assertIn("feature7_edit_dispatch_enabled(os.environ)", body)
        # Auto-edit requests run after F7 edits, even if the edit dispatch fails.
        self.assertLess(body.index("dispatch_feature7_edits"), body.index("dispatch_feature7_auto_edits"))
        self.assertIn("feature7_auto_edit_dispatch_enabled(os.environ)", body)


class WorkerDepsTests(unittest.TestCase):
    def setUp(self):
        self.shop, self.job, self.token, self.asset = (str(uuid4()) for _ in range(4))
        self.key = f"{self.shop}/uploads/{self.asset}.mp4"
        self.calls = []
        outer = self

        class Store:
            def feature7_worker_rpc(self, name, body):
                outer.calls.append(name)
                if name == "feature7_worker_approved_edit":
                    return {"shop_id": outer.shop, "campaign_id": str(uuid4()),
                            "media_snapshot": [{}]}
                if name == "feature7_worker_register_output":
                    return outer.asset
                return True

            def feature7_edit_snapshot(self, shop, campaign, job, media):
                if outer.snapshot_error:
                    raise outer.snapshot_error
                return {"shop_id": shop, "assets": {outer.asset: {"object_path": outer.key}}}

        class Media:
            def __init__(self):
                self.downloads, self.uploads = [], []

            def download(self, shop, key, dest):
                self.downloads.append((shop, key))
                Path(dest).write_bytes(b"x")

            def upload(self, shop, job, movie, *, lease_token):
                self.uploads.append(lease_token)
                return f"{shop}/renders/{job}/{lease_token}.mp4"

            def verify_uploaded_mp4(self, shop, key, sha):
                return outer.verified

        self.snapshot_error = None
        self.verified = True
        self.media = Media()
        self.deps = Feature7EditDeps(Store(), self.media)

    def load(self):
        with patch.object(feature7_edit_worker, "approved_edit_from_worker_row",
                          lambda row, snap, shop_id: {"draft": {}, "snapshot": snap,
                                                      "approved_edits": {}}):
            return self.deps.load_approved_edit(self.shop, self.job, self.token)

    def test_stage_uses_snapshot_keys_never_manifest_paths(self):
        self.load()
        with tempfile.TemporaryDirectory() as tmp:
            self.deps.stage_sources({"shop_id": self.shop,
                                     "assets": {self.asset: {"path": "in00.mp4"}}}, Path(tmp))
            self.assertTrue((Path(tmp) / "in00.mp4").is_file())
        self.assertEqual(self.media.downloads, [(self.shop, self.key)])

    def test_stage_refuses_unloaded_or_escaping_media(self):
        with self.assertRaises(Feature7ExecutionError):
            self.deps.stage_sources({"shop_id": self.shop, "assets": {}}, Path("/tmp"))
        self.load()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(Feature7ExecutionError):
                self.deps.stage_sources({"shop_id": self.shop,
                                         "assets": {str(uuid4()): {"path": "in00.mp4"}}}, Path(tmp))
            with self.assertRaises(Feature7ExecutionError):
                self.deps.stage_sources({"shop_id": self.shop,
                                         "assets": {self.asset: {"path": "../in00.mp4"}}}, Path(tmp))

    def test_snapshot_failure_is_definitive_before_dispatch(self):
        self.snapshot_error = StorageUnavailable("rights changed")
        with self.assertRaises(CreativeContractError):
            self.load()

    def test_store_output_uploads_reads_back_then_registers(self):
        path = f"{self.shop}/renders/{self.job}/{self.token}.mp4"
        self.assertEqual(self.deps.store_output(self.shop, self.job, self.token, "m.mp4",
                                                path, "a" * 64, 1000), self.asset)
        self.assertEqual(self.calls[-1], "feature7_worker_register_output")
        self.verified = False
        with self.assertRaises(Feature7ExecutionError):
            self.deps.store_output(self.shop, self.job, self.token, "m.mp4", path, "a" * 64, 1000)
        with self.assertRaises(Feature7ExecutionError):
            self.deps.store_output(self.shop, self.job, self.token, "m.mp4",
                                   f"{self.shop}/renders/{self.job}/other.mp4", "a" * 64, 1000)


class WorkerPackagingTests(unittest.TestCase):
    def test_trigger_is_default_off_and_packaged(self):
        app = (ROOT / "azure-functions/feature4-cpu-worker/function_app.py").read_text()
        gate = app.index("if feature7_edit_worker_enabled(os.environ):")
        self.assertLess(gate, app.index('queue_name="retail-feature7-edit-render"'))
        import package_feature4_cpu as pack
        mapping = pack.sources()
        self.assertEqual(mapping["edit_execution.py"],
                         ROOT / "video-engine/feature7/edit_execution.py")
        self.assertIn("feature7_edit_worker.py", mapping)


if __name__ == "__main__":
    unittest.main()


class Feature7AutoEditFailureLogTests(unittest.TestCase):
    def test_uncertain_auto_edit_failure_is_logged_redacted_and_reraised(self):
        src = (ROOT / "azure-functions/feature4-cpu-worker/function_app.py").read_text()
        self.assertIn("log_feature7_auto_edit_failure(request_id, exc)\n                raise", src)
        import feature4_worker_handoff as handoff
        exc = RuntimeError("Review staging unconfirmed https://x.example/a?sig=abc eyJhbGciOiJIUzI1NiJ9.e30.x")
        detail = handoff.failure_detail(exc)
        self.assertIn("Review staging unconfirmed", detail)
        self.assertNotIn("https://", detail)
        self.assertNotIn("eyJhbGci", detail)
