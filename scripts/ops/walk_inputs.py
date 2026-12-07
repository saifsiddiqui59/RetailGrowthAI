#!/usr/bin/env python3
"""Gather presenter walking-clip inputs from the private GPU output container (no GPU).

--spec is JSON: {"clips": [{"name": "walk-hall",
                            "image": "<session-uuid>/presenter-hall-1.png",
                            "prompt": "The man walks slowly forward ..."}]}
Writes walk-NN.png + walk.json into --out for
scripts/ops/gpu_dev_session_run.py --modes walk. Needs AZURE_STORAGE_KEY.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ACCOUNT = "rgaimodelseastus26"
CONTAINER = "gpu-session-outputs"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
IMAGE_BLOB = re.compile(r"^" + UUID + r"/(presenter|room)-[a-z0-9-]{1,40}\.png$")
NAME = re.compile(r"^walk-[a-z0-9-]{1,30}$")
MAX_CLIPS = 4


class SpecError(ValueError):
    pass


def parse_spec(text):
    try:
        clips = json.loads(text)["clips"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SpecError("spec must be JSON with clips") from exc
    if not isinstance(clips, list) or not 1 <= len(clips) <= MAX_CLIPS:
        raise SpecError("spec needs 1-%d clips" % MAX_CLIPS)
    out, names = [], set()
    for i, c in enumerate(clips, 1):
        if not isinstance(c, dict):
            raise SpecError("clip must be an object")
        name, image, prompt = c.get("name"), c.get("image"), c.get("prompt")
        if not (isinstance(name, str) and NAME.fullmatch(name)) or name in names:
            raise SpecError("bad or duplicate clip name")
        if not (isinstance(image, str) and IMAGE_BLOB.fullmatch(image)):
            raise SpecError("image must be <session>/presenter-*.png or room-*.png")
        if not (isinstance(prompt, str) and 3 <= len(prompt) <= 600) or any(ord(ch) < 32 for ch in prompt):
            raise SpecError("prompt must be 3-600 printable characters")
        names.add(name)
        out.append({"name": name, "blob": image, "image": "walk-%02d.png" % i, "prompt": prompt})
    return out


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args(argv)
    clips = parse_spec(a.spec)
    a.out.mkdir(parents=True, exist_ok=True)
    for c in clips:
        subprocess.run(["az", "storage", "blob", "download", "--account-name", ACCOUNT, "-c", CONTAINER,
                        "-n", c["blob"], "-f", str(a.out / c["image"]), "--auth-mode", "key",
                        "--only-show-errors", "-o", "none"], check=True, timeout=300)
    (a.out / "walk.json").write_text(json.dumps(
        {"clips": [{k: c[k] for k in ("name", "image", "prompt")} for c in clips]}, indent=2))
    print(json.dumps([{k: c[k] for k in ("name", "blob")} for c in clips]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
