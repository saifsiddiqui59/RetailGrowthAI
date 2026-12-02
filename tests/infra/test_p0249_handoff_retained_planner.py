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
                         "feature2_ai_budget_store.py", "feature2_ai_activation.py"):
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


    def test_provider_stage_missing_only_preserves_existing_values(self):
        old, new, evidence = baseline()
        old.update(dict(zip(m.FOUNDRY, (m.PROVIDER_ORIGIN, m.PROVIDER_DEPLOYMENT, "test-secret-only"))))
        new[m.FOUNDRY[0]] = old[m.FOUNDRY[0]]
        m.inert_baseline(old, new, evidence)
        plan = m.provider_stage_plan(old, new, "123")
        self.assertEqual(set(plan), {m.FOUNDRY[1], m.FOUNDRY[2], m.PROVIDER_STAGE_OWNER})
        self.assertEqual(m.provider_stage_plan(old, {**new, **plan}, "124"), {})
        for bad in ({**new, m.FOUNDRY[2]: "different"}, {**new, m.PROVIDER_STAGE_OWNER: "42"}):
            with self.assertRaises(RuntimeError):
                m.provider_stage_plan(old, bad, "123")
        for bad in ({**old, m.FOUNDRY[0]: "https://foreign.openai.azure.com"},
                    {**old, m.FOUNDRY[1]: "other-model"}, {**old, m.FOUNDRY[2]: ""}):
            with self.assertRaises(RuntimeError):
                m.provider_stage_plan(bad, new, "123")
        for flag in (*m.MODE, m.REAL_AI_FLAG, m.METERED_FLAG):
            with self.assertRaises(RuntimeError):
                m.inert_baseline(old, {**new, flag: "true"}, evidence)
        # The exact existing Flex configuration stays untouched in the
        # fixture-only lane. Any credential on Y1 still blocks activation.
        m.baseline(old, {k:v for k,v in new.items() if k not in m.FOUNDRY}, evidence)
        with self.assertRaises(RuntimeError):
            m.baseline(old, new, evidence)

    def test_provider_stage_write_never_exposes_value_on_argv_or_enables_worker(self):
        import json
        from types import SimpleNamespace
        secret = "fixture-secret-no-egress"
        captured = []
        def runner(args, **kw):
            captured.append(args)
            self.assertNotIn(secret, repr(args))
            self.assertIn(m.Y1, args)
            self.assertNotIn(m.FLEX, args)
            p = Path(args[args.index("--settings") + 1][1:])
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(p.read_text())[0]["value"], secret)
            return SimpleNamespace(returncode=0)
        m.provider_stage_change({m.FOUNDRY[2]: secret, m.PROVIDER_STAGE_OWNER: "123"}, runner=runner)
        self.assertEqual(len(captured), 1)
        for key in (m.METERED_FLAG, m.REAL_AI_FLAG, m.DISABLE[0], "RETAIL_STORAGE"):
            with self.assertRaises(RuntimeError):
                m.provider_stage_change({key: "true", m.PROVIDER_STAGE_OWNER: "123"}, runner=runner)
        self.assertEqual(len(captured), 1)

    def test_provider_arm_exact_identity_and_model_drift(self):
        import json
        from types import SimpleNamespace
        sub = "12345678-1234-1234-1234-123456789abc"
        prefix = "/subscriptions/" + sub + "/resourceGroups/" + m.RG + "/providers/Microsoft.CognitiveServices/accounts/" + m.PROVIDER_ACCOUNT
        account = {"id": prefix, "name": m.PROVIDER_ACCOUNT, "location": "southindia",
                   "kind": "OpenAI", "sku": {"name": "S0"},
                   "properties": {"provisioningState": "Succeeded", "endpoint": m.PROVIDER_ORIGIN + "/"}}
        dep = {"id": prefix + "/deployments/" + m.PROVIDER_DEPLOYMENT, "name": m.PROVIDER_DEPLOYMENT,
               "sku": {"name": "Standard", "capacity": 1},
               "properties": {"provisioningState": "Succeeded", "model": {"name": "gpt-4.1-mini", "version": "2025-04-14"}}}
        old = {m.FOUNDRY[0]: m.PROVIDER_ORIGIN}
        def runner_for(rows):
            remaining = iter(rows)
            def runner(args, **kw):
                self.assertIn("show", args)
                self.assertNotIn("keys", args)
                self.assertIn(m.PROVIDER_ACCOUNT, args)
                return SimpleNamespace(returncode=0, stdout=json.dumps(next(remaining)))
            return runner
        m.verify_provider_resource({"AZURE_SUBSCRIPTION_ID": sub}, old, runner_for([account, dep]))
        for a, d in (({**account, "location": "eastus"}, dep),
                     (account, {**dep, "sku": {"name": "GlobalStandard", "capacity": 1}}),
                     (account, {**dep, "sku": {"name": "Standard", "capacity": 2}})):
            with self.assertRaises(RuntimeError):
                m.verify_provider_resource({"AZURE_SUBSCRIPTION_ID": sub}, old, runner_for([a, d]))

    def test_provider_stage_preserves_ownership_and_rolls_back_only_exact_owned_settings(self):
        from unittest.mock import patch
        old, new, evidence = baseline()
        old.update(dict(zip(m.FOUNDRY, (m.PROVIDER_ORIGIN, m.PROVIDER_DEPLOYMENT, "test-secret-only"))))
        plan = m.provider_stage_plan(old, new, "123")
        state = {m.FLEX: dict(old), m.Y1: dict(new)}
        def mutate(values, remove=()):
            self.assertTrue(set(values) | set(remove) <= set(plan))
            state[m.Y1].update(values)
            for key in remove:
                state[m.Y1].pop(key)
        with patch.object(m, "inventory", return_value=evidence), patch.object(m, "verify_stage_receipt"), \
             patch.object(m, "idle_database"), patch.object(m, "verify_provider_resource"), \
             patch.object(m, "verify_public_prices"), patch.object(m, "settings", side_effect=lambda app: dict(state[app])), \
             patch.object(m, "provider_stage_change", side_effect=mutate) as write, \
             patch.object(m.guard, "probe", side_effect=RuntimeError("synthetic health failure")):
            with self.assertRaisesRegex(RuntimeError, "synthetic health failure"):
                m.stage_provider({}, "123", "456", old, new)
            self.assertEqual(state, {m.FLEX: old, m.Y1: new})
            self.assertEqual(write.call_count, 2)


    def test_current_subscription_scope_rejects_any_ordinary_or_unverified_row(self):
        from datetime import datetime, timezone
        fixture_ids = {"fixture-a", "fixture-b"}
        now = datetime(2026, 11, 29, tzinfo=timezone.utc)
        good = [{"shop_id": "fixture-a"}, {"shop_id": "fixture-b"}]
        get = Mock(return_value=good)
        m.assert_fixture_subscription_scope(get, fixture_ids, now)
        table, query = get.call_args.args
        self.assertEqual(table, "shop_subscriptions")
        self.assertEqual(query["limit"], 3)
        self.assertEqual(query["status"], "in.(TRIAL,ACTIVE)")
        for field in ("valid_from", "period_start"):
            self.assertEqual(query[field], "lte." + now.isoformat())
        for field in ("valid_until", "period_end"):
            self.assertEqual(query[field], "gt." + now.isoformat())
        for rows in (None, [], good[:1], good + [{"shop_id": "ordinary"}],
                     [good[0], {"shop_id": "ordinary"}], [good[0], good[0]],
                     [{"shop_id": "fixture-a", "extra": 1}, good[1]]):
            with self.assertRaisesRegex(RuntimeError, "NONFIXTURE_OR_UNVERIFIED_CURRENT_SUBSCRIPTION"):
                m.assert_fixture_subscription_scope(Mock(return_value=rows), fixture_ids, now)

    def test_drain_rechecks_scope_and_stops_before_activation(self):
        from unittest.mock import patch
        old, new, _ = baseline()
        with patch.object(m, "prove_exact"), \
             patch.object(m, "idle_database", side_effect=RuntimeError("scope drift")) as read, \
             patch.object(m.time, "monotonic", side_effect=[0, 0]):
            with self.assertRaisesRegex(RuntimeError, "scope drift"):
                m.drain({}, 10, old, new, sleep=Mock(), fixture_scope=True)
        read.assert_called_once_with({}, fixture_scope=True)

    def test_flex_existing_provider_preserved_target_never_has_credentials(self):
        old, new, evidence = baseline()
        old.update(dict(zip(m.FOUNDRY, (m.PROVIDER_ORIGIN, m.PROVIDER_DEPLOYMENT, "test-secret-only"))))
        m.baseline(old, new, evidence)
        for key in (*m.FOUNDRY, m.PROVIDER_STAGE_OWNER):
            with self.assertRaises(RuntimeError):
                m.baseline(old, {**new, key: ""}, evidence)
        for missing in m.FOUNDRY:
            with self.assertRaises(RuntimeError):
                m.baseline({k:v for k,v in old.items() if k != missing}, new, evidence)

    def test_read_retry_only_transient_and_never_drift(self):
        from unittest.mock import Mock
        sleep = Mock()
        reader = Mock(side_effect=[RuntimeError("AZURE_READ_ONLY_INVENTORY_FAILED"),
                                   RuntimeError("PLANNING_QUEUE_METADATA_UNAVAILABLE"), "ok"])
        self.assertEqual(m.read_checkpoint(reader, sleep), "ok")
        self.assertEqual(reader.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        for reason in ("HANDOFF_SETTING_DRIFT", "PLANNING_QUEUE_NOT_IDLE",
                       "NONFIXTURE_OR_UNVERIFIED_CURRENT_SUBSCRIPTION", "HANDOFF_SETTING_WRITE_FAILED"):
            reader = Mock(side_effect=RuntimeError(reason))
            with self.assertRaisesRegex(RuntimeError, reason):
                m.read_checkpoint(reader, sleep)
            reader.assert_called_once()

    def test_failed_owner_recovery_refuses_foreign_or_active_target(self):
        from unittest.mock import patch
        old, new, _ = baseline()
        paused = {**old, **dict.fromkeys(m.DISABLE, "true"), m.OWNER: m.FAILED_HANDOFF,
                  m.BACKUP: m.save_baseline(old, m.DISABLE)}
        for a, b in (({**paused, m.OWNER: "123"}, new),
                     (paused, {**new, m.OWNER: m.FAILED_HANDOFF}),
                     (paused, {**new, m.DISABLE[0]: "false"}),
                     ({**paused, m.BACKUP: "{}"}, new)):
            with patch.object(m, "change") as write:
                with self.assertRaises(RuntimeError):
                    m.recover_failed_flex_pause({}, "456", a, b)
                write.assert_not_called()

    def test_failure_log_does_not_leak_external_payload(self):
        from unittest.mock import patch
        with patch("builtins.print") as out:
            m.log_failure(RuntimeError("secret raw response"))
            m.log_failure(RuntimeError("HANDOFF_SETTING_DRIFT"))
        self.assertNotIn("secret raw response", repr(out.call_args_list))
        self.assertIn("HANDOFF_SETTING_DRIFT", repr(out.call_args_list))

    def test_historical_fixture_stage_only_accepts_exact_reviewed_blob(self):
        import hashlib
        import tempfile
        from zipfile import ZipFile
        from unittest.mock import patch
        files = {m.MEMBER: m.strip_only_long_render_trigger(m.ORIGINAL.read_bytes()),
                 "host.json": m.SHORT_HOST.read_bytes()}
        for name in ("planning_worker.py", "admin_store.py", "http_api.py", "security.py",
                     "tenant_store.py", "queue_adapter.py", "feature2_ai_budget_store.py",
                     "feature2_ai_activation.py"):
            key = "azure-functions/campaign-api/" + name
            files[key] = (ROOT / key).read_bytes()
        for name in ("providers.py", "feature2_llm.py"):
            files["ai_agents/" + name] = (ROOT / "ai-agents/src/ai_agents" / name).read_bytes()
        key = "azure-functions/campaign-api/feature2_ai_budget_store.py"
        historical = b"old reviewed paid-disabled source"
        blob = hashlib.sha1(b"blob " + str(len(historical)).encode("ascii") + bytes([0]) + historical).hexdigest()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "active.zip"
            def write(content):
                with ZipFile(path, "w") as z:
                    for member, value in {**files, key: content}.items():
                        z.writestr(member, value)
            write(historical)
            with self.assertRaisesRegex(RuntimeError, "ACTIVE_PLANNER_SOURCE_DRIFT"):
                m.verify_active_sources(path)
            with patch.object(m, "FIXTURE_STAGE_BLOBS", {key: blob}):
                m.verify_fixture_stage_sources(path)
                write(historical + b"tampered")
                with self.assertRaisesRegex(RuntimeError, "ACTIVE_PLANNER_SOURCE_DRIFT"):
                    m.verify_fixture_stage_sources(path)

    def test_historical_stage_rejects_paid_or_foreign_scope_before_download(self):
        from unittest.mock import patch
        with patch.object(m, "verify_stage_receipt") as receipt:
            for stage, target in (("999", {}), (m.FIXTURE_STAGE_RUN, {}),
                (m.FIXTURE_STAGE_RUN, {m.STAGE_OWNER:m.FIXTURE_STAGE_RUN,
                    m.OWNER:m.FIXTURE_HANDOFF_RUN, m.BACKUP:"saved",
                    m.MODE[0]:"false", m.MODE[1]:"true", m.METERED_FLAG:"true"})):
                with self.assertRaises(RuntimeError):
                    m.verify_retained_fixture_stage_receipt({}, stage, target)
            receipt.assert_not_called()

    def test_only_the_exact_approved_real_ai_profile_passes_the_stage_scope(self):
        base = {m.STAGE_OWNER: m.FIXTURE_STAGE_RUN, m.OWNER: m.FIXTURE_HANDOFF_RUN,
                m.BACKUP: "saved", m.MODE[0]: "false", m.MODE[1]: "true"}
        approved = {**base, m.REAL_AI_FLAG: "true", m.METERED_FLAG: "true",
                    m.FOUNDRY[0]: m.PROVIDER_ORIGIN, m.FOUNDRY[1]: m.PROVIDER_DEPLOYMENT,
                    m.FOUNDRY[2]: "synthetic-key-value", m.REAL_AI_ENABLE_OWNER: "4677000000",
                    **m.APPROVED_REAL_AI_RATES}
        self.assertTrue(m.zero_paid_profile(base))
        self.assertTrue(m.approved_real_ai_profile(approved))
        for drift in ({m.FOUNDRY[0]: "https://foreign.openai.azure.com"},
                      {m.FOUNDRY[1]: "gpt-4o"},
                      {"RETAIL_FEATURE2_MAX_CALL_USD": "0.50"},
                      {m.METERED_FLAG: "false"},
                      {m.REAL_AI_ENABLE_OWNER: ""},
                      {m.PROVIDER_STAGE_OWNER: "123"}):
            with self.subTest(drift=drift):
                self.assertFalse(m.approved_real_ai_profile({**approved, **drift}))
                self.assertFalse(m.zero_paid_profile({**approved, **drift}))
