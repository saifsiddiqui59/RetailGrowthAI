"""Offline regression tests for source parity and non-release evidence."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "deploy"))
import verify_feature4_cpu_candidate as c


class NativeCandidate(unittest.TestCase):
    def test_current_source_exact_and_source_drift_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.py"
            source.write_bytes(b"test")
            package = root / "native.zip"
            with ZipFile(package, "w") as z:
                z.writestr("source.py", b"test")
            digest = hashlib.sha256(package.read_bytes()).hexdigest()
            proof = {"verified_sha256": digest, "bytes": package.stat().st_size}
            with patch.object(c, "verify_release", return_value=proof), \
                 patch.object(c, "sources", return_value={"source.py": source}):
                self.assertEqual(c.verify_reviewed_native_package(package)["reviewed_source_sha256"],
                                 {"source.py": hashlib.sha256(b"test").hexdigest()})
                source.write_bytes(b"next")
                with self.assertRaisesRegex(ValueError, "SOURCE_DRIFT"):
                    c.verify_reviewed_native_package(package)
                source.write_bytes(b"test")
                with patch.object(c, "verify_release", return_value={**proof, "verified_sha256": "a"*64}):
                    with self.assertRaisesRegex(ValueError, "BYTES_CHANGED"):
                        c.verify_reviewed_native_package(package)

    def test_candidate_is_not_active_receipt_and_wrong_head_fails_before_package(self):
        source = "a"*40
        head = SimpleNamespace(stdout=source+"\n")
        clean = SimpleNamespace(returncode=0)
        proof = {"verified_sha256":"b"*64,"bytes":100,"reviewed_source_sha256":{"host.json":"c"*64}}
        with patch.object(c.subprocess, "run", side_effect=[head,clean]), \
             patch.object(c, "verify_reviewed_native_package", return_value=proof):
            receipt = c.candidate_receipt(Path("fake.zip"),source)
        self.assertEqual(receipt["kind"],"F4_NATIVE_CPU_SOURCE_CANDIDATE_NOT_RELEASE")
        self.assertFalse(receipt["deployed"])
        self.assertFalse(receipt["active_package_verified"])
        self.assertNotIn("worker_app",receipt)
        with patch.object(c.subprocess,"run",return_value=head), \
             patch.object(c,"verify_reviewed_native_package") as verify:
            with self.assertRaisesRegex(ValueError,"SOURCE_MISMATCH"):
                c.candidate_receipt(Path("fake.zip"),"d"*40)
            verify.assert_not_called()
        with patch.object(c.subprocess,"run",side_effect=[head,SimpleNamespace(returncode=1)]), \
             patch.object(c,"verify_reviewed_native_package") as verify:
            with self.assertRaisesRegex(ValueError,"CHECKOUT_CHANGED"):
                c.candidate_receipt(Path("fake.zip"),source)
            verify.assert_not_called()

    def test_existing_workflow_candidate_job_is_offline_and_hosted_gate_separate(self):
        source=(ROOT/".github/workflows/retail-dev-f2-f4-task6-acceptance.yml").read_text()
        candidate,hosted=source.split("  task6:\n",1)
        self.assertIn("native-cpu-candidate:",candidate)
        self.assertIn("probe_feature4_cpu_native_index.py",candidate)
        self.assertIn("verify_feature4_cpu_candidate.py",candidate)
        self.assertIn("f4-native-cpu-candidate-",candidate)
        for forbidden in ("azure/login", "Azure/functions-action", "id-token: write",
                          "secrets.", "environment: dev", "active-cpu-release.json"):
            self.assertNotIn(forbidden,candidate)
        self.assertIn("inputs.mode != 'PREPARE_NATIVE_CPU'",hosted)
        self.assertIn("environment: dev",hosted)
        self.assertIn("active-cpu-release.json",hosted)
