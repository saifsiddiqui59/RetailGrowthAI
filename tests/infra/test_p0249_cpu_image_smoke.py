from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]

class CpuSmokeContract(unittest.TestCase):
    def test_actual_image_smoke_no_registry_publish_or_hosted_activation(self):
        workflow = (ROOT / ".github/workflows/p0249-y1-cpu-image-smoke.yml").read_text()
        build = (ROOT / "ops/p0249-y1-cutover/build_cpu_release_image.sh").read_text()
        for expected in ("pull_request:", "contents: read", "build_cpu_release_image.sh"):
            self.assertIn(expected, workflow)
        for expected in ("docker image inspect", "python@sha256:",
                         "docker build --platform linux/amd64", "--network none", "--read-only",
                         "--cap-drop ALL", "--entrypoint python", "P0249_CPU_IMAGE_PUBLISHED=false"):
            self.assertIn(expected, build)
        for forbidden in ("docker push", "azure/login", "secrets.", "id-token: write", "environment: dev", "packages: write"):
            self.assertNotIn(forbidden, workflow + build)

    def test_local_release_archive_is_retained_after_smoke(self):
        workflow = (ROOT / ".github/workflows/p0249-y1-cpu-image-smoke.yml").read_text()
        build = (ROOT / "ops/p0249-y1-cutover/build_cpu_release_image.sh").read_text()
        for expected in ("source.sha", "base-image.txt", "debian-snapshot.txt", "image-id.txt",
                         "debian-packages.txt", "python-packages.txt", "docker save",
                         "sha256sum cpu-image.tar.gz", "P0249_CPU_RELEASE_ARCHIVE=LOCAL_ONLY"):
            self.assertIn(expected, build)
        self.assertIn("retention-days: 1", workflow)
        self.assertLess(build.index("cpu_image_smoke.py"), build.index("docker save"))

    def test_actual_renderer_font_and_unprivileged_entrypoint(self):
        docker = (ROOT / "ops/p0249-y1-cutover/Dockerfile.cpu-render").read_text()
        smoke = (ROOT / "ops/p0249-y1-cutover/cpu_image_smoke.py").read_text()
        self.assertIn("fonts-dejavu-core", docker)
        self.assertIn("USER 65532:65532", docker)
        self.assertIn("snapshot.debian.org/archive/debian/", docker)
        self.assertNotIn("allow-unauthenticated", docker)
        for expected in ("cpu_render_job.preflight({})", "render_worker.process_render", "fc-match",
                         "libx264", "aac", "1080x1920", "ffprobe", "P0249_CPU_IMAGE_HOSTED_ACTIVATION=false"):
            self.assertIn(expected, smoke)

    def test_real_worker_smoke_uses_production_render_and_private_readback(self):
        smoke = (ROOT / "ops/p0249-y1-cutover/cpu_image_smoke.py").read_text()
        build = (ROOT / "ops/p0249-y1-cutover/build_cpu_release_image.sh").read_text()
        for expected in ("actual_worker_smoke()", "cpu_render_job.process_one", "cpu_render_job.VerifiedPrivateMedia", "render_worker.process_render", "P0249_CPU_ACTUAL_30S_WORKER_UPLOAD_READBACK_ACK=OFFLINE_PASS", 'events[-1] == "complete"', 'events[-1] == "readback"'):
            self.assertIn(expected, smoke)
        self.assertIn("--cpus 1 --memory 2g", build)
