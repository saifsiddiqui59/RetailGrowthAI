"""Repository-wide guard: nothing merged to main can start a paid GPU.

The owner keeps F3 (poster studio) and F5 (motion video) GPU OFF until they
explicitly approve it. Allowed start paths: the manual, operator-run
scripts/ops/feature3_flux_gpu.py with all gates, and the owner-approved
(2026-12-02) one-session workflow retail-dev-gpu-session-once.yml, which is
manual dispatch only, needs a confirmation phrase, runs inside the
gpu_run_guard.py teardown wrapper and always calls the watchdog teardown
(see tests/infra/test_gpu_dev_session.py), and the owner-requested
(2026-12-02) premium motion reel workflow retail-dev-f5-gpu-reel.yml, which
runs ONE F5 execution per queued, database-capped retailer request inside the
same wrapper and teardown (see tests/infra/test_f5_gpu_reel.py), and the
owner-requested (2026-12-06) try-on on My model workflow
retail-dev-self-tryon.yml, the same shape for one FLUX try-on request (see
tests/infra/test_self_tryon.py). This test fails CI if any other
workflow, template or default flag would start or allocate a GPU by itself.
Offline file reads only: no Azure, GitHub or provider calls.
"""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.y*ml"))

START_COMMANDS = re.compile(
    r"containerapp\s+job\s+start|\baz\s+vm\s+(create|start)\b|"
    r"workload-profile\s+(add|set|update)|start-feature3-flux-gpu\.sh|"
    r"feature3_flux_gpu\.py\"?\s+start|api\.runpod\.io|console\.vast\.ai|cloud\.vast\.ai",
    re.I)
GPU_PROFILE = re.compile(r"Consumption-GPU|NC\d+as[-_]?(T4|A100)|Standard_N[CDV]\d", re.I)
APPROVAL_FLAG = re.compile(
    r"(RETAIL_FEATURE3_GPU_ENABLED|FEATURE7_GPU_ENABLED)\s*[:=]\s*[\"']?(1|true|yes)\b|"
    r"(RETAIL_FEATURE3_FLUX_START_APPROVED|RETAIL_FEATURE35_[A-Z_]*APPROVED|"
    r"RETAIL_FEATURE35_LEASE_PROTOCOL_ACTIVE)\s*[:=]\s*[\"']?YES\b", re.I)


class GpuStaysOff(unittest.TestCase):
    def test_workflows_cannot_start_or_allocate_gpu(self):
        self.assertTrue(WORKFLOWS)
        for wf in WORKFLOWS:
            text = wf.read_text(encoding="utf-8")
            for pattern in (START_COMMANDS, APPROVAL_FLAG):
                with self.subTest(workflow=wf.name, pattern=pattern.pattern[:40]):
                    self.assertIsNone(pattern.search(text))
            # GPU profile/SKU names may only appear in read-only quota checks.
            for line in text.splitlines():
                if GPU_PROFILE.search(line):
                    with self.subTest(workflow=wf.name, line=line.strip()[:80]):
                        self.assertNotRegex(line, r"\b(create|add|set|update|deploy|start)\b")

    def test_only_the_approved_session_workflow_drives_the_gpu_session_script(self):
        users = [wf.name for wf in WORKFLOWS
                 if "gpu_dev_session_run.py" in wf.read_text(encoding="utf-8")]
        self.assertEqual(users, ["retail-dev-gpu-session-once.yml"])

    def test_only_approved_workflows_run_anything_inside_the_gpu_run_guard(self):
        users = [wf.name for wf in WORKFLOWS
                 if re.search(r"gpu_run_guard\.py\"?\s+run\b", wf.read_text(encoding="utf-8"))]
        self.assertEqual(users, ["retail-dev-f5-gpu-reel.yml", "retail-dev-gpu-session-once.yml",
                                 "retail-dev-self-tryon.yml"])

    def test_templates_declare_no_gpu_profile_or_vm(self):
        templates = [p for p in (ROOT / "infra").rglob("*")
                     if p.suffix in (".bicep", ".json") and p.is_file()]
        self.assertTrue(templates)
        for path in templates:
            text = path.read_text(encoding="utf-8")
            with self.subTest(template=str(path.relative_to(ROOT))):
                self.assertIsNone(GPU_PROFILE.search(text))
                for kind in re.findall(r"workloadProfileType[\"']?\s*[:=]\s*[\"']([^\"']+)", text):
                    self.assertEqual(kind, "Consumption")

    def test_website_keeps_gpu_bound_features_off(self):
        env = (ROOT / "frontend/.env.production").read_text(encoding="utf-8")
        for key in ("VITE_FEATURE3_MODEL_REVIEW_ENABLED", "VITE_FEATURE3_PRIVATE_BINARY_ENABLED"):
            self.assertRegex(env, r"(?m)^" + key + r"=false$")

    def test_f3_launcher_caps_and_gates(self):
        sys.path.insert(0, str(ROOT / "scripts/ops"))
        import feature3_flux_gpu as f3
        from decimal import Decimal
        self.assertLessEqual(f3.MAX_SECONDS, 900)
        self.assertLessEqual(f3.MAX_CAP_USD, Decimal("2.5"))
        src = (ROOT / "scripts/ops/feature3_flux_gpu.py").read_text(encoding="utf-8")
        for needle in ('"--execute", action="store_true"', "RETAIL_FEATURE3_GPU_ENABLED",
                       "RETAIL_FEATURE3_FLUX_START_APPROVED", "_require_cost_budget(sub, runner)",
                       'replicaRetryLimit") != 0', '"manual"'):
            self.assertIn(needle, src)

    def test_f5_motion_runtime_defaults_off(self):
        # Parse source instead of importing: the F5 package needs Pillow,
        # which not every CI job installs.
        import ast
        tree = ast.parse((ROOT / "feature5_motion/runtime_host.py").read_text(encoding="utf-8"))
        flags = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "RuntimeFlags")
        defaults = [n.value for n in flags.body if isinstance(n, ast.AnnAssign)]
        self.assertEqual(len(defaults), 5)
        self.assertTrue(all(isinstance(d, ast.Constant) and d.value is False for d in defaults))
        tree = ast.parse((ROOT / "feature5_motion/native_worker_invocation.py").read_text(encoding="utf-8"))
        init = next(f for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "NativeWorkerInvocation"
                    for f in c.body if isinstance(f, ast.FunctionDef) and f.name == "__init__")
        kw = dict(zip([a.arg for a in init.args.kwonlyargs], init.args.kw_defaults))
        self.assertIsInstance(kw["enabled"], ast.Constant)
        self.assertIs(kw["enabled"].value, False)
        # The F5 job route is not registered on the live function app.
        app = (ROOT / "azure-functions/campaign-api/function_app.py").read_text(encoding="utf-8")
        self.assertNotIn("register_motion_route", app)


if __name__ == "__main__":
    unittest.main()
