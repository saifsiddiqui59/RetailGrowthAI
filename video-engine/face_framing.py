"""OSS-06 face-aware 9:16 framing for reviewed private previews (local CPU only).

Detector: YuNet (MIT), OpenCV FaceDetectorYN, pinned by SHA-256. Boxes only:
no landmarks kept, no embeddings, no identity or emotion inference, nothing
stored except the per-sample crop centre. When faces are not reliably found the
plan is REFUSED; centre crop happens only if the reviewer chose it explicitly.
"""
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # run with python -I as a CLI
from kajiyama_runner import canonical_sha, fingerprint  # noqa: E402

MODEL_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
MODEL_SOURCE = ("https://huggingface.co/opencv/face_detection_yunet/resolve/"
                "3cc26e7f1014a5ee5d74a42acee58bafc9d0a310/face_detection_yunet_2023mar.onnx")
SAMPLE_FPS = 4
DECODE_W = 640
MAX_KEYFRAMES = 61


class FramingError(ValueError):
    pass


class NoReliableFace(FramingError):
    pass


def _require(ok, msg, exc=FramingError):
    if not ok:
        raise exc(msg)


def load_detector(model_path):
    p = Path(model_path)
    _require(p.is_absolute() and p.is_file() and not p.is_symlink(), "Trusted model path required")
    _require(hashlib.sha256(p.read_bytes()).hexdigest() == MODEL_SHA256, "Face model digest mismatch")
    import cv2  # local CPU only; installed from the hash-locked requirements file
    return cv2.FaceDetectorYN.create(str(p), "", (320, 320), 0.8, 0.3, 50)


def sample_faces(video, start_ms, end_ms, model_path, *, ffmpeg="ffmpeg", src_w, src_h):
    """Largest face per sample, as normalised centre/width; None when no face."""
    _require(all(type(x) is int for x in (start_ms, end_ms, src_w, src_h)) and 0 <= start_ms < end_ms
             and end_ms - start_ms <= 60000 and src_w > 0 and src_h > 0, "Invalid sampling window")
    det = load_detector(model_path)
    h = round(src_h * DECODE_W / src_w / 2) * 2
    det.setInputSize((DECODE_W, h))
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-ss", f"{start_ms/1000:.3f}", "-t", f"{(end_ms-start_ms)/1000:.3f}",
           "-i", str(video), "-an", "-vf", f"fps={SAMPLE_FPS},scale={DECODE_W}:{h}", "-pix_fmt", "bgr24",
           "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, timeout=180, check=True).stdout
    import numpy as np
    size = DECODE_W * h * 3
    _require(len(raw) % size == 0 and 0 < len(raw) // size <= 60 * SAMPLE_FPS + 1, "Unexpected decode size")
    samples = []
    for i in range(len(raw) // size):
        frame = np.frombuffer(raw, np.uint8, size, i * size).reshape(h, DECODE_W, 3)
        _, faces = det.detect(frame)
        t = round(i * 1000 / SAMPLE_FPS)
        if faces is None or len(faces) == 0:
            samples.append({"t_ms": t, "cx": None})
            continue
        x, _, w, _ = max(faces, key=lambda f: f[2] * f[3])[:4]
        samples.append({"t_ms": t, "cx": round(float(x + w / 2) / DECODE_W, 4), "w": round(float(w) / DECODE_W, 4)})
    return samples


def plan_crop(src_w, src_h, samples, *, min_coverage=0.6, max_pan_per_s=0.25, dead_zone=0.04):
    """Smoothed 9:16 crop track. Refuses (no silent centre fallback) on weak coverage."""
    _require(type(src_w) is int and type(src_h) is int and src_w > 0 and src_h > 0, "Invalid source size")
    crop_w = int(src_h * 9 / 16) // 2 * 2
    _require(crop_w < src_w, "Source is not wider than 9:16; no reframing needed")
    _require(isinstance(samples, list) and 1 <= len(samples) <= 60 * SAMPLE_FPS + 1, "Invalid samples")
    for s in samples:
        _require(type(s.get("t_ms")) is int and (s["cx"] is None or (isinstance(s["cx"], float)
                 and 0 <= s["cx"] <= 1)), "Invalid sample")
    hits = [s["cx"] for s in samples if s["cx"] is not None]
    coverage = len(hits) / len(samples)
    _require(coverage >= min_coverage, f"Face found in {coverage:.0%} of samples; choose centre crop explicitly",
             NoReliableFace)
    # Hold the last seen face through short misses (first miss uses the first hit).
    targets, last = [], hits[0]
    for s in samples:
        last = s["cx"] if s["cx"] is not None else last
        targets.append(last * src_w)
    step = max_pan_per_s * src_w / SAMPLE_FPS
    x = targets[0]
    track = []
    for target in targets:
        if abs(target - x) > dead_zone * src_w:
            x += max(-step, min(step, target - x))
        track.append(x)
    left = [int(min(max(c - crop_w / 2, 0), src_w - crop_w)) // 2 * 2 for c in track]
    stride = max(1, math.ceil(len(left) / (MAX_KEYFRAMES - 1)))
    idx = sorted(set(list(range(0, len(left), stride)) + [len(left) - 1]))
    keyframes = [[samples[i]["t_ms"], left[i]] for i in idx]
    plan = {"version": "feature7_face_track_plan_v1", "crop_w": crop_w, "crop_h": src_h // 2 * 2,
            "src_w": src_w, "src_h": src_h, "keyframes": keyframes, "coverage": round(coverage, 4),
            "model_sha256": MODEL_SHA256, "identity_inference": False}
    return {**plan, "plan_sha256": canonical_sha(plan)}


def crop_x_expr(keyframes):
    """Piecewise-linear crop x(t) built only from integers (no caller text)."""
    _require(1 <= len(keyframes) <= MAX_KEYFRAMES and all(type(a) is int and type(b) is int and b >= 0
             for a, b in keyframes), "Invalid keyframes")
    expr = str(keyframes[-1][1])
    for (t0, x0), (t1, x1) in reversed(list(zip(keyframes, keyframes[1:]))):
        _require(t1 > t0, "Unordered keyframes")
        a, b = t0 / 1000, t1 / 1000
        expr = f"if(lt(t,{b:.3f}),{x0}+({x1-x0})*(t-{a:.3f})/{b-a:.3f},{expr})"
    return expr


def render_framed(source, start_ms, end_ms, plan, out, *, ffmpeg="ffmpeg"):
    body = {k: v for k, v in plan.items() if k != "plan_sha256"}
    _require(canonical_sha(body) == plan.get("plan_sha256") and plan.get("model_sha256") == MODEL_SHA256,
             "Tampered framing plan")
    vf = (f"crop={plan['crop_w']}:{plan['crop_h']}:'{crop_x_expr(plan['keyframes'])}':0,"
          "scale=1080:1920:flags=lanczos,fps=24,setsar=1")
    subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-ss", f"{start_ms/1000:.3f}", "-t",
                    f"{(end_ms-start_ms)/1000:.3f}", "-i", str(source), "-vf", vf, "-map", "0:v:0", "-map", "0:a:0",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-threads", "2",
                    "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-movflags", "+faststart", str(out)],
                   capture_output=True, timeout=300, check=True)
    return fingerprint(Path(out))


def frame_reviewed_clip(*, source, start_ms, end_ms, model_path, out, ffmpeg="ffmpeg", ffprobe="ffprobe"):
    """Detect -> plan -> render. Raises NoReliableFace rather than guessing."""
    info = json.loads(subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                      "stream=width,height", "-of", "json", str(source)],
                                     capture_output=True, timeout=30, check=True).stdout)["streams"][0]
    w, h = int(info["width"]), int(info["height"])
    samples = sample_faces(source, start_ms, end_ms, model_path, ffmpeg=ffmpeg, src_w=w, src_h=h)
    plan = plan_crop(w, h, samples)
    size, digest = render_framed(source, start_ms, end_ms, plan, out, ffmpeg=ffmpeg)
    return {"plan": plan, "bytes": size, "sha256": digest}


def center_plan(src_w, src_h):
    """Fixed centre 9:16 crop, used only when the caller labels the result CENTER."""
    crop_w = int(src_h * 9 / 16) // 2 * 2
    _require(crop_w < src_w, "Source is not wider than 9:16; no reframing needed")
    plan = {"version": "feature7_face_track_plan_v1", "crop_w": crop_w, "crop_h": src_h // 2 * 2,
            "src_w": src_w, "src_h": src_h, "keyframes": [[0, (src_w - crop_w) // 4 * 2]], "coverage": 0.0,
            "model_sha256": MODEL_SHA256, "identity_inference": False}
    return {**plan, "plan_sha256": canonical_sha(plan)}


def frame_preview(*, source, start_ms, end_ms, model_path, out, ffmpeg="ffmpeg", ffprobe="ffprobe"):
    """Auto preview for a private Short: follow the face, else a labelled centre crop.
    Portrait or square sources (not wider than 9:16) are scaled/padded, never cropped."""
    info = json.loads(subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                      "stream=width,height", "-of", "json", str(source)],
                                     capture_output=True, timeout=30, check=True).stdout)["streams"][0]
    w, h = int(info["width"]), int(info["height"])
    if int(h * 9 / 16) // 2 * 2 >= w:
        vf = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps=24,setsar=1"
        subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-ss", f"{start_ms/1000:.3f}", "-t",
                        f"{(end_ms-start_ms)/1000:.3f}", "-i", str(source), "-vf", vf, "-map", "0:v:0", "-map", "0:a:0",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-threads", "2",
                        "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-movflags", "+faststart", str(out)],
                       capture_output=True, timeout=300, check=True)
        size, digest = fingerprint(Path(out))
        return {"crop_mode": "FIT", "plan": None, "bytes": size, "sha256": digest}
    try:
        plan = plan_crop(w, h, sample_faces(source, start_ms, end_ms, model_path, ffmpeg=ffmpeg, src_w=w, src_h=h))
        mode = "FACE_TRACK"
    except NoReliableFace:
        plan, mode = center_plan(w, h), "CENTER"
    size, digest = render_framed(source, start_ms, end_ms, plan, out, ffmpeg=ffmpeg)
    return {"crop_mode": mode, "plan": plan, "bytes": size, "sha256": digest}


def fetch_model(dest, attempts=3):
    """Image build only: download the pinned YuNet file and refuse any other bytes."""
    import time
    import urllib.request
    for attempt in range(attempts):  # anonymous Hugging Face downloads can rate-limit (429)
        try:
            data = urllib.request.urlopen(MODEL_SOURCE, timeout=60).read()
            break
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(20 * (attempt + 1))
    _require(hashlib.sha256(data).hexdigest() == MODEL_SHA256, "Face model digest mismatch")
    with open(dest, "xb") as out:
        out.write(data)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fetch-model"] and len(sys.argv) == 3:
        fetch_model(sys.argv[2])
        raise SystemExit(0)
    req = json.loads(sys.stdin.read(4096))
    if set(req) != {"source", "start_ms", "end_ms", "model_path", "out", "ffmpeg", "ffprobe"}:
        raise SystemExit("Unexpected preview request")
    print(json.dumps(frame_preview(**req), sort_keys=True))
