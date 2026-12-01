"""Source fence regressions using actual F3 producer fixture, GPU OFF."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from feature5_motion.feature3_reference_bridge import stage_approved_fashion_first_frame
from feature5_motion.wan22_motion_adapter import WanCompatibilityError
from test_feature5_f3_to_wan_cpu_e2e import source_fixture, guarded_job, resolve_first_frame

class ApprovedSourceFence(TestCase):
    def test_mutating_resolver_cannot_replace_manifest(self):
        f,b,*_=source_fixture()
        original=deepcopy(b)
        def mutate(**kwargs):
            result=resolve_first_frame(**kwargs)
            kwargs["expected_manifest"]["reference_fingerprint"]="a"*64
            return result
        with TemporaryDirectory() as root:
            with self.assertRaises(WanCompatibilityError):
                with stage_approved_fashion_first_frame(expected_manifest=b,current_readers=f.readers(),
                        verify_worker_job=guarded_job(f,b),resolve_first_frame=mutate,
                        private_job_dir=root,technical_letterbox_approved=True):
                    self.fail("mutated source staged")
            self.assertEqual(list(Path(root).iterdir()),[])
        self.assertEqual(b,original)

    def test_lease_revoked_after_resolution_never_stages(self):
        f,b,*_=source_fixture()
        approved=guarded_job(f,b)
        active=True
        def resolve(**kwargs):
            nonlocal active
            result=resolve_first_frame(**kwargs)
            active=False
            return result
        with TemporaryDirectory() as root:
            with self.assertRaises(WanCompatibilityError):
                with stage_approved_fashion_first_frame(expected_manifest=b,current_readers=f.readers(),
                        verify_worker_job=lambda *args:active and approved(*args),
                        resolve_first_frame=resolve,private_job_dir=root,technical_letterbox_approved=True):
                    self.fail("revoked source staged")
            self.assertEqual(list(Path(root).iterdir()),[])
