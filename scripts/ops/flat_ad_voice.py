#!/usr/bin/env python3
"""Voice the flat ad script with a commercially licensed TTS (CPU).

Owner feedback 2026-12-07 on v1: "audio quality is bad". Engines:
  parler   ai4bharat/indic-parler-tts (Apache 2.0): Indian English speaker
           "Thoma", fixed seed per line for one consistent voice. Default.
  kokoro   hexgrad/Kokoro-82M (Apache 2.0): American English "am_michael".
  omnivoice the v1 voice (CC-BY-NC weights: pilot only).
Each line -> segNN.wav (mono, the model's own rate, peak-normalised to
-1 dBFS, 80 ms of silence trimmed/padded at both ends) + an MP3 preview.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

PARLER_REPO = "ai4bharat/indic-parler-tts"
PARLER_DESCRIPTION = ("Thoma speaks in a warm, confident and friendly voice at a moderate pace, "
                      "like a real-estate presenter. Very clear, close-sounding, very high quality "
                      "recording with no background noise.")
KOKORO_VOICE = "am_michael"
LICENCES = {"parler": "Apache-2.0", "kokoro": "Apache-2.0", "omnivoice": "CC-BY-NC (pilot only)"}


def tidy(audio, rate, pad_s=0.08, floor_db=-45.0):
    """Trim leading/trailing silence, add a short pad, peak-normalise to -1 dBFS."""
    a = np.asarray(audio, dtype=np.float32).reshape(-1)
    if a.size == 0:
        raise ValueError("empty audio")
    thr = 10 ** (floor_db / 20) * max(1e-6, float(np.max(np.abs(a))))
    idx = np.where(np.abs(a) > thr)[0]
    if idx.size:
        a = a[idx[0]:idx[-1] + 1]
    pad = np.zeros(int(pad_s * rate), dtype=np.float32)
    a = np.concatenate([pad, a, pad])
    peak = float(np.max(np.abs(a)))
    if peak > 0:
        a = a * (10 ** (-1 / 20) / peak)
    return a


def write_wav(path, a, rate):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())


def parler_synth():
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer
    torch.set_num_threads(max(1, __import__("os").cpu_count() or 1))
    model = ParlerTTSForConditionalGeneration.from_pretrained(PARLER_REPO)
    tok = AutoTokenizer.from_pretrained(PARLER_REPO)
    dtok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
    desc = dtok(PARLER_DESCRIPTION, return_tensors="pt")

    def synth(text, i):
        torch.manual_seed(1234)  # same seed every line -> one consistent voice
        p = tok(text, return_tensors="pt")
        with torch.no_grad():
            gen = model.generate(input_ids=desc.input_ids, attention_mask=desc.attention_mask,
                                 prompt_input_ids=p.input_ids, prompt_attention_mask=p.attention_mask,
                                 do_sample=True, temperature=0.8)
        return gen.cpu().numpy().squeeze(), model.config.sampling_rate
    return synth


def kokoro_synth(speed=1.0):
    from kokoro import KPipeline
    pipe = KPipeline(lang_code="a")

    def synth(text, i):
        parts = [audio for _, _, audio in pipe(text, voice=KOKORO_VOICE, speed=speed)]
        return np.concatenate([np.asarray(p, dtype=np.float32) for p in parts]), 24000
    return synth


def omnivoice_synth(voice="male"):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ad_reel_make import load_synth
    s = load_synth(voice)

    def synth(text, i):
        audios, rate = s([text])
        return audios[0], rate
    return synth


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--engine", choices=sorted(LICENCES), default="parler")
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True, type=Path)
    # Kokoro at 1.0 read the v2 script in 69.5 s; 1.1 brings it to about 63 s.
    p.add_argument("--speed", type=float, default=1.1, help="kokoro only, 0.8-1.3")
    a = p.parse_args(argv)
    lines = json.loads(Path(a.spec).read_text())["lines"]
    if not 1 <= len(lines) <= 8 or not all(5 <= len(x) <= 400 for x in lines):
        raise SystemExit("spec needs 1-8 lines of 5-400 characters")
    if not 0.8 <= a.speed <= 1.3:
        raise SystemExit("--speed must be 0.8-1.3")
    synth = (kokoro_synth(a.speed) if a.engine == "kokoro" else
             {"parler": parler_synth, "omnivoice": omnivoice_synth}[a.engine]())
    a.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, text in enumerate(lines, 1):
        audio, rate = synth(text, i)
        audio = tidy(audio, rate)
        path = a.out / ("seg%02d.wav" % i)
        write_wav(path, audio, rate)
        rows.append({"file": path.name, "seconds": round(len(audio) / rate, 2), "rate": int(rate)})
    lst = a.out / "list.txt"
    lst.write_text("".join("file '%s'\n" % (a.out / r["file"]).resolve() for r in rows))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-ac", "1", "-b:a", "96k", str(a.out / ("preview-%s.mp3" % a.engine))], check=True)
    lst.unlink()
    print(json.dumps({"engine": a.engine, "licence": LICENCES[a.engine], "lines": rows,
                      "presenter_seconds": round(sum(r["seconds"] for r in rows[:4]), 1),
                      "total_seconds": round(sum(r["seconds"] for r in rows), 1)}, indent=2))


if __name__ == "__main__":
    main()
