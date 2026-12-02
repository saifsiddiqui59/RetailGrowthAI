"""Feature3 GPU lifecycle: mocked CLI only, never an actual Azure start."""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import json
from copy import deepcopy
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/ops"))
from feature3_flux_gpu import execute, GPUControlDenied
from feature35_gpu_admission import AdmissionDenied

SUB = str(uuid4())
JOB = "rgai-feature3-flux-job"
ENV_ID = ("/subscriptions/" + SUB + "/resourceGroups/rg-retailgrowth-dev/providers/"
          "Microsoft.App/managedEnvironments/rgai-f5-gpu-canary-eastus")
GOOD_JOB = {
    "tags": {"project": "retailgrowthai", "environment": "dev", "feature": "feature3"},
    "properties": {
        "environmentId": ENV_ID,
        "configuration": {
            "triggerType": "Manual", "replicaTimeout": 900, "replicaRetryLimit": 0,
            "manualTriggerConfig": {"parallelism": 1, "replicaCompletionCount": 1},
        },
        "template": {
            "containers": [{"image": "registry.invalid/feature3-flux@sha256:" + "a" * 64,
                            "volumeMounts":[{"volumeName":"models","mountPath":"/mnt/retailgrowth-models"}]}],
            "volumes":[{"name":"models","storageType":"AzureFile","storageName":"rgai-models-readonly"}],
        },
    },
}


class GPUControls(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.data = deepcopy(GOOD_JOB)
        self.binding = {"properties":{"azureFile":{"accountName":"rgaimodelseastus26",
            "shareName":"retailgrowth-models","accessMode":"ReadOnly"}}}
        self.executions = []
        self.budgets = {"value": [{
            "id": "/subscriptions/" + SUB + "/resourceGroups/rg-retailgrowth-dev/providers/"
                  "Microsoft.Consumption/budgets/rgai-dev-monthly",
            "properties": {"category": "Cost", "timeGrain": "Monthly", "amount": 50,
                           "notifications": {"actual80": {"enabled": True, "threshold": 80,
                                                          "contactEmails": ["owner@example.invalid"]}}}}]}
        self.admission_id = str(uuid4())
        self.lease = patch('feature3_flux_gpu.acquire', return_value=True).start()
        self.addCleanup(patch.stopall)
        self.env = {"RETAIL_GPU_RUN_GUARD_ACTIVE": "1",
                    "RETAIL_FEATURE3_GPU_ENABLED": "1",
                    "RETAIL_FEATURE3_FLUX_START_APPROVED": "YES",
                    "RETAIL_FEATURE3_COMFY_SHARED_MODELS_APPROVED": "YES",
                    "RETAIL_FEATURE35_EXCLUSIVE_ADMISSION_APPROVED": "YES",
                    "RETAIL_FEATURE35_LEASE_PROTOCOL_ACTIVE": "YES",
                    "RETAIL_FEATURE35_ADMISSION_ID": self.admission_id,
                    "RETAIL_FEATURE3_FLUX_REVIEWED_IMAGE": GOOD_JOB["properties"]["template"]["containers"][0]["image"]}

    def runner(self, argv, **kwargs):
        self.calls.append(argv)
        if argv[1:3] == ["account", "show"]:
            val = {"id": SUB}
        elif argv[1:4] == ["containerapp", "job", "show"]:
            val = self.data
        elif argv[1:5] == ["containerapp","env","storage","show"]:
            val = self.binding
        elif argv[1:4] == ["rest", "--method", "get"]:
            assert "Microsoft.Consumption/budgets" in argv[5], argv
            val = self.budgets
        elif argv[1:5] == ["containerapp", "job", "execution", "list"]:
            val = self.executions
        elif argv[1:4] == ["containerapp", "job", "start"]:
            val = {"name": "running-1"}
        elif argv[1:4] == ["containerapp", "job", "stop"]:
            val = {"name": "running-1"}
        else:
            raise AssertionError("Unknown or unsafe az command: " + str(argv))
        return SimpleNamespace(returncode=0, stdout=json.dumps(val), stderr="")

    def args(self, action="start", **kwargs):
        obj = {
            "action": action, "subscription": SUB, "job": JOB,
            "rate_usd_per_sec": "0.0005", "max_usd": "0.50",
            "execute": False, "execution": None,
        }
        obj.update(kwargs)
        return SimpleNamespace(**obj)

    def invoke(self, action="start", **kwargs):
        return execute(self.args(action, **kwargs), runner=self.runner, environ=self.env)

    def test_default_dry_run_never_calls_azure(self):
        p = self.invoke()
        self.assertEqual(p["mode"], "DRY_RUN")
        self.assertEqual(p["worst_case_usd"], "0.4500")
        self.assertEqual(self.calls, [])
        p = self.invoke("stop", execution="running-1")
        self.assertEqual(p["mode"], "DRY_RUN")
        self.assertEqual(self.calls, [])

    def test_disabled_gpu_does_not_even_lookup_job(self):
        for key in ("RETAIL_FEATURE3_GPU_ENABLED", "RETAIL_FEATURE3_FLUX_START_APPROVED",
                    "RETAIL_FEATURE3_COMFY_SHARED_MODELS_APPROVED",
                    "RETAIL_FEATURE35_EXCLUSIVE_ADMISSION_APPROVED",
                    "RETAIL_FEATURE35_LEASE_PROTOCOL_ACTIVE", "RETAIL_FEATURE35_ADMISSION_ID"):
            old = self.env.pop(key)
            with self.subTest(key=key), self.assertRaises(GPUControlDenied):
                self.invoke(execute=True)
            self.env[key] = old
        self.assertEqual(self.calls, [])

    def test_invalid_subscription_cost_and_max_cap_denied_before_az(self):
        for changes in ({"subscription": "not-a-uuid"}, {"rate_usd_per_sec": "NaN"},
                        {"rate_usd_per_sec": "0.5", "max_usd": "2.50"},
                        {"max_usd": "3.0"}, {"job": "invalid JOB"}):
            with self.subTest(changes=changes), self.assertRaises(GPUControlDenied):
                self.invoke(execute=True, **changes)
        self.assertEqual(self.calls, [])

    def test_existing_exact_job_one_execution_only(self):
        receipt = self.invoke(execute=True)
        self.assertEqual(receipt["result"], "COMMAND_SUBMITTED_NOT_VERIFIED")
        self.assertTrue(receipt["shared_admission_retained"])
        self.lease.assert_called_once()
        self.assertEqual(self.lease.call_args.kwargs["lease_id"], self.admission_id)
        self.assertTrue(any(x[1:4] == ["containerapp", "job", "start"] for x in self.calls))
        self.assertFalse(any("create" in x for argv in self.calls for x in argv))

    def test_missing_or_weak_cost_budget_blocks_start(self):
        good = deepcopy(self.budgets)
        weak = []
        for mutate in (lambda b: b["value"].clear(),
                       lambda b: b["value"][0]["properties"].update(timeGrain="Annually"),
                       lambda b: b["value"][0]["properties"].update(amount=5000),
                       lambda b: b["value"][0]["properties"]["notifications"]["actual80"].update(enabled=False),
                       lambda b: b["value"][0]["properties"]["notifications"]["actual80"].update(contactEmails=[]),
                       lambda b: b["value"][0].update(id="/subscriptions/" + SUB +
                           "/resourceGroups/other-rg/providers/Microsoft.Consumption/budgets/x"),
                       lambda b: b.update(value=None)):
            self.budgets = deepcopy(good)
            mutate(self.budgets)
            weak.append(self.budgets)
        for budget in weak:
            self.budgets = budget
            with self.subTest(budget=budget), self.assertRaises(GPUControlDenied):
                self.invoke(execute=True)
        self.lease.assert_not_called()
        self.assertFalse(any(x[1:4] == ["containerapp","job","start"] for x in self.calls))

    def test_owner_role_alert_counts_as_budget_contact(self):
        budget = self.budgets["value"][0]["properties"]["notifications"]["actual80"]
        budget["contactEmails"] = []
        budget["contactRoles"] = ["Owner"]
        self.invoke(execute=True)
        self.assertTrue(any(x[1:4] == ["containerapp", "job", "start"] for x in self.calls))

    def test_reader_role_alone_is_not_a_budget_contact(self):
        budget = self.budgets["value"][0]["properties"]["notifications"]["actual80"]
        budget["contactEmails"] = []
        budget["contactRoles"] = ["Reader"]
        with self.assertRaises(GPUControlDenied):
            self.invoke(execute=True)
        self.assertFalse(any(x[1:4] == ["containerapp", "job", "start"] for x in self.calls))

    def test_stop_never_depends_on_cost_budget(self):
        self.budgets = {"value": []}
        self.executions = [{"name": "running-1", "status": "Running"}]
        receipt = self.invoke("stop", execute=True, execution="running-1")
        self.assertEqual(receipt["result"], "COMMAND_SUBMITTED_NOT_VERIFIED")
        self.assertFalse(any(x[1:2] == ["rest"] for x in self.calls))

    def test_failed_or_uncertain_lease_never_starts(self):
        self.lease.side_effect = AdmissionDenied("unavailable")
        with self.assertRaises(GPUControlDenied):
            self.invoke(execute=True)
        self.lease.assert_called_once()
        self.assertFalse(any(x[1:4] == ["containerapp","job","start"] for x in self.calls))

    def test_existing_execution_after_lease_blocks_start(self):
        def acquired(*args, **kwargs):
            self.executions = [{"name":"external-run","status":"Running"}]
            return True
        self.lease.side_effect = acquired
        with self.assertRaises(GPUControlDenied):
            self.invoke(execute=True)
        self.lease.assert_called_once()
        self.assertFalse(any(x[1:4] == ["containerapp","job","start"] for x in self.calls))

    def test_gpu_off_inspect_only_reads_and_never_approves_inference(self):
        self.env.pop("RETAIL_FEATURE3_GPU_ENABLED")
        self.env.pop("RETAIL_FEATURE3_FLUX_START_APPROVED")
        report=self.invoke("inspect",execute=True)
        self.assertEqual(report["result"],"CONFIG_VERIFIED_ONLY")
        self.assertTrue(report["model_binding_readonly"])
        self.assertFalse(report["model_snapshot_bytes_verified"])
        self.assertFalse(report["provider_call_permitted"])
        self.assertEqual(len(self.calls),3)
        self.lease.assert_not_called()
        self.assertFalse(any("start" in x or "stop" in x for x in self.calls))

    def ghcr(self):
        image=__import__("feature3_flux_gpu").GHCR_REPOSITORY+"@sha256:"+"c"*64
        self.data["properties"]["template"]["containers"][0]["image"]=image
        self.data["properties"]["configuration"]["registries"]=[
            {"server":"ghcr.io","username":"saifsiddiqui59","passwordSecretRef":"ghcr-pull"}]
        self.data["properties"]["configuration"]["secrets"]=[{"name":"ghcr-pull"}]
        self.env["RETAIL_FEATURE3_FLUX_REVIEWED_IMAGE"]=image

    def test_private_ghcr_image_requires_exact_secret_referenced_pull_credential(self):
        self.ghcr()
        self.env.pop("RETAIL_FEATURE3_GPU_ENABLED")
        report=self.invoke("inspect",execute=True)
        self.assertEqual((report["registry"],report["registry_pull_credential_checked"]),("ghcr.io",True))
        self.assertEqual(report["result"],"CONFIG_VERIFIED_ONLY")
        cfg=lambda: self.data["properties"]["configuration"]
        breaks={
            "no_registry":lambda: cfg().pop("registries"),
            "two_ghcr":lambda: cfg()["registries"].append(dict(cfg()["registries"][0])),
            "identity":lambda: cfg()["registries"][0].update(identity="system"),
            "inline_or_missing_ref":lambda: cfg()["registries"][0].pop("passwordSecretRef"),
            "no_user":lambda: cfg()["registries"][0].update(username=" "),
            "secret_absent":lambda: cfg().update(secrets=[{"name":"other"}]),
        }
        for mode,broken in breaks.items():
            self.setUp(); self.ghcr(); broken()
            with self.subTest(mode=mode),self.assertRaises(GPUControlDenied):
                self.invoke(execute=True)
            self.assertFalse(any(x[1:4]==["containerapp","job","start"] for x in self.calls))

    def test_other_ghcr_package_refused(self):
        self.ghcr()
        image="ghcr.io/someone/feature3-comfyui@sha256:"+"c"*64
        self.data["properties"]["template"]["containers"][0]["image"]=image
        self.env["RETAIL_FEATURE3_FLUX_REVIEWED_IMAGE"]=image
        with self.assertRaises(GPUControlDenied):
            self.invoke("inspect",execute=True)

    def test_ghcr_start_reaches_single_start_after_credential_check(self):
        self.ghcr()
        report=self.invoke(execute=True)
        self.assertEqual(report["result"],"COMMAND_SUBMITTED_NOT_VERIFIED")
        self.assertEqual(sum(x[1:4]==["containerapp","job","start"] for x in self.calls),1)

    def test_wrong_digest_rw_binding_and_overrides_block_start(self):
        for mode in ("wrong_digest","rw","override","overlap","wrong_volume","subpath"):
            self.setUp()
            c=self.data["properties"]["template"]["containers"][0]
            if mode=="wrong_digest":
                self.env["RETAIL_FEATURE3_FLUX_REVIEWED_IMAGE"]="registry.invalid/feature3-flux@sha256:"+"b"*64
            elif mode=="rw":
                self.binding["properties"]["azureFile"]["accessMode"]="ReadWrite"
            elif mode=="override": c["command"]=["python","other.py"]
            elif mode=="overlap": c["volumeMounts"].append({"volumeName":"other","mountPath":"/mnt"})
            elif mode=="wrong_volume": self.data["properties"]["template"]["volumes"][0]["storageName"]="other"
            else: c["volumeMounts"][0]["subPath"]="other"
            with self.subTest(mode=mode),self.assertRaises(GPUControlDenied):
                self.invoke(execute=True)
            self.assertFalse(any(x[1:4]==["containerapp","job","start"] for x in self.calls))

    def test_no_duplicate_or_unknown_job_execution(self):
        for state in ("Running", "Pending", "Unknown"):
            self.calls.clear()
            self.executions = [{"name": "running-1", "status": state}]
            with self.subTest(state=state), self.assertRaises(GPUControlDenied):
                self.invoke(execute=True)
            self.assertFalse(any(x[1:4] == ["containerapp", "job", "start"] for x in self.calls))

    def test_wrong_tenant_job_metadata_or_mutable_image_denied(self):
        bad = [
            {"tags": {"project": "other", "environment": "dev", "feature": "feature3"}},
            {"properties": {**GOOD_JOB["properties"], "environmentId": "unrelated"}},
            {"properties": {**GOOD_JOB["properties"], "configuration": {
                **GOOD_JOB["properties"]["configuration"], "replicaRetryLimit": 1}}},
            {"properties": {**GOOD_JOB["properties"], "template": {
                "containers": [{"image": "latest:unreviewed"}]}}},
        ]
        for patch in bad:
            self.data = {**GOOD_JOB, **patch}
            self.calls.clear()
            with self.subTest(patch=str(patch)[:50]), self.assertRaises(GPUControlDenied):
                self.invoke(execute=True)
            self.assertFalse(any(x[1:4] == ["containerapp", "job", "start"] for x in self.calls))
        self.data = GOOD_JOB

    def test_exact_stop_allowed_even_when_gpu_start_disabled(self):
        self.env.clear()
        self.executions = [{"name": "running-1", "status": "Running"}]
        out = self.invoke("stop", execute=True, execution="running-1")
        self.assertEqual(out["result"], "COMMAND_SUBMITTED_NOT_VERIFIED")
        cmd = next(x for x in self.calls if x[1:4] == ["containerapp", "job", "stop"])
        self.assertIn("--job-execution-name", cmd)
        self.assertEqual(cmd[cmd.index("--job-execution-name") + 1], "running-1")
        self.lease.assert_not_called()

    def test_stop_requires_named_execution_and_does_not_bulk_stop(self):
        with self.assertRaises(GPUControlDenied):
            self.invoke("stop", execute=True)
        with self.assertRaises(GPUControlDenied):
            self.invoke("stop", execute=True, execution="foreign-run")
        self.assertFalse(any(x[1:4] == ["containerapp", "job", "stop"] for x in self.calls))

    def test_completed_stop_is_noop(self):
        self.executions = [{"name": "old-run", "status": "Succeeded"}]
        out = self.invoke("stop", execute=True, execution="old-run")
        self.assertEqual(out["result"], "ALREADY_TERMINAL")
        self.assertFalse(any(x[1:4] == ["containerapp", "job", "stop"] for x in self.calls))


if __name__ == "__main__":
    unittest.main()
