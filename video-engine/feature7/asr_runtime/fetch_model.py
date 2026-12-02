#!/usr/bin/env python3
"""Fetch the pinned Feature7 CPU speech-to-text checkpoint and verify it.

Build-time only (F4 CPU worker image build and the F7 real-ASR CI job); never
called inside a customer job. Downloads exactly the files named in
``model_manifest.json`` from the pinned Hugging Face revision of
Systran/faster-whisper-small (MIT), refuses redirects to other hosts, bounds
each file's size, and fails unless every SHA256 matches the manifest. The
result is the local model directory ``faster_whisper_cpu.py`` validates again
before and after each inference.

``--print-hashes`` downloads into a scratch directory and prints the observed
SHA256 values without verifying them; it is for re-pinning only and its
output is never installed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "model_manifest.json"
PROJECT = "Systran/faster-whisper-small"
REVISION = "536b0662742c02347bc0e980a01041f333bce120"
FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
MAX_BYTES = {"model.bin": 600 * 1024 * 1024}
DEFAULT_MAX = 8 * 1024 * 1024
ALLOWED_HOSTS = ("huggingface.co", "cdn-lfs.huggingface.co", "cdn-lfs-us-1.huggingface.co",
                 "cas-bridge.xethub.hf.co", "cdn-lfs.hf.co", "cdn-lfs-us-1.hf.co")
SHA = re.compile(r"^[0-9a-f]{64}$")


class FetchError(RuntimeError):
    pass


def _check(ok, reason):
    if not ok:
        raise FetchError(reason)


def load_manifest(path=MANIFEST):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    _check(data.get("version") == "feature7_faster_whisper_model_manifest_v1"
           and data.get("model_project") == PROJECT
           and data.get("model_revision") == REVISION
           and data.get("commercial_rights_reviewed") is True
           and isinstance(data.get("files"), dict)
           and tuple(sorted(data["files"])) == tuple(sorted(FILES))
           and all(isinstance(v, str) and SHA.fullmatch(v) for v in data["files"].values()),
           "Pinned model manifest is incomplete or not reviewed")
    return data


class _HostGuard(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urllib.parse.urlsplit(newurl).hostname or ""
        _check(urllib.parse.urlsplit(newurl).scheme == "https" and
               (host in ALLOWED_HOSTS or host.endswith(".huggingface.co") or host.endswith(".hf.co")),
               "Model download redirected to an unreviewed host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(name, target):
    url = f"https://huggingface.co/{PROJECT}/resolve/{REVISION}/{name}"
    opener = urllib.request.build_opener(_HostGuard)
    limit = MAX_BYTES.get(name, DEFAULT_MAX)
    digest, size = hashlib.sha256(), 0
    with opener.open(urllib.request.Request(url, headers={"User-Agent": "retailgrowth-build"}),
                     timeout=120) as response, open(target, "xb") as out:
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            size += len(block)
            _check(size <= limit, "Model file exceeds its size bound: " + name)
            digest.update(block)
            out.write(block)
    os.chmod(target, 0o444)
    return digest.hexdigest(), size


def fetch(dest, manifest_path=MANIFEST):
    manifest = load_manifest(manifest_path)
    dest = Path(dest)
    _check(dest.is_absolute() and not dest.exists(), "Model destination must be a new absolute path")
    work = Path(tempfile.mkdtemp(prefix="f7-asr-model-", dir=dest.parent))
    try:
        for name in FILES:
            sha, _ = _download(name, work / name)
            _check(sha == manifest["files"][name], "Pinned model file hash mismatch: " + name)
        work.rename(dest)
    finally:
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
    return dest


def print_hashes():
    with tempfile.TemporaryDirectory(prefix="f7-asr-pin-") as tmp:
        observed = {}
        for name in FILES:
            observed[name], _ = _download(name, Path(tmp) / name)
    print(json.dumps(observed, indent=2, sort_keys=True))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dest", help="new absolute directory for the verified model")
    parser.add_argument("--print-hashes", action="store_true")
    args = parser.parse_args(argv)
    if args.print_hashes:
        print_hashes()
        return 0
    _check(bool(args.dest), "--dest required")
    fetch(args.dest)
    print("F7_ASR_MODEL_VERIFIED=" + args.dest)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (FetchError, OSError, ValueError) as exc:
        print("F7_ASR_MODEL_FETCH_FAILED: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        sys.exit(2)
