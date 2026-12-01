"""Offline CPU release fences: no actual Azure, Docker, or queue writes."""
import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ops/p0249-y1-cutover"))
import release_long_cpu as m

SUB = "00000000-0000-4000-8000-000000000001"
ENV = m.resource_id(SUB, "Microsoft.App/managedEnvironments", "rgai-dev-cpu")
IDENTITY = m.resource_id(SUB, "Microsoft.ManagedIdentity/userAssignedIdentities", "rgai-dev-cpu")
IMAGE = "ghcr.io/saifsiddiqui59/retailgrowthai-p0249-cpu-render@sha256:" + "a"*64

def body(active=False):
    return m.job_body(ENV,"synthetic-pull-token",IMAGE,"storage-secret",
                      "service-secret","b"*40,"123",active=active)

def observed(expected):
    row = copy.deepcopy(expected)
    row.update(id=m.runtime.job_id(SUB),name=m.runtime.JOB,type="Microsoft.App/jobs")
    row["properties"]["provisioningState"] = "Succeeded"
    for s in row["properties"]["configuration"]["secrets"]:
        s.pop("value")
    return row

class CpuReleaseTests(unittest.TestCase):
    def test_existing_exact_tagged_infra_only(self):
        kind="Microsoft.App/managedEnvironments"
        row={"id":ENV,"name":"rgai-dev-cpu","type":kind,"location":"centralindia",
             "tags":{"app":"RetailGrowthAI","environment":"dev","purpose":m.PURPOSE}}
        self.assertEqual(m.selected_resource([row],SUB,kind,"ENVIRONMENT"),row)
        for rows in ([],[row,row],[{**row,"location":"eastus"}],
                     [{**row,"id":ENV.replace(m.RG,"foreign")}],
                     [{**row,"tags":{}}]):
            with self.assertRaises(RuntimeError):
                m.selected_resource(rows,SUB,kind,"ENVIRONMENT")

    def test_manual_inert_then_exact_single_event(self):
        for active in (False,True):
            b=body(active)
            m.verify_job(observed(b),b,SUB)
            row=observed(b)
            row["properties"]["template"]["containers"][0]["image"]="foreign:latest"
            with self.assertRaises(RuntimeError):
                m.verify_job(row,b,SUB)
        self.assertNotIn("RGAI_CPU_RENDER_SINGLE_OWNER_ACTIVATED",str(body(False)))
        self.assertIn("RGAI_CPU_RENDER_SINGLE_OWNER_ACTIVATED",str(body(True)))
        self.assertEqual(body(True)["properties"]["configuration"]["eventTriggerConfig"]["scale"]["maxExecutions"],1)

    def test_archive_binds_exact_source_base_snapshot_and_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)
            data=b"archive"
            for name,value in {"source.sha":"b"*40,"base-image.txt":m.BASE,
                "debian-snapshot.txt":m.SNAPSHOT,"debian-packages.txt":"ffmpeg 1",
                "python-packages.txt":"Pillow==13","image-id.txt":"sha256:"+"a"*64,
                "image-archive.sha256":hashlib.sha256(data).hexdigest()+"  cpu-image.tar.gz"}.items():
                (p/name).write_text(value)
            (p/"cpu-image.tar.gz").write_bytes(data)
            self.assertEqual(m.image_archive(p,"b"*40)[1],"sha256:"+"a"*64)
            with self.assertRaises(RuntimeError):
                m.image_archive(p,"c"*40)
            (p/"cpu-image.tar.gz").write_bytes(b"changed")
            with self.assertRaises(RuntimeError):
                m.image_archive(p,"b"*40)

    def test_no_foreign_or_duplicate_queue_consumer(self):
        other={"id":"other","properties":{"configuration":{"triggerType":"Event",
          "eventTriggerConfig":{"scale":{"rules":[{"metadata":{"queueName":"retail-reel-render"}}]}}}}}
        with patch.object(m,"job_list",return_value=[other]):
            with self.assertRaises(RuntimeError):
                m.check_jobs(SUB,expect_target=False)

    def test_arm_readback_empty_fields_and_ephemeral_storage_accepted(self):
        for active in (False,True):
            b=body(active)
            row=observed(b)
            row["properties"]["configuration"]["registries"][0]["identity"]=""
            row["properties"]["configuration"]["scheduleTriggerConfig"]=None
            if not active:
                row["properties"]["configuration"]["eventTriggerConfig"]=None
            row["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"]="4Gi"
            row["properties"]["template"]["containers"][0]["resources"]["cpu"]=1.0
            with patch.object(m.runtime,"validate_cpu_job"):
                m.verify_job(row,b,SUB)
            bad=copy.deepcopy(row)
            bad["properties"]["configuration"]["registries"][0]["username"]="someone"
            with patch("builtins.print") as printed:
                with self.assertRaisesRegex(RuntimeError,"CPU_JOB_CONFIGURATION_DRIFT"):
                    m.verify_job(bad,b,SUB)
            self.assertNotIn("synthetic-pull-token",str(printed.call_args_list))
            bad=copy.deepcopy(row)
            bad["properties"]["template"]["containers"][0]["resources"]["memory"]="4Gi"
            with self.assertRaisesRegex(RuntimeError,"CPU_JOB_RUNTIME_DRIFT"):
                m.verify_job(bad,b,SUB)

    def test_only_inert_manual_prior_job_is_replaceable(self):
        inert=observed(body())
        with patch.object(m,"job_list",return_value=[inert]),patch.object(m,"no_executions") as none:
            m.check_jobs(SUB,expect_target=False,allow_inert=True)
            none.assert_called_once()
            with self.assertRaisesRegex(RuntimeError,"CPU_PRIOR_JOB_RECONCILIATION_REQUIRED"):
                m.check_jobs(SUB,expect_target=False)
        active=observed(body(True))
        with patch.object(m,"job_list",return_value=[active]),patch.object(m,"no_executions"):
            with self.assertRaisesRegex(RuntimeError,"CPU_PRIOR_JOB_RECONCILIATION_REQUIRED"):
                m.check_jobs(SUB,expect_target=False,allow_inert=True)
        with patch.object(m,"job_list",return_value=[inert]), \
             patch.object(m,"no_executions",side_effect=RuntimeError("CPU_JOB_EXECUTION_PRESENT_OR_UNKNOWN")):
            with self.assertRaisesRegex(RuntimeError,"CPU_JOB_EXECUTION_PRESENT_OR_UNKNOWN"):
                m.check_jobs(SUB,expect_target=False,allow_inert=True)

    def _prior(self):
        prior="46626390925"
        sha="c"*40
        old={m.FLAG:"true",m.OWNER:prior,m.BACKUP:"saved",m.short.OWNER:m.SHORT_RUN,
             "RETAIL_STORAGE":"st","RETAIL_SUPABASE_SERVICE_ROLE_KEY":"k"*40,"RETAIL_SUPABASE_URL":m.SUPABASE}
        new={m.short.OWNER:m.SHORT_RUN,"RETAIL_STORAGE":"st","RETAIL_SUPABASE_SERVICE_ROLE_KEY":"k"*40,
             "RETAIL_SUPABASE_URL":m.SUPABASE}
        meta={"id":int(prior),"path":m.WORKFLOW_PATH,"head_branch":"main","event":"workflow_dispatch",
              "status":"completed","conclusion":"failure","repository":{"full_name":m.short.REPO},"head_sha":sha}
        active=m.job_body(ENV,"synthetic-pull-token",IMAGE,"st","k"*40,sha,prior,active=True)
        env={"AZURE_SUBSCRIPTION_ID":SUB,"GITHUB_RUN_ID":"999","RGAI_DEV_SERVICE_KEY":"k"*40,
             "RGAI_P0249_CPU_OUTPUT_CONFIRM":"YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE"}
        return prior,old,new,meta,observed(active),env

    def test_acceptance_only_after_prior_exclusive_handoff_never_replays(self):
        prior,old,new,meta,live,env=self._prior()
        with patch.object(m.short,"github_read",return_value=meta), \
             patch.object(m,"exact_storage_connection",return_value=True), \
             patch.object(m,"discover",return_value=ENV), patch.object(m,"arm",return_value=live) as arm, \
             patch.object(m,"verify_secrets"), patch.object(m,"inventory"), \
             patch.object(m.runtime,"validate_ownership"), patch.object(m.runtime,"validate_cpu_job"), \
             patch.object(m,"check_jobs"), patch.object(m,"long_settings") as change, \
             patch.object(m,"accept_outputs") as accept:
            m.accept_completed_handoff(env,prior,old,new,"synthetic-pull-token",False)
            change.assert_not_called()
            self.assertTrue(all(c.args[1:2] in ((),) for c in arm.call_args_list))
            self.assertEqual(accept.call_args.kwargs["handoff_run"],prior)
        for mutate in (lambda o,n,mt,l: o.update({m.FLAG:"false"}),
                       lambda o,n,mt,l: mt.update(path=".github/workflows/other.yml"),
                       lambda o,n,mt,l: l["tags"].update(handoffRun="1"),
                       lambda o,n,mt,l: n.update({m.OWNER:prior})):
            prior,old,new,meta,live,env=self._prior()
            mutate(old,new,meta,live)
            with patch.object(m.short,"github_read",return_value=meta), \
                 patch.object(m,"exact_storage_connection",return_value=True), \
                 patch.object(m,"discover",return_value=ENV), patch.object(m,"arm",return_value=live), \
                 patch.object(m,"verify_secrets"), patch.object(m,"inventory"), \
                 patch.object(m.runtime,"validate_ownership"), patch.object(m.runtime,"validate_cpu_job"), \
                 patch.object(m,"check_jobs"), patch.object(m,"accept_outputs") as accept:
                with self.assertRaises(RuntimeError):
                    m.accept_completed_handoff(env,prior,old,new,"synthetic-pull-token",False)
                accept.assert_not_called()

    def test_no_host_access_without_explicit_confirmation(self):
        with patch.object(m,"verify_receipt") as check,patch.object(m,"arm") as arm:
            with self.assertRaises(RuntimeError):
                m.run({})
            check.assert_not_called()
            arm.assert_not_called()

    def test_event_attempt_uncertainty_never_reenables_flex(self):
        env={"AZURE_SUBSCRIPTION_ID":SUB,"GITHUB_RUN_ID":"123"}
        with patch.object(m.h,"prove_exact"),patch.object(m,"await_job"), \
             patch.object(m,"no_executions"),patch.object(m,"check_jobs"), \
             patch.object(m.short,"idle"),patch.object(m.short,"drain"), \
             patch.object(m.runtime,"validate_ownership"),patch.object(m,"inventory"), \
             patch.object(m,"long_settings") as change, \
             patch.object(m,"arm",side_effect=RuntimeError("uncertain")):
            with self.assertRaisesRegex(RuntimeError,"CPU_EVENT_ACTIVATION_UNCERTAIN"):
                m.transfer(env,{}, {},body(),body(True))
            change.assert_called_once()
            self.assertEqual(change.call_args.args[0][m.FLAG],"true")

    def test_execution_provenance_never_accepts_foreign_image(self):
        path=m.runtime.job_id(SUB)+"/executions/test-one"
        row={"id":path,"name":"test-one","properties":{"status":"Succeeded",
             "startTime":"2026-11-30T11:00:00Z","endTime":"2026-11-30T11:04:00Z",
             "template":{"containers":[{"image":IMAGE}]}}}
        with patch.object(m,"arm",return_value={"value":[row]}):
            self.assertEqual(set(m.execution_snapshot(SUB,IMAGE)),{"test-one"})
            with self.assertRaises(RuntimeError):
                m.execution_snapshot(SUB,IMAGE.replace("a"*64,"b"*64))


    def _accept(self, before, after=None):
        sys.path[:0]=[str(m.h.ROOT/"tests/e2e"),str(m.h.ROOT/"ai-agents/src")]
        import p0249_task3_consolidated_readback as task3
        import p0249_retained_output_acceptance as output
        active={"properties":{"template":{"containers":[{"image":IMAGE}]}}}
        snaps=[before, after if after is not None else before]
        calls={}
        def run(env, report, submit_outputs):
            calls["result"]=submit_outputs(["s"],"key")
        flex={m.OWNER:"555",m.FLAG:"true"}
        with patch.object(m.h,"settings",return_value=flex), patch.object(m.h,"prove_exact"), \
             patch.object(m.runtime,"validate_ownership"), patch.object(m,"inventory"), \
             patch.object(m,"verify_job"), patch.object(m,"arm"), patch.object(m,"check_jobs"), \
             patch.object(m,"execution_snapshot",side_effect=snaps), patch.object(m.short,"idle"), \
             patch.object(m,"await_job"), patch.object(task3,"run",side_effect=run), \
             patch.object(output,"submit",return_value="fresh") as fresh, \
             patch.object(output,"reconcile",return_value="reconciled") as rec:
            m.accept_outputs({"AZURE_SUBSCRIPTION_ID":SUB,"GITHUB_SHA":"a"*40},{},active,handoff_run="555")
        return calls["result"], fresh, rec

    def test_prior_succeeded_executions_reconcile_without_resubmitting(self):
        from datetime import datetime, timezone
        t=datetime(2026,12,1,12,44,tzinfo=timezone.utc)
        prior={"one":("Succeeded",t),"two":("Succeeded",t)}
        result,fresh,rec=self._accept(prior)
        self.assertEqual(result,"reconciled")
        fresh.assert_not_called(); rec.assert_called_once()
        for bad in ({"one":("Succeeded",t)},{"one":("Succeeded",t),"two":("Failed",t)}):
            with self.assertRaisesRegex(RuntimeError,"NO_REPLAY"):
                self._accept(bad)
        with self.assertRaisesRegex(RuntimeError,"NO_REPLAY"):
            self._accept(prior,{**prior,"three":("Running",t)})

    def test_inventory_reports_all_three_types_and_distinct_missing_ambiguous(self):
        import json
        kind="Microsoft.App/managedEnvironments"
        tags={"App":"RetailGrowthAI","Environment":"DEV","Purpose":m.PURPOSE}
        row={"id":ENV,"name":"rgai-dev-cpu","type":kind,"location":"centralindia","tags":tags}
        second={**row,"name":"rgai-dev-second","id":m.resource_id(SUB,kind,"rgai-dev-second")}
        self.assertEqual(m.selected_resource([row],SUB,kind,"ENVIRONMENT"),row)
        for rows,reason in (([],"MISSING"),([row,second],"AMBIGUOUS")):
            with self.assertRaisesRegex(RuntimeError,"CPU_EXISTING_ENVIRONMENT_"+reason):
                m.selected_resource(rows,SUB,kind,"ENVIRONMENT")
        reports=[]
        def reader(*args):
            self.assertEqual(args[:4],("resource","list","-g",m.RG))
            return [row,second] if args[-1]==kind else []
        result=m.read_infra_inventory(SUB,reader=reader,report=reports.append)
        self.assertEqual(len(result),3)
        data=[json.loads(x.split("=",1)[1]) for x in reports]
        self.assertEqual([x["status"] for x in data],["AMBIGUOUS","MISSING","MISSING"])
        self.assertNotIn(SUB,str(reports))
        self.assertNotIn("RetailGrowthAI",str(reports))
        self.assertNotIn("Purpose",str(reports))

    def test_inventory_does_not_adopt_foreign_or_mistagged_resources(self):
        kind="Microsoft.App/managedEnvironments"
        row={"id":ENV,"name":"rgai-dev-cpu","type":kind,"location":"centralindia",
             "tags":{"app":"RetailGrowthAI","environment":"dev","purpose":"other"}}
        self.assertFalse(m.classify_resource(row,SUB,kind)["eligible"])
        self.assertIsNone(m.classify_resource({**row,"tags":{}},SUB,kind)["name"])
        with self.assertRaisesRegex(RuntimeError,"CPU_RESOURCE_TAG_CASE_AMBIGUOUS"):
            m.classify_resource({**row,"tags":{**row["tags"],"App":"Other"}},SUB,kind)
        with self.assertRaisesRegex(RuntimeError,"CPU_RESOURCE_SCOPE_MISMATCH"):
            m.classify_resource({**row,"id":ENV.replace(m.RG,"other")},SUB,kind)

    def test_inventory_never_invokes_mutation_and_requires_exact_context(self):
        env={"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"saifsiddiqui59/RetailGrowthAI",
             "GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch",
             "GITHUB_SHA":"a"*40,"REVIEWED_MAIN_SHA":"a"*40,
             "RGAI_CPU_INFRA_INVENTORY_ONLY":"YES","AZURE_SUBSCRIPTION_ID":SUB}
        with patch.object(m.h.guard,"group_scoped",return_value=SUB), \
             patch.object(m,"read_infra_inventory",return_value={}), \
             patch.object(m,"discover",side_effect=RuntimeError("CPU_EXISTING_ENVIRONMENT_MISSING")), \
             patch.object(m,"transfer") as transfer,patch.object(m,"publish") as publish, \
             patch.object(m,"arm") as arm,patch("builtins.print") as out:
            m.inspect_cpu_infra(env)
            out.assert_any_call("P0249_CPU_INFRA_READINESS=BLOCKED_CPU_EXISTING_ENVIRONMENT_MISSING",flush=True)
            transfer.assert_not_called()
            publish.assert_not_called()
            arm.assert_not_called()
            with self.assertRaisesRegex(RuntimeError,"CPU_INVENTORY_SCOPE_INVALID"):
                m.inspect_cpu_infra({**env,"GITHUB_EVENT_NAME":"pull_request"})
            with self.assertRaisesRegex(RuntimeError,"CPU_INVENTORY_SCOPE_INVALID"):
                m.inspect_cpu_infra({**env,"GITHUB_EVENT_NAME":"push"})


    def test_provisioning_preview_allows_only_one_consumption_environment(self):
        expected=m.resource_id(SUB,"Microsoft.App/managedEnvironments",m.ENV_NAME)
        row={"resourceId":expected,"changeType":"Create"}
        m.verify_preview({"changes":[row]},expected)
        acr={"resourceId":m.resource_id(SUB,"Microsoft.ContainerRegistry/registries","forbiddenacr"),"changeType":"Create"}
        for bad in ([],[row,row],[row,acr],[{**row,"changeType":"Modify"}],[row,{"resourceId":ENV,"changeType":"Delete"}]):
            with self.assertRaises(RuntimeError):
                m.verify_preview({"changes":bad},expected)

    def test_missing_environment_requires_consent_and_never_creates_acr(self):
        env={"AZURE_SUBSCRIPTION_ID":SUB}
        rows={kind:[] for kind,_ in m.INFRA_TYPES}
        with patch.object(m,"command") as command,patch.object(m,"verify_inventory_receipt") as receipt:
            with self.assertRaisesRegex(RuntimeError,"CPU_NEW_CONSUMPTION_ENVIRONMENT_APPROVAL_REQUIRED"):
                m.provision_if_missing(env,rows)
            command.assert_not_called()
            receipt.assert_not_called()
        kind=m.INFRA_TYPES[0][0]
        rows[kind]=[{"id":m.resource_id(SUB,kind,"foreign-env"),"name":"foreign-env","type":kind,"location":"centralindia","tags":{}}]
        with patch.object(m,"command") as command:
            with self.assertRaisesRegex(RuntimeError,"CPU_INFRA_PARTIAL_OR_FOREIGN_RECONCILE_ONLY"):
                m.provision_if_missing({**env,"RGAI_P0249_NEW_INFRA_CONFIRM":m.INFRA_CONFIRM},rows)
            command.assert_not_called()

    def test_preflight_reports_both_missing_token_and_db_failure_without_mutation(self):
        env={"RGAI_P0249_CPU_OUTPUT_CONFIRM":"YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE",
             "RETAIL_SUPABASE_DB_URL":"synthetic"}
        output=Mock()
        output.billing_profile.side_effect=RuntimeError("POSTER_PRIVATE_DB_SCOPE_INVALID")
        report=Mock()
        with patch.object(m,"github_package_read") as network, patch.object(m,"publish") as publish, patch.object(m,"arm") as arm:
            with self.assertRaisesRegex(RuntimeError,"CPU_RELEASE_PREREQUISITES_BLOCKED"):
                m.release_prerequisites(env,output_module=output,report=report)
            network.assert_not_called()
            publish.assert_not_called()
            arm.assert_not_called()
        report.assert_any_call("P0249_CPU_GHCR_PREFLIGHT=CPU_GHCR_READ_PACKAGES_SECRET_REQUIRED",flush=True)
        report.assert_any_call("P0249_CPU_PRIVATE_BILLING_PREFLIGHT=POSTER_PRIVATE_DB_SCOPE_INVALID",flush=True)
        self.assertEqual(m.safe_reason(RuntimeError("raw-secret-synthetic")), "FAILED_OR_BLOCKED")

    def test_combined_preflight_requires_private_receipt_and_preserves_false_credit_profile(self):
        env={"RGAI_P0249_CPU_OUTPUT_CONFIRM":"YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE"}
        output=Mock()
        output.billing_profile.return_value=False
        with patch.object(m,"pull_credentials",return_value="synthetic-token"):
            with self.assertRaisesRegex(RuntimeError,"CPU_RELEASE_PREREQUISITES_BLOCKED"):
                m.release_prerequisites(env,output_module=output,report=Mock())
            output.billing_profile.assert_not_called()
            self.assertEqual(m.release_prerequisites({**env,"RETAIL_SUPABASE_DB_URL":"synthetic"},
                             output_module=output,report=Mock()),("synthetic-token",False))

    def test_pull_token_must_be_classic_owner_read_packages_only(self):
        token="ghp_"+"a"*36
        with patch.object(m,"github_package_read",return_value=({"login":m.GHCR_OWNER},"read:packages")), \
             patch.object(m,"verify_private_package") as private:
            self.assertEqual(m.pull_credentials({"RGAI_GHCR_PULL_TOKEN":token}),token)
            private.assert_called_once_with(token,missing=True)
        for scope in ("repo, read:packages","write:packages",""):
            with patch.object(m,"github_package_read",return_value=({"login":m.GHCR_OWNER},scope)):
                with self.assertRaises(RuntimeError):
                    m.pull_credentials({"RGAI_GHCR_PULL_TOKEN":token})
        with patch.object(m,"github_package_read") as request:
            with self.assertRaisesRegex(RuntimeError,"CPU_GHCR_READ_PACKAGES_SECRET_REQUIRED"):
                m.pull_credentials({})
            request.assert_not_called()

    def test_pull_credential_failure_codes_distinguish_owner_and_scopes(self):
        env={"RGAI_GHCR_PULL_TOKEN":"ghp_"+"a"*36}
        for login,scopes,reason in (
            ("other","read:packages","CPU_GHCR_PULL_TOKEN_OWNER_INVALID"),
            (m.GHCR_OWNER,"","CPU_GHCR_READ_PACKAGES_SCOPE_MISSING"),
            (m.GHCR_OWNER,"read:packages, repo","CPU_GHCR_PULL_TOKEN_EXTRA_SCOPES"),
        ):
            with patch.object(m,"github_package_read",return_value=({"login":login},scopes)), \
                 patch.object(m,"verify_private_package") as verify:
                with self.assertRaisesRegex(RuntimeError,reason):
                    m.pull_credentials(env)
                verify.assert_not_called()

    def test_public_package_denied_and_password_not_in_argv(self):
        row={"name":m.GHCR_PACKAGE,"package_type":"container","owner":{"login":m.GHCR_OWNER},"visibility":"public"}
        bad_links=(None,{"full_name":"someone/else","private":False},
                   {"full_name":m.GHCR_SOURCE_REPOSITORY,"private":True},
                   {"full_name":m.GHCR_SOURCE_REPOSITORY},
                   {"full_name":m.GHCR_SOURCE_REPOSITORY,"private":False,"visibility":"internal"})
        for link in bad_links:
            item=dict(row) if link is None else {**row,"repository":link}
            with patch.object(m,"github_package_read",return_value=(item,"")):
                with self.assertRaisesRegex(RuntimeError,"CPU_GHCR_PACKAGE_NOT_PRIVATE"):
                    m.verify_private_package("test")
        for vis in ("internal",None):
            item={**row,"visibility":vis,"repository":{"full_name":m.GHCR_SOURCE_REPOSITORY,"private":False}}
            with patch.object(m,"github_package_read",return_value=(item,"")):
                with self.assertRaisesRegex(RuntimeError,"CPU_GHCR_PACKAGE_NOT_PRIVATE"):
                    m.verify_private_package("test")

    def test_private_or_public_source_linked_package_accepted(self):
        base={"name":m.GHCR_PACKAGE,"package_type":"container","owner":{"login":m.GHCR_OWNER}}
        for item in ({**base,"visibility":"private"},
                     {**base,"visibility":"public","repository":{"full_name":m.GHCR_SOURCE_REPOSITORY,
                      "private":False,"visibility":"public"}}):
            with patch.object(m,"github_package_read",return_value=(item,"")):
                self.assertIsNone(m.verify_private_package("test"))
        wrong={**base,"name":"other","visibility":"private"}
        with patch.object(m,"github_package_read",return_value=(wrong,"")):
            with self.assertRaisesRegex(RuntimeError,"CPU_GHCR_PACKAGE_NOT_PRIVATE"):
                m.verify_private_package("test")
        runner=Mock(return_value=Mock(returncode=0))
        m.docker_login("/tmp/synthetic",m.GHCR_OWNER,"synthetic-token",runner=runner)
        self.assertNotIn("synthetic-token",runner.call_args.args[0])
        self.assertEqual(runner.call_args.kwargs["input"],"synthetic-token\n")

    def test_command_failure_marker_is_sanitized(self):
        err=('ERROR: (AuthorizationFailed) The client \'abc\' with object id \'secret-guid\' '
             'does not have authorization at /subscriptions/0000/resourceGroups/rg Code: AuthorizationFailed '
             '{"code": "InvalidTemplateDeployment", "message": "password=hunter2 sig=xyz"}')
        line=m.command_failure_report(["az","deployment","group","create","-g","rg-secret",
                                       "--template-file","/tmp/x.bicep"],err)
        self.assertEqual(line,'P0249_CPU_COMMAND_FAILURE={"codes": ["AuthorizationFailed", '
                              '"InvalidTemplateDeployment"], "step": "az deployment group create"}')
        detail=m.command_failure_report(["az","deployment","group","validate","-g","rg-secret"],
            '{"code": "InvalidRequestParameterWithDetails", "message": "AppLogsConfiguration.Destination '
            'is invalid for /subscriptions/0000/resourceGroups/rg id 12345678-1234-1234-1234-123456789abc '
            'key QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo= https://example.test/x"}')
        self.assertIn('"detail": "AppLogsConfiguration.Destination is invalid for <redacted>',detail)
        for leaked in ("0000","12345678-1234","QUJDREVG","example.test"):
            self.assertNotIn(leaked,detail)
        for leaked in ("secret-guid","0000","hunter2","xyz","rg-secret","bicep"):
            self.assertNotIn(leaked,line)
        self.assertIn('"step": "az rest"',m.command_failure_report(["az","rest","--method","put"],None))
        self.assertIn('"step": "docker"',m.command_failure_report(["docker","--config","/tmp/a","push"],"x"))
        runner=Mock(return_value=Mock(returncode=1,stdout="",stderr="(ResourceNotFound) gone"))
        with patch("builtins.print") as printed:
            with self.assertRaisesRegex(RuntimeError,"CPU_COMMAND_FAILED"):
                m.command(["az","group","show"],runner=runner)
        self.assertIn("ResourceNotFound",printed.call_args.args[0])

    def test_ghcr_job_secret_is_not_in_container_env_and_no_acr_identity(self):
        b=body(True)
        cfg=b["properties"]["configuration"]
        self.assertEqual(cfg["registries"],[{"server":"ghcr.io","username":m.GHCR_OWNER,"passwordSecretRef":m.GHCR_SECRET}])
        self.assertNotIn("identity",b)
        self.assertNotIn("synthetic-pull-token",str(b["properties"]["template"]))
        self.assertEqual({x["name"] for x in cfg["secrets"]},{"retail-storage","retail-supabase-service",m.GHCR_SECRET})
        bad=observed(b)
        bad["properties"]["configuration"]["registries"]=[{"server":"other.example","identity":"system"}]
        with self.assertRaises(RuntimeError):
            m.verify_job(bad,b,SUB)
