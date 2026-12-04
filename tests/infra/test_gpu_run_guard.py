"""GPU is always released: teardown, watchdog and run wrapper (offline fakes only)."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
import gpu_run_guard as g  # noqa: E402

SUB = "00000000-0000-4000-8000-000000000001"
NOW = datetime(2026, 12, 2, 21, 0, tzinfo=timezone.utc)
RG = "rg-retailgrowth-dev"
ENV_ID = f"/subscriptions/{SUB}/resourceGroups/{RG}/providers/Microsoft.App/managedEnvironments/gpu-env"


SAFE_JOB_CONFIG = {"triggerType": "Manual", "replicaTimeout": 900, "replicaRetryLimit": 0,
                   "manualTriggerConfig": {"parallelism": 1, "replicaCompletionCount": 1}}


def ago(minutes):
    return (NOW - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


class FakeAzure:
    def __init__(self):
        self.envs = [{"id": ENV_ID, "name": "gpu-env", "properties": {"workloadProfiles": [
            {"name": "Consumption", "workloadProfileType": "Consumption"},
            {"name": "t4", "workloadProfileType": "Consumption-GPU-NC8as-T4"},
            {"name": "a100", "workloadProfileType": "NC24-A100", "minimumCount": 1, "maximumCount": 1},
        ]}}]
        self.jobs = [
            {"name": "f3-flux", "id": f"/subscriptions/{SUB}/resourceGroups/{RG}/x",
             "properties": {"environmentId": ENV_ID, "workloadProfileName": "t4",
                            "configuration": dict(SAFE_JOB_CONFIG)}},
            {"name": "f4-cpu", "id": f"/subscriptions/{SUB}/resourceGroups/{RG}/x",
             "properties": {"environmentId": ENV_ID, "workloadProfileName": "Consumption"}},
        ]
        self.execs = {
            "f3-flux": [{"name": "f3-old", "properties": {"status": "Running", "startTime": ago(20)}},
                        {"name": "f3-new", "properties": {"status": "Running", "startTime": ago(3)}},
                        {"name": "f3-done", "properties": {"status": "Succeeded", "startTime": ago(90)}}],
            "f4-cpu": [{"name": "cpu-run", "properties": {"status": "Running", "startTime": ago(99)}}],
        }
        self.apps = [{"name": "f5-app", "id": f"/subscriptions/{SUB}/resourceGroups/{RG}/x",
                      "properties": {"environmentId": ENV_ID, "workloadProfileName": "a100",
                                     "template": {"scale": {"minReplicas": 1}}}}]
        self.revs = [{"name": "f5-app--r1", "properties": {"active": True, "createdTime": ago(40)}}]
        self.vms = [
            {"name": "gpu-vm", "resourceGroup": RG, "powerState": "VM running",
             "hardwareProfile": {"vmSize": "Standard_NC4as_T4_v3"}},
            {"name": "gpu-stopped", "resourceGroup": RG, "powerState": "VM stopped",
             "hardwareProfile": {"vmSize": "Standard_NC24ads_A100_v4"}},
            {"name": "gpu-off", "resourceGroup": RG, "powerState": "VM deallocated",
             "hardwareProfile": {"vmSize": "Standard_NC4as_T4_v3"}},
            {"name": "cpu-vm", "resourceGroup": RG, "powerState": "VM running",
             "hardwareProfile": {"vmSize": "Standard_B2s"}},
        ]
        self.vm_started = ago(30)
        self.calls = []
        self.writes = []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        a = argv[1:argv.index("--only-show-errors")]
        out = None
        if a[:3] == ["containerapp", "env", "list"]:
            out = self.envs
        elif a[:3] == ["containerapp", "job", "list"]:
            out = self.jobs
        elif a[:4] == ["containerapp", "job", "execution", "list"]:
            out = self.execs[a[a.index("--name") + 1]]
        elif a[:2] == ["containerapp", "list"]:
            out = self.apps
        elif a[:3] == ["containerapp", "revision", "list"]:
            out = self.revs
        elif a[:2] == ["vm", "list"]:
            out = self.vms
        elif a[:2] == ["vm", "get-instance-view"]:
            out = {"instanceView": {"statuses": [
                {"code": "ProvisioningState/succeeded", "time": self.vm_started},
                {"code": "PowerState/running"}]}}
        else:
            self.writes.append(a)
            self._apply(a)
        return SimpleNamespace(returncode=0, stdout=json.dumps(out), stderr="")

    def _apply(self, a):
        val = lambda flag: a[a.index(flag) + 1]
        if a[:3] == ["containerapp", "job", "stop"]:
            for e in self.execs[val("--name")]:
                if e["name"] == val("--job-execution-name"):
                    e["properties"]["status"] = "Stopped"
        elif a[:2] == ["containerapp", "update"]:
            self.apps[0]["properties"]["template"]["scale"]["minReplicas"] = 0
        elif a[:3] == ["containerapp", "revision", "deactivate"]:
            self.revs[0]["properties"]["active"] = False
        elif a[:4] == ["containerapp", "env", "workload-profile", "update"]:
            self.envs[0]["properties"]["workloadProfiles"][2]["minimumCount"] = 0
        elif a[:3] == ["containerapp", "job", "update"]:
            job = next(j for j in self.jobs if j["name"] == val("--name"))
            job["properties"]["configuration"] = dict(SAFE_JOB_CONFIG)
        elif a[:2] == ["vm", "deallocate"]:
            next(v for v in self.vms if v["name"] == val("--name"))["powerState"] = "VM deallocated"


class Sweep(unittest.TestCase):
    def test_watchdog_respects_grace_and_skips_cpu(self):
        az = FakeAzure()
        r = g.sweep(SUB, grace_s=900, execute=False, runner=az, now=NOW)
        kinds = sorted((a["kind"], a.get("execution") or a.get("vm") or a.get("revision")
                        or a.get("profile") or a.get("app")) for a in r["actions"])
        self.assertEqual(kinds, [("app_min_zero", "f5-app"),
                                 ("app_revision_deactivate", "f5-app--r1"),
                                 ("job_stop", "f3-old"),
                                 ("profile_min_zero", "a100"),
                                 ("vm_deallocate", "gpu-stopped"),
                                 ("vm_deallocate", "gpu-vm")])
        self.assertEqual(az.writes, [])  # dry run writes nothing

    def test_young_gpu_vm_left_alone_by_watchdog_but_stopped_vm_always_deallocated(self):
        az = FakeAzure()
        az.vm_started = ago(2)
        names = [a.get("vm") for a in g.plan(SUB, az, grace_s=900, now=NOW)]
        self.assertNotIn("gpu-vm", names)
        self.assertIn("gpu-stopped", names)

    def test_teardown_stops_everything_gpu_now_and_reads_back(self):
        az = FakeAzure()
        r = g.sweep(SUB, grace_s=0, execute=True, runner=az, now=NOW, sleep=lambda s: None)
        self.assertTrue(r["gpu_billing_stopped"], r)
        stopped = {a.get("execution") for a in r["actions"] if a["kind"] == "job_stop"}
        self.assertEqual(stopped, {"f3-old", "f3-new"})
        self.assertNotIn("cpu-run", json.dumps(az.writes))
        self.assertNotIn("cpu-vm", json.dumps(az.writes))
        self.assertEqual(g.plan(SUB, az, grace_s=0, now=NOW), [])

    def test_vm_is_deallocated_not_just_stopped(self):
        az = FakeAzure()
        g.sweep(SUB, grace_s=0, execute=True, runner=az, now=NOW, sleep=lambda s: None)
        vm_writes = [w[:2] for w in az.writes if w[0] == "vm"]
        self.assertEqual(vm_writes, [["vm", "deallocate"], ["vm", "deallocate"]])

    def test_stop_that_does_not_take_effect_is_reported_failed(self):
        az = FakeAzure()
        az._apply = lambda a: None  # Azure accepts but nothing changes
        r = g.sweep(SUB, grace_s=0, execute=True, runner=az, now=NOW, sleep=lambda s: None)
        self.assertFalse(r["gpu_billing_stopped"])
        self.assertTrue(r["failed"])

    def test_unknown_start_time_counts_as_old(self):
        self.assertTrue(g._old_enough(None, NOW, 900))
        self.assertFalse(g._old_enough(ago(5), NOW, 900))
        self.assertTrue(g._old_enough("2026-12-02T20:40:00.1234567+00:00", NOW, 900))


class RunWrapper(unittest.TestCase):
    def _popen(self, code=0, hang=False, seen=None):
        class P:
            def __init__(self, cmd, env=None):
                if seen is not None:
                    seen.append(env.get("RETAIL_GPU_RUN_GUARD_ACTIVE"))
                self.rc = None if hang else code
                self.terminated = False

            def wait(self, timeout=None):
                if self.rc is None:
                    raise subprocess.TimeoutExpired("x", timeout)
                return self.rc

            def poll(self):
                return self.rc

            def terminate(self):
                self.rc = -15

            def kill(self):
                self.rc = -9
        return P

    def _teardown(self, ok=True):
        calls = []

        def t():
            calls.append(1)
            return {"gpu_billing_stopped": ok}
        return calls, t

    def test_success_then_teardown(self):
        calls, t = self._teardown()
        seen = []
        rc = g.run_guarded(["true"], SUB, limit_s=60, popen=self._popen(0, seen=seen), teardown=t)
        self.assertEqual((rc, calls, seen), (0, [1], ["1"]))

    def test_failure_still_tears_down(self):
        calls, t = self._teardown()
        rc = g.run_guarded(["false"], SUB, limit_s=60, popen=self._popen(7), teardown=t)
        self.assertEqual((rc, calls), (7, [1]))

    def test_timeout_kills_session_and_tears_down(self):
        calls, t = self._teardown()
        rc = g.run_guarded(["sleep"], SUB, limit_s=1, popen=self._popen(hang=True), teardown=t)
        self.assertEqual((rc, calls), (124, [1]))

    def test_launch_error_still_tears_down(self):
        calls, t = self._teardown()

        def boom(*a, **k):
            raise FileNotFoundError("no such command")
        with self.assertRaises(FileNotFoundError):
            g.run_guarded(["missing"], SUB, limit_s=60, popen=boom, teardown=t)
        self.assertEqual(calls, [1])

    def test_incomplete_teardown_makes_success_fail(self):
        calls, t = self._teardown(ok=False)
        rc = g.run_guarded(["true"], SUB, limit_s=60, popen=self._popen(0), teardown=t)
        self.assertEqual(rc, 3)


class AzureHardStop(unittest.TestCase):
    """Azure itself ends every GPU execution; the sweep keeps those limits tight."""

    def test_compliant_gpu_job_needs_nothing(self):
        self.assertEqual(g.job_limit_drift({"configuration": SAFE_JOB_CONFIG}), [])

    def test_loose_limits_are_tightened_and_read_back(self):
        az = FakeAzure()
        az.jobs[0]["properties"]["configuration"] = {
            "triggerType": "Manual", "replicaTimeout": 7200, "replicaRetryLimit": 2,
            "manualTriggerConfig": {"parallelism": 3, "replicaCompletionCount": 1}}
        r = g.sweep(SUB, grace_s=0, execute=True, runner=az, now=NOW, sleep=lambda _: None)
        harden = [a for a in r["actions"] if a["kind"] == "job_harden"]
        self.assertEqual(harden[0]["drift"], ["replica_timeout", "retries", "parallelism"])
        upd = next(w for w in az.writes if w[:3] == ["containerapp", "job", "update"])
        self.assertEqual(upd[upd.index("--replica-timeout") + 1], "900")
        self.assertEqual(upd[upd.index("--replica-retry-limit") + 1], "0")
        self.assertFalse([f for f in r["failed"] if f["kind"] == "job_harden"])

    def test_self_starting_gpu_job_is_reported_not_ignored(self):
        az = FakeAzure()
        az.jobs[0]["properties"]["configuration"] = dict(SAFE_JOB_CONFIG, triggerType="Schedule")
        r = g.sweep(SUB, grace_s=0, execute=True, runner=az, now=NOW, sleep=lambda _: None)
        self.assertTrue([f for f in r["failed"] if f["kind"] == "job_harden"])
        self.assertFalse(r["gpu_billing_stopped"])

    def test_cpu_job_limits_are_never_touched(self):
        az = FakeAzure()
        g.sweep(SUB, grace_s=0, execute=True, runner=az, now=NOW, sleep=lambda _: None)
        self.assertFalse([w for w in az.writes if "f4-cpu" in w])

    def test_session_jobs_are_created_inside_the_hard_stop(self):
        import gpu_dev_session_run as s
        import os
        os.environ.setdefault("RGAI_GHCR_TOKEN", "t")
        os.environ.setdefault("RGAI_OUT_SAS", "https://a.blob.core.windows.net/c?sig")
        for mode in ("f3", "f5"):
            body = s.job_body(sub="s", mode=mode, image="i", session="x", shop="y",
                              location="eastus", env_id="e")
            self.assertEqual(g.job_limit_drift(body["properties"]), [])

    def test_watchdog_also_runs_after_every_ci_run(self):
        wf = (ROOT / ".github/workflows/retail-dev-gpu-watchdog.yml").read_text(encoding="utf-8")
        self.assertIn('workflows: ["RetailGrowthAI Part 1 CI"]', wf)
        ci = (ROOT / ".github/workflows/frontend-bootstrap.yml").read_text(encoding="utf-8")
        self.assertIn("name: RetailGrowthAI Part 1 CI", ci)


class StaysStopOnly(unittest.TestCase):
    def test_guard_script_never_starts_creates_or_deletes(self):
        src = (ROOT / "scripts/ops/gpu_run_guard.py").read_text(encoding="utf-8")
        code = re.sub(r'"""[\s\S]*?"""', "", src)
        for bad in (r'"start"', r'"create"', r'"delete"', r'"restart"',
                    r'"activate"', r'"--min-nodes", "[1-9]', r'"--min-replicas", "[1-9]',
                    r'"--max-'):
            self.assertIsNone(re.search(bad, code), bad)

    def test_f3_live_start_requires_run_guard(self):
        src = (ROOT / "scripts/ops/feature3_flux_gpu.py").read_text(encoding="utf-8")
        self.assertIn('env.get("RETAIL_GPU_RUN_GUARD_ACTIVE") != "1"', src)

    def test_watchdog_workflow_is_scheduled_and_stop_only(self):
        wf = (ROOT / ".github/workflows/retail-dev-gpu-watchdog.yml").read_text(encoding="utf-8")
        self.assertRegex(wf, r'cron: "\*/10 \* \* \* \*"')
        self.assertIn("workflow_call", wf)
        self.assertIn("gpu_run_guard.py \"$MODE\" --subscription \"$SUB\" --execute", wf)
        self.assertEqual(g.DEFAULT_GRACE_MINUTES, 15)

    def test_any_gpu_run_workflow_has_always_teardown(self):
        for wf in sorted((ROOT / ".github/workflows").glob("*.y*ml")):
            text = wf.read_text(encoding="utf-8")
            if re.search(r"gpu_run_guard\.py\"?\s+run\b|feature3_flux_gpu\.py\"?\s+start|gpu_dev_session_run|feature5.*gpu.*start", text):
                with self.subTest(workflow=wf.name):
                    self.assertIn("if: always()", text)
                    self.assertIn("retail-dev-gpu-watchdog.yml", text)


if __name__ == "__main__":
    unittest.main()
