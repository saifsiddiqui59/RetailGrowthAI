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

ENV_ID = ("/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-retailgrowth-dev"
          "/providers/Microsoft.App/managedEnvironments/rgai-dev-p0249-cpu-env")
CAE = {"id": ENV_ID, "name": "rgai-dev-p0249-cpu-env", "location": "Central India",
       "properties": {"workloadProfiles": [{"name": "Consumption"}]}}
IMAGE = "ghcr.io/saifsiddiqui59/retailgrowthai-ad-reel-worker@sha256:" + "a" * 64
SECRETS = {"RETAIL_SUPABASE_SERVICE_ROLE_KEY": "sb_secret_" + "x" * 30,
           "RETAIL_SUPABASE_DB_URL": "postgresql://postgres.ref:pw@aws-0-x.pooler.supabase.com:6543/postgres",
           "RGAI_GHCR_TOKEN": "ghp_" + "y" * 30, "RGAI_FOUNDRY_API_KEY": "k" * 32,
           "RGAI_FOUNDRY_ENDPOINT": "https://rgai-dev-openai-d4e5ddbd.openai.azure.com/",
           "RGAI_FOUNDRY_DEPLOYMENT": "rgai-gpt-41-mini"}


class AdReelAzureJobTests(unittest.TestCase):
    def make(self, **over):
        return job.body(CAE, IMAGE, "123", "b" * 40, {**SECRETS, **over})

    def test_event_driven_cpu_job_with_secrets_by_reference_only(self):
        b = self.make()
        text = json.dumps(b["properties"]["template"])
        for secret in ("sb_secret_", "ghp_", "k" * 32, "pooler.supabase.com"):
            self.assertNotIn(secret, text)
        cfg = b["properties"]["configuration"]
        self.assertEqual(cfg["triggerType"], "Event")
        self.assertEqual(cfg["replicaRetryLimit"], 0)
        rule = cfg["eventTriggerConfig"]["scale"]["rules"][0]
        self.assertEqual(rule["type"], "postgresql")
        self.assertIn("status = 'QUEUED'", rule["metadata"]["query"])
        self.assertEqual(rule["auth"][0]["secretRef"], "reel-queue-db")
        self.assertEqual(b["properties"]["workloadProfileName"], "Consumption")
        self.assertNotIn("ingress", cfg)
        self.assertNotIn("gpu", json.dumps(b).lower())
        b["name"] = job.JOB
        b["properties"]["provisioningState"] = "Succeeded"
        self.assertEqual(job.verify(b, IMAGE), [])

    def test_refuses_unpinned_image_foreign_env_and_missing_secret(self):
        with self.assertRaises(ValueError):
            job.body(CAE, "ghcr.io/saifsiddiqui59/retailgrowthai-ad-reel-worker:latest", "1", "b" * 40, SECRETS)
        with self.assertRaises(ValueError):
            job.body({**CAE, "name": "other"}, IMAGE, "1", "b" * 40, SECRETS)
        with self.assertRaises(ValueError):
            self.make(RGAI_FOUNDRY_API_KEY="")
        with self.assertRaises(ValueError):
            self.make(RGAI_FOUNDRY_ENDPOINT="https://evil.example.com")

    def test_keda_connection_survives_unescaped_password(self):
        conn = job.keda_connection("postgresql://postgres.ref:pa:s@w'd@aws-0-x.pooler.supabase.com:6543/postgres")
        self.assertIn("host='aws-0-x.pooler.supabase.com'", conn)
        self.assertIn("password='pa:s@w\\'d'", conn)
        self.assertIn("sslmode=require", conn)
        with self.assertRaises(ValueError):
            job.keda_connection("postgresql://u:p@evil.example.com:5432/postgres")
        secret = next(s for s in self.make()["properties"]["configuration"]["secrets"] if s["name"] == "reel-queue-db")
        self.assertTrue(secret["value"].startswith("host="))

    def test_verify_flags_drift(self):
        b = self.make()
        b["name"] = job.JOB
        b["properties"]["provisioningState"] = "Succeeded"
        b["properties"]["configuration"]["replicaRetryLimit"] = 3
        b["properties"]["template"]["containers"][0]["env"].append({"name": "RGAI_FOUNDRY_API_KEY", "value": "x"})
        problems = job.verify(b, IMAGE)
        self.assertIn("limits", problems)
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


if __name__ == "__main__":
    unittest.main()
