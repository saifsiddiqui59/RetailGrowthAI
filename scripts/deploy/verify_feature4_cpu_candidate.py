#!/usr/bin/env python3
"""Verify the exact reviewed F4 native package; source candidate, never release.

This helper has no cloud access, cannot deploy, and cannot issue an active
package receipt. Both the offline package build and the protected Task 6
consumer use the same sealed-byte/current-source validation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from zipfile import ZipFile

from package_feature4_cpu import sources
from verify_feature4_cpu_release import verify_release

SOURCE_LIMIT = 16 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[2]


def verify_reviewed_native_package(path: Path) -> dict:
    """Check every packaged reviewed source against the current checkout."""
    path = Path(path)
    proof = verify_release(path)
    digests = {}
    with ZipFile(path) as z:
        for member, source in sorted(sources().items()):
            info = z.getinfo(member)
            if (info.file_size != source.stat().st_size or
                    info.file_size > SOURCE_LIMIT):
                raise ValueError("CPU_RELEASE_SOURCE_DRIFT")
            expected = source.read_bytes()
            actual = z.read(info)
            if actual != expected:
                raise ValueError("CPU_RELEASE_SOURCE_DRIFT")
            digests[member] = hashlib.sha256(expected).hexdigest()
    # The archive has already been fully verified. Rehash after source parity
    # to reject replacement between the two reads, before deriving evidence.
    with path.open("rb") as stream:
        if (hashlib.file_digest(stream, "sha256").hexdigest() !=
                proof["verified_sha256"]):
            raise ValueError("CPU_RELEASE_BYTES_CHANGED")
    return {**proof, "reviewed_source_sha256": digests}


def candidate_receipt(path: Path, source_sha: str) -> dict:
    if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("INVALID_CANDIDATE_SOURCE")
    head = subprocess.run(("git", "rev-parse", "HEAD"), cwd=ROOT,
                          capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    if head != source_sha:
        raise ValueError("CANDIDATE_SOURCE_MISMATCH")
    # Require all tracked files unchanged; untracked dependencies are checked
    # by the existing package/manifest/native index verifiers.
    changed = subprocess.run(("git", "diff", "--quiet", "HEAD", "--"),
                             cwd=ROOT, timeout=15, check=False)
    if changed.returncode != 0:
        raise ValueError("CANDIDATE_CHECKOUT_CHANGED")
    proof = verify_reviewed_native_package(path)
    return {"kind": "F4_NATIVE_CPU_SOURCE_CANDIDATE_NOT_RELEASE",
            "source_sha": source_sha,
            "package_sha256": proof["verified_sha256"],
            "package_bytes": proof["bytes"],
            "reviewed_source_sha256": proof["reviewed_source_sha256"],
            "cpu_only": True, "deployed": False,
            "active_package_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipt = candidate_receipt(args.zip, args.source_sha)
    # Create-only output; no write to any deployed artifact.
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(receipt, out, sort_keys=True, indent=2)
        out.write("\n")
    print("PASS: sealed F4 CPU candidate matches exact reviewed sources; no deployment")


if __name__ == "__main__":
    main()
