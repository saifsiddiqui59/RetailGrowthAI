from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]

class CpuSmokeContract(unittest.TestCase):
    def test_actual_image_smoke_no_registry_publish_or_hosted_activation(self):
        workflow = (ROOT / ".github/workflows/p0249-y1-cpu-image-smoke.yml").read_text()
        for expected in ("pull_request:", "contents: read", "docker image inspect", "python@sha256:",
                         "docker build --platform linux/amd64", "--network none", "--read-only",
                         "--cap-drop ALL", "--entrypoint python", "P0249_CPU_IMAGE_PUBLISHED=false"):
            self.assertIn(expected, workflow)
        for forbidden in ("docker push", "azure/login", "secrets.", "id-token: write", "environment: dev"):
            self.assertNotIn(forbidden, workflow)
    def test_actual_renderer_font_and_unprivileged_entrypoint(self):
        docker = (ROOT / "ops/p0249-y1-cutover/Dockerfile.cpu-render").read_text()
        smoke = (ROOT / "ops/p0249-y1-cutover/cpu_image_smoke.py").read_text()
        self.assertIn("fonts-dejavu-core", docker)
        self.assertIn("USER 65532:65532", docker)
        for expected in ("cpu_render_job.preflight({})", "render_worker.process_render", "fc-match",
                         "libx264", "aac", "1080x1920", "ffprobe", "P0249_CPU_IMAGE_HOSTED_ACTIVATION=false"):
            self.assertIn(expected, smoke)
