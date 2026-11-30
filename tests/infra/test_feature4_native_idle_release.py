"""Offline fail-closed tests for the isolated F4 protected release."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"/"deploy"))
sys.path.insert(0,str(ROOT/"ops"/"p0249-y1-cutover"))
import feature4_native_idle_release as r


class NativeIdleRelease(unittest.TestCase):
    def setUp(self):
        self.sub="11111111-1111-4111-8111-111111111111"
        self.key="sb_secret_"+ "a"*40
        self.env={"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":r.REPO,
                  "GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch",
                  "GITHUB_RUN_ATTEMPT":"1","GITHUB_RUN_ID":"123","GITHUB_SHA":"a"*40,
                  "RGAI_REVIEWED_MAIN_SHA":"a"*40,"RGAI_F4_RELEASE_CONFIRM":r.CONFIRM,
                  "RGAI_F4_PREVIOUS_SHA":"b"*64}
        flags={"retail_supabase_url":r.DB,"retail_supabase_service_role_key":self.key,
               "retail_storage":"DefaultEndpointsProtocol=https;AccountName="+r.STORAGE+
                    ";AccountKey=fixture;EndpointSuffix=core.windows.net",
               "retail_feature4_cpu_render_enabled":"false"}
        def site(name):
            return {"name":name,"id":r.site_id(self.sub,name),"state":"Running",
                    "tags":{"app":"retailgrowthai","environment":"dev"}}
        worker=site(r.WORKER)
        worker["tags"]["purpose"]="feature4-cpu-private-worker"
        worker["properties"]={"functionAppConfig":{"scaleAndConcurrency":{
            "maximumInstanceCount":1,"instanceMemoryMB":2048},
            "runtime":{"name":"python","version":"3.11"},"deployment":{"storage":{
            "type":"blobContainer","value":f"https://{r.STORAGE}.blob.core.windows.net/{r.CONTAINER}"}}}}
        self.apps={r.Y1:(site(r.Y1),dict(flags),set()),r.FLEX:(site(r.FLEX),{},set()),
                   r.WORKER:(worker,{**flags,"retail_feature4_cpu_worker_enabled":"true"},set(r.TRIGGERS))}
        self.old={"blob_etag":"0xABC","blob_size":100}
        self.new={"blob_etag":"0xDEF","blob_size":200}
        self.snapshot={"deployment_storage_sha256":"c"*64,"settings_sha256":"d"*64}
        self.prior={"before":self.snapshot,"previous":self.old,"previous_sha256":"b"*64,
                    "new_sha256":"e"*64,"new_bytes":200}
        self.oldproof={"verified_sha256":"b"*64,"bytes":100}
        self.newproof={"verified_sha256":"e"*64,"bytes":200}

    def test_dispatch_exact_source_and_explicit_scope(self):
        r.guard(self.env)
        for bad in ({"GITHUB_EVENT_NAME":"push"},{"GITHUB_RUN_ATTEMPT":"2"},
                    {"RGAI_F4_RELEASE_CONFIRM":"NO"},{"RGAI_REVIEWED_MAIN_SHA":"c"*40}):
            with self.assertRaisesRegex(ValueError,"F4_NATIVE_RELEASE_SCOPE"):
                r.guard({**self.env,**bad})

    def test_scope_rejects_live_render_ingress_and_duplicate_worker(self):
        self.assertIn("deployment_storage_sha256",r.scope(self.apps,self.sub,self.key))
        for app,mutate in (
            (r.Y1,lambda x:x[1].update(retail_feature4_cpu_render_enabled="true")),
            (r.FLEX,lambda x:x[1].update(retail_feature4_cpu_render_enabled="true")),
            (r.FLEX,lambda x:x[2].update(r.TRIGGERS)),
            (r.WORKER,lambda x:x[2].clear()),
            (r.WORKER,lambda x:x[1].update(retail_supabase_service_role_key="foreign")),
            (r.WORKER,lambda x:x[1].update(website_run_from_package="1")),
            (r.WORKER,lambda x:x[0]["properties"]["functionAppConfig"]["scaleAndConcurrency"].update(maximumInstanceCount=2)),
            (r.WORKER,lambda x:x[0]["properties"]["functionAppConfig"]["deployment"]["storage"].update(value="https://foreign.invalid"))):
            apps=copy.deepcopy(self.apps)
            mutate(apps[app])
            with self.assertRaises(ValueError):
                r.scope(apps,self.sub,self.key)

    def test_prepare_requires_exact_rollback_package_and_no_drift(self):
        root=Path("/tmp/f4-release-mock")
        with patch.object(r,"verify_reviewed_native_package",return_value=self.newproof), \
             patch.object(r,"snapshot",return_value=self.snapshot), \
             patch.object(r,"blob",return_value=self.old), \
             patch.object(r,"download",return_value=self.oldproof):
            self.assertEqual(r.prepare(self.env,root,root/"new.zip"),self.prior)
        with patch.object(r,"verify_reviewed_native_package",return_value=self.newproof), \
             patch.object(r,"snapshot",return_value=self.snapshot), \
             patch.object(r,"blob",return_value=self.old), \
             patch.object(r,"download",return_value={**self.oldproof,"verified_sha256":"f"*64}):
            with self.assertRaisesRegex(ValueError,"F4_PREVIOUS_PACKAGE_MISMATCH"):
                r.prepare(self.env,root,root/"new.zip")

    def test_receipt_requires_changed_etag_exact_bytes_and_unchanged_runtime(self):
        root=Path("/tmp/f4-release-mock")
        with patch.object(r,"snapshot",return_value=self.snapshot), \
             patch.object(r,"blob",return_value=self.new), \
             patch.object(r,"download",return_value=self.newproof), \
             patch.object(r,"verify_reviewed_native_package",return_value=self.newproof):
            receipt=r.verify_after(self.env,root,root/"new.zip",self.prior)
            self.assertEqual(receipt,{"schema_version":1,"run_id":"123","source_sha":"a"*40,
                "worker_app":r.WORKER,"package_sha256":"e"*64,"deployment_storage_sha256":"c"*64,
                **self.new,"active_package_verified":True,"cpu_only_verified":True})
        for identity,proof in ((self.old,self.newproof),(self.new,self.oldproof)):
            with patch.object(r,"snapshot",return_value=self.snapshot), \
                 patch.object(r,"blob",return_value=identity), \
                 patch.object(r,"download",return_value=proof), \
                 patch.object(r,"verify_reviewed_native_package",return_value=self.newproof):
                with self.assertRaises(ValueError):
                    r.verify_after(self.env,root,root/"new.zip",self.prior)

    def test_diagnostic_only_emits_internal_allowlisted_codes(self):
        with self.assertRaises(r.ReleaseDenied) as captured:
            r.require(False, "F4_QUEUE_NOT_EMPTY")
        self.assertEqual(r.diagnostic(captured.exception), "F4_QUEUE_NOT_EMPTY")
        for error in (ValueError("F4_QUEUE_NOT_EMPTY"),
                      r.ReleaseDenied("arbitrary external response"),
                      RuntimeError("credential example"),
                      r.ReleaseDenied("F4_QUEUE_NOT_EMPTY", "extra data")):
            self.assertEqual(r.diagnostic(error), "F4_UNCLASSIFIED_FAILURE")

    def test_external_read_failure_is_classified_without_raw_text(self):
        with patch.object(r.subprocess, "run", side_effect=RuntimeError("private response")):
            with self.assertRaises(r.ReleaseDenied) as captured:
                r.cli("account", "show", category="F4_ACCOUNT_READ")
            self.assertEqual(r.diagnostic(captured.exception), "F4_ACCOUNT_READ")
        with self.assertRaises(r.ReleaseDenied) as captured:
            r.checked_read("F4_SCHEMA_READ", lambda: (_ for _ in ()).throw(ValueError("private response")))
        self.assertEqual(r.diagnostic(captured.exception), "F4_SCHEMA_READ")
        with self.assertRaises(r.ReleaseDenied) as captured:
            r.checked_read("F4_SCHEMA_READ", r.require, False, "F4_QUEUE_NOT_EMPTY")
        self.assertEqual(r.diagnostic(captured.exception), "F4_QUEUE_NOT_EMPTY")

    def test_workflow_manual_only_and_no_unknown_publish_retry(self):
        wf=(ROOT/".github/workflows/retail-dev-feature4-cpu-zip-once.yml").read_text()
        self.assertIn("workflow_dispatch:",wf)
        self.assertNotIn("  push:",wf)
        self.assertIn("environment: dev",wf)
        self.assertIn("rgai-dev-live-canary",wf)
        self.assertIn("f4-active-cpu-release-receipt-",wf)
        self.assertIn("steps.publish.outcome == 'success' && steps.verify.outcome == 'failure'",wf)
        self.assertIn("steps.rollback-check.outcome == 'success'",wf)
        self.assertNotIn("appsettings set",wf)
        self.assertNotIn("storage blob upload",wf)
