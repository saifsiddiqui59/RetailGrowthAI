"""Offline Task 4 configuration-gate tests. No Azure access."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ops" / "p0249-y1-cutover"))
import verify_task4_runtime_config as m

SUB = "00000000-0000-4000-8000-000000000001"


def good_ownership():
    return {"y1_exact_short_worker_index": True, "y1_long_render_indexed": False,
            "unknown_y1_index": False, "shared_exact_planning_storage": True,
            "duplicate_potential_consumers": [],
            "flex_worker_flags": dict.fromkeys(m.WORKERS, m.DISABLED),
            "y1_worker_flags": {**dict.fromkeys(m.SHORT, m.ACTIVE), m.LONG: m.ABSENT}}


def good_job():
    env = {"RETAIL_STORAGE": {"secretRef": "retail-storage"},
           "RETAIL_SUPABASE_SERVICE_ROLE_KEY": {"secretRef": "retail-supabase-service"},
           "RETAIL_SUPABASE_URL": {"value": m.SUPABASE},
           "RGAI_CPU_RENDER_HOSTING": {"value": "azure-container-apps-job"},
           "RGAI_CPU_RENDER_RG": {"value": m.RG},
           "RGAI_CPU_RENDER_QUEUE_NAME": {"value": "retail-reel-render"},
           "RGAI_CPU_RENDER_REPLICA_TIMEOUT_SECONDS": {"value": "1380"},
           "RGAI_CPU_RENDER_SINGLE_OWNER_ACTIVATED": {"value": "VERIFIED_FLEX_RENDER_CONSUMER_DISABLED"}}
    return {"id": m.job_id(SUB), "name": m.JOB, "type": "Microsoft.App/jobs",
            "location": "centralindia",
            "tags": {"app": "RetailGrowthAI", "environment": "dev", "issue": "249",
                     "activation": "protected-event-cutover"},
            "properties": {"provisioningState": "Succeeded",
                "environmentId": "/subscriptions/" + SUB + "/resourceGroups/" + m.RG +
                                 "/providers/Microsoft.App/managedEnvironments/retail-dev",
                "configuration": {"triggerType": "Event", "replicaTimeout": 1380,
                    "replicaRetryLimit": 0,
                    "secrets": [{"name": "retail-storage"}, {"name": "retail-supabase-service"}, {"name":"retail-ghcr-pull"}],
                    "registries":[{"server":"ghcr.io","username":"saifsiddiqui59","passwordSecretRef":"retail-ghcr-pull"}],
                    "eventTriggerConfig": {"parallelism": 1, "replicaCompletionCount": 1,
                        "scale": {"minExecutions": 0, "maxExecutions": 1, "pollingInterval": 60,
                          "rules": [{"name": "retail-reel-render", "type": "azure-queue",
                              "metadata": {"accountName": m.STORAGE, "queueName": "retail-reel-render",
                                           "queueLength": "1"},
                              "auth": [{"triggerParameter": "connection", "secretRef": "retail-storage"}]}]}}},
                "template": {"containers": [{"name": "retailgrowth-cpu-render",
                    "image": "ghcr.io/saifsiddiqui59/retailgrowthai-p0249-cpu-render@sha256:" + "a"*64,
                    "resources": {"cpu": 1, "memory": "2Gi"},
                    "env": [{"name": k, **v} for k,v in env.items()]}]}}}


class Task4ConfigTests(unittest.TestCase):
    def test_exclusive_flags(self):
        m.validate_ownership(good_ownership())
        for key, worker, value in (("flex_worker_flags", m.LONG, m.ACTIVE),
                                  ("flex_worker_flags", "plan_campaign", m.ACTIVE),
                                  ("y1_worker_flags", "planning_poison", m.DISABLED)):
            bad = good_ownership()
            bad[key][worker] = value
            with self.assertRaises(RuntimeError):
                m.validate_ownership(bad)

    def test_cpu_config_fences(self):
        m.validate_cpu_job(good_job(), SUB)
        for key, value in (("triggerType", "Manual"), ("replicaTimeout", 1800),
                           ("replicaRetryLimit", 1)):
            bad = good_job()
            bad["properties"]["configuration"][key] = value
            with self.assertRaises(RuntimeError):
                m.validate_cpu_job(bad, SUB)
        bad = good_job()
        bad["properties"]["configuration"]["eventTriggerConfig"]["scale"]["maxExecutions"] = 2
        with self.assertRaises(RuntimeError):
            m.validate_cpu_job(bad, SUB)
        bad = good_job()
        bad["properties"]["template"]["containers"][0]["image"] = "registry.example/worker:latest"
        with self.assertRaises(RuntimeError):
            m.validate_cpu_job(bad, SUB)
        bad = good_job()
        bad["properties"]["template"]["containers"][0]["resources"]["gpu"] = 1
        with self.assertRaises(RuntimeError):
            m.validate_cpu_job(bad, SUB)

    def test_no_arm_read_outside_protected_scope(self):
        with patch.object(m, "inventory") as inv, patch.object(m, "arm_get") as arm:
            with self.assertRaises(RuntimeError):
                m.run({})
            inv.assert_not_called()
            arm.assert_not_called()

    def test_config_pass_never_claims_full_acceptance(self):
        env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "saifsiddiqui59/RetailGrowthAI",
               "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
               "GITHUB_ENVIRONMENT": "dev", "GITHUB_SHA": "a"*40,
               "REVIEWED_MAIN_SHA": "a"*40, "AZURE_SUBSCRIPTION_ID": SUB}
        reports = []
        with patch.object(m, "inventory", return_value=good_ownership()), \
             patch.object(m, "arm_get", return_value=good_job()):
            m.run(env, report=reports.append)
        self.assertEqual(reports, ["P0249_TASK4_SHORT_AND_LEGACY_FLAGS=PASS_CONFIG_ONLY",
                                  "P0249_TASK4_CPU_JOB_CONFIG=PASS_CONFIG_ONLY",
                                  "P0249_TASK4_FULL_ACCEPTANCE=false"])
