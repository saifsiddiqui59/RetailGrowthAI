"""Synthetic attestation tests, no actual OCI or model files."""
from unittest import TestCase
from feature5_motion.infra.wan22_release_evidence import validate_release_evidence,_digest
from feature5_motion.shared_model_mount import EXPECTED
from feature5_motion.wan22_motion_adapter import WanCompatibilityError
from test_feature5_wan22_native_preflight import fake_lock,fabricated_object_info,IMAGE,BASE
from test_feature5_wan22_comfy_execution import synthetic_package

class RuntimeEvidenceTests(TestCase):
    def setUp(self):
        self.pkg=synthetic_package()
        self.lock=fake_lock()
        self.hashes={k:v[1] for k,v in EXPECTED.items()}
        self.info=fabricated_object_info(self.pkg.graph)
        self.evidence=dict(schema="retailgrowth.f5-runtime-evidence.v1",image=IMAGE,base_image=BASE,
            runtime_lock_sha256=_digest(self.lock),model_hashes_sha256=_digest(self.hashes),
            object_info_sha256=_digest(self.info),sbom_sha256="a"*64,build_receipt_sha256="b"*64,
            mount_receipt_sha256="c"*64,runtime_receipt_sha256="d"*64)
    def check(self,**kw):
        p=dict(package=self.pkg,runtime_lock=self.lock,approved_image_digest=IMAGE,approved_base_image=BASE,
            reviewed_wheel_sha256=self.lock["wheels_sha256"],mounted_hashes=self.hashes,
            object_info=self.info,evidence=self.evidence,verify_protected_evidence=lambda *a:True)
        p.update(kw)
        return validate_release_evidence(**p)
    def test_verified_attestation_is_not_gpu_approval(self):
        row=self.check()
        self.assertFalse(row["gpu_authorized"])
        self.assertFalse(row["can_generate"])
    def test_missing_original_weight_or_unreviewed_base_denied(self):
        hashes=dict(self.hashes); hashes.pop(next(iter(hashes)))
        for change in (dict(mounted_hashes=hashes),dict(approved_base_image=IMAGE),
                       dict(verify_protected_evidence=lambda *a:False)):
            with self.assertRaises(WanCompatibilityError): self.check(**change)
    def test_attestation_drift_denied(self):
        def mutate(*a):
            self.hashes[next(iter(self.hashes))]="f"*64
            return True
        with self.assertRaises(WanCompatibilityError): self.check(verify_protected_evidence=mutate)
    def test_attestation_lineage_drift_denied(self):
        def mutate(*a):
            self.pkg.lineage["source_sha256"]="f"*64
            return True
        with self.assertRaises(WanCompatibilityError):
            self.check(verify_protected_evidence=mutate)

    def test_attestation_malformed_metadata_denied(self):
        def mutate(*a):
            self.info["unserializable"]=object()
            return True
        with self.assertRaises(WanCompatibilityError):
            self.check(verify_protected_evidence=mutate)
