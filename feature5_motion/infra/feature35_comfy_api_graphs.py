"""GPU-OFF ComfyUI API graph constructors for staged FLUX.2 and Wan2.2 weights.

Source references:
Comfy-Org/workflow_templates@e7cd011d4ded3411c2f481200544f0be6fdc962e:
  templates/image_flux2_klein_text_to_image.json (distilled subgraph)
  templates/image_flux2_klein_image_edit_4b_distilled.json
  templates/video_wan2_2_5B_ti2v.json
Comfy-Org/ComfyUI@79cf64c21a1dba50749945ba9fe2e3a692f45438
These API graphs use the native nodes and staged checkpoint filenames.
Never submit them to a live ComfyUI server from source tests.
"""
from __future__ import annotations
import re

CHECKPOINTS = {
    "flux": ("flux-2-klein-4b.safetensors", "qwen_3_4b.safetensors", "flux2-vae.safetensors"),
    "wan": ("wan2.2_ti2v_5B_fp16.safetensors", "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan2.2_vae.safetensors"),
    # Wan 2.2 S2V-14B (speech-to-video, A100): model, text encoder, VAE, audio encoder.
    "s2v": ("wan2.2_s2v_14B_fp8_scaled.safetensors", "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
            "wan_2.1_vae.safetensors", "wav2vec2_large_english_fp16.safetensors"),
}
SAFE_AUDIO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,128}\.wav$")
SAFE_INPUT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,128}\.(?:png|jpg|jpeg|webp)$")
SAFE_OUTPUT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_/-]{0,110}$")


class WorkflowError(ValueError):
    pass


def _text(s):
    if not isinstance(s, str) or not s.strip() or len(s) > 3000 or any(ord(ch) < 32 and ch not in "\n\t" for ch in s):
        raise WorkflowError("Invalid narrative prompt")
    return s.strip()


def _dim(x, *, minimum=256, maximum=1280, multiple=32):
    if type(x) is not int or not minimum <= x <= maximum or x % multiple:
        raise WorkflowError("Dimension outside reviewed profile")
    return x


def _seed(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise WorkflowError("Random seed must be explicit and bounded")
    return value


def _filename(value):
    if not isinstance(value, str) or not SAFE_INPUT.fullmatch(value) or ".." in value or "/" in value or "\\" in value:
        raise WorkflowError("ComfyUI input must be a validated private staging basename")
    return value


def _prefix(value):
    if not isinstance(value,str) or not SAFE_OUTPUT.fullmatch(value) or value.startswith("/") or ".." in value:
        raise WorkflowError("Output filename prefix must be private and bounded")
    return value


def _node(nodes, key, kind, **inputs):
    nodes[str(key)] = {"class_type": kind, "inputs": inputs}


def flux_klein_4b(*, prompt, seed, width=1024, height=1024, approved_input_file=None, output_prefix="rgai/feature3"):
    """FLUX.2 Klein distilled 4B T2I; optional I2I references one staged owned image.

    Caller MUST verify authenticated shop, copyright/consent and private input
    bytes before placing an image in the private worker's input folder.
    """
    prompt = _text(prompt)
    seed = _seed(seed)
    width = _dim(width, maximum=1536, multiple=16)
    height = _dim(height, maximum=1536, multiple=16)
    prefix = _prefix(output_prefix)
    input_name = _filename(approved_input_file) if approved_input_file is not None else None
    model, clip, vae = CHECKPOINTS["flux"]
    n = {}
    _node(n, 1, "UNETLoader", unet_name=model, weight_dtype="default")
    _node(n, 2, "CLIPLoader", clip_name=clip, type="flux2", device="default")
    _node(n, 3, "VAELoader", vae_name=vae)
    _node(n, 4, "CLIPTextEncode", clip=["2",0], text=prompt)
    _node(n, 5, "ConditioningZeroOut", conditioning=["4",0])
    positive = ["4",0]
    if input_name is not None:
        _node(n, 16, "LoadImage", image=input_name)
        _node(n, 17, "VAEEncode", pixels=["16",0], vae=["3",0])
        _node(n, 18, "ReferenceLatent", conditioning=positive, latent=["17",0])
        positive = ["18",0]
    _node(n, 6, "CFGGuider", model=["1",0], positive=positive, negative=["5",0], cfg=1)
    _node(n, 7, "EmptyFlux2LatentImage", width=width, height=height, batch_size=1)
    _node(n, 8, "RandomNoise", noise_seed=seed)
    _node(n, 9, "KSamplerSelect", sampler_name="euler")
    _node(n, 10, "Flux2Scheduler", steps=4, width=width, height=height)
    _node(n, 11, "SamplerCustomAdvanced", noise=["8",0], guider=["6",0], sampler=["9",0], sigmas=["10",0], latent_image=["7",0])
    _node(n, 12, "VAEDecode", samples=["11",0], vae=["3",0])
    _node(n, 13, "SaveImage", images=["12",0], filename_prefix=prefix)
    return {"prompt": n}


def wan22_ti2v_5b(*, prompt, seed, approved_input_file=None, width=1280, height=704, frames=121, fps=24, output_prefix="rgai/feature5"):
    """Official native Wan2.2 5B hybrid TI2V nodes; optional start_image enables I2V."""
    prompt = _text(prompt)
    seed = _seed(seed)
    width = _dim(width, maximum=1280, multiple=32)
    height = _dim(height, maximum=1280, multiple=32)
    if (width,height) not in ((704,1280),(1280,704)):
        raise WorkflowError("Pinned Wan TI2V-5B supports only native 704x1280 or 1280x704")
    if type(frames) is not int or frames != 121:
        raise WorkflowError("Approved Wan native profile requires 121 frames (~5s at 24fps)")
    if fps != 24 or type(fps) is not int:
        raise WorkflowError("Only 24fps is pre-reviewed")
    prefix = _prefix(output_prefix)
    input_name = _filename(approved_input_file) if approved_input_file is not None else None
    model, clip, vae = CHECKPOINTS["wan"]
    n = {}
    _node(n, 1, "UNETLoader", unet_name=model, weight_dtype="default")
    _node(n, 2, "CLIPLoader", clip_name=clip, type="wan", device="default")
    _node(n, 3, "VAELoader", vae_name=vae)
    _node(n, 4, "CLIPTextEncode", clip=["2",0], text=prompt)
    _node(n, 5, "CLIPTextEncode", clip=["2",0], text="low quality, deformed anatomy, extra fingers, flicker, unreadable embedded text")
    latent_inputs={"vae":["3",0], "width":width, "height":height, "length":frames, "batch_size":1}
    if input_name is not None:
        _node(n, 6, "LoadImage", image=input_name)
        latent_inputs["start_image"]=["6",0]
    _node(n, 7, "Wan22ImageToVideoLatent", **latent_inputs)
    _node(n, 8, "ModelSamplingSD3", model=["1",0], shift=8)
    _node(n, 9, "KSampler", model=["8",0], positive=["4",0], negative=["5",0],
          latent_image=["7",0], seed=seed, steps=20, cfg=5, sampler_name="uni_pc", scheduler="simple", denoise=1)
    _node(n, 10, "VAEDecode", samples=["9",0], vae=["3",0])
    _node(n, 11, "CreateVideo", images=["10",0], fps=fps)
    _node(n, 12, "SaveVideo", video=["11",0], filename_prefix=prefix, format={"format":"mp4","codec":{"codec":"h264"}})
    return {"prompt":n}


# Owner 2026-12-07 "Lets start on A100": Wan 2.2 S2V-14B turns one presenter
# still plus a voice line into a talking clip (mouth, head and body move with
# the speech). Native ComfyUI nodes (WanSoundImageToVideo, AudioEncoderEncode)
# of the pinned commit; one chunk of up to 77 frames at 16 fps (~4.8 s).
# Defaults follow the Comfy-Org S2V template without the speed LoRA: 20 steps, cfg 6.
S2V = {"fps": 16, "max_frames": 77, "steps": 20, "cfg": 6.0}


# Wan's own trained negative prompt (Chinese, from the Wan 2.x reference code),
# plus the failure modes we saw on the flat ad (blur, mouth, hands, flicker).
WAN_NEGATIVE = (
    "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，"
    "低质量，JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，"
    "形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走, "
    "blurry face, distorted mouth, deformed teeth, extra fingers, flicker, plastic skin, waxy skin, "
    "frozen face, text, watermark")
S2V_MAX_CHUNKS = 3
S2V_MAX_TOTAL = 4 * (S2V_MAX_CHUNKS * 20 - 1) + 1  # 237 frames, about 14.8 s


def s2v_chunks(frames):
    """Split a 4n+1 frame clip into near-equal S2V chunks of at most 77 frames.

    Owner 2026-12-07: independent 3-4 s chunks "reset" the presenter. One
    voice line is now one clip: the first chunk is sampled normally and each
    later chunk continues from the latents before it (WanSoundImageToVideoExtend),
    so pose, light and expression carry over and the audio stays in step.
    """
    if type(frames) is not int or not 13 <= frames <= S2V_MAX_TOTAL or (frames - 1) % 4:
        raise WorkflowError("S2V length must be 4n+1 frames, 13-%d" % S2V_MAX_TOTAL)
    latents = (frames - 1) // 4 + 1
    k = -(-latents // 20)
    parts = [latents // k + (1 if i < latents % k else 0) for i in range(k)]
    return [4 * (t - 1) + 1 for t in parts]


def wan22_s2v_14b(*, prompt, seed, image_file, audio_file, width=480, height=832, frames=77,
                  steps=20, output_prefix="rgai-s2v"):
    prompt = _text(prompt)
    seed = _seed(seed)
    width = _dim(width, minimum=320, maximum=1280, multiple=16)
    height = _dim(height, minimum=320, maximum=1280, multiple=16)
    chunks = s2v_chunks(frames)
    if type(steps) is not int or not 4 <= steps <= 40:
        raise WorkflowError("S2V steps outside reviewed range")
    image_name = _filename(image_file)
    if not isinstance(audio_file, str) or not SAFE_AUDIO.fullmatch(audio_file) or ".." in audio_file:
        raise WorkflowError("S2V audio must be a validated private staging .wav basename")
    prefix = _prefix(output_prefix)
    model, clip, vae, audio_encoder = CHECKPOINTS["s2v"]
    n = {}
    _node(n, 1, "UNETLoader", unet_name=model, weight_dtype="default")
    _node(n, 2, "CLIPLoader", clip_name=clip, type="wan", device="default")
    _node(n, 3, "VAELoader", vae_name=vae)
    _node(n, 4, "AudioEncoderLoader", audio_encoder_name=audio_encoder)
    _node(n, 5, "LoadAudio", audio=audio_file)
    _node(n, 6, "AudioEncoderEncode", audio_encoder=["4",0], audio=["5",0])
    _node(n, 7, "LoadImage", image=image_name)
    _node(n, 8, "CLIPTextEncode", clip=["2",0], text=prompt)
    _node(n, 9, "CLIPTextEncode", clip=["2",0], text=WAN_NEGATIVE)
    _node(n, 10, "WanSoundImageToVideo", positive=["8",0], negative=["9",0], vae=["3",0],
          width=width, height=height, length=chunks[0], batch_size=1,
          audio_encoder_output=["6",0], ref_image=["7",0])
    _node(n, 11, "ModelSamplingSD3", model=["1",0], shift=8)
    sample = dict(model=["11",0], seed=seed, steps=steps, cfg=S2V["cfg"], sampler_name="uni_pc",
                  scheduler="simple", denoise=1)
    _node(n, 12, "KSampler", positive=["10",0], negative=["10",1], latent_image=["10",2], **sample)
    video = ["12", 0]
    key = 20
    for length in chunks[1:]:
        _node(n, key, "WanSoundImageToVideoExtend", positive=["8",0], negative=["9",0], vae=["3",0],
              length=length, video_latent=video, audio_encoder_output=["6",0], ref_image=["7",0])
        _node(n, key + 1, "KSampler", positive=[str(key),0], negative=[str(key),1],
              latent_image=[str(key),2], **sample)
        _node(n, key + 2, "LatentConcat", samples1=video, samples2=[str(key + 1),0], dim="t")
        video = [str(key + 2), 0]
        key += 3
    if len(chunks) > 1:
        # Template tail: repeat the first latent so the causal VAE decodes the
        # joined video cleanly, then drop the 3 extra leading frames.
        _node(n, 15, "LatentCut", samples=video, dim="t", index=0, amount=1)
        _node(n, 16, "LatentConcat", samples1=["15",0], samples2=video, dim="t")
        _node(n, 13, "VAEDecode", samples=["16",0], vae=["3",0])
        _node(n, 17, "ImageFromBatch", image=["13",0], batch_index=3, length=4096)
        _node(n, 14, "SaveImage", images=["17",0], filename_prefix=prefix)
    else:
        _node(n, 13, "VAEDecode", samples=video, vae=["3",0])
        _node(n, 14, "SaveImage", images=["13",0], filename_prefix=prefix)
    return {"prompt": n}


# Owner-approved DEV T4 preview (2026-12-02): the native 1280x704x121 profile
# does not fit a 16 GB T4 within the 900 s job timeout. Same weights and nodes,
# smaller vertical reel size, 49 frames (~2 s at 24 fps). Frames are saved as
# PNGs and encoded to MP4 outside the GPU job, so no video codec runs here.
T4_PREVIEW = {"width": 480, "height": 832, "frames": 49, "fps": 24, "steps": 20}


def wan22_ti2v_5b_t4_preview(*, prompt, seed, approved_input_file, output_prefix="rgai-f5-frame"):
    """Wan2.2 5B image-to-video at the fixed T4 preview profile."""
    prompt = _text(prompt)
    seed = _seed(seed)
    prefix = _prefix(output_prefix)
    input_name = _filename(approved_input_file)
    p = T4_PREVIEW
    model, clip, vae = CHECKPOINTS["wan"]
    n = {}
    _node(n, 1, "UNETLoader", unet_name=model, weight_dtype="default")
    _node(n, 2, "CLIPLoader", clip_name=clip, type="wan", device="default")
    _node(n, 3, "VAELoader", vae_name=vae)
    _node(n, 4, "CLIPTextEncode", clip=["2",0], text=prompt)
    _node(n, 5, "CLIPTextEncode", clip=["2",0], text="low quality, deformed anatomy, extra fingers, flicker, unreadable embedded text")
    _node(n, 6, "LoadImage", image=input_name)
    _node(n, 7, "Wan22ImageToVideoLatent", vae=["3",0], width=p["width"], height=p["height"],
          length=p["frames"], batch_size=1, start_image=["6",0])
    _node(n, 8, "ModelSamplingSD3", model=["1",0], shift=8)
    _node(n, 9, "KSampler", model=["8",0], positive=["4",0], negative=["5",0],
          latent_image=["7",0], seed=seed, steps=p["steps"], cfg=5, sampler_name="uni_pc", scheduler="simple", denoise=1)
    _node(n, 10, "VAEDecode", samples=["9",0], vae=["3",0])
    _node(n, 11, "SaveImage", images=["10",0], filename_prefix=prefix)
    return {"prompt": n}


def offline_graph_validate(payload):
    """CPU-only checks, not proof that ComfyUI runtime accepts/executed nodes."""
    if not isinstance(payload,dict) or not isinstance(payload.get("prompt"),dict):
        raise WorkflowError("Expected a ComfyUI API prompt")
    nodes=payload["prompt"]
    for key,node in nodes.items():
        if not isinstance(node,dict) or not isinstance(node.get("class_type"),str) or not isinstance(node.get("inputs"),dict):
            raise WorkflowError("Malformed API node")
        for value in node["inputs"].values():
            if isinstance(value,list):
                if len(value)!=2 or not isinstance(value[0],str) or value[0] not in nodes or type(value[1]) is not int or value[1]<0:
                    raise WorkflowError("Broken API node link")
    return len(nodes)
