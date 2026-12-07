#!/usr/bin/env python3
"""Join Wan S2V talking chunks into one video per voice line (CPU, no GPU).

Owner 2026-12-07 chose the A100 "faster setting": each voice line segNN.wav is
rendered as chunks talk-sNN-a.mp4, talk-sNN-b.mp4, ... (each at most 4.8 s,
16 fps) that tile the line from 0 s. This writes segNN.mp4 (video only, the
assembler lays the original voice WAV under it). Every second chunk is a
slight punch-in, so a join reads as a camera cut instead of a jump.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

CHUNK = re.compile(r"^talk-s(0[1-9])-([a-e])\.mp4$")
PUNCH = 1.12


def groups(folder):
    out = {}
    for p in sorted(Path(folder).iterdir()):
        m = CHUNK.fullmatch(p.name)
        if m:
            out.setdefault(m.group(1), []).append(p)
    for seg, files in out.items():
        letters = [CHUNK.fullmatch(f.name).group(2) for f in files]
        if letters != list("abcde"[:len(letters)]):
            raise SystemExit("Missing chunk for seg%s: have %s" % (seg, letters))
    return out


def concat(files, out):
    args, parts = ["ffmpeg", "-loglevel", "error", "-y"], []
    for f in files:
        args += ["-i", str(f)]
    for i in range(len(files)):
        punch = ("scale=iw*%s:-2:flags=lanczos,crop=iw/%s:ih/%s:(iw-iw/%s)/2:(ih-ih/%s)*0.3,"
                 % ((PUNCH,) * 5)) if i % 2 else ""
        parts.append("[%d:v]%sscale=480:832:flags=lanczos,setsar=1,fps=16,setpts=PTS-STARTPTS[v%d]"
                     % (i, punch, i))
    graph = ";".join(parts) + ";" + "".join("[v%d]" % i for i in range(len(files))) + \
        "concat=n=%d:v=1:a=0[v]" % len(files)
    subprocess.run(args + ["-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-crf", "14",
                           "-pix_fmt", "yuv420p", str(out)], check=True, timeout=600)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True, type=Path)
    a = p.parse_args(argv)
    g = groups(a.src)
    if not g:
        raise SystemExit("No talk-sNN-x.mp4 chunks found")
    for seg, files in sorted(g.items()):
        concat(files, a.src / ("seg%s.mp4" % seg))
        print("seg%s.mp4 from %d chunks" % (seg, len(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
