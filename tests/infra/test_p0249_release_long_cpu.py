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
IMAGE = "registry.azurecr.io/retailgrowthai/p0249-cpu-render@sha256:" + "a"*64

def body(active=False):
    return m.job_body(ENV,"registry.azurecr.io",IDENTITY,IMAGE,"storage-secret",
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
