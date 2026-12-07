#!/usr/bin/env python3
"""Gather lip-sync inputs from the private GPU output container (no GPU).

--spec is JSON: {"segments": [{"name": "seg01",
                               "face": "<session-uuid>/presenter-hall-1.png",
                               "audio": "voice/<ticket-uuid>/seg01.wav",
                               "steps": 20}]}
Faces come from an earlier presenter session (or a motion clip), voices from
retail-dev-flat-ad-once.yml step=voice. Writes segNN.<ext> + manifest.json
into --out for scripts/ops/gpu_dev_session_run.py --modes lipsync.
Needs AZURE_STORAGE_KEY in the environment (the workflow masks it).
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
FACE_BLOB = re.compile(r"^" + UUID + r"/(presenter-[a-z0-9-]{1,40}\.png|seg[0-9]{2}\.mp4|motion-[a-z0-9-]{1,40}\.mp4|walk-[a-z0-9-]{1,30}\.mp4)$")
AUDIO_BLOB = re.compile(r"^voice/" + UUID + r"/seg[0-9]{2}\.wav$")
NAME = re.compile(r"^seg[0-9]{2}$")
MAX_SEGMENTS = 8


class SpecError(ValueError):
    pass


def parse_spec(text):
    try:
        spec = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SpecError("spec is not JSON") from exc
    segs = spec.get("segments") if isinstance(spec, dict) else None
    if not isinstance(segs, list) or not 1 <= len(segs) <= MAX_SEGMENTS:
        raise SpecError("spec needs 1-%d segments" % MAX_SEGMENTS)
    out, names = [], set()
    for s in segs:
        if not isinstance(s, dict):
            raise SpecError("segment must be an object")
        name, face, audio = s.get("name"), s.get("face"), s.get("audio")
        steps = s.get("steps", 20)
        if not (isinstance(name, str) and NAME.fullmatch(name)) or name in names:
            raise SpecError("bad or duplicate segment name")
        if not (isinstance(face, str) and FACE_BLOB.fullmatch(face)):
            raise SpecError("face must be <session>/presenter-*.png or a clip")
        if not (isinstance(audio, str) and AUDIO_BLOB.fullmatch(audio)):
            raise SpecError("audio must be voice/<ticket>/segNN.wav")
        if not isinstance(steps, int) or not 8 <= steps <= 30:
            raise SpecError("steps must be 8-30")
        names.add(name)
        out.append({"name": name, "face_blob": face, "audio_blob": audio, "steps": steps})
    return out


def local_names(seg):
    ext = seg["face_blob"].rsplit(".", 1)[1]
    return seg["name"] + "." + ext, seg["name"] + ".wav"


def manifest(segs):
    rows = []
    for s in segs:
        face, audio = local_names(s)
        rows.append({"name": s["name"], "face": face, "audio": audio, "steps": s["steps"]})
    return {"segments": rows}


def download(blob, dest, run=subprocess.run):
    run(["az", "storage", "blob", "download", "--account-name", ACCOUNT, "--container-name", CONTAINER,
         "--name", blob, "--file", str(dest), "--auth-mode", "key", "--only-show-errors", "-o", "none"],
        check=True, timeout=300)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args(argv)
    segs = parse_spec(a.spec)
    a.out.mkdir(parents=True, exist_ok=True)
    for s in segs:
        face, audio = local_names(s)
        download(s["face_blob"], a.out / face)
        download(s["audio_blob"], a.out / audio)
    (a.out / "manifest.json").write_text(json.dumps(manifest(segs), indent=2))
    print("lip-sync inputs ready:", len(segs), "segments")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SpecError as exc:
        raise SystemExit("Refused: " + str(exc))
