#!/usr/bin/env python3
"""Flat sales ad v2 assembly (CPU). Owner feedback 2026-12-07 on v1: lip-sync
failed, audio bad, video too basic. Changes vs v1:
  * presenter parts use the original full-band voice WAV (v1 kept the
    16 kHz audio that LatentSync writes into its clips);
  * one audio timeline: voice + original music bed ducked under the voice
    (sidechain), mastered to -14 LUFS / -1.5 dBTP for Reels;
  * cross-transitions between every part (xfade), colour grade, captions
    that fade/slide in, an opening wide shot of the presenter in the hall;
  * room tour uses motion clips room-<name>.mp4 when present (GPU, Wan 2.2),
    otherwise smooth photo moves.
Inputs (--in): seg01..04.mp4 lip-synced presenter clips, seg01..06.wav voice,
room-hall/bedroom/kitchen.png (+ optional .mp4), presenter-hall-1.png (wide).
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
T = 0.45  # transition length
LEAD = 0.2  # voice starts this long after its part; lip-synced video is held by the same amount
VIDEO = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS)]
GRADE = "eq=contrast=1.06:saturation=1.12:brightness=0.01,vignette=PI/5"
TRANSITIONS = ("smoothleft", "fade", "slideup", "smoothright", "circleopen", "fade", "wipeleft")
ROOMS = ("kitchen", "bedroom", "hall")
# Voice polish: cut rumble, a little warmth and presence, gentle even compression,
# soft de-ess. Keeps the TTS voice close and clear rather than thin.
VOICE_POLISH = ("highpass=f=75,equalizer=f=180:t=q:w=1.0:g=1.5,equalizer=f=3200:t=q:w=1.4:g=2.0,"
                "acompressor=threshold=-20dB:ratio=2.5:attack=8:release=160:makeup=2,"
                "deesser=i=0.3")


def ff(args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-nostdin", *args], check=True)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                          "default=nk=1:nw=1", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def wav_seconds(path):
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def caption(textfile, *, y, size, start=0.25, box=True):
    alpha = f"if(lt(t,{start}),0,if(lt(t,{start + 0.35}),(t-{start})/0.35,1))"
    yy = f"({y})+18*(1-min(1,max(0,(t-{start})/0.35)))"
    f = (f"drawtext=fontfile={FONT}:textfile={textfile}:fontcolor=white:fontsize={size}"
         f":x=(w-text_w)/2:y='{yy}':line_spacing=12:text_align=C:alpha='{alpha}'"
         f":shadowcolor=black@0.6:shadowx=2:shadowy=2")
    if box:
        f += ":box=1:boxcolor=black@0.42:boxborderw=26"
    return f


def text(tmp, name, value):
    p = Path(tmp) / (name + ".txt")
    p.write_text(value, encoding="utf-8")
    return p


def photo_move(photo, seconds, z0, z1, pan=0.0):
    """Smooth Ken Burns: oversample 3x so zoompan rounding does not jitter."""
    n = max(1, int(round(seconds * FPS)))
    return (f"scale={W * 3}:{H * 3}:force_original_aspect_ratio=increase,crop={W * 3}:{H * 3},"
            f"zoompan=z='{z0}+({z1}-{z0})*on/{n}':d={n}:fps={FPS}:s={W}x{H}"
            f":x='iw/2-(iw/zoom/2)+{pan}*iw*on/{n}':y='ih/2-(ih/zoom/2)',setsar=1")


def part_photo(tmp, photo, seconds, out, cap=None, z=(1.0, 1.12), pan=0.0, title=None):
    vf = photo_move(photo, seconds, *z, pan) + "," + GRADE
    if title:
        vf += ",eq=brightness=-0.10," + caption(text(tmp, out.stem + "-t1", title[0]), y="h*0.60", size=104, box=False)
        vf += "," + caption(text(tmp, out.stem + "-t2", title[1]), y="h*0.60+150", size=54, start=0.6, box=False)
    if cap:
        vf += "," + caption(text(tmp, out.stem + "-c", cap), y="h-430", size=50)
    ff(["-loop", "1", "-i", str(photo), "-vf", vf, "-t", "%.3f" % seconds, *VIDEO, "-an", str(out)])


def part_clip(tmp, clip, seconds, out, cap=None):
    """A motion clip (room b-roll): fill 9:16, slowed/looped to the length."""
    vf = (f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},{GRADE}")
    if cap:
        vf += "," + caption(text(tmp, out.stem + "-c", cap), y="h-430", size=50)
    src = duration(clip)
    speed = max(0.5, min(1.0, src / seconds))
    ff(["-stream_loop", "-1", "-i", str(clip), "-vf", f"setpts=PTS/{speed:.4f}," + vf,
        "-t", "%.3f" % seconds, *VIDEO, "-an", str(out)])


def part_presenter(tmp, clip, seconds, out, cap):
    """Lip-synced close-up (3:4) large on top of a blurred copy, slow push-in."""
    n = int(round(seconds * FPS))
    fc = (f"[0:v]fps={FPS},tpad=start_duration={LEAD}:start_mode=clone,split[a][b];"
          f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2,eq=brightness=-0.15[bg];"
          f"[b]scale={W}:-2:flags=lanczos,unsharp=5:5:0.7:5:5:0.0,scale='trunc(iw*(1+0.04*n/{n})/2)*2':-2:eval=frame,crop={W}:'min(ih,{int(W * 4 / 3)})':0:'(ih-oh)*0.2'[fg];"
          f"[bg][fg]overlay=(W-w)/2:110:eval=frame,{GRADE},"
          + caption(text(tmp, out.stem + "-c", cap), y="h-400", size=46) + "[v]")
    ff(["-i", str(clip), "-filter_complex", fc, "-map", "[v]", "-t", "%.3f" % seconds, *VIDEO, "-an", str(out)])


def end_card(tmp, photo, spec, seconds, out):
    vf = (photo_move(photo, seconds, 1.10, 1.0) + ",boxblur=10:2,eq=brightness=-0.28," + GRADE + ","
          + caption(text(tmp, "e1", spec["end_title"]), y="h*0.38", size=100, box=False) + ","
          + caption(text(tmp, "e2", spec["end_line"]), y="h*0.38+160", size=56, start=0.6, box=False))
    ff(["-loop", "1", "-i", str(photo), "-vf", vf, "-t", "%.3f" % seconds, *VIDEO, "-an", str(out)])


def xfade_chain(parts, durations, out):
    """Join video parts with alternating transitions; returns start times."""
    args, fc, prev, offset, starts = [], [], "s0", 0.0, [0.0]
    for i, p in enumerate(parts):
        args += ["-i", str(p)]
        # Hold the last frame so every part lasts exactly its planned length
        # (a part a few frames short makes xfade end the whole chain early).
        fc.append(f"[{i}:v]tpad=stop_mode=clone:stop_duration=2,trim=0:{durations[i]:.3f},"
                  f"setpts=PTS-STARTPTS[s{i}]")
    for i in range(1, len(parts)):
        offset += durations[i - 1] - T
        starts.append(offset)
        lab = "x%d" % i
        fc.append(f"[{prev}][s{i}]xfade=transition={TRANSITIONS[(i - 1) % len(TRANSITIONS)]}"
                  f":duration={T}:offset={offset:.3f}[{lab}]")
        prev = lab
    ff([*args, "-filter_complex", ";".join(fc), "-map", f"[{prev}]", *VIDEO, str(out)])
    return starts


# Owner 2026-12-08 (CPU only, more real): a dry TTS voice over dead silence
# sounds like a booth. A few short early reflections place it in a small room,
# and a very quiet room tone fills the gaps the way a real recording does.
ROOM_VOICE = "aecho=0.85:0.55:19|31|47:0.09|0.06|0.04"
ROOM_TONE_DB = -54


def audio_timeline(voices, starts, total, music, out, room=False):
    """Voice lines at their part start (+0.2 s), music ducked under them, mastered."""
    args, fc, labs = [], [], []
    polish = VOICE_POLISH + ("," + ROOM_VOICE if room else "")
    for i, (v, st) in enumerate(zip(voices, starts)):
        args += ["-i", str(v)]
        ms = int(round((st + LEAD) * 1000))
        fc.append(f"[{i}:a]aresample=48000:resampler=soxr,{polish},aformat=channel_layouts=stereo,adelay={ms}|{ms}[v{i}]")
        labs.append(f"[v{i}]")
    k = len(voices)
    args += ["-i", str(music)]
    fc.append("".join(labs) + f"amix=inputs={k}:normalize=0:duration=longest,apad,atrim=0:{total:.3f},asplit[vo][sc]")
    fc.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,volume=-12dB,atrim=0:{total:.3f},"
              f"afade=t=in:d=0.8,afade=t=out:st={max(0, total - 2):.3f}:d=2[mu]")
    fc.append("[mu][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[duck]")
    if room:
        fc.append(f"anoisesrc=color=brown:sample_rate=48000:amplitude=1,lowpass=f=900,highpass=f=60,"
                  f"volume={ROOM_TONE_DB}dB,aformat=channel_layouts=stereo,atrim=0:{total:.3f}[rt]")
        fc.append("[vo][duck][rt]amix=inputs=3:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[a]")
    else:
        fc.append("[vo][duck]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[a]")
    ff([*args, "-filter_complex", ";".join(fc), "-map", "[a]", "-c:a", "pcm_s16le", "-ar", "48000", str(out)])


def assemble(src, spec, out):
    src, out = Path(src), Path(out)
    with tempfile.TemporaryDirectory(prefix="rgai-flat-ad2-") as tmp:
        tmp = Path(tmp)
        parts, durs, voice_parts = [], [], []
        # 1. Opening: wide shot of the presenter in the hall, title + price.
        wide = src / "presenter-hall-1.png"
        p = tmp / "p00.mp4"
        d = float(spec.get("title_seconds", 3.0))
        part_photo(tmp, wide if wide.exists() else src / "room-hall.png", d, p,
                   z=(1.0, 1.10), title=(spec["title"], spec["subtitle"]))
        parts.append(p); durs.append(d); voice_parts.append(None)
        # 2. Four lip-synced presenter close-ups, each as long as its line.
        for i in range(4):
            v = src / ("seg%02d.wav" % (i + 1))
            d = wav_seconds(v) + 0.45
            p = tmp / ("p%02d.mp4" % (i + 1))
            part_presenter(tmp, src / ("seg%02d.mp4" % (i + 1)), d, p, spec["captions"][i])
            parts.append(p); durs.append(d); voice_parts.append(v)
        # 3. Room tour over line 5: motion clips if present, else photo moves.
        v5 = src / "seg05.wav"
        tour = wav_seconds(v5) + 0.6 + 2 * T
        each = tour / len(ROOMS)
        for j, room in enumerate(ROOMS):
            p = tmp / ("t%02d.mp4" % j)
            clip = src / ("room-%s.mp4" % room)
            cap = spec["tour_captions"][j]
            if clip.exists():
                part_clip(tmp, clip, each, p, cap)
            else:
                part_photo(tmp, src / ("room-%s.png" % room), each, p, cap,
                           z=(1.0, 1.14) if j % 2 == 0 else (1.14, 1.0), pan=0.03 if j == 1 else 0.0)
            parts.append(p); durs.append(each); voice_parts.append(v5 if j == 0 else None)
        # 4. End card over line 6.
        v6 = src / "seg06.wav"
        d = max(4.5, wav_seconds(v6) + 1.4)
        p = tmp / "p99.mp4"
        end_card(tmp, src / "room-hall.png", spec, d, p)
        parts.append(p); durs.append(d); voice_parts.append(v6)
        video = tmp / "video.mp4"
        starts = xfade_chain(parts, durs, video)
        total = duration(video)
        sys.path.insert(0, str(HERE))
        from ad_reel_make import make_music
        bed = tmp / "music.wav"
        make_music(spec.get("music_mood", "upbeat"), total + 1, bed)
        voices = [(v, s) for v, s in zip(voice_parts, starts) if v is not None]
        audio = tmp / "audio.wav"
        audio_timeline([v for v, _ in voices], [s for _, s in voices], total, bed, audio)
        ff(["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)])
        return {"seconds": round(duration(out), 2), "parts": [round(x, 2) for x in durs]}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    spec = json.loads(Path(a.spec).read_text())
    if len(spec.get("captions", [])) != 4 or len(spec.get("tour_captions", [])) != 3:
        raise SystemExit("spec needs 4 captions and 3 tour_captions")
    print(json.dumps(assemble(a.src, spec, a.out)))


if __name__ == "__main__":
    main()
