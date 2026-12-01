#!/usr/bin/env python3
"""Credential-free verification of the actual F4 OCI image filesystem/index."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Queue triggers only: KEDA wakes the container from the queue, and the
# always-ready app's recover_stale_jobs owns F4 outbox dispatch.
EXPECTED = ("feature4_cpu_poison_message", "feature4_cpu_render_message")
ROOT = Path("/home/site/wwwroot")


def verify_tree(root):
    manifest = json.loads((root / "oci-source-manifest.json").read_text())
    if manifest.get("schema") != "retailgrowth-f4-cpu-oci-v1" or manifest.get("cpu_only") is not True:
        raise ValueError("F4_OCI_MANIFEST")
    hashes = manifest["file_sha256"]
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("F4_OCI_LINK")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("F4_OCI_FILE")
        rel = path.relative_to(root).as_posix()
        if rel == "oci-source-manifest.json":
            continue
        actual.add(rel)
        with path.open("rb") as reader:
            if hashlib.file_digest(reader, "sha256").hexdigest() != hashes.get(rel):
                raise ValueError("F4_OCI_BYTES")
    if actual != set(hashes):
        raise ValueError("F4_OCI_FILE_SET")


def verify_runtime(root, enabled):
    if os.environ.get("RETAIL_FEATURE4_CPU_WORKER_DISPATCH_TIMER") != "false":
        raise ValueError("F4_OCI_TIMER_NOT_DELEGATED")
    if sys.version_info[:2] != (3, 11):
        raise ValueError("F4_OCI_PYTHON")
    for name in ("RETAIL_SUPABASE_SERVICE_ROLE_KEY", "RETAIL_STORAGE", "AzureWebJobsStorage"):
        if os.environ.get(name):
            raise ValueError("F4_OCI_PROBE_CREDENTIAL")
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / ".python_packages/lib/site-packages"))
    import function_app
    names = sorted(fn.get_function_name() for fn in function_app.app.get_functions())
    if names != (list(EXPECTED) if enabled else []):
        raise ValueError("F4_OCI_INDEX")
    if enabled:
        def output(args):
            return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, timeout=30)
        if not output([str(root / "bin/node"), "--version"]).startswith("v22."):
            raise ValueError("F4_OCI_NODE")
        enc = output([str(root / "bin/ffmpeg"), "-hide_banner", "-encoders"])
        if "libx264" not in enc or not re.search(r"\baac\b", enc):
            raise ValueError("F4_OCI_ENCODERS")
        filters = output([str(root / "bin/ffmpeg"), "-hide_banner", "-filters"])
        if "drawtext" not in filters:
            raise ValueError("F4_OCI_FILTERS")
        output([str(root / "bin/ffprobe"), "-version"])
        browser = os.environ["PUPPETEER_EXECUTABLE_PATH"]
        output([browser, "--version"])
        if "not found" in output(["ldd", browser]):
            raise ValueError("F4_OCI_BROWSER_LIBS")
        subprocess.run([str(root / "bin/node"), "--input-type=module", "-e",
                        "import('@hyperframes/producer').then(m=>{if(typeof m.executeRenderJob!=='function')process.exit(1)})"],
                       cwd=root / "hyperframes", timeout=60, check=True)


if __name__ == "__main__":
    verify_tree(ROOT)
    flag = os.environ.get("RETAIL_FEATURE4_CPU_WORKER_ENABLED")
    if flag not in ("true", "false"):
        raise ValueError("F4_OCI_FLAG")
    verify_runtime(ROOT, flag == "true")
    print("F4_OCI_OFFLINE_INDEX=" + ("TWO" if flag == "true" else "ZERO"))
