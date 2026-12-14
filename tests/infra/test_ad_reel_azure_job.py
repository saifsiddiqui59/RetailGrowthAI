import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
sys.path.insert(0, str(ROOT / "scripts/ops"))
import ad_reel_azure_job as job  # noqa: E402
import ad_reel_job as runner  # noqa: E402
import ad_reel_wake as wake  # noqa: E402

ENV_ID = ("/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-retailgrowth-dev"
          "/providers/Microsoft.App/managedEnvironments/rgai-dev-p0249-cpu-env")
CAE = {"id": ENV_ID, "name": "rgai-dev-p0249-cpu-env", "location": "Central India",
       "properties": {"workloadProfiles": [{"name": "Consumption"}]}}
IMAGE = "ghcr.io/saifsiddiqui59/retailgrowthai-ad-reel-worker@sha256:" + "a" * 64
SECRETS = {"RETAIL_SUPABASE_SERVICE_ROLE_KEY": "sb_secret_" + "x" * 30,
           "RETAIL_STORAGE": "DefaultEndpointsProtocol=https;AccountName=rgaid4e5ddbdf0d21d96;AccountKey=" + "z" * 40,
           "RGAI_AD_REEL_QUEUE_URL": "https://rgaid4e5ddbdf0d21d96.queue.core.windows.net/retail-ad-reel",
           "RGAI_AD_REEL_QUEUE_SAS": "sv=2021&sp=rap&se=2027&sig=" + "s" * 20,
           "RGAI_GHCR_TOKEN": "ghp_" + "y" * 30, "RGAI_FOUNDRY_API_KEY": "k" * 32,
           "RGAI_FOUNDRY_ENDPOINT": "https://rgai-dev-openai-d4e5ddbd.openai.azure.com/",
           "RGAI_FOUNDRY_DEPLOYMENT": "rgai-gpt-41-mini"}


class AdReelAzureJobTests(unittest.TestCase):
    def make(self, **over):
        return job.body(CAE, IMAGE, "123", "b" * 40, {**SECRETS, **over})

    def test_worker_is_queue_woken_cpu_job_with_secrets_by_reference_only(self):
        b = self.make()
        text = json.dumps(b["properties"]["template"])
        for secret in ("sb_secret_", "ghp_", "k" * 32, "AccountKey", "sig="):
            self.assertNotIn(secret, text)
        cfg = b["properties"]["configuration"]
        self.assertEqual(cfg["triggerType"], "Event")
        self.assertEqual(cfg["replicaRetryLimit"], 0)
        rule = cfg["eventTriggerConfig"]["scale"]["rules"][0]
        self.assertEqual(rule["type"], "azure-queue")
        self.assertEqual(rule["metadata"], {"accountName": "rgaid4e5ddbdf0d21d96", "queueName": "retail-ad-reel",
                                            "queueLength": "1"})
        self.assertEqual(rule["auth"][0]["secretRef"], "retail-storage")
        self.assertEqual(b["properties"]["workloadProfileName"], "Consumption")
        self.assertNotIn("ingress", cfg)
        self.assertNotIn("gpu", json.dumps(b).lower())
        b["name"] = job.JOB
        b["properties"]["provisioningState"] = "Succeeded"
        self.assertEqual(job.verify(b, IMAGE), [])

    def test_tick_is_small_two_minute_timer(self):
        b = job.tick_body(CAE, IMAGE, "123", "b" * 40, SECRETS)
        cfg = b["properties"]["configuration"]
        self.assertEqual(cfg["triggerType"], "Schedule")
        self.assertEqual(cfg["scheduleTriggerConfig"]["cronExpression"], "*/2 * * * *")
        self.assertLessEqual(cfg["replicaTimeout"], 120)
        c = b["properties"]["template"]["containers"][0]
        self.assertEqual(c["resources"], {"cpu": 0.25, "memory": "0.5Gi"})
        self.assertEqual(c["args"], ["tick"])
        self.assertEqual({s["name"] for s in cfg["secrets"]}, {"supabase-service", "ghcr-pull", "queue-sas"})
        self.assertNotIn("foundry", json.dumps(b).lower())
        b["name"] = job.TICK_JOB
        b["properties"]["provisioningState"] = "Succeeded"
        self.assertEqual(job.verify(b, IMAGE, "tick"), [])
        self.assertIn("name", job.verify(b, IMAGE, "worker"))

    def test_refuses_unpinned_image_foreign_env_and_missing_secret(self):
        with self.assertRaises(ValueError):
            job.body(CAE, "ghcr.io/saifsiddiqui59/retailgrowthai-ad-reel-worker:latest", "1", "b" * 40, SECRETS)
        with self.assertRaises(ValueError):
            job.body({**CAE, "name": "other"}, IMAGE, "1", "b" * 40, SECRETS)
        with self.assertRaises(ValueError):
            self.make(RGAI_FOUNDRY_API_KEY="")
        with self.assertRaises(ValueError):
            self.make(RGAI_FOUNDRY_ENDPOINT="https://evil.example.com")
        with self.assertRaises(ValueError):
            self.make(RGAI_AD_REEL_QUEUE_URL="https://evil.example.com/retail-ad-reel")
        with self.assertRaises(ValueError):
            self.make(RETAIL_STORAGE="DefaultEndpointsProtocol=https;AccountName=other;AccountKey=" + "z" * 40)

    def test_tick_adds_only_missing_wake_messages(self):
        self.assertEqual(wake.to_add(0, 0), 0)
        self.assertEqual(wake.to_add(1, 0), 1)
        self.assertEqual(wake.to_add(1, 1), 0)
        self.assertEqual(wake.to_add(5, 0), 2)
        calls = []

        class Resp:
            def __init__(self, headers=None, body=b""):
                self.status, self.headers, self.body = 200, headers or {}, body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return self.body

        def opener(req, timeout):
            calls.append(req.get_method())
            return Resp({"x-ms-approximate-messages-count": "0"})
        env = {"RGAI_AD_REEL_QUEUE_URL": SECRETS["RGAI_AD_REEL_QUEUE_URL"],
               "RGAI_AD_REEL_QUEUE_SAS": SECRETS["RGAI_AD_REEL_QUEUE_SAS"]}
        self.assertEqual(wake.tick(env, opener, pending_fn=lambda: 1), 1)
        self.assertEqual(calls, ["GET", "POST"])
        calls.clear()
        self.assertEqual(wake.tick(env, opener, pending_fn=lambda: 0), 0)
        self.assertEqual(calls, [])

        def take_opener(req, timeout):
            calls.append(req.get_method())
            xml = (b"<QueueMessagesList><QueueMessage><MessageId>m1</MessageId>"
                   b"<PopReceipt>p/1+=</PopReceipt></QueueMessage></QueueMessagesList>")
            return Resp(body=xml)
        self.assertTrue(wake.take(wake.queue_config(env), take_opener))
        self.assertEqual(calls[-2:], ["GET", "DELETE"])

    def test_gpu_tick_dispatches_guarded_workflow_only_when_needed(self):
        calls = []

        class Resp:
            def __init__(self, body=b"{}"):
                self.status, self.body = 200, body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return self.body

        def idle_runs(req, timeout):
            calls.append((req.get_method(), req.full_url))
            return Resp(b'{"total_count": 0}')
        env = {"RGAI_ACTIONS_DISPATCH_TOKEN": "github_pat_" + "x" * 30}
        self.assertEqual(wake.gpu_tick(env, idle_runs, pending_fn=lambda: 0), "idle")
        self.assertEqual(calls, [])
        self.assertEqual(wake.gpu_tick({}, idle_runs, pending_fn=lambda: 1), "no-token")
        self.assertEqual(wake.gpu_tick(env, idle_runs, pending_fn=lambda: 1), "started")
        self.assertEqual(calls[-1][0], "POST")
        self.assertTrue(calls[-1][1].endswith("/actions/workflows/retail-dev-f5-gpu-reel.yml/dispatches"))
        calls.clear()

        def busy(req, timeout):
            calls.append((req.get_method(), req.full_url))
            return Resp(b'{"total_count": 1}')
        self.assertEqual(wake.gpu_tick(env, busy, pending_fn=lambda: 1), "busy")
        self.assertNotIn("POST", [c[0] for c in calls])
        b = job.tick_body(CAE, IMAGE, "123", "b" * 40, {**SECRETS, **env})
        self.assertIn("actions-dispatch", {s["name"] for s in b["properties"]["configuration"]["secrets"]})
        self.assertNotIn("github_pat_", json.dumps(b["properties"]["template"]))

    def test_long_reel_storage_sas_is_an_optional_secret_and_the_hard_stop_is_four_hours(self):
        self.assertEqual(job.REPLICA_TIMEOUT, 4 * 3600)
        plain = job.body(CAE, IMAGE, "123", "b" * 40, SECRETS)
        self.assertNotIn("reels-sas-url", {s["name"] for s in plain["properties"]["configuration"]["secrets"]})
        url = "https://rgaireelsabc.blob.core.windows.net/ad-reels?sv=2022-11-02&sp=cw&sig=" + "x" * 20
        b = job.body(CAE, IMAGE, "123", "b" * 40, {**SECRETS, "RGAI_REELS_SAS_URL": url})
        self.assertIn("reels-sas-url", {s["name"] for s in b["properties"]["configuration"]["secrets"]})
        self.assertNotIn("sig=", json.dumps(b["properties"]["template"]))
        with self.assertRaises(ValueError):
            job.body(CAE, IMAGE, "123", "b" * 40, {**SECRETS, "RGAI_REELS_SAS_URL": "https://evil.example/x?y=1"})

    def test_app_insights_connection_is_an_optional_secret(self):
        plain = job.body(CAE, IMAGE, "123", "b" * 40, SECRETS)
        self.assertNotIn("appinsights", {s["name"] for s in plain["properties"]["configuration"]["secrets"]})
        conn = ("InstrumentationKey=00000000-0000-4000-8000-000000000001;"
                "IngestionEndpoint=https://centralindia-0.in.applicationinsights.azure.com/;LiveEndpoint=https://x")
        b = job.body(CAE, IMAGE, "123", "b" * 40, {**SECRETS, "APPLICATIONINSIGHTS_CONNECTION_STRING": conn})
        self.assertIn("appinsights", {s["name"] for s in b["properties"]["configuration"]["secrets"]})
        self.assertNotIn("InstrumentationKey", json.dumps(b["properties"]["template"]))
        with self.assertRaises(ValueError):
            job.body(CAE, IMAGE, "123", "b" * 40, {**SECRETS, "APPLICATIONINSIGHTS_CONNECTION_STRING": "InstrumentationKey=x;IngestionEndpoint=https://evil.example/"})
        problems = []
        job._secrets_by_reference({"env": [{"name": "APPLICATIONINSIGHTS_CONNECTION_STRING", "value": conn}]}, problems)
        self.assertTrue(problems)

    def test_reel_director_model_is_an_optional_plain_setting(self):
        env = {e["name"]: e.get("value") for e in self.make()["properties"]["template"]["containers"][0]["env"]}
        self.assertNotIn("RGAI_DIRECTOR_DEPLOYMENT", env)
        b = self.make(RGAI_DIRECTOR_DEPLOYMENT="rgai-cd-gpt-5-4-mini", RGAI_LLM_INR_PER_CALL="0.7")
        env = {e["name"]: e.get("value") for e in b["properties"]["template"]["containers"][0]["env"]}
        self.assertEqual(env["RGAI_DIRECTOR_DEPLOYMENT"], "rgai-cd-gpt-5-4-mini")
        self.assertEqual(env["RGAI_FOUNDRY_DEPLOYMENT"], "rgai-gpt-41-mini")  # fallback stays
        self.assertEqual(env["RGAI_LLM_INR_PER_CALL"], "0.7")
        with self.assertRaises(Exception):
            self.make(RGAI_DIRECTOR_DEPLOYMENT="bad name;rm")

    def test_story_plan_model_is_an_optional_plain_setting(self):
        env = {e["name"]: e.get("value") for e in self.make()["properties"]["template"]["containers"][0]["env"]}
        self.assertNotIn("RGAI_STORY_PLAN_DEPLOYMENT", env)
        b = self.make(RGAI_STORY_PLAN_DEPLOYMENT="rgai-cd-gpt-5-2")
        env = {e["name"]: e.get("value") for e in b["properties"]["template"]["containers"][0]["env"]}
        self.assertEqual(env["RGAI_STORY_PLAN_DEPLOYMENT"], "rgai-cd-gpt-5-2")
        with self.assertRaises(Exception):
            self.make(RGAI_STORY_PLAN_DEPLOYMENT="bad name;rm")

    def test_verify_flags_drift(self):
        b = self.make()
        b["name"] = job.JOB
        b["properties"]["provisioningState"] = "Succeeded"
        b["properties"]["configuration"]["replicaRetryLimit"] = 3
        b["properties"]["template"]["containers"][0]["env"].append({"name": "RGAI_FOUNDRY_API_KEY", "value": "x"})
        problems = job.verify(b, IMAGE)
        self.assertIn("limits", problems)
        self.assertTrue(problems)
        self.assertTrue(any(p.startswith("secret_not_by_reference") for p in problems))

    def test_cost_in_inr_uses_95_floor_and_compute_time(self):
        self.assertEqual(runner.cost_inr(0.001, 0, 84), 0.1)
        self.assertEqual(runner.cost_inr(0.0, 600, 100, per_second=0.00012), 7.2)

    def test_rate_falls_back_to_floor(self):
        def broken(*a, **k):
            raise OSError("offline")
        self.assertEqual(runner.usd_inr(fetch=broken), 95.0)

    def test_dockerfile_bakes_weights_runs_offline_and_not_as_root(self):
        text = (ROOT / "infra/azure/ad-reel-worker/Dockerfile").read_text()
        self.assertIn("probe --real-voice", text)
        self.assertIn("HF_HUB_OFFLINE=1", text)
        self.assertIn("USER 10001", text)
        self.assertIn("ad_reel_job.py", text)
        self.assertIn("ad_reel_wake.py", text)


if __name__ == "__main__":
    unittest.main()
