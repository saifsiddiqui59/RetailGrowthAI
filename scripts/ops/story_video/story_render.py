#!/usr/bin/env python3
"""Cartoon story video for the Long video tab (CPU only, no GPU anywhere).

The Creative Director story mode (scripts/ops/creative_director_story.py)
writes a Hindi cartoon script; the retailer reads and edits it in the app;
this turns the approved script into a vertical 1080x1920 MP4:

  voices  Kokoro (kokoro-onnx, CPU) Hindi voices per character
  frames  2D cairo puppets and sets (engine.py, sets.py, catlib.py), or the
          3D cartoon look (three_render.py, three_d/) with --look 3d
  audio   synthesised music + SFX + dialogue with ducking (audio2.py)
  end     a 4-second end card with the shop's own photo and name

Commands:
  review  --story S --out J          story JSON -> the reviewable script the app stores
  render  --script J --photo P --out MP4 [--shop-name N] [--work D] [--workers N]
  sample  --out-dir D                offline sample (no model) for tests

Env: RGAI_KOKORO_DIR (kokoro-v1.0.onnx, voices-v1.0.bin), RGAI_STORY_FONT
(Baloo 2, OFL), RGAI_STORY_WORK (scratch). Prints counts and timings only.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

W, H, FPS = 1080, 1920, 30
END_SECONDS = 4.0
# Character -> (Kokoro voice, semitones, speed); 'all' is a small chorus.
VOICE = {
    "sheru": ("hm_omega", 0, 1.0), "mishti": ("hf_alpha", 2, 1.0), "chiku": ("hm_psi", 4, 1.08),
    "grey": ("hm_psi", -2, 1.0), "black": ("hm_omega", 3, 1.0), "tux": ("hm_psi", -5, 0.85),
    "fluffy": ("hm_omega", -4, 0.92), "aunty": ("hf_beta", -1, 1.1), "host": ("hm_psi", 1, 1.1),
}
CHORUS = ["grey", "black", "fluffy", "chiku"]
NARRATOR = "narrator"
# Human voice types (owner 2026-12-12: child and other voices). Kokoro has two
# Hindi female and two male voices; pitch (semitones) and tempo make the ages.
# CPU only, no extra download.
VOICE_TYPES = {
    "boy": ("hm_psi", 5, 1.08), "girl": ("hf_alpha", 4, 1.08),
    "teen_boy": ("hm_psi", 2, 1.04), "teen_girl": ("hf_alpha", 2, 1.04),
    "man": ("hm_omega", 0, 1.0), "man_deep": ("hm_psi", -2, 0.96),
    "woman": ("hf_alpha", 0, 1.0), "woman_warm": ("hf_beta", -1, 0.98),
    "old_man": ("hm_omega", -3, 0.88), "old_woman": ("hf_beta", -2, 0.9),
}
# Characters who share a voice type are nudged apart so no two sound the same.
VOICE_NUDGE = (0, 1, -1, 2, -2)


def voice_plan(appearances):
    """slot -> (kokoro voice, semitones, speed) for every human character."""
    out, seen = {}, {}
    for slot in sorted(appearances):
        a = appearances[slot] or {}
        vt = a.get("voice_type")
        if a.get("species") != "human" or vt not in VOICE_TYPES:
            continue
        n = seen.get(vt, 0)
        seen[vt] = n + 1
        voice, pitch, speed = VOICE_TYPES[vt]
        out[slot] = (voice, pitch + VOICE_NUDGE[n % len(VOICE_NUDGE)], speed)
    return out
REVIEW_SCHEMA = "retailgrowthai.long_video_story.v1"


class RenderError(RuntimeError):
    pass


# ------------------------------------------------------------------ review format
def to_review(story):
    """Story JSON -> what the app stores and shows: one part per scene, each
    beat a line (spoken text in 'say'; silent beats have say "")."""
    parts, beats_n, words = [], 0, 0
    for i, sc in enumerate(story["scenes"], 1):
        lines = []
        for bt in sc.get("beats", []):
            lines.append({"speaker": bt["speaker"], "say": bt["line"], "emotion": bt["emotion"],
                          "camera": bt["camera"], "action": bt["action"], "seconds": bt["seconds"],
                          "fx": bt["fx"], "sfx": bt["sfx"], "move": bt.get("move", "none"),
                          "subject": bt.get("subject", "")})
            words += len(bt["line"].split())
        beats_n += len(lines)
        parts.append({"index": i, "hook": sc["title"], "title": sc["title"], "set": sc["set"], "music": sc["music"],
                      "summary": sc.get("summary", ""), "cast": sc["cast"], "scenes": len(lines), "cta": "",
                      **({"target_seconds": sc["target_seconds"]} if sc.get("target_seconds") else {}),
                      "lines": lines})
    import creative_director_story as cds
    cast = {}
    for k, v in story["brief"]["cast"].items():
        cast[k] = {"name": v["name"], "role": v.get("role", "")}
        appearance = cds.character_appearance(v.get("appearance"), k)
        if appearance is not None:
            cast[k]["appearance"] = appearance
        if v.get("sheet"):
            cast[k]["sheet"] = cds.character_sheet(v["sheet"])
    extra = {k: story[k] for k in ("writer", "refrain", "moral", "narrator") if story.get(k)}
    return {"kind": "story", "schema": REVIEW_SCHEMA, "title": story.get("title", ""), **extra,
            "logline": story.get("logline", ""), "cast": cast, "parts": parts, "scenes": beats_n, "words": words,
            "usd": round(float((story.get("usage") or {}).get("usd") or 0), 6),
            **({"quality": story["quality"]} if story.get("quality") else {})}


def from_review(doc):
    """The approved (maybe edited) script -> a story the renderer draws. Every
    scene goes back through the story writer's own checks, so an edited line
    that is not Hindi (Devanagari) or names an unknown character is dropped
    to a silent beat instead of reaching the renderer."""
    import creative_director_story as cds
    if not isinstance(doc, dict) or doc.get("kind") != "story" or not isinstance(doc.get("parts"), list) \
            or not 1 <= len(doc["parts"]) <= 16:
        raise RenderError("STORY_INVALID")
    source_cast = doc.get("cast")
    if not isinstance(source_cast, dict):
        raise RenderError("STORY_INVALID")
    cast = {k: v for k, v in source_cast.items() if k in cds.CAST_LIBRARY and isinstance(v, dict)}
    if not cast:
        raise RenderError("STORY_INVALID")
    scenes = []
    for part in doc["parts"]:
        sc_cast = [k for k in (part.get("cast") or []) if k in cast] or list(cast)[:2]
        sc = {"title": cds.clean(part.get("title") or part.get("hook"), 40) or "सीन",
              "set": part.get("set") if part.get("set") in cds.SETS else "room",
              "music": part.get("music") if part.get("music") in cds.MUSIC else "theme",
              "summary": cds.clean(part.get("summary"), 400), "cast": sc_cast}
        raw = {"beats": [{"speaker": x.get("speaker") or "", "line": x.get("say") or "", "emotion": x.get("emotion"),
                          "camera": x.get("camera"), "action": x.get("action"), "seconds": x.get("seconds") or 2,
                          "fx": x.get("fx") or [], "sfx": x.get("sfx") or [],
                          "move": x.get("move") or "none", "subject": x.get("subject") or ""}
                         for x in (part.get("lines") or [])[:60] if isinstance(x, dict)]}
        try:
            sc["beats"] = cds.build_beats(raw, sc)
        except cds.StoryError:
            raise RenderError("STORY_SCENE_INVALID") from None
        scenes.append(sc)
    validated_cast = {}
    for k, v in cast.items():
        appearance = cds.character_appearance(v.get("appearance"), k)
        if "appearance" in v and appearance is None:
            raise RenderError("STORY_APPEARANCE_INVALID")
        validated_cast[k] = {"name": cds.clean(v.get("name"), 40), "role": cds.clean(v.get("role"), 200),
                             "look": cds.CAST_LIBRARY[k]}
        if appearance is not None:
            validated_cast[k]["appearance"] = appearance
            validated_cast[k]["look"] = ", ".join(x for key, x in appearance.items() if key != "voice_type")
        if v.get("sheet"):
            validated_cast[k]["sheet"] = cds.character_sheet(v["sheet"])
    story = {"schema": cds.SCHEMA, "title": cds.clean(doc.get("title"), 80), "scenes": scenes,
             "brief": {"cast": validated_cast}}
    narrator = doc.get("narrator") if isinstance(doc.get("narrator"), dict) else {}
    if doc.get("writer") == "narrator" or any(bt["speaker"] == NARRATOR for sc in scenes for bt in sc["beats"]):
        vt = narrator.get("voice_type")
        story["narrator"] = {"voice_type": vt if vt in cds.NARRATOR_VOICES else "woman_warm"}
    return story


# ------------------------------------------------------------------ voices
def kokoro():
    from kokoro_onnx import Kokoro
    d = Path(os.environ.get("RGAI_KOKORO_DIR", "/opt/kokoro"))
    return Kokoro(str(d / "kokoro-v1.0.onnx"), str(d / "voices-v1.0.bin"))


# Words the Hindi voice misreads, written the way it says them right. The
# subtitle keeps the script's spelling. (DEV 2026-12-14: "मैम" came out as "मैं".)
SPEECH_FIXES = ((re.compile(r"मैम(?![\u0900-\u097f])"), "मैडम"), (re.compile(r"मेम(?=\s*(?:जी|,|!|\?|।|$))"), "मैडम"))


def speech_text(text):
    for pat, repl in SPEECH_FIXES:
        text = pat.sub(repl, text)
    return text


def synth(k, spk, text, sing, out, appearance=None, planned=None):
    import soundfile as sf
    voice, pitch, speed = VOICE.get(spk, VOICE["sheru"])
    if planned:
        voice, pitch, speed = planned
    elif appearance and appearance.get("voice") in ("male", "female"):
        if appearance["voice"] == "female":
            voice = "hf_beta" if spk in ("aunty", "chiku", "tux") else "hf_alpha"
        else:
            voice = "hm_psi" if spk in ("grey", "host", "chiku", "mishti") else "hm_omega"
    if sing:
        speed *= 0.85
    s, sr = k.create(speech_text(text), voice=voice, speed=speed, lang="hi")
    raw = out + ".raw.wav"
    sf.write(raw, s, sr)
    r = 2 ** (pitch / 12)
    af = (f"asetrate={int(sr * r)},aresample=44100,atempo={1 / r:.4f}," if pitch else "aresample=44100,")
    if sing:
        af += "vibrato=f=5.5:d=0.6,"
    af += ("silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
           "silenceremove=start_periods=1:start_threshold=-45dB,areverse")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", raw, "-af", af, "-ac", "1", out],
                   check=True)
    os.remove(raw)


def envelope(path):
    import numpy as np
    import soundfile as sf
    y, sr = sf.read(path)
    hop = sr // FPS
    n = len(y) // hop + 1
    e = np.array([np.sqrt(np.mean(y[i * hop:(i + 1) * hop] ** 2) + 1e-12) for i in range(n)])
    e = np.clip(e / (np.percentile(e, 95) + 1e-9), 0, 1)
    return np.convolve(e, [0.25, 0.5, 0.25], mode="same")


def make_voices(story_scenes, k=None, progress=lambda *args: None, narrator=None):
    import numpy as np
    import soundfile as sf
    import engine
    os.makedirs(engine.VO, exist_ok=True)
    k = k or kokoro()
    durs = {}
    lines = engine.all_lines(story_scenes)
    appearances = {slot: actor.get("st", {}).get("appearance")
                   for scene in story_scenes for slot, actor in scene.cast.items()}
    if narrator:
        # The storyteller takes part in voice planning so no character sounds like them.
        appearances[NARRATOR] = {"species": "human", "voice_type": narrator.get("voice_type") or "woman_warm"}
    planned = voice_plan(appearances)
    progress("voices", 0, len(lines))
    for i, (spk, text, sing) in enumerate(lines, 1):
        lid = engine.line_id(spk, text)
        out = f"{engine.VO}/{lid}.wav"
        if not os.path.exists(out):
            if spk == "all":
                parts = []
                for s2 in CHORUS:
                    p = f"{engine.VO}/{lid}_{s2}.wav"
                    synth(k, s2, text, False, p)
                    parts.append(p)
                inputs = sum([["-i", p] for p in parts], [])
                delays = ";".join(f"[{i}]adelay={i * 40}|{i * 40}[a{i}]" for i in range(len(parts)))
                mix = "".join(f"[a{i}]" for i in range(len(parts)))
                subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex",
                                f"{delays};{mix}amix=inputs={len(parts)}:normalize=0,volume=0.6", "-ac", "1", out],
                               check=True)
                for p in parts:
                    os.remove(p)
            else:
                synth(k, spk, text, sing, out, appearances.get(spk), planned.get(spk))
        y, sr = sf.read(out)
        durs[lid] = round(len(y) / sr, 3)
        np.save(f"{engine.VO}/{lid}.env.npy", envelope(out))
        progress("voices", i, len(lines))
    with open(f"{engine.VO}/durations.json", "w") as fh:
        json.dump(durs, fh)
    return {"lines": len(lines), "speech_seconds": round(sum(durs.values()), 1)}


# ------------------------------------------------------------------ frames
_TL = _S = None


def _init(path):
    global _TL, _S
    import director
    import engine
    _S, _ = director.build(path)
    _TL = engine.Timeline(_S)


def _frame(i):
    import engine
    s = engine.frame(_TL, _S, i / FPS)
    s.flush()
    return bytes(s.get_data())


def end_card(photo, shop_name, out_png):
    """The shop's own photo, its name and a short Hindi call to action."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
    font_path = os.environ.get("RGAI_STORY_FONT", "/usr/share/fonts/truetype/baloo2/Baloo2.ttf")
    with Image.open(photo) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        bg = ImageOps.fit(im, (W, H)).filter(ImageFilter.GaussianBlur(28))
        fg = ImageOps.contain(im, (W - 160, int(H * 0.55)))
    card = Image.blend(bg, Image.new("RGB", (W, H), (20, 12, 30)), 0.45)
    card.paste(fg, ((W - fg.width) // 2, 260))
    d = ImageDraw.Draw(card)

    def put(text, y, size, fill):
        try:
            f = ImageFont.truetype(font_path, size, layout_engine=ImageFont.Layout.RAQM)
        except OSError:
            f = ImageFont.load_default()
        tw = d.textlength(text, font=f)
        d.text(((W - tw) / 2, y), text, font=f, fill=fill, stroke_width=4, stroke_fill=(0, 0, 0))
    y = 260 + fg.height + 80
    if shop_name:
        put(shop_name[:40], y, 92, (255, 214, 102))
        y += 130
    put("आज ही आइए!", y, 84, (255, 255, 255))
    card.save(out_png)


def render(script_doc, photo, out, *, shop_name="", work=None, workers=None, progress=lambda *args: None, look="2d"):
    """Approved script -> MP4 (story + end card). Returns numbers only. `look`
    picks who draws the frames (2D cairo puppets or 3D cartoon); all else is shared."""
    draw_init, draw_frame = _init, _frame
    if look == "3d":
        import three_render
        draw_init, draw_frame = three_render.init, three_render.frame
    started = time.time()
    work = Path(work or os.environ.get("RGAI_STORY_WORK", "/tmp/rgai-story"))
    work.mkdir(parents=True, exist_ok=True)
    os.environ["RGAI_STORY_WORK"] = str(work)
    progress("preparing")
    story = from_review(script_doc)
    spath = work / "story.json"
    spath.write_text(json.dumps(story, ensure_ascii=False))
    import director
    import engine
    engine.VO = str(work / "vo")
    scenes, _ = director.build(str(spath))
    voices = make_voices(scenes, progress=progress, narrator=story.get("narrator"))
    progress("music")
    tl = engine.Timeline(scenes)
    tl.export(str(work / "timeline.json"))
    env = dict(os.environ, RGAI_STORY_WORK=str(work))
    subprocess.run([sys.executable, str(HERE / "audio2.py"), str(work / "timeline.json"), str(work / "mix.wav")],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    n = int(tl.total * FPS)
    progress("animating", 0, n, 0, n // FPS)
    vid = work / "story.video.mp4"
    ff = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr0",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium",
                           "-crf", "21", "-pix_fmt", "yuv420p", str(vid)], stdin=subprocess.PIPE)
    from multiprocessing import Pool
    with Pool(workers or max(1, os.cpu_count() or 1), initializer=draw_init, initargs=(str(spath),)) as pool:
        for i, b in enumerate(pool.imap(draw_frame, range(n), chunksize=16), 1):
            ff.stdin.write(b)
            if i % FPS == 0 or i == n:
                progress("animating", i, n, i // FPS, n // FPS)
    ff.stdin.close()
    if ff.wait() != 0:
        raise RenderError("FRAMES_FAILED")
    progress("assembling", n, n, n // FPS, n // FPS)
    if photo is None:
        total = n / FPS
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(vid), "-i", str(work / "mix.wav"),
            "-filter_complex",
            f"[1:a]apad,atrim=0:{total:.3f},afade=t=out:st={max(0.0, total - 1):.3f}:d=1,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[a]",
            "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
            "-ar", "44100", "-movflags", "+faststart", str(out)], check=True)
    else:
        card = work / "end.png"
        end_card(photo, shop_name, card)
        total = tl.total + END_SECONDS
        # Story + end card in one pass; the mix fades out under the end card.
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(vid), "-loop", "1", "-framerate", str(FPS),
            "-t", str(END_SECONDS), "-i", str(card), "-i", str(work / "mix.wav"),
            "-filter_complex",
            f"[1:v]format=yuv420p,fade=t=in:st=0:d=0.4[e];[0:v][e]concat=n=2:v=1:a=0[v];"
            f"[2:a]apad,atrim=0:{total:.3f},afade=t=out:st={max(0.0, total - 2.5):.3f}:d=2.5,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[a]",
            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-maxrate", "4M",
            "-bufsize", "8M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
            "-movflags", "+faststart", str(out)], check=True)
    return {"scenes": len(scenes), "frames": n + (int(END_SECONDS * FPS) if photo is not None else 0), "seconds": round(total, 1), **voices,
            "render_seconds": round(time.time() - started, 1), "bytes": Path(out).stat().st_size}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    rv = sub.add_parser("review")
    rv.add_argument("--story", required=True)
    rv.add_argument("--out", required=True)
    r = sub.add_parser("render")
    r.add_argument("--script", required=True)
    r.add_argument("--photo")
    r.add_argument("--out", required=True)
    r.add_argument("--shop-name", default="")
    r.add_argument("--work")
    r.add_argument("--workers", type=int)
    r.add_argument("--claim")
    r.add_argument("--look", choices=["2d", "3d"], help="default: the look saved with the approved script, else 2d")
    s = sub.add_parser("sample")
    s.add_argument("--out-dir", required=True)
    a = p.parse_args(argv)
    if a.cmd == "review":
        doc = to_review(json.loads(Path(a.story).read_text(encoding="utf-8")))
        Path(a.out).write_text(json.dumps(doc, ensure_ascii=False))
        print(json.dumps({"parts": len(doc["parts"]), "scenes": doc["scenes"]}))
        return 0
    if a.cmd == "sample":
        import creative_director_story as cds
        out = Path(a.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "review.json").write_text(json.dumps(to_review(cds.sample_story()), ensure_ascii=False))
        print(json.dumps({"review": str(out / "review.json")}))
        return 0
    doc = json.loads(Path(a.script).read_text(encoding="utf-8"))
    look = a.look or ("3d" if (doc.get("options") or {}).get("look") == "3d" else "2d")
    doc = doc.get("script", doc)  # accepts long_video_for_reel's answer as is
    report = lambda *args: None
    if a.claim:
        from ad_reel_queue import progress_reporter
        report = progress_reporter(json.loads(Path(a.claim).read_text()), "render")
    print(json.dumps(render(doc, a.photo, a.out, shop_name=a.shop_name[:40], work=a.work, workers=a.workers, progress=report, look=look)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RenderError as exc:
        print("STORY_RENDER_ERROR: " + str(exc), file=sys.stderr)
        sys.exit(3)
