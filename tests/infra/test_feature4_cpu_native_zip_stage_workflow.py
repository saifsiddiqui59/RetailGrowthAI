"""Protect the manual native F4 refresh, exact rollback and activation fences."""
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[2]
W=ROOT/".github/workflows/retail-dev-feature4-cpu-zip-once.yml"
H=ROOT/"scripts/deploy/feature4_native_idle_release.py"


class F4CpuZipStageWorkflowContract(unittest.TestCase):
    def test_isolated_main_only_protected_dev(self):
        src=W.read_text()
        for token in ("workflow_dispatch:",
            "github.repository == 'saifsiddiqui59/RetailGrowthAI'",
            "github.ref == 'refs/heads/main'",
            "github.event_name == 'workflow_dispatch'",
            "environment: dev","id-token: write","persist-credentials: false",
            "az account show --query id","rgai-dev-f4cpu-d4e5ddbd",
            "rg-retailgrowth-dev","RGAI_F4_RELEASE_CONFIRM",
            "RGAI_REVIEWED_MAIN_SHA","expected_previous_sha256"):
            self.assertIn(token,src)
        for forbidden in ("  push:","schedule:","pull_request:","workflow_run:"):
            self.assertNotIn(forbidden,src)

    def test_off_ingress_and_both_private_queues_before_publish(self):
        src=W.read_text()
        helper=H.read_text()
        for token in ("retail-feature4-cpu-render","retail-feature4-cpu-render-poison",
            "retail_feature4_cpu_worker_enabled","retail_feature4_cpu_render_enabled",
            "F4_RENDER_INGRESS_MUST_STAY_OFF","F4_DUPLICATE_WORKER",
            'scale.get("maximumInstanceCount")==1',
            'scale.get("instanceMemoryMB")==2048',
            'runtime.get("name")=="python" and runtime.get("version")=="3.11"',
            "F4_QUEUE_NOT_EMPTY","F4_JOBS_NOT_EMPTY",
            "F4_PREVIOUS_PACKAGE_MISMATCH","F4_PREFLIGHT_CHANGED"):
            self.assertIn(token,helper)
        self.assertLess(src.index("feature4_native_idle_release.py prepare"),
                        src.index("uses: Azure/functions-action@"))
        for forbidden in ("az functionapp config appsettings set",
                          "az role assignment create","--auth-mode key"):
            self.assertNotIn(forbidden,src+helper)

    def test_sources_sealed_before_azure_publish(self):
        src=W.read_text()
        for token in (
            "ffmpeg-n8.1.3-1018-g945159fc5b-linux64-gpl-8.1.tar.xz",
            "3bd3f0fbc19de29dc1ab395ca8539cd4f202d6a95be6a7ff7a8e2ddb966f92da",
            "npm ci --prefix video-engine/hyperframes","lock_guard.py",
            "browsers install chrome-headless-shell","uv python install 3.11",
            "package_feature4_cpu.py --build","verify_feature4_cpu_release.py",
            "probe_feature4_cpu_native_index.py","sha256sum --check"):
            self.assertIn(token,src)
        self.assertLess(src.index("verify_feature4_cpu_release.py"),
                        src.index("uses: Azure/functions-action@"))
        self.assertEqual(src.count("actions/upload-artifact"),1)
        self.assertIn("path: ${{ runner.temp }}/f4-native-private/active-cpu-release.json",src)
        self.assertNotIn("FEATURE4_CPU_WORKER_ENABLED: 'true'",src)
        self.assertIn("steps.publish.outcome == 'success' && steps.verify.outcome == 'failure'",src)


if __name__=="__main__":
    unittest.main()
