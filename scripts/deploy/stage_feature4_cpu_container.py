#!/usr/bin/env python3
"""Stage an isolated F4 CPU OCI build context directly, without a ZIP.

Only the reviewed worker sources and locally installed runtime files enter
the context. No repository root, credentials, media or cloud configuration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from package_feature4_cpu import (
    ROOT, VIDEO, MAX_FILES, _assert_native_binary, _collect_tree, _version, sources,
)

MAX_CONTEXT_BYTES = 2 * 1024**3
DOCKERFILE = ROOT / "infra/azure/feature4-cpu-container/Dockerfile"
PROBE = ROOT / "scripts/deploy/probe_feature4_cpu_container.py"


def stage_context(destination, node, ffmpeg, ffprobe, python_packages, browser_cache):
    dest = Path(destination)
    if dest.exists() or dest.is_symlink():
        raise ValueError("F4_CONTAINER_CONTEXT_EXISTS")
    mapping = dict(sources())
    for name, binary in (("node", node), ("ffmpeg", ffmpeg), ("ffprobe", ffprobe)):
        binary = Path(binary)
        _assert_native_binary(binary)
        _version(binary, ["--version" if name == "node" else "-version"],
                 r"^v22\." if name == "node" else r"^(ffmpeg|ffprobe) version")
        mapping["bin/" + name] = binary
    installed = VIDEO / "hyperframes" / "node_modules"
    if not (installed / "@hyperframes" / "producer").is_dir():
        raise ValueError("F4_CONTAINER_RENDERER_MISSING")
    packages = Path(python_packages)
    if not (packages / "azure" / "functions").is_dir():
        raise ValueError("F4_CONTAINER_PYTHON_MISSING")
    browsers = Path(browser_cache) / "chrome-headless-shell"
    if len(list(browsers.glob("*/chrome-headless-shell-linux64/chrome-headless-shell"))) != 1:
        raise ValueError("F4_CONTAINER_BROWSER_MISSING")
    mapping.update(_collect_tree(installed, "hyperframes/node_modules", omit_bin_shims=True))
    mapping.update(_collect_tree(packages, ".python_packages/lib/site-packages"))
    mapping.update(_collect_tree(browsers, "puppeteer-cache/chrome-headless-shell"))
    if len(mapping) > MAX_FILES:
        raise ValueError("F4_CONTAINER_TOO_MANY_FILES")
    total = 0
    hashes = {}
    try:
        dest.mkdir(mode=0o700, parents=False)
        root = dest / "worker"
        root.mkdir()
        for name, source in sorted(mapping.items()):
            parts = name.split("/")
            if any(p in ("", ".", "..") for p in parts) or "\\" in name:
                raise ValueError("F4_CONTAINER_UNSAFE_PATH")
            source = Path(source)
            if source.is_symlink() or any(p.is_symlink() for p in source.parents):
                raise ValueError("F4_CONTAINER_LINK")
            info = source.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("F4_CONTAINER_NOT_REGULAR")
            total += info.st_size
            if total > MAX_CONTEXT_BYTES:
                raise ValueError("F4_CONTAINER_TOO_LARGE")
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as inp, target.open("xb") as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
            with target.open("rb") as data:
                hashes[name] = hashlib.file_digest(data, "sha256").hexdigest()
            if target.stat().st_size != info.st_size:
                raise ValueError("F4_CONTAINER_SOURCE_CHANGED")
            with source.open("rb") as data:
                if hashlib.file_digest(data, "sha256").hexdigest() != hashes[name]:
                    raise ValueError("F4_CONTAINER_SOURCE_CHANGED")
            target.chmod(0o755 if info.st_mode & 0o111 else 0o644)
        manifest = {"schema": "retailgrowth-f4-cpu-oci-v1", "cpu_only": True,
                    "file_sha256": hashes}
        (root / "oci-source-manifest.json").write_text(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")))
        shutil.copyfile(DOCKERFILE, dest / "Dockerfile")
        shutil.copyfile(PROBE, dest / "probe_feature4_cpu_container.py")
    except BaseException:
        if dest.is_dir() and not dest.is_symlink():
            shutil.rmtree(dest)
        raise
    return {"files": len(hashes), "bytes": total}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("destination", "node", "ffmpeg", "ffprobe",
                   "python-packages", "browser-cache"):
        parser.add_argument("--" + option, type=Path, required=True)
    a = parser.parse_args()
    result = stage_context(a.destination, a.node, a.ffmpeg, a.ffprobe,
                           a.python_packages, a.browser_cache)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
