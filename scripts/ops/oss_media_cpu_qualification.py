"""One-shot synthetic-media qualification, not a production worker.

Run only on disposable development compute. No cloud credentials, customer
media, model downloads, Azure calls, publishing, or production fallback.
"""
import array
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

PINS = {
    "editing": ("kajisho5/video-editing-skill", "4512dbf5c904402354ef396b39233f12cdb8678a"),
    "ffmpeg": ("kajisho5/ffmpeg-skill", "6e452fe4f3f1d15787a02c061e4a7736bf1fa2b6"),
    "earshot": ("Leonxlnx/earshot", "613c86743cc912c1dbbbf7a8c54ac472184b5b05"),
}

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def run(argv, *, cwd=None, env=None, timeout=180, payload=None):
    result = subprocess.run(argv, cwd=cwd, env=env, input=payload,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(str(argv[:2]) + " exited " + str(result.returncode)
                           + ": " + result.stderr[-3000:].decode("utf-8", "replace")
                           + "\n" + result.stdout[-3000:].decode("utf-8", "replace"))
    return result.stdout

def fetch(name, root):
    repo, sha = PINS[name]
    dest = root / name
    run(["git", "init", "-q", str(dest)])
    run(["git", "-C", str(dest), "fetch", "--depth=1",
         "https://github.com/" + repo + ".git", sha], timeout=180)
    run(["git", "-C", str(dest), "checkout", "--detach", "-q", "FETCH_HEAD"])
    require(run(["git", "-C", str(dest), "rev-parse", "HEAD"]).decode().strip() == sha,
            "Upstream revision mismatch")
    require((dest / "LICENSE").is_file(), "Missing upstream license")
    return dest

def probe(file):
    return json.loads(run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                           "-show_streams", "-show_format", "-of", "json", str(file)],
                          timeout=20))

def sha256(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()

def tone(file, color, frequency):
    run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
         "color=c=" + color + ":s=320x240:r=24:d=2", "-f", "lavfi", "-i",
         "sine=frequency=" + str(frequency) + ":sample_rate=48000:duration=2",
         "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-c:a",
         "aac", "-shortest", str(file)], timeout=30)

def audio_frequency(file, start):
    raw = run(["ffmpeg", "-v", "error", "-nostdin", "-ss", str(start),
               "-i", str(file), "-t", "0.4", "-vn", "-ac", "1", "-ar", "48000",
               "-f", "s16le", "-"], timeout=20)
    samples = array.array("h", raw)
    if sys.byteorder != "little":
        samples.byteswap()
    require(len(samples) >= 18000, "Audio sample too short")
    require(math.sqrt(sum(x*x for x in samples) / len(samples)) > 100,
            "Audio silent")
    crossings = sum((a < 0) != (b < 0) for a, b in zip(samples, samples[1:]))
    return crossings * 48000 / (2 * len(samples))

def kajiyama(root):
    editing = fetch("editing", root)
    engine = fetch("ffmpeg", root)
    env = dict(os.environ, PYTHONPATH=str(editing / "src"))
    work = root / "work"
    (work / "in").mkdir(parents=True)
    (work / "out").mkdir()
    tone(work / "in/a.mp4", "red", 440)
    tone(work / "in/b.mp4", "blue", 880)
    source_hashes = [sha256(work / "in" / name) for name in ("a.mp4", "b.mp4")]
    request = {"schema": "video-editing/request@1", "project": {
        "id": "rgai-synthetic", "sources": [
            {"id": "a", "path": "in/a.mp4"}, {"id": "b", "path": "in/b.mp4"}],
        "operations": [
            {"id": "ta", "type": "TRIM", "input": "a", "params": {"start": 0.25, "end": 1.25}},
            {"id": "tb", "type": "TRIM", "input": "b", "params": {"start": 0.25, "end": 1.25}},
            {"id": "fa", "type": "FILL", "input": "ta", "params": {"aspect": "9:16", "width": 1080}},
            {"id": "fb", "type": "FILL", "input": "tb", "params": {"aspect": "9:16", "width": 1080}},
            {"id": "joined", "type": "CONCAT", "inputs": ["fa", "fb"],
             "params": {"width": 1080, "height": 1920, "fps": 24}}],
        "outputs": [{"id": "final", "operation": "joined", "path": "out/final.mp4"}]},
        "options": {"timeout_seconds": 90, "overwrite": False, "reuse": False}}
    payload = json.dumps(request, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
    start = time.monotonic()
    receipt = json.loads(run([sys.executable, "-m", "video_editing_skill", "run",
                              "-", "--json", "--workspace", str(work),
                              "--allowed-input", str(work / "in"),
                              "--ffmpeg-skill-dir", str(engine)],
                             env=env, payload=payload, timeout=300))
    elapsed = time.monotonic() - start
    require(receipt.get("ok") is True and receipt.get("status") == "completed",
            "Upstream execution not completed")
    require(receipt.get("request_sha256") == hashlib.sha256(payload).hexdigest(),
            "Upstream request identity mismatch")
    require(receipt.get("skill", {}).get("version") == "0.10.5", "Unexpected editing version")
    output = work / "out/final.mp4"
    require(output.is_file() and not output.is_symlink() and
            0 < output.stat().st_size <= 50*1024*1024, "Unsafe or missing output")
    data = probe(output)
    video = [x for x in data["streams"] if x["codec_type"] == "video"]
    audio = [x for x in data["streams"] if x["codec_type"] == "audio"]
    require(len(data["streams"]) == 2 and len(video) == len(audio) == 1, "Wrong stream layout")
    v, a = video[0], audio[0]
    require((v["width"], v["height"], v["codec_name"], v["pix_fmt"], a["codec_name"])
            == (1080, 1920, "h264", "yuv420p", "aac"), "Wrong export format")
    from fractions import Fraction
    require(Fraction(v["avg_frame_rate"]) == 24, "Wrong frame rate")
    require(abs(float(data["format"]["duration"]) - 2) <= 0.15, "Wrong duration")
    frequencies = [audio_frequency(output, 0.25), audio_frequency(output, 1.25)]
    require(abs(frequencies[0]-440) < 45 and abs(frequencies[1]-880) < 60,
            "Audio lost or clip order incorrect")
    require(source_hashes == [sha256(work / "in" / name) for name in ("a.mp4", "b.mp4")],
            "Source modified")
    return {"engine": "kajiyama", "status": "PASS", "elapsed_seconds": round(elapsed, 3),
            "output_sha256": sha256(output), "bytes": output.stat().st_size,
            "audio_hz": frequencies, "duration": data["format"]["duration"],
            "pins": [PINS["editing"][1], PINS["ffmpeg"][1]]}

def earshot(root):
    source = fetch("earshot", root)
    venv = root / "venv"
    run([sys.executable, "-m", "venv", str(venv)])
    py = str(venv / "bin/python")
    # Install only the upstream base package, never listen/LLM extras.
    run([py, "-m", "pip", "install", "--no-input", str(source)], timeout=360)
    output = root / "whoosh.wav"
    start = time.monotonic()
    run([str(venv / "bin/earshot"), "--threads", "2", "sfx", "render",
         "whoosh_fast/crisp", "-o", str(output), "--seed", "42",
         "--dur", "0.8", "--peak", "-6", "--sr", "48000"], timeout=180)
    elapsed = time.monotonic() - start
    require(output.is_file() and not output.is_symlink() and
            0 < output.stat().st_size < 5*1024*1024, "Missing or unsafe sound")
    data = probe(output)
    stream = data["streams"][0]
    require(len(data["streams"]) == 1 and stream["codec_type"] == "audio"
            and int(stream["sample_rate"]) == 48000, "Wrong sound format")
    require(abs(float(data["format"]["duration"]) - 0.8) <= 0.05, "Wrong sound duration")
    raw = run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(output),
               "-ac", "1", "-f", "s16le", "-"], timeout=20)
    samples = array.array("h", raw)
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(abs(x) for x in samples)
    require(100 < peak < 32767, "Silent or clipped sound")
    return {"engine": "earshot", "status": "PASS", "elapsed_seconds": round(elapsed, 3),
            "sha256": sha256(output), "bytes": output.stat().st_size,
            "peak_pcm16": peak, "pin": PINS["earshot"][1]}

if __name__ == "__main__":
    require(len(sys.argv) == 2 and sys.argv[1] in ("kajiyama", "earshot"),
            "Expected kajiyama or earshot")
    with tempfile.TemporaryDirectory(prefix="rgai-oss-cpu-") as tmp:
        print(json.dumps(globals()[sys.argv[1]](Path(tmp)), sort_keys=True))
