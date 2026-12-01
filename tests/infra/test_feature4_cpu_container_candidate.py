"""OCI candidate source and security contracts; no Docker/cloud on unit CI."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/deploy"))
from probe_feature4_cpu_container import verify_tree


class F4ContainerCandidate(unittest.TestCase):
    def test_image_manifest_rejects_byte_drift_and_extra_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "host.json").write_bytes(b"fixture")
            (root / "oci-source-manifest.json").write_text(json.dumps({
                "schema": "retailgrowth-f4-cpu-oci-v1", "cpu_only": True,
                "file_sha256": {"host.json": hashlib.sha256(b"fixture").hexdigest()}}))
            verify_tree(root)
            (root / "host.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "F4_OCI_BYTES"):
                verify_tree(root)
            (root / "host.json").write_bytes(b"fixture")
            (root / "extra.txt").write_text("unreviewed")
            with self.assertRaises(ValueError):
                verify_tree(root)
            (root / "extra.txt").unlink()
            (root / "linked").symlink_to(root / "host.json")
            with self.assertRaisesRegex(ValueError, "F4_OCI_LINK"):
                verify_tree(root)

    def test_existing_candidate_build_is_oci_only_and_has_no_cloud_writes(self):
        workflow = (ROOT / ".github/workflows/retail-dev-f2-f4-task6-acceptance.yml").read_text()
        candidate, hosted = workflow.split("  task6:\n", 1)
        self.assertIn("options: [PREPARE_CONTAINER_CPU]", candidate)
        for term in ("docker build --platform linux/amd64", "docker run --rm --network none",
                     "stage_feature4_cpu_container.py", "probe_feature4_cpu_container.py",
                     "active_image_verified:false", "deployed:false"):
            self.assertIn(term, candidate)
        for term in ("--zip", "zip-once", "docker push", "packages: write",
                     "azure/login", "id-token: write", "secrets."):
            self.assertNotIn(term, candidate)
        self.assertIn("environment: dev", hosted)
        docker = (ROOT / "infra/azure/feature4-cpu-container/Dockerfile").read_text()
        self.assertIn("FROM ${FUNCTIONS_BASE}", docker)
        self.assertIn("RETAIL_FEATURE4_CPU_WORKER_ENABLED=false", docker)
        self.assertNotIn("COPY . ", docker)

    def test_apt_uses_real_candidate_and_exact_base_digest(self):
        docker = (ROOT / "infra/azure/feature4-cpu-container/Dockerfile").read_text()
        workflow = (ROOT / ".github/workflows/retail-dev-f2-f4-task6-acceptance.yml").read_text()
        self.assertIn('apt-cache policy "$pkg"', docker)
        self.assertIn('"$candidate" != "(none)"', docker)
        self.assertIn('test -n "$audio"', docker)
        self.assertNotIn("apt-cache show libasound2t64", docker)
        self.assertIn("mcr.microsoft.com/azure-functions/python@sha256:18950c5360096c1b03337e823988d3707051d735d9337f449aea72451c9cf82e", docker)
        self.assertIn("mcr.microsoft.com/azure-functions/python@sha256:18950c5360096c1b03337e823988d3707051d735d9337f449aea72451c9cf82e", workflow)
