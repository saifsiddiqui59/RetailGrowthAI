#!/usr/bin/env python3
"""Join Wan S2V talking chunks into one video per voice line (CPU, no GPU).

Owner 2026-12-07 chose the A100 "faster setting": each voice line segNN.wav is
rendered as chunks talk-sNN-a.mp4, talk-sNN-b.mp4, ... (each at most 4.8 s,
16 fps) that tile the line from 0 s. This writes segNN.mp4 (video only, the
assembler lays the original voice WAV under it). Every second chunk is a
slight punch-in, so a join reads as a camera cut instead of a jump.

Owner 2026-12-07 ("make it smooth and realistic"): S2V renders 16 fps, which
looked choppy when shown at 30 fps by repeating frames. Each chunk is now
motion-interpolated to 30 fps on its own (never across a join, which would
morph one take into the next), and every chunk's colour is matched to the
first chunk of its line so a join does not shift skin tone or light.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

CHUNK = re.compile(r"^talk-s(0[1-9])-([a-e])\.mp4$")
PUNCH = 1.12
FPS_OUT = 30
SMOOTH = ("minterpolate=fps=%d:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=fdiff:scd_threshold=8"
          % FPS_OUT)


def mean_rgb(path):
    """Average R, G, B of a clip's middle frame (0-255), via ffmpeg, no numpy."""
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                            str(path)], capture_output=True, text=True, timeout=60, check=True)
    mid = max(0.0, float(probe.stdout.strip() or 0) / 2)
    raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", "%.3f" % mid, "-i", str(path),
                          "-frames:v", "1", "-vf", "scale=32:56", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, timeout=60, check=True).stdout
    n = len(raw) // 3 or 1
    return [sum(raw[c::3]) / n for c in range(3)]


def colour_gains(files):
    """Per-chunk RGB gains that pull each chunk's average colour to the first chunk's."""
    ref = mean_rgb(files[0])
    gains = [(1.0, 1.0, 1.0)]
    for f in files[1:]:
        m = mean_rgb(f)
        gains.append(tuple(max(0.85, min(1.15, r / max(v, 1.0))) for r, v in zip(ref, m)))
    return gains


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


def write_joins(files, out):
    """segNN.joins: one line per join, seconds from the start of the line.
    The assembler cuts to a room shot over each join (owner 2026-12-08: no
    GPU, so the chunk resets are hidden by editing instead)."""
    t, joins = 0.0, []
    for f in files[:-1]:
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                str(f)], capture_output=True, text=True, timeout=60, check=True)
        t += float(probe.stdout.strip())
        joins.append("%.3f" % t)
    Path(out).with_suffix(".joins").write_text("\n".join(joins) + ("\n" if joins else ""))


def concat(files, out, smooth=True):
    gains = colour_gains(files) if len(files) > 1 else [(1.0, 1.0, 1.0)]
    args, parts = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y"], []
    for f in files:
        args += ["-i", str(f)]
    for i in range(len(files)):
        punch = ("scale=iw*%s:-2:flags=lanczos,crop=iw/%s:ih/%s:(iw-iw/%s)/2:(ih-ih/%s)*0.3,"
                 % ((PUNCH,) * 5)) if i % 2 else ""
        r, g, b = gains[i]
        grade = ("colorchannelmixer=rr=%.4f:gg=%.4f:bb=%.4f," % (r, g, b)) if (r, g, b) != (1.0, 1.0, 1.0) else ""
        motion = (SMOOTH + ",") if smooth else ""
        parts.append("[%d:v]%sscale=480:832:flags=lanczos,setsar=1,%sfps=16,%sfps=%d,setpts=PTS-STARTPTS[v%d]"
                     % (i, punch, grade, motion, FPS_OUT, i))
    graph = ";".join(parts) + ";" + "".join("[v%d]" % i for i in range(len(files))) + \
        "concat=n=%d:v=1:a=0[v]" % len(files)
    subprocess.run(args + ["-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-crf", "14",
                           "-pix_fmt", "yuv420p", str(out)], check=True, timeout=600)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True, type=Path)
    p.add_argument("--no-smooth", action="store_true", help="keep 16 fps (no motion interpolation)")
    a = p.parse_args(argv)
    g = groups(a.src)
    if not g:
        raise SystemExit("No talk-sNN-x.mp4 chunks found")
    for seg, files in sorted(g.items()):
        concat(files, a.src / ("seg%s.mp4" % seg), smooth=not a.no_smooth)
        write_joins(files, a.src / ("seg%s.mp4" % seg))
        print("seg%s.mp4 from %d chunks" % (seg, len(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
