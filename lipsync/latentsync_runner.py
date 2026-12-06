"""Run ByteDance LatentSync 1.5 (Apache 2.0) lip-sync on one face clip + voice.

Used by lipsync_session.py inside the private GPU image, and by the CPU smoke
test in CI. Differences from upstream scripts/inference.py:
  * weights come from a read-only folder (no download at runtime);
  * InsightFace (non-commercial weights) is replaced by MediaPipe (face_points);
  * fp16 on the T4 (upstream falls back to fp32 on compute capability 7.x);
  * a still photo is turned into a short still clip first.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WEIGHTS = {
    "unet": "latentsync_unet.pt",
    "whisper": "whisper/tiny.pt",
    "vae": "sd-vae-ft-mse/diffusion_pytorch_model.safetensors",
    "face": "face_landmarker.task",
}
# stabilityai/sd-vae-ft-mse config.json (MIT). Kept here so only the large,
# checksummed LFS weight file has to be staged.
VAE_CONFIG = {
    "act_fn": "silu", "block_out_channels": [128, 256, 512, 512],
    "down_block_types": ["DownEncoderBlock2D"] * 4, "in_channels": 3, "latent_channels": 4,
    "layers_per_block": 2, "norm_num_groups": 32, "out_channels": 3, "sample_size": 256,
    "up_block_types": ["UpDecoderBlock2D"] * 4,
}
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")
VIDEO_SUFFIXES = (".mp4", ".mov")


def weight_paths(weights_dir):
    root = Path(weights_dir)
    paths = {k: root / v for k, v in WEIGHTS.items()}
    missing = [str(p) for p in paths.values() if not p.exists()]
    if missing:
        raise FileNotFoundError("LatentSync weights missing: " + ", ".join(missing))
    return paths


def still_to_clip(image, out, seconds=2.0, ffmpeg="ffmpeg"):
    """A still photo becomes a 25 fps clip; LatentSync loops it to the voice length."""
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-nostdin", "-loop", "1", "-i", str(image),
                    "-t", "%.2f" % seconds, "-r", "25", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
                    "-c:v", "libx264", "-crf", "16", str(out)], check=True)
    return out


def prepare_still(image, out, detector, size=(768, 1024)):
    """Full-body presenter stills have faces too small for the face model:
    crop a 3:4 mid-shot around the face and upscale it. Returns the crop box
    (or None when the face is already big enough)."""
    import cv2
    from face_points import presenter_crop_box

    bgr = cv2.imread(str(image))
    if bgr is None:
        raise ValueError("Unreadable face image")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    if detector(rgb)[0] is not None:
        cv2.imwrite(str(out), bgr)
        return None
    mesh = detector.find_small_face(rgb)
    if mesh is None:
        raise RuntimeError("Face not detected in the presenter still")
    x, y, w, h = presenter_crop_box(mesh, rgb.shape[1], rgb.shape[0])
    crop = cv2.resize(bgr[y:y + h, x:x + w], size, interpolation=cv2.INTER_LANCZOS4)
    cv2.imwrite(str(out), crop)
    if detector(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))[0] is None:
        raise RuntimeError("Face not detected after the mid-shot crop")
    return [x, y, w, h]


def build_pipeline(latentsync_root, weights_dir, device="cuda", fp16=True, deepcache=True):
    root = Path(latentsync_root).resolve()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import types
    import torch
    from omegaconf import OmegaConf

    # Upstream imports InsightFace at module level; we never use it (non-commercial weights).
    if "insightface" not in sys.modules:
        stub = types.ModuleType("insightface")
        stub.app = types.ModuleType("insightface.app")

        class _NoInsightFace:  # pragma: no cover - must never run
            def __init__(self, *a, **k):
                raise RuntimeError("InsightFace is not used; MediaPipe face points replace it")

        stub.app.FaceAnalysis = _NoInsightFace
        sys.modules["insightface"] = stub
        sys.modules["insightface.app"] = stub.app
    from diffusers import AutoencoderKL, DDIMScheduler
    from latentsync.models.unet import UNet3DConditionModel
    from latentsync.pipelines import lipsync_pipeline as lp
    from latentsync.utils import image_processor as ip
    from latentsync.whisper.audio2feature import Audio2Feature
    from face_points import MediaPipeFaceDetector

    paths = weight_paths(weights_dir)
    config = OmegaConf.load(root / "configs/unet/stage2.yaml")  # 256 px + whisper tiny = v1.5
    if config.model.cross_attention_dim != 384:
        raise RuntimeError("Unexpected LatentSync config (not 1.5)")
    dtype = torch.float16 if (fp16 and device != "cpu") else torch.float32

    detector = MediaPipeFaceDetector(str(paths["face"]))
    base_init = ip.ImageProcessor.__init__

    def init(self, resolution=512, device_arg="cpu", mask_image=None, **kw):
        kw.pop("device", None)
        base_init(self, resolution, "cpu", mask_image)
        from latentsync.utils.affine_transform import AlignRestore
        self.restorer = AlignRestore(resolution=resolution, device=device,
                                     dtype=torch.float16 if device != "cpu" else torch.float32)
        self.face_detector = detector

    ip.ImageProcessor.__init__ = init
    lp.ImageProcessor = ip.ImageProcessor

    scheduler = DDIMScheduler.from_pretrained(str(root / "configs"))
    audio_encoder = Audio2Feature(model_path=str(paths["whisper"]), device=device,
                                  num_frames=config.data.num_frames,
                                  audio_feat_length=config.data.audio_feat_length)
    import json
    vae_dir = Path(tempfile.mkdtemp(prefix="rgai-vae-"))
    (vae_dir / "config.json").write_text(json.dumps({"_class_name": "AutoencoderKL", **VAE_CONFIG}))
    (vae_dir / "diffusion_pytorch_model.safetensors").symlink_to(paths["vae"])
    # from_pretrained also converts the old attention key names of this 2022 checkpoint.
    vae = AutoencoderKL.from_pretrained(str(vae_dir), torch_dtype=dtype, local_files_only=True)
    vae.config.scaling_factor = 0.18215
    vae.config.shift_factor = 0
    unet, _ = UNet3DConditionModel.from_pretrained(OmegaConf.to_container(config.model),
                                                   str(paths["unet"]), device="cpu")
    unet = unet.to(dtype=dtype)
    pipeline = lp.LipsyncPipeline(vae=vae, audio_encoder=audio_encoder, unet=unet,
                                  scheduler=scheduler).to(device)
    if deepcache:
        from DeepCache import DeepCacheSDHelper
        helper = DeepCacheSDHelper(pipe=pipeline)
        helper.set_params(cache_interval=3, cache_branch_id=0)
        helper.enable()
    pipeline._rgai = {"config": config, "dtype": dtype, "root": root, "detector": detector}
    return pipeline


def lipsync(pipeline, face, audio, out, *, steps=20, guidance=1.5, seed=1247):
    """face = still photo or clip; audio = WAV; out = MP4 with the voice."""
    import torch
    from accelerate.utils import set_seed

    face, audio, out = Path(face), Path(audio), Path(out)
    meta = pipeline._rgai
    config = meta["config"]
    set_seed(seed)
    t0 = time.monotonic()
    old = os.getcwd()
    with tempfile.TemporaryDirectory(prefix="rgai-ls-") as tmp:
        tmp = Path(tmp)
        if face.suffix.lower() in IMAGE_SUFFIXES:
            meta["last_crop"] = prepare_still(face, tmp / "still.png", meta["detector"])
            clip = still_to_clip(tmp / "still.png", tmp / "still.mp4")
        elif face.suffix.lower() in VIDEO_SUFFIXES:
            clip = face
        else:
            raise ValueError("Face input must be an image or a video")
        os.chdir(tmp)  # upstream writes ./temp; keep it inside our temp dir
        try:
            pipeline(video_path=str(clip.resolve()), audio_path=str(audio.resolve()),
                     video_out_path=str(out.resolve()), num_frames=config.data.num_frames,
                     num_inference_steps=steps, guidance_scale=guidance, weight_dtype=meta["dtype"],
                     width=config.data.resolution, height=config.data.resolution,
                     mask_image_path=str(meta["root"] / config.data.mask_image_path),
                     temp_dir=str(tmp / "temp"))
        finally:
            os.chdir(old)
    if not out.exists() or out.stat().st_size < 1000:
        raise RuntimeError("LatentSync produced no video")
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return round(time.monotonic() - t0, 2)


def main(argv=None):
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--latentsync-root", required=True)
    p.add_argument("--weights", required=True)
    p.add_argument("--face", required=True)
    p.add_argument("--audio", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--device", default="cuda")
    p.add_argument("--steps", type=int, default=20)
    p.add_argument("--no-deepcache", action="store_true")
    a = p.parse_args(argv)
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg not on PATH")
    t0 = time.monotonic()
    pipe = build_pipeline(a.latentsync_root, a.weights, device=a.device, deepcache=not a.no_deepcache)
    load = round(time.monotonic() - t0, 2)
    seconds = lipsync(pipe, a.face, a.audio, a.out, steps=a.steps)
    print({"load_seconds": load, "lipsync_seconds": seconds, "out": a.out})


if __name__ == "__main__":
    main()
