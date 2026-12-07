#!/usr/bin/env python3
"""Gather Wan S2V talking-clip inputs from the private GPU output container (no GPU).

--spec is JSON: {"clips": [{"name": "talk-hall",
                            "image": "<session-uuid>/presenter-close-hall-2.png",
                            "audio": "voice/<ticket-uuid>/seg01.wav",
                            "start": 0.0, "seconds": 3.8,
                            "prompt": "The man talks warmly to the camera ...",
                            "steps": 20, "width": 480, "height": 832}]}
The voice WAV is cut to [start, start+seconds] here (plain PCM, Python wave
module) and the clip length in frames is set from it (16 fps, 4n+1, max 237:
one clip of up to 3 continued S2V chunks, so a whole voice line is one take).
Writes talk-NN.png, talk-NN.wav and talk.json into --out for
scripts/ops/gpu_dev_session_run.py --modes talk. Needs AZURE_STORAGE_KEY.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import wave
from pathlib import Path

ACCOUNT = "rgaimodelseastus26"
CONTAINER = "gpu-session-outputs"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
IMAGE_BLOB = re.compile(r"^" + UUID + r"/(presenter|room)-[a-z0-9-]{1,40}\.png$")
# The owner's real photo, decrypted from a staged ticket into --out by the
# session workflow (owner 2026-12-07: start from a real photo, not an AI still).
STAGED = "staged:person.jpg"
AUDIO_BLOB = re.compile(r"^voice/" + UUID + r"/seg[0-9]{2}\.wav$")
NAME = re.compile(r"^talk-[a-z0-9-]{1,30}$")
MAX_CLIPS = 3
FPS = 16
MAX_FRAMES = 237  # 3 continued S2V chunks (feature35 s2v_chunks)
DEFAULT_SECONDS = 77 / 16


class SpecError(ValueError):
    pass


def frames_for(seconds):
    """Frames (4n+1, 13..237) that cover all of `seconds` of speech at 16 fps."""
    n = -(-int(round(seconds * FPS * 1000)) // 1000)
    n = max(13, min(MAX_FRAMES, n + (-(n - 1)) % 4))
    return n - ((n - 1) % 4)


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
        name, image, audio, prompt = c.get("name"), c.get("image"), c.get("audio"), c.get("prompt")
        if not (isinstance(name, str) and NAME.fullmatch(name)) or name in names:
            raise SpecError("bad or duplicate clip name")
        if not (isinstance(image, str) and (IMAGE_BLOB.fullmatch(image) or image == STAGED)):
            raise SpecError("image must be <session>/presenter-*.png, room-*.png or staged:person.jpg")
        if not (isinstance(audio, str) and AUDIO_BLOB.fullmatch(audio)):
            raise SpecError("audio must be voice/<ticket>/segNN.wav")
        if not (isinstance(prompt, str) and 3 <= len(prompt) <= 600) or any(ord(ch) < 32 for ch in prompt):
            raise SpecError("prompt must be 3-600 printable characters")
        start, seconds = c.get("start", 0.0), c.get("seconds", DEFAULT_SECONDS)
        if not (isinstance(start, (int, float)) and 0 <= start <= 60):
            raise SpecError("start must be 0-60 s")
        if not (isinstance(seconds, (int, float)) and 0.8 <= seconds <= MAX_FRAMES / FPS):
            raise SpecError("seconds must be 0.8-14.8")
        clip = {"name": name, "blob": image, "audio_blob": audio, "image": "talk-%02d.png" % i,
                "audio": "talk-%02d.wav" % i, "prompt": prompt, "start": float(start),
                "seconds": float(seconds), "frames": frames_for(seconds)}
        for key, lo, hi in (("steps", 4, 40), ("width", 320, 1280), ("height", 320, 1280)):
            if key in c:
                if not (type(c[key]) is int and lo <= c[key] <= hi and (key == "steps" or c[key] % 16 == 0)):
                    raise SpecError("bad " + key)
                clip[key] = c[key]
        names.add(name)
        out.append(clip)
    return out


def cut_wav(src, dst, start, seconds):
    """Copy [start, start+seconds] of a PCM WAV; pads with silence to the clip length."""
    with wave.open(str(src), "rb") as r:
        params = r.getparams()
        rate, width, channels = r.getframerate(), r.getsampwidth(), r.getnchannels()
        r.setpos(min(r.getnframes(), int(start * rate)))
        want = int(seconds * rate)
        data = r.readframes(want)
    data += b"\0" * (want * width * channels - len(data))
    with wave.open(str(dst), "wb") as w:
        w.setparams(params)
        w.writeframes(data)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args(argv)
    clips = parse_spec(a.spec)
    a.out.mkdir(parents=True, exist_ok=True)
    get = ["az", "storage", "blob", "download", "--account-name", ACCOUNT, "-c", CONTAINER,
           "--auth-mode", "key", "--only-show-errors", "-o", "none"]
    staged = a.out / "person.jpg"
    for c in clips:
        if c["blob"] == STAGED:
            if not staged.is_file():
                raise SpecError("staged:person.jpg needs an inputs_ticket with person.jpg")
            (a.out / c["image"]).write_bytes(staged.read_bytes())
        else:
            subprocess.run(get + ["-n", c["blob"], "-f", str(a.out / c["image"])], check=True, timeout=300)
        full = a.out / ("full-" + c["audio"])
        subprocess.run(get + ["-n", c["audio_blob"], "-f", str(full)], check=True, timeout=300)
        # The clip covers frames/16 s; the voice is cut to the same length.
        cut_wav(full, a.out / c["audio"], c["start"], c["frames"] / FPS)
        full.unlink()
    staged.unlink(missing_ok=True)
    keys = ("name", "image", "audio", "prompt", "frames", "steps", "width", "height")
    (a.out / "talk.json").write_text(json.dumps(
        {"clips": [{k: c[k] for k in keys if k in c} for c in clips]}, indent=2))
    print(json.dumps([{k: c[k] for k in ("name", "blob", "audio_blob", "start", "frames")} for c in clips]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
