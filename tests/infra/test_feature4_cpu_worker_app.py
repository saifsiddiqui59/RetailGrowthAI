"""Offline guards for the F4 CPU worker DEV release (scale-to-zero Container App)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
import feature4_cpu_worker_app as m  # noqa: E402

WORKFLOW = (ROOT / ".github/workflows/retail-dev-f4-cpu-worker-release.yml").read_text()
SUB = "00000000-0000-0000-0000-000000000000"
CAE = {"name": m.ENV_NAME, "location": "Central India",
       "id": f"/subscriptions/{SUB}/resourceGroups/{m.RG}/providers/Microsoft.App/managedEnvironments/{m.ENV_NAME}",
       "properties": {"workloadProfiles": [{"name": "Consumption", "workloadProfileType": "Consumption"}]}}
IMAGE = "ghcr.io/saifsiddiqui59/retailgrowthai-f4-cpu-worker@sha256:" + "a" * 64
SECRETS = {"RETAIL_STORAGE": "DefaultEndpointsProtocol=https;AccountName=x;AccountKey=synthetic",
           "RETAIL_SUPABASE_SERVICE_ROLE_KEY": "sb_secret_synthetic_value",
           "RGAI_GHCR_TOKEN": "ghp_" + "b" * 36}


def live(min_replicas=0):
    app = m.body(CAE, IMAGE, "4680000001", "c" * 40, SECRETS, min_replicas=min_replicas)
    app["name"] = m.APP
    app["properties"]["provisioningState"] = "Succeeded"
    return app


class BodyTests(unittest.TestCase):
    def test_scale_to_zero_single_replica_cpu_only_no_ingress(self):
        app = m.body(CAE, IMAGE, "4680000001", "c" * 40, SECRETS)
        props = app["properties"]
        scale = props["template"]["scale"]
        self.assertEqual((scale["minReplicas"], scale["maxReplicas"]), (0, 1))
        self.assertGreater(scale["cooldownPeriod"], 20 * 60)  # > Functions timeout
        self.assertEqual(props["workloadProfileName"], "Consumption")
        self.assertNotIn("ingress", props["configuration"])
        self.assertEqual(sorted(r["azureQueue"]["queueName"] for r in scale["rules"]), sorted(m.QUEUES))
        self.assertEqual(m.verify(live(), IMAGE), [])
        self.assertNotIn("gpu", str(app).lower())

    def test_secrets_only_by_reference(self):
        env = {e["name"]: e for e in m.body(CAE, IMAGE, "4680000001", "c" * 40, SECRETS)
               ["properties"]["template"]["containers"][0]["env"]}
        for name in ("RETAIL_STORAGE", "RETAIL_SUPABASE_SERVICE_ROLE_KEY", "AzureWebJobsStorage"):
            self.assertIn("secretRef", env[name])
            self.assertNotIn("value", env[name])
        self.assertEqual(env["RETAIL_FEATURE4_CPU_WORKER_DISPATCH_TIMER"]["value"], "false")
        self.assertEqual(env["AzureFunctionsJobHost__Logging__Console__IsEnabled"]["value"], "true")

    def test_rejects_unpinned_image_wrong_env_and_missing_secret(self):
        with self.assertRaises(ValueError):
            m.body(CAE, "ghcr.io/saifsiddiqui59/retailgrowthai-f4-cpu-worker:latest", "1", "c" * 40, SECRETS)
        with self.assertRaises(ValueError):
            m.body({**CAE, "name": "other-env"}, IMAGE, "4680000001", "c" * 40, SECRETS)
        with self.assertRaises(ValueError):
            m.body(CAE, IMAGE, "4680000001", "c" * 40, {**SECRETS, "RGAI_GHCR_TOKEN": ""})

    def test_verify_flags_drift(self):
        app = live()
        app["properties"]["template"]["scale"]["maxReplicas"] = 3
        app["properties"]["configuration"]["ingress"] = {"external": True}
        self.assertIn("replicas", m.verify(app, IMAGE))
        self.assertIn("ingress_must_be_absent", m.verify(app, IMAGE))
        self.assertIn("image", m.verify(live(), IMAGE.replace("a", "d")))


class SwitchTests(unittest.TestCase):
    def test_y1_switches(self):
        self.assertTrue(all(v == "true" for v in m.Y1_ON.values()))
        self.assertIn("RETAIL_FEATURE4_CPU_DISPATCH_ENABLED", m.Y1_ON)
        self.assertIn("RETAIL_FEATURE7_EDIT_DISPATCH_ENABLED", m.Y1_ON)
        self.assertTrue(all(v == "false" for v in m.Y1_OFF.values()))
        self.assertEqual(set(m.Y1_OFF), set(m.Y1_ON) - {"RETAIL_FEATURE3_V2_ENABLED"})


class WorkflowTests(unittest.TestCase):
    def test_protected_manual_main_only(self):
        self.assertIn("environment: dev", WORKFLOW)
        self.assertIn("YES-F4-CPU-WORKER-DEV-ENABLE", WORKFLOW)
        self.assertIn("github.ref == 'refs/heads/main'", WORKFLOW)
        self.assertIn("group: ${{ github.event_name == 'pull_request'", WORKFLOW)
        self.assertNotIn("push:", WORKFLOW)

    def test_switches_on_only_after_scale_to_zero_verified(self):
        self.assertLess(WORKFLOW.index("THREE_TRIGGERS_INDEXED"), WORKFLOW.index("--min 0"))
        self.assertLess(WORKFLOW.index("--image \"$IMAGE\" --min 0"), WORKFLOW.index("m.Y1_ON.items()"))
        self.assertIn("Y1_SWITCHES_OFF", WORKFLOW)

    def test_queues_created_match_scale_rules(self):
        for q in m.QUEUES:
            self.assertIn(q, WORKFLOW)


    def test_legacy_native_worker_stops_taking_render_jobs_before_switches(self):
        # A second consumer of the render queue (old native ZIP app) failed
        # DEV reels as INVALID_RENDER_INPUT; only this container may render.
        self.assertIn("RETAIL_FEATURE4_CPU_WORKER_ENABLED=false", WORKFLOW)
        self.assertIn("rgai-dev-f4cpu-d4e5ddbd", WORKFLOW)
        self.assertLess(WORKFLOW.index("F4_LEGACY_NATIVE_WORKER=RENDER_TRIGGER_OFF"),
                        WORKFLOW.index("m.Y1_ON.items()"))

if __name__ == "__main__":
    unittest.main()
