"""Synthetic negative checks: no real Azure/DB access."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops" / "p0249-y1-cutover"))
import handoff_retained_planner as m


def baseline():
    old = {}
    new = {"AzureWebJobs." + n + ".Disabled": "true" for n in m.ALL}
    evidence = {"y1_exact_short_worker_index": True, "y1_long_render_indexed": False,
                "unknown_y1_index": False, "shared_exact_planning_storage": True,
                "duplicate_potential_consumers": [], "planning_queues_zero_snapshot": True,
                "flex_worker_flags": dict.fromkeys(m.PAIR, "INDEXED_POTENTIAL_CONSUMER"),
                "y1_worker_flags": dict.fromkeys(m.PAIR, "INDEXED_DISABLED_SETTING")}
    return old, new, evidence


class PlannerHandoff(unittest.TestCase):
    def test_inert_and_idle_required(self):
        old, new, evidence = baseline()
        m.baseline(old, new, evidence)
        for bad in ({**evidence, "planning_queues_zero_snapshot": False},
                    {**evidence, "duplicate_potential_consumers": ["plan_campaign"]},
                    {**evidence, "y1_exact_short_worker_index": False}):
            with self.assertRaises(RuntimeError):
                m.baseline(old, new, bad)
        for bad in ({**new, m.FOUNDRY[0]: "configured"},
                    {**new, m.DISABLE[0]: "false"}, {**new, m.OWNER: "1"}):
            with self.assertRaises(RuntimeError):
                m.baseline(old, bad, evidence)

    def test_timeout_override_bounds(self):
        m.timeout_override({}, 1800)
        m.timeout_override({"AzureFunctionsJobHost__functionTimeout": "00:30:00"}, 1800)
        for value in ("-1", "00:31:00", "garbage"):
            with self.assertRaises(RuntimeError):
                m.timeout_override({"AzureFunctionsJobHost__functionTimeout": value}, 1800)

    def test_no_unapproved_write(self):
        cli = Mock()
        for app, values in ((m.FLEX, {m.MODE[0]: "true"}),
                            (m.Y1, {"RETAIL_FEATURE3_GPU_ENABLED": "true"}),
                            ("foreign", {m.DISABLE[0]: "true"})):
            with self.assertRaises(RuntimeError):
                m.change(app, values, runner=cli)
        cli.assert_not_called()

    def test_stage_must_be_real_main_success(self):
        sha = "a" * 40
        good = {"id": 123, "path": m.STAGE_PATH, "event": "workflow_dispatch",
                "head_branch": "main", "status": "completed", "conclusion": "success",
                "run_attempt": 1, "head_repository": {"full_name": "saifsiddiqui59/RetailGrowthAI"},
                "head_sha": sha}
        m.verify_stage_meta(good, "123", sha)
        for key, value in (("conclusion", "failure"), ("head_branch", "test"),
                           ("event", "push"), ("run_attempt", 2), ("path", "other.yml")):
            with self.assertRaises(RuntimeError):
                m.verify_stage_meta({**good, key: value}, "123", sha)

    def test_blob_endpoint_cannot_override_exact_storage(self):
        prefix = ("DefaultEndpointsProtocol=https;AccountName=" + m.guard.STORAGE
                  + ";AccountKey=synthetic-test-key;EndpointSuffix=core.windows.net")
        self.assertTrue(m.verified_blob_connection(prefix))
        self.assertFalse(m.verified_blob_connection(prefix + ";BlobEndpoint=https://foreign.example"))
        self.assertFalse(m.verified_blob_connection(prefix + ";BlobEndpoint=http://"
                                                      + m.guard.STORAGE + ".blob.core.windows.net"))

    def test_global_mock_or_paid_fallback_never_allowed_on_either_host(self):
        old, new, evidence = baseline()
        for host in (0, 1):
            for name, value in ((m.MODE[0], "true"), (m.MODE[1], "true"),
                                (m.FOUNDRY[0], "configured"),
                                ("RETAIL_FEATURE2_REAL_AI_ENABLED", "true")):
                pair = [dict(old), dict(new)]
                pair[host][name] = value
                with self.assertRaises(RuntimeError):
                    m.baseline(*pair, evidence)

    def test_provider_profile_never_discloses_setting_values(self):
        old = {m.FOUNDRY[0]: "secret-endpoint", m.FOUNDRY[1]: "secret-model",
               m.FOUNDRY[2]: "secret-key", m.MODE[0]: "false",
               "RETAIL_FEATURE2_REAL_AI_ENABLED": "unexpected-secret"}
        new = {m.FOUNDRY[0]: "another-secret"}
        result = m.planner_configuration_summary(old, new)
        self.assertEqual(result["flex"]["foundry"], "COMPLETE")
        self.assertEqual(result["y1"]["foundry"], "PARTIAL")
        self.assertEqual(result["flex"]["global_mock"], "OFF")
        self.assertEqual(result["flex"]["feature2_real_ai"], "INVALID")
        self.assertFalse(result["existing_foundry_values_match"])
        self.assertNotIn("secret", repr(result))


    def test_profile_mode_never_mutates_or_reads_credentials_into_logs(self):
        from unittest.mock import patch
        old, new, _ = baseline()
        old[m.FOUNDRY[2]] = "secret-never-log"
        proof = dict.fromkeys(("flex_running", "y1_running", "y1_same_core_connection_values",
                               "y1_exact_full_short_worker_index", "y1_frontend_cors_allowed"), True)
        env = {"RGAI_P0249_HANDOFF_CONFIRM": m.PROFILE_CONFIRM}
        with patch.object(m, "trusted", return_value=("123", "456")), \
             patch.object(m.guard, "verify"), patch.object(m, "inspect", return_value=proof), \
             patch.object(m, "settings", side_effect=[old, new]), \
             patch.object(m, "baseline") as guard_baseline, \
             patch.object(m, "verify_stage_receipt") as stage, \
             patch.object(m, "idle_database") as database, \
             patch.object(m, "change") as write, patch("builtins.print") as output:
            m.run(env)
            for unused in (guard_baseline, stage, database, write):
                unused.assert_not_called()
            self.assertNotIn("secret-never-log", repr(output.call_args_list))
            self.assertIn("READ_ONLY_NO_HANDOFF", repr(output.call_args_list))


    def test_active_source_receipt_binds_metered_provider_and_budget(self):
        import tempfile
        from zipfile import ZipFile
        expected = {m.MEMBER: m.strip_only_long_render_trigger(m.ORIGINAL.read_bytes()),
                    "host.json": m.SHORT_HOST.read_bytes()}
        for filename in ("planning_worker.py", "admin_store.py", "http_api.py",
                         "security.py", "tenant_store.py", "queue_adapter.py",
                         "feature2_ai_budget_store.py"):
            key = "azure-functions/campaign-api/" + filename
            expected[key] = (ROOT / key).read_bytes()
        for filename in ("providers.py", "feature2_llm.py"):
            expected["ai_agents/" + filename] = (
                ROOT / "ai-agents" / "src" / "ai_agents" / filename).read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "stage.zip"
            def build(entries):
                with ZipFile(package, "w") as archive:
                    for name, data in entries.items():
                        archive.writestr(name, data)
            build(expected)
            m.verify_active_sources(package)
            for key in ("ai_agents/providers.py", "ai_agents/feature2_llm.py",
                        "azure-functions/campaign-api/feature2_ai_budget_store.py"):
                build({**expected, key: expected[key] + b"\n# drift"})
                with self.assertRaisesRegex(RuntimeError, "ACTIVE_PLANNER_SOURCE_DRIFT"):
                    m.verify_active_sources(package)
