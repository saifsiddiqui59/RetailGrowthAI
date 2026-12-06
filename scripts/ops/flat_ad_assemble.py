#!/usr/bin/env python3
"""Assemble the 60 s vertical flat sales ad on the CPU (owner request 2026-12-06).

Inputs in --in (all private, from the GPU session outputs and the voice step):
  seg01.mp4 .. seg04.mp4  lip-synced presenter clips (with their voice)
  room-hall.png room-bedroom.png room-kitchen.png  the owner's room photos
  seg05.wav  room-tour voice-over, seg06.wav  call-to-action voice
--spec JSON gives the on-screen text (title, captions, end card).
Output: --out MP4, 1080x1920, 30 fps, H.264/AAC, with an original music bed
(scripts/ops/ad_reel_make.make_music) about 18 dB under the voice.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FONT = ROOT / "poster-engine/fonts/DejaVuSans-Bold.ttf"
W, H, FPS = 1080, 1920, 30
AUDIO = ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
VIDEO = ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p", "-r", str(FPS)]
PRESENTER = ("seg01", "seg02", "seg03", "seg04")
ROOMS = ("hall", "bedroom", "kitchen")


def ff(args, ffmpeg="ffmpeg"):
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-nostdin", *args], check=True)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                          "default=nk=1:nw=1", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def wav_seconds(path):
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def text_filter(textfile, *, y, size, box=True):
    f = (f"drawtext=fontfile={FONT}:textfile={textfile}:fontcolor=white:fontsize={size}"
         f":x=(w-text_w)/2:y={y}:line_spacing=12:text_align=C")
    if box:
        f += ":box=1:boxcolor=black@0.45:boxborderw=24"
    return f


def write_text(tmp, name, text):
    p = Path(tmp) / (name + ".txt")
    p.write_text(text, encoding="utf-8")
    return p


def photo_bg(photo, seconds, zoom_from, zoom_to):
    """Ken Burns on a still photo filling the 9:16 frame."""
    frames = max(1, int(round(seconds * FPS)))
    return (f"[0:v]scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
            f"zoompan=z='{zoom_from}+({zoom_to}-{zoom_from})*on/{frames}':d={frames}"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},setsar=1")


def title_card(tmp, photo, spec, seconds, out):
    t1 = write_text(tmp, "title1", spec["title"])
    t2 = write_text(tmp, "title2", spec["subtitle"])
    vf = (photo_bg(photo, seconds, 1.0, 1.08) + ",boxblur=12:2,eq=brightness=-0.18,"
          + text_filter(t1, y="h*0.40", size=110, box=False) + ","
          + text_filter(t2, y="h*0.40+170", size=52, box=False) + f",fade=t=in:st=0:d=0.4")
    ff(["-loop", "1", "-i", str(photo), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-filter_complex", vf + "[v]", "-map", "[v]", "-map", "1:a", "-t", "%.2f" % seconds,
        *VIDEO, *AUDIO, str(out)])


def presenter_part(tmp, clip, caption, out):
    """Lip-synced clip (3:4) over a blurred copy of itself, slow push-in, caption."""
    c = write_text(tmp, Path(clip).stem + "-cap", caption)
    secs = duration(clip)
    frames = int(round(secs * FPS))
    fc = (f"[0:v]fps={FPS},split[a][b];"
          f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=20:2,eq=brightness=-0.12[bg];"
          f"[b]scale={W}:-2,scale='trunc(iw*(1+0.05*n/{frames})/2)*2':-2:eval=frame,"
          f"crop={W}:'min(ih,{int(W * 4 / 3)})'[fg];"
          f"[bg][fg]overlay=(W-w)/2:(H-h)/2-60:eval=frame,"
          + text_filter(c, y="h-380", size=44) + "[v]")
    ff(["-i", str(clip), "-filter_complex", fc, "-map", "[v]", "-map", "0:a", *VIDEO, *AUDIO, str(out)])


def tour_part(tmp, photos, captions, voice, out):
    secs = wav_seconds(voice) + 0.6
    each = secs / len(photos)
    parts = []
    for i, (photo, cap) in enumerate(zip(photos, captions)):
        c = write_text(tmp, "tour%d" % i, cap)
        p = Path(tmp) / ("tour%d.mp4" % i)
        z = (1.0, 1.10) if i % 2 == 0 else (1.10, 1.0)
        vf = photo_bg(photo, each, *z) + "," + text_filter(c, y="h-420", size=50)
        ff(["-loop", "1", "-i", str(photo), "-filter_complex", vf + "[v]", "-map", "[v]",
            "-t", "%.3f" % each, *VIDEO, "-an", str(p)])
        parts.append(p)
    lst = Path(tmp) / "tour.txt"
    lst.write_text("".join("file '%s'\n" % p for p in parts))
    ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(voice), "-map", "0:v", "-map", "1:a",
        "-filter_complex", "[1:a]apad[a]", "-map", "[a]", "-t", "%.3f" % secs, *VIDEO, *AUDIO, str(out)])


def end_card(tmp, photo, spec, voice, out):
    secs = max(5.0, wav_seconds(voice) + 1.2)
    t1 = write_text(tmp, "end1", spec["end_title"])
    t2 = write_text(tmp, "end2", spec["end_line"])
    vf = (photo_bg(photo, secs, 1.08, 1.0) + ",boxblur=10:2,eq=brightness=-0.25,"
          + text_filter(t1, y="h*0.38", size=100, box=False) + ","
          + text_filter(t2, y="h*0.38+160", size=54, box=False) + f",fade=t=out:st={secs - 0.5:.2f}:d=0.5")
    ff(["-loop", "1", "-i", str(photo), "-i", str(voice), "-filter_complex",
        vf + "[v];[1:a]apad[a]", "-map", "[v]", "-map", "[a]", "-t", "%.3f" % secs,
        *VIDEO, *AUDIO, str(out)])


def assemble(src, spec, out, *, music=True):
    src, out = Path(src), Path(out)
    with tempfile.TemporaryDirectory(prefix="rgai-flat-ad-") as tmp:
        tmp = Path(tmp)
        rooms = {r: src / ("room-%s.png" % r) for r in ROOMS}
        parts = [tmp / "p0.mp4"]
        title_card(tmp, rooms["hall"], spec, float(spec.get("title_seconds", 3.0)), parts[0])
        for i, name in enumerate(PRESENTER):
            p = tmp / ("p%d.mp4" % (i + 1))
            presenter_part(tmp, src / (name + ".mp4"), spec["captions"][i], p)
            parts.append(p)
        p = tmp / "p5.mp4"
        tour_part(tmp, [rooms["kitchen"], rooms["bedroom"], rooms["hall"]], spec["tour_captions"],
                  src / "seg05.wav", p)
        parts.append(p)
        p = tmp / "p6.mp4"
        end_card(tmp, rooms["hall"], spec, src / "seg06.wav", p)
        parts.append(p)
        lst = tmp / "all.txt"
        lst.write_text("".join("file '%s'\n" % x for x in parts))
        joined = tmp / "joined.mp4"
        ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])
        total = duration(joined)
        if not music:
            joined.replace(out)
            return {"seconds": round(total, 2)}
        sys.path.insert(0, str(HERE))
        from ad_reel_make import make_music
        bed = tmp / "music.wav"
        make_music(spec.get("music_mood", "upbeat"), total + 0.5, bed)
        ff(["-i", str(joined), "-i", str(bed), "-filter_complex",
            "[1:a]volume=-18dB,afade=t=out:st=%.2f:d=1.5[m];[0:a][m]amix=inputs=2:duration=first:normalize=0[a]"
            % max(0.0, total - 1.5), "-map", "0:v", "-map", "[a]", "-c:v", "copy", *AUDIO,
            "-movflags", "+faststart", str(out)])
        return {"seconds": round(duration(out), 2), "parts": [round(duration(x), 2) for x in parts]}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--spec", required=True, help="JSON file with on-screen text")
    p.add_argument("--out", required=True)
    p.add_argument("--no-music", action="store_true")
    a = p.parse_args(argv)
    spec = json.loads(Path(a.spec).read_text())
    if len(spec.get("captions", [])) != 4 or len(spec.get("tour_captions", [])) != 3:
        raise SystemExit("spec needs 4 captions and 3 tour_captions")
    print(json.dumps(assemble(a.src, spec, a.out, music=not a.no_music)))


if __name__ == "__main__":
    main()
