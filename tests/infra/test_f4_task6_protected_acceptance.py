"""Offline tests for Task 6 prerequisite, scope and one-use marker guards."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"ai-agents"/"src"))
sys.path.insert(0,str(ROOT/"tests"/"e2e"))
import f4_task6_protected_acceptance as t


class Task6(unittest.TestCase):
    def setUp(self):
        self.sub="11111111-1111-4111-8111-111111111111"
        self.uid="22222222-2222-4222-8222-222222222222"
        self.run_info={"id":123,"path":t.TASK5_PATH,"event":"workflow_dispatch",
                       "head_branch":"main","status":"completed","conclusion":"success",
                       "run_attempt":1,"head_sha":"a"*40,"repository":{"full_name":t.REPO},
                       "head_repository":{"full_name":t.REPO}}
        self.task5_jobs={"total_count":1,"jobs":[{"name":"task5","run_id":123,
                         "head_sha":"a"*40,"run_attempt":1,"status":"completed","conclusion":"success",
                         "steps":[{"name":t.TASK5_ACCEPTANCE_STEP,"status":"completed","conclusion":"success"}]}]}
        def site(name):
            return {"name":name,"id":"/subscriptions/"+self.sub+"/resourceGroups/"+t.RG+
                    "/providers/Microsoft.Web/sites/"+name,"state":"Running",
                    "tags":{"app":"retailgrowthai","environment":"dev"}}
        config={"retail_supabase_url":t.SUPABASE,
                "retail_supabase_service_role_key":"fixture-secret",
                "retail_storage":"fixture-storage",
                "retail_supabase_publishable_key":t.fixtures.helper.PUBLIC}
        worker=site(t.WORKER)
        worker["tags"]["purpose"]="feature4-cpu-private-worker"
        worker["properties"]={"functionAppConfig":{"scaleAndConcurrency":
            {"maximumInstanceCount":1,"instanceMemoryMB":2048},
            "runtime":{"name":"python","version":"3.11"}}}
        self.apps={t.API:(site(t.API),{**config,**{k.lower():"true" for k in t.FLAGS}},set(t.F4_ROUTES)),
                   t.FLEX:(site(t.FLEX),{},set()),
                   t.WORKER:(worker,{**config,"retail_feature4_cpu_worker_enabled":"true",
                                     "retail_feature4_cpu_render_enabled":"false"},set(t.TRIGGERS))}
        self.subject=SimpleNamespace(bearer={"apikey":t.fixtures.helper.PUBLIC,"Authorization":"Bearer test"},
            shop=t.fixtures.expected_shop("a","Synthetic Boutique A",self.uid),slot="a")

    def test_task5_success_must_be_actual_protected_run(self):
        t.validate_task5(self.run_info,"123",self.task5_jobs)
        for bad in ({"path":".github/workflows/ci.yml"},{"conclusion":"failure"},
                    {"head_branch":"other"},{"event":"pull_request"},{"run_attempt":2}):
            with self.assertRaisesRegex(RuntimeError,"TASK5_PROTECTED_SUCCESS_REQUIRED"):
                t.validate_task5({**self.run_info,**bad},"123",self.task5_jobs)
        for bad in ({"name":"offline"},{"head_sha":"b"*40},{"run_attempt":2},{"conclusion":"skipped"}):
            jobs=copy.deepcopy(self.task5_jobs)
            jobs["jobs"][0].update(bad)
            with self.assertRaisesRegex(RuntimeError,"TASK5_ACCEPTANCE_JOB_REQUIRED"):
                t.validate_task5(self.run_info,"123",jobs)
        for conclusion in ("skipped","failure",None):
            jobs=copy.deepcopy(self.task5_jobs)
            jobs["jobs"][0]["steps"][0]["conclusion"]=conclusion
            with self.assertRaisesRegex(RuntimeError,"TASK5_ACCEPTANCE_STEP_REQUIRED"):
                t.validate_task5(self.run_info,"123",jobs)

    def test_runtime_rejects_missing_route_duplicate_trigger_or_inactive_flags(self):
        self.assertTrue(t.check_runtime(self.apps,subscription=self.sub))
        for app,action in (
            (t.API,lambda row:row[2].remove("create_feature4_render")),
            (t.FLEX,lambda row:row[2].add("feature4_cpu_render_message")),
            (t.API,lambda row:row[1].update(retail_feature4_cpu_render_enabled="false")),
            (t.WORKER,lambda row:row[1].update(retail_supabase_url="https://foreign.invalid")),
            (t.WORKER,lambda row:row[1].update({"azurewebjobs.feature4_cpu_render_message.disabled":"true"})),
            (t.FLEX,lambda row:row[1].update(retail_feature4_cpu_render_enabled="true"))):
            sample=copy.deepcopy(self.apps)
            action(sample[app])
            with self.assertRaises(RuntimeError):
                t.check_runtime(sample,subscription=self.sub)

    def test_runtime_rejects_foreign_or_wrong_worker(self):
        for key,value in (("id","foreign"),("name","legacy"),("state","Stopped")):
            sample=copy.deepcopy(self.apps)
            sample[t.WORKER][0][key]=value
            with self.assertRaises(RuntimeError):
                t.check_runtime(sample,subscription=self.sub)

    def test_case_duplicate_settings_rejected(self):
        with self.assertRaises(RuntimeError):
            t.settings([{"name":"RETAIL_STORAGE","value":"a"},{"name":"retail_storage","value":"b"}])

    def test_permits_distinct_per_shop_and_stage(self):
        sid=self.subject.shop["id"]
        other=t.fixtures.shop_id(self.sub)
        paths={t.permit_path(s,k) for s in (sid,other) for k in ("issue","review","render")}
        self.assertEqual(len(paths),6)
        self.assertTrue(all(x.endswith(".png") and "/uploads/" in x for x in paths))
        with self.assertRaises(RuntimeError):
            t.permit_path(sid,"delete")

    def test_readonly_recovery_cannot_consume_permit(self):
        with patch.object(t.fixtures.helper.NO_REDIRECT_OPENER,"open") as send:
            self.assertFalse(t.claim(self.subject,"render","VERIFY_EXISTING"))
            send.assert_not_called()

    def test_single_manual_workflow_reuses_same_fixture_lock(self):
        source=(ROOT/".github/workflows/retail-dev-f2-f4-task6-acceptance.yml").read_text()
        for term in ("workflow_dispatch:","environment: dev","rgai-dev-live-canary",
                     "cancel-in-progress: false","task5_run_id","f4_task6_protected_acceptance.py"):
            self.assertIn(term,source)
        self.assertNotIn("workflow_run:",source)
        self.assertNotIn("contents: write",source)


    def test_active_worker_release_not_offline_or_inert_stage(self):
        run={**self.run_info,"path":t.CPU_RELEASE_PATH,"event":"workflow_dispatch","head_sha":"a"*40}
        jobs={"total_count":1,"jobs":[{"name":t.CPU_RELEASE_JOB,"run_id":123,
             "head_sha":"a"*40,"run_attempt":1,"status":"completed","conclusion":"success",
             "steps":[{"name":name,"status":"completed","conclusion":"success"} for name in t.CPU_RELEASE_STEPS]}]}
        proof={"schema_version":1,"run_id":"123","source_sha":"a"*40,
               "worker_app":t.WORKER,"package_sha256":"b"*64,"deployment_storage_sha256":"c"*64,
               "blob_etag":"0x8ABC","blob_size":1000,"active_package_verified":True,"cpu_only_verified":True}
        self.assertEqual(t.validate_worker_release(run,proof,"123",jobs),proof)
        for bad in ({"path":t.TASK5_PATH},{"conclusion":"failure"},{"event":"pull_request"},{"event":"push"},{"run_attempt":2}):
            with self.assertRaises(RuntimeError):
                t.validate_worker_release({**run,**bad},proof,"123",jobs)
        for step in range(len(t.CPU_RELEASE_STEPS)):
            invalid=copy.deepcopy(jobs)
            invalid["jobs"][0]["steps"][step]["conclusion"]="skipped"
            with self.assertRaisesRegex(RuntimeError,"CPU_RELEASE_EXECUTED_STEP_REQUIRED"):
                t.validate_worker_release(run,proof,"123",invalid)
        invalid=copy.deepcopy(jobs)
        invalid["jobs"][0]["steps"].reverse()
        with self.assertRaisesRegex(RuntimeError,"CPU_RELEASE_EXECUTED_STEP_REQUIRED"):
            t.validate_worker_release(run,proof,"123",invalid)
        for bad in ({"active_package_verified":False},{"cpu_only_verified":1},{"schema_version":True},
                    {"worker_app":"legacy-worker"},{"blob_size":0},{"blob_size":t.MAX_CPU_PACKAGE_BYTES+1},{"blob_etag":"unknown"}):
            with self.assertRaises(RuntimeError):
                t.validate_worker_release(run,{**proof,**bad},"123",jobs)

    def test_render_receipts_require_one_actual_usage_reservation(self):
        import json
        other=SimpleNamespace(bearer={"Authorization":"Bearer other"},
            shop=t.fixtures.expected_shop("b","Synthetic Boutique B",self.sub),slot="b")
        pair={
            "a":{"campaign_id":"11111111-1111-4111-8111-111111111111",
                 "plan_id":"22222222-2222-4222-8222-222222222222",
                 "job_id":"33333333-3333-4333-8333-333333333333","status":"SUCCEEDED"},
            "b":{"campaign_id":"44444444-4444-4444-8444-444444444444",
                 "plan_id":"55555555-5555-4555-8555-555555555555",
                 "job_id":"66666666-6666-4666-8666-666666666666","status":"SUCCEEDED"}}
        subjects=[self.subject,other]
        rows=[[{"shop_id":s.shop["id"],"operation":"render","job_id":pair[s.slot]["job_id"]}] for s in subjects]
        jobs=[[{"id":pair[s.slot]["job_id"],"shop_id":s.shop["id"],
                "campaign_id":pair[s.slot]["campaign_id"],"plan_id":pair[s.slot]["plan_id"],
                "status":"SUCCEEDED"}] for s in subjects]
        wire="TASK6_PRIVATE_RESULT="+json.dumps(pair)
        with patch.object(t.fixtures.helper,"request",side_effect=[(200,row,None,0) for row in rows]), \
             patch.object(t.fixtures,"user_call",side_effect=jobs):
            self.assertEqual(t.verify_render_receipts(wire,subjects,pair,"sb_secret_test"),pair)
        with patch.object(t.fixtures.helper,"request",return_value=(200,rows[0]*2,None,0)), \
             patch.object(t.fixtures,"user_call") as signed:
            with self.assertRaisesRegex(RuntimeError,"TASK6_SINGLE_QUOTA_RESERVATION_REQUIRED"):
                t.verify_render_receipts(wire,subjects,pair,"sb_secret_test")
            signed.assert_not_called()

    def test_revoke_never_targets_shop_a(self):
        with patch.object(t,"claim") as claim:
            with self.assertRaisesRegex(RuntimeError,"FINAL_REVOKE_SCOPE"):
                t.finalize_revocation(self.subject,{},mode="SUBMIT_ABSENT_ONCE",verify=lambda:True)
            claim.assert_not_called()


    def test_uncertain_revoke_ack_reconciles_without_replay(self):
        from urllib.error import HTTPError
        import io
        item={"plan_id":self.uid,"job_id":self.sub,"campaign_id":"33333333-3333-4333-8333-333333333333"}
        self.subject.slot="b"
        before={"plan_id":item["plan_id"],"campaign_id":item["campaign_id"],
                "shop_id":self.subject.shop["id"],"status":"APPROVED",
                "proposal_sha256":"c"*64,"proposal":{"test":"synthetic"}}
        after={**before,"status":"REVOKED"}
        download=t.Y1+"/api/feature4-render-jobs/"+item["job_id"]+"/download"
        with patch.object(t,"signed_plan_api",side_effect=[(200,before),(200,before),(200,after)]), \
             patch.object(t,"claim",return_value=True), \
             patch.object(t.fixtures.helper.NO_REDIRECT_OPENER,"open",side_effect=[
                 TimeoutError(),HTTPError(download,404,"not found",{},io.BytesIO(b"{}"))]) as send:
            t.finalize_revocation(self.subject,item,mode="SUBMIT_ABSENT_ONCE",verify=lambda:True)
            self.assertEqual([call.args[0].get_method() for call in send.call_args_list],["POST","GET"])
        with patch.object(t,"signed_plan_api",side_effect=[(200,before),(200,before),(200,before)]), \
             patch.object(t,"claim",return_value=True), \
             patch.object(t.fixtures.helper.NO_REDIRECT_OPENER,"open",side_effect=TimeoutError()) as send:
            with self.assertRaisesRegex(RuntimeError,"REVOKE_UNCERTAIN_RECONCILE_ONLY"):
                t.finalize_revocation(self.subject,item,mode="SUBMIT_ABSENT_ONCE",verify=lambda:True)
            send.assert_called_once()

    def test_worker_blob_readback_matches_exact_protected_digest_and_etag(self):
        receipt={"blob_etag":"0xABC123","blob_size":4,"package_sha256":"d"*64}
        row={"name":t.CPU_BLOB,"properties":{"etag":"0xABC123","contentLength":4}}
        from unittest.mock import Mock
        cli=Mock(return_value=row)
        written=[]
        def download(args,**kwargs):
            self.assertEqual(args[args.index("--if-match")+1],receipt["blob_etag"])
            self.assertEqual(args[args.index("--auth-mode")+1],"login")
            self.assertNotIn("--account-key",args)
            path=Path(args[args.index("--file")+1])
            path.write_bytes(b"test")
            written.append(path)
            return SimpleNamespace(returncode=0)
        verify=Mock(return_value={"bytes":4,"verified_sha256":"d"*64})
        self.assertTrue(t.verify_worker_blob(receipt,cli=cli,runner=download,verify=verify))
        self.assertEqual(cli.call_count,2)
        self.assertFalse(written[0].exists())
        verify.return_value={"bytes":4,"verified_sha256":"e"*64}
        with self.assertRaisesRegex(RuntimeError,"CPU_RELEASE_BYTES_UNVERIFIED"):
            t.verify_worker_blob(receipt,cli=cli,runner=download,verify=verify)
        self.assertFalse(written[-1].exists())

    def test_worker_blob_drift_or_wrong_size_never_authorizes_render(self):
        from unittest.mock import Mock
        receipt={"blob_etag":"0xABC123","blob_size":4,"package_sha256":"d"*64}
        before={"name":t.CPU_BLOB,"properties":{"etag":"0xABC123","contentLength":4}}
        after={"name":t.CPU_BLOB,"properties":{"etag":"0xABC124","contentLength":4}}
        def download(args,**kwargs):
            Path(args[args.index("--file")+1]).write_bytes(b"test")
            return SimpleNamespace(returncode=0)
        verify=Mock(return_value={"bytes":4,"verified_sha256":"d"*64})
        with self.assertRaisesRegex(RuntimeError,"CPU_RELEASE_BYTES_UNVERIFIED"):
            t.verify_worker_blob(receipt,cli=Mock(side_effect=[before,after]),
                                 runner=download,verify=verify)
        for bad in (after,{"name":t.CPU_BLOB,"properties":{"etag":"0xABC123","contentLength":True}}):
            runner=Mock()
            with self.assertRaisesRegex(RuntimeError,"CPU_RELEASE_BYTES_UNVERIFIED"):
                t.verify_worker_blob(receipt,cli=Mock(return_value=bad),runner=runner,verify=verify)
            runner.assert_not_called()
