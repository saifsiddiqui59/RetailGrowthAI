#!/usr/bin/env python3
"""Flat sales ad v3 (owner 2026-12-07: "I should walk and show the rooms").

Same look and sound chain as v2 (flat_ad_assemble_v2.py), driven by the spec's
"timeline": walking clips (walk-*.mp4 from GPU mode walk, Wan 2.2, 24 fps
480x832) between the lip-synced close-ups, then a quick photo tour and the end
card. A missing walk clip falls back to a smooth photo move of its room.

Inputs in --in: seg01..04.mp4 (lip-synced), seg01..06.wav (voice),
room-hall/bedroom/kitchen.png, optional walk-*.mp4.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import subprocess
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flat_ad_assemble_v2 as v2  # noqa: E402

WALK_SLOW = 0.8  # Wan clips are ~2 s; play at 0.8x with motion interpolation
ROOMS = ("kitchen", "bedroom", "hall")


def part_walk(tmp, clip, out, cap=None, title=None, keep=None):
    """Walking clip: motion-interpolated to 30 fps at 0.8x, filled to 9:16, sharpened, graded.
    keep = seconds of the source clip to use (drops a bad ending)."""
    src_s = v2.duration(clip) if keep is None else min(float(keep), v2.duration(clip))
    seconds = src_s / WALK_SLOW
    vf = (f"setpts=PTS/{WALK_SLOW},minterpolate=fps={v2.FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
          f"scale={v2.W}:{v2.H}:force_original_aspect_ratio=increase:flags=lanczos,crop={v2.W}:{v2.H},"
          f"unsharp=5:5:0.6:5:5:0.0,{v2.GRADE}")
    if title:
        vf += ",eq=brightness=-0.08," + v2.caption(v2.text(tmp, out.stem + "-t1", title[0]), y="h*0.62", size=104, box=False)
        vf += "," + v2.caption(v2.text(tmp, out.stem + "-t2", title[1]), y="h*0.62+150", size=54, start=0.5, box=False)
    if cap:
        vf += "," + v2.caption(v2.text(tmp, out.stem + "-c", cap), y="h-430", size=50)
    v2.ff(["-t", "%.3f" % src_s, "-i", str(clip), "-vf", vf, "-t", "%.3f" % seconds, *v2.VIDEO, "-an", str(out)])
    return seconds


def two_camera(tmp, a, b, cut, out, b_first=False):
    """Owner 2026-12-07: keep the sharp still-based close-up (a, 3:4) and the
    moving one with blinks (b, Wan 480x832) by cutting between them like a
    two-camera shoot. Both are lip-synced to the same voice from t=0, so a cut
    at the same timestamp stays in sync. Returns a 768x1024 clip, no audio."""
    fa = "[0:v]fps=25,scale=768:1024:flags=lanczos,setsar=1[a]"
    fb = ("[1:v]fps=25,scale=768:-2:flags=lanczos,crop=768:1024:0:'(ih-oh)*0.2',"
          "cas=0.5,setsar=1[b]")
    first, second = ("b", "a") if b_first else ("a", "b")
    end = min(v2.duration(a), v2.duration(b))
    fc = (f"{fa};{fb};[{first}]trim=0:{cut:.3f},setpts=PTS-STARTPTS[x];"
          f"[{second}]trim={cut:.3f}:{end:.3f},setpts=PTS-STARTPTS[y];[x][y]concat=n=2:v=1:a=0[v]")
    v2.ff(["-i", str(a), "-i", str(b), "-filter_complex", fc, "-map", "[v]", "-c:v", "libx264",
           "-crf", "14", "-pix_fmt", "yuv420p", str(out)])
    return out


# Owner 2026-12-08 "No gpu going forward": the talking takes were rendered in
# 3-4 s pieces, and each join resets the presenter a little. Like a property
# video editor would, cut away to a slow detail shot of the room over every
# join while the voice carries on, then come back to the presenter.
CUTAWAY_ROOM = {1: "hall", 2: "hall", 3: "bedroom", 4: "kitchen"}
CUT_BEFORE, CUT_AFTER = 0.55, 0.75
# Owner 2026-12-08 "more real, CPU only": a locked-off AI frame reads as
# synthetic. Talking shots get a slow, small handheld drift (two slow sines,
# about 1% of the frame), computed at 2x size so it moves by sub-pixels instead
# of whole-pixel steps; the finished ad gets fine moving film grain so AI
# shots and photos look like one camera.
DRIFT_X = "22*sin(2*PI*t/6.1)+9*sin(2*PI*t/2.3+1.1)"
DRIFT_Y = "16*sin(2*PI*t/5.3+0.7)+6*sin(2*PI*t/1.9)"
GRAIN = "noise=c0s=9:c1s=3:c2s=3:allf=t+u"
# (zoom from, zoom to, pan): a different detail framing for each cutaway
CUT_MOVES = ((1.30, 1.42, -0.06), (1.35, 1.25, 0.06), (1.25, 1.38, 0.0))


def joins_for(clip):
    f = Path(clip).with_suffix(".joins")
    if not f.exists():
        return []
    return [float(x) for x in f.read_text().split() if x.strip()]


def cut_windows(joins, seconds):
    """Cutaway [start, end] in part time (voice starts at LEAD); skips windows
    that would touch the first/last 0.8 s or overlap the one before."""
    out = []
    for j in joins:
        a, b = v2.LEAD + j - CUT_BEFORE, v2.LEAD + j + CUT_AFTER
        if a < 0.8 or b > seconds - 0.8 or (out and a < out[-1][1] + 0.6):
            continue
        out.append((round(a, 3), round(b, 3)))
    return out


def part_talk_full(tmp, clip, seconds, out, cap, room=None):
    """Owner 2026-12-07 ("smooth and realistic"): a 9:16 talking take (Wan S2V)
    fills the whole frame. No 3:4 box on a blurred copy and no per-frame
    push-in: that zoom rounds to whole pixels every frame and reads as a
    wobble. Lanczos upscale, light sharpening, the same grade as the rest.
    With a room photo, joins between rendered pieces are covered by cutaways."""
    W, H = v2.W, v2.H
    wins = cut_windows(joins_for(clip), seconds) if room is not None and Path(room).exists() else []
    inputs = ["-i", str(clip)]
    fc = (f"[0:v]fps={v2.FPS},tpad=start_duration={v2.LEAD}:start_mode=clone,"
          f"scale={2 * W + 144}:{2 * H + 256}:flags=lanczos:force_original_aspect_ratio=increase,"
          f"crop={2 * W}:{2 * H}:x='(iw-ow)/2+2*({DRIFT_X})':y='(ih-oh)/2+2*({DRIFT_Y})',"
          f"scale={W}:{H}:flags=lanczos,cas=0.4,setsar=1,{v2.GRADE}[b0]")
    for k, (a, b) in enumerate(wins):
        z0, z1, pan = CUT_MOVES[k % len(CUT_MOVES)]
        inputs += ["-i", str(room)]
        fc += (f";[{k + 1}:v]{v2.photo_move(room, b - a, z0, z1, pan)},{v2.GRADE},"
               f"fade=t=in:st=0:d=0.12,setpts=PTS-STARTPTS+{a}/TB[c{k}];"
               f"[b{k}][c{k}]overlay=0:0:eof_action=pass:enable='between(t,{a},{b})'[b{k + 1}]")
    fc += (f";[b{len(wins)}]" + v2.caption(v2.text(tmp, out.stem + "-c", cap), y="h-400", size=46) + "[v]")
    v2.ff([*inputs, "-filter_complex", fc, "-map", "[v]", "-t", "%.3f" % seconds, *v2.VIDEO,
           "-an", str(out)])
    return wins


def is_tall(clip):
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", str(clip)],
                           capture_output=True, text=True, timeout=60, check=True)
    w, h = (int(x) for x in probe.stdout.strip().split(",")[:2])
    return h / w > 1.6


def check_spec(spec):
    tl = spec.get("timeline")
    if not isinstance(tl, list) or not tl:
        raise SystemExit("spec needs a timeline")
    says = [p["say"] for p in tl if "say" in p]
    if says != [1, 2, 3, 4] or len(spec.get("captions", [])) != 4 or len(spec.get("tour_captions", [])) != 3:
        raise SystemExit("timeline needs say 1-4 in order, 4 captions and 3 tour_captions")
    return tl


def assemble(src, spec, out):
    src, out = Path(src), Path(out)
    tl = check_spec(spec)
    with tempfile.TemporaryDirectory(prefix="rgai-flat-ad3-") as tmp:
        tmp = Path(tmp)
        parts, durs, voices = [], [], []
        for k, step in enumerate(tl):
            p = tmp / ("p%02d.mp4" % k)
            if "walk" in step:
                clip = src / (step["walk"] + ".mp4")
                title = (spec["title"], spec["subtitle"]) if step.get("title") else None
                if clip.exists():
                    d = part_walk(tmp, clip, p, cap=step.get("caption"), title=title, keep=step.get("keep"))
                else:
                    d = float(step.get("seconds", 2.4))
                    v2.part_photo(tmp, src / step["fallback"], d, p, step.get("caption"), z=(1.0, 1.12), title=title)
                parts.append(p); durs.append(d); voices.append(None)
            elif "say" in step:
                i = step["say"]
                v = src / ("seg%02d.wav" % i)
                d = v2.wav_seconds(v) + v2.T + v2.LEAD
                clip = src / ("seg%02d.mp4" % i)
                alt = src / ("seg%02db.mp4" % i)
                if alt.exists():
                    # cut near the middle of the line; odd lines open on the moving camera
                    clip = two_camera(tmp, clip, alt, round(v2.wav_seconds(v) * 0.5, 2),
                                      tmp / ("two%02d.mp4" % i), b_first=bool(i % 2))
                if not alt.exists() and is_tall(clip):
                    part_talk_full(tmp, clip, d, p, spec["captions"][i - 1],
                                   room=src / ("room-%s.png" % CUTAWAY_ROOM[i]))
                else:
                    v2.part_presenter(tmp, clip, d, p, spec["captions"][i - 1])
                parts.append(p); durs.append(d); voices.append(v)
            elif "tour" in step:
                v = src / ("seg%02d.wav" % step["tour"])
                each = (v2.wav_seconds(v) + 0.6 + 2 * v2.T) / len(ROOMS)
                for j, room in enumerate(ROOMS):
                    q = tmp / ("p%02d-%d.mp4" % (k, j))
                    v2.part_photo(tmp, src / ("room-%s.png" % room), each, q, spec["tour_captions"][j],
                                  z=(1.0, 1.14) if j % 2 == 0 else (1.14, 1.0), pan=0.03 if j == 1 else 0.0)
                    parts.append(q); durs.append(each); voices.append(v if j == 0 else None)
            elif "end" in step:
                v = src / ("seg%02d.wav" % step["end"])
                d = max(4.0, v2.wav_seconds(v) + 1.2)
                v2.end_card(tmp, src / "room-hall.png", spec, d, p)
                parts.append(p); durs.append(d); voices.append(v)
            else:
                raise SystemExit("unknown timeline step %r" % step)
        video = tmp / "video.mp4"
        starts = v2.xfade_chain(parts, durs, video)
        total = v2.duration(video)
        from ad_reel_make import make_music
        bed = tmp / "music.wav"
        make_music(spec.get("music_mood", "upbeat"), total + 1, bed)
        pairs = [(v, s) for v, s in zip(voices, starts) if v is not None]
        audio = tmp / "audio.wav"
        v2.audio_timeline([v for v, _ in pairs], [s for _, s in pairs], total, bed, audio, room=True)
        v2.ff(["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-vf", GRAIN, *v2.VIDEO,
               "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)])
        return {"seconds": round(v2.duration(out), 2), "parts": [round(x, 2) for x in durs],
                "walks_used": sorted(p.name for p in src.glob("walk-*.mp4")),
                "two_camera": sorted(p.name for p in src.glob("seg0[1-4]b.mp4"))}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    print(json.dumps(assemble(a.src, json.loads(Path(a.spec).read_text()), a.out)))


if __name__ == "__main__":
    main()
