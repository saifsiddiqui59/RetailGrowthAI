"""One DEV GPU session execution on a serverless T4 (owner-approved 2026-12-02).

Runs inside the reviewed ComfyUI image as the command of ONE manual Container
Apps job execution. Two modes, each its own job and execution:

* ``f3``: Feature 3 AI posters on FLUX.2 Klein 4B (shared read-only model
  mount). Produces a product poster, a synthetic adult model and a FLUX
  garment preview (the repo's only "virtual try-on": image editing, not a
  specialist try-on model).
* ``f5``: Feature 5 motion video on Wan 2.2 TI2V 5B, a short T4 preview clip
  animated from the F3 poster.
* ``self_tryon``: the owner's own consented try-on (2026-12-06). FLUX.2 Klein
  4B multi-reference edit: the owner's own photo is the base image (so the
  face, hair and glasses come from a real photo, not a generated identity),
  the retailer's garment photo is a second reference. Inputs are read from
  ``<session>/inputs/`` of the private output container; no face model,
  training or extra weights.

ComfyUI runs on loopback only, with no custom nodes and offline flags. All
outputs plus a receipt and the ComfyUI log are uploaded to ONE private blob
container through a short-lived SAS given as a job secret (env RGAI_OUT_SAS).
The upload happens in ``finally`` so a failed run still leaves its log. No
database, tenant credential or provider key is present in this process.
"""
from __future__ import annotations

import json
import re
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, ProxyHandler, build_opener
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

MOUNT = "/mnt/retailgrowth-models"
COMFY_ROOT = "/opt/ComfyUI"
STARTUP_SECONDS = 300
PROMPT_SECONDS = 420

F3_POSTER = ("Premium festive retail poster photograph: a folded emerald green silk kurta "
             "with fine gold embroidery on a warm marble table, soft studio light, marigold "
             "petals, shallow depth of field, clean empty space at the top for a headline, "
             "high-end boutique catalog style")
F3_MODEL = ("Full body studio photo of a smiling adult woman, about 30 years old, standing "
            "straight facing the camera, plain light grey background, wearing a plain white "
            "t-shirt and jeans, natural soft light")
F3_GARMENT = ("Flat lay product photo of a single emerald green silk kurta with gold "
              "embroidery on the neckline, laid flat on a plain white background, catalog style")
F5_PROMPT = ("Slow cinematic push-in on the emerald silk kurta on the marble table, gentle "
             "light shimmer on the gold embroidery, a few marigold petals drifting down, "
             "steady camera, premium retail advert")


# Owner's consented self try-on (2026-12-06). {garment} is a short plain
# description of the retailer's garment; the image references do the rest.
# Owner feedback 2026-12-06 15:41 UTC: the hand was not appropriate (with the
# chair removed, the free hand hung in front of the body). Every variant now
# names where both hands are, and hands never rest in front of the body.
SELF_TRYON_HANDS_STUDIO = ("Both arms hang relaxed straight down at his sides, each hand resting "
                           "beside his outer thigh. ")
SELF_TRYON_HANDS_POCKET = ("His right hand is in his right trouser side pocket; his left arm hangs "
                           "relaxed straight down at his left side, hand beside his outer thigh. ")
SELF_TRYON_KEEP = ("Keep his face, glasses, hairstyle, beard, skin tone and body exactly as in "
                   "image 1; it must clearly be the same real person. Natural, anatomically "
                   "correct hands with five fingers; no hand in front of his waist, belt or "
                   "crotch. Photorealistic, natural fabric folds, the sleeve band text reads "
                   "BALMAIN, no extra logos, no price tag, no text overlay.")
SELF_TRYON_VARIANTS = (
    ("self-tryon-1", ("person", "garment"),
     "Image 1 is a real photo of a man. Image 2 is a garment: {garment}. Edit image 1 so he "
     "wears exactly this garment from image 2 instead of his blazer and t-shirt, untucked, "
     "short sleeves. Keep the background, the chair, his watch and trousers; his left forearm "
     "rests on the top of the chair back and his right hand is in his trouser side pocket. "),
    ("self-tryon-2", ("person", "garment"),
     "Image 1 is a real photo of a man. Image 2 is a garment: {garment}. Show the same man "
     "standing straight, facing the camera, wearing exactly this garment from image 2, "
     "untucked, with dark jeans, on a plain light grey studio background with soft even "
     "catalog light. " + SELF_TRYON_HANDS_STUDIO),
    ("self-tryon-3", ("person", "garment"),
     "Image 1 is a real photo of a man. Image 2 is a garment: {garment}. Show the same man "
     "standing relaxed, facing the camera, wearing exactly this garment from image 2, "
     "untucked, with dark jeans, on a plain light grey studio background with soft even "
     "catalog light. " + SELF_TRYON_HANDS_POCKET),
    ("self-tryon-4", ("person", "garment"),
     "Image 1 is a real photo of a man. Image 2 is a garment: {garment}. Show the same man "
     "from the waist up, facing the camera, wearing exactly this garment from image 2, on a "
     "plain light grey studio background with soft even catalog light; his arms hang "
     "relaxed at his sides and his hands are out of frame. "),
    ("self-tryon-5", ("person", "face", "garment"),
     "Images 1 and 2 are real photos of the same man. Image 3 is a garment: {garment}. Make "
     "a premium menswear catalog photo of this same man, standing relaxed and facing the "
     "camera, wearing exactly this garment from image 3 with dark jeans, warm boutique "
     "interior softly blurred behind him. " + SELF_TRYON_HANDS_POCKET),
)
SELF_TRYON_INPUTS = {"person": "inputs/person.jpg", "face": "inputs/face.jpg",
                     "garment": "inputs/garment.jpg"}
SELF_TRYON_GARMENT_B64_ENV = "RGAI_SELF_TRYON_GARMENT_B64"
# Same reviewed files as gpu_worker_v2.COMFY_MODELS (a test keeps them equal;
# importing gpu_worker_v2 here would pull Pillow into CPU-only test jobs).
COMFY_MODELS = ("flux-2-klein-4b.safetensors", "qwen_3_4b.safetensors", "flux2-vae.safetensors")


class SessionError(RuntimeError):
    pass


def _uuid(value, name):
    try:
        if str(UUID(value)) != value:
            raise ValueError
    except (TypeError, ValueError, AttributeError) as exc:
        raise SessionError(name + " must be a canonical UUID") from exc
    return value


class Uploader:
    """PUT block blobs into one container SAS. Never logs the SAS."""

    def __init__(self, sas_url, prefix):
        parts = urlsplit(sas_url or "")
        if parts.scheme != "https" or not parts.netloc.endswith(".blob.core.windows.net") or not parts.query:
            raise SessionError("Private output container SAS missing")
        self.base = parts.scheme + "://" + parts.netloc + parts.path.rstrip("/")
        self.query = parts.query
        self.prefix = prefix
        self.opener = build_opener()

    def url(self, name):
        return self.base + "/" + quote(self.prefix + "/" + name) + "?" + self.query

    def put(self, name, data, content_type):
        req = Request(self.url(name), data=data, method="PUT", headers={
            "x-ms-blob-type": "BlockBlob", "Content-Type": content_type,
            "x-ms-version": "2021-08-06"})
        with self.opener.open(req, timeout=120) as response:
            if response.status not in (200, 201):
                raise SessionError("Blob upload failed")

    def get(self, name, limit=40 * 1024 * 1024):
        req = Request(self.url(name), headers={"x-ms-version": "2021-08-06"})
        with self.opener.open(req, timeout=120) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise SessionError("Input too large")
        return data


def _comfy(port, route, body=None, timeout=10):
    data = None if body is None else json.dumps(body).encode()
    req = Request("http://127.0.0.1:%d%s" % (port, route), data=data,
                  headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(req, timeout=timeout) as response:
        return json.loads(response.read(8 * 1024 * 1024).decode("utf-8"))


class Comfy:
    """One private loopback ComfyUI process serving several fixed graphs."""

    def __init__(self, folder, feature, log_path):
        self.folder = folder
        for name in ("input", "output", "temp", "user", "home"):
            (folder / name).mkdir(mode=0o700, exist_ok=True)
        config = folder / "models.yaml"
        if feature == "s2v":
            # Wan 2.2 S2V weights live in s2v/; the umt5 text encoder is the F5 one.
            config.write_text("retailgrowth_s2v:\n  base_path: %s\n  is_default: true\n"
                              "  diffusion_models: s2v/diffusion_models\n  audio_encoders: s2v/audio_encoders\n"
                              "  vae: s2v/vae\n  text_encoders: feature5/text_encoders\n" % MOUNT,
                              encoding="utf-8")
        else:
            config.write_text("retailgrowth_%s:\n  base_path: %s/%s\n  is_default: true\n"
                              "  diffusion_models: diffusion_models\n  text_encoders: text_encoders\n"
                              "  vae: vae\n" % (feature, MOUNT, feature), encoding="utf-8")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if k in (
            "PATH", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES",
            "NVIDIA_DRIVER_CAPABILITIES", "LANG", "LC_ALL")}
        env.update(HOME=str(folder / "home"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                   PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        self.log = open(log_path, "ab")
        self.process = subprocess.Popen(
            [sys.executable, COMFY_ROOT + "/main.py", "--listen", "127.0.0.1", "--port", str(self.port),
             "--disable-auto-launch", "--disable-all-custom-nodes", "--offline",
             "--extra-model-paths-config", str(config),
             "--input-directory", str(folder / "input"), "--output-directory", str(folder / "output"),
             "--temp-directory", str(folder / "temp"), "--user-directory", str(folder / "user")],
            cwd=COMFY_ROOT, env=env, stdin=subprocess.DEVNULL, stdout=self.log,
            stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + STARTUP_SECONDS
        while True:
            if self.process.poll() is not None or time.monotonic() > deadline:
                raise SessionError("ComfyUI did not start")
            try:
                stats = _comfy(self.port, "/system_stats", timeout=5)
                break
            except OSError:
                time.sleep(1)
        devices = [d for d in stats.get("devices", []) if isinstance(d, dict)]
        if not any(d.get("type") == "cuda" for d in devices):
            raise SessionError("ComfyUI reported no CUDA device")
        self.devices = [{k: d.get(k) for k in ("name", "type", "vram_total")} for d in devices]

    def run(self, graph, output_node, limit_s=PROMPT_SECONDS):
        ack = _comfy(self.port, "/prompt", {"prompt": graph, "client_id": str(uuid4())}, timeout=30)
        prompt_id = ack.get("prompt_id")
        if not isinstance(prompt_id, str) or ack.get("node_errors"):
            raise SessionError("ComfyUI refused the graph: " + json.dumps(ack.get("node_errors"))[:800])
        t0 = time.monotonic()
        while True:
            if self.process.poll() is not None:
                raise SessionError("ComfyUI exited during inference")
            if time.monotonic() - t0 > limit_s:
                raise SessionError("ComfyUI prompt exceeded %ss" % round(limit_s))
            history = _comfy(self.port, "/history/" + prompt_id, timeout=30)
            if history:
                break
            time.sleep(1)
        record = history[prompt_id]
        status = record.get("status") or {}
        if status.get("status_str") != "success":
            raise SessionError("ComfyUI run failed: " + json.dumps(status.get("messages"))[-1500:])
        images = (record.get("outputs", {}).get(output_node) or {}).get("images") or []
        files = []
        for item in images:
            name = item.get("filename", "")
            if item.get("type") != "output" or item.get("subfolder") or "/" in name or ".." in name:
                raise SessionError("Untrusted ComfyUI output path")
            files.append(self.folder / "output" / name)
        if not files:
            raise SessionError("ComfyUI produced no output")
        return files, round(time.monotonic() - t0, 2)

    def close(self):
        try:
            os.killpg(self.process.pid, signal.SIGTERM)
            self.process.wait(timeout=15)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.log.close()


def _gpu_info():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                              "--format=csv,noheader"], capture_output=True, text=True, timeout=20)
        return out.stdout.strip()[:200] or None
    except (OSError, subprocess.SubprocessError):
        return None


def _image_quality(path):
    """Cheap, honest signals only: size, sharpness, brightness, contrast."""
    from PIL import Image, ImageFilter, ImageStat
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        gray = rgb.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        stat, estat = ImageStat.Stat(gray), ImageStat.Stat(edges)
        return {"width": rgb.width, "height": rgb.height,
                "mean_brightness": round(stat.mean[0], 1), "contrast_stddev": round(stat.stddev[0], 1),
                "edge_sharpness": round(estat.mean[0], 2),
                "blank_or_flat": stat.stddev[0] < 8}


def run_f3(comfy, job_seed, shop_id, up, receipt):
    from ai_providers_v2 import InferenceJob
    from gpu_worker_v2 import build_comfy_flux_graph, build_comfy_garment_preview_graph
    from PIL import Image

    def flux(name, capability, prompt, size, assets=(), category=None):
        job = InferenceJob(shop_id=shop_id, job_id=str(uuid4()), capability=capability,
                           source_asset_ids=tuple(assets), prompt=prompt, category=category)
        if capability == "virtual_try_on":
            graph = build_comfy_garment_preview_graph(job, width=size, height=size)
        else:
            graph = build_comfy_flux_graph(job, width=size, height=size)
        graph["6"]["inputs"]["noise_seed"] = job_seed
        files, seconds = comfy.run(graph, "13")
        data = files[0].read_bytes()
        up.put(name + ".png", data, "image/png")
        receipt["outputs"][name] = {"capability": capability, "seconds": seconds,
                                    "sha256": sha256(data).hexdigest(), "bytes": len(data),
                                    "quality": _image_quality(files[0])}
        return files[0]

    poster = flux("f3-poster", "text_to_image", F3_POSTER, 1024)
    receipt["steps"].append("f3-poster")
    model = flux("f3-model", "human_model", F3_MODEL, 768)
    receipt["steps"].append("f3-model")
    garment = flux("f3-garment", "text_to_image", F3_GARMENT, 768)
    receipt["steps"].append("f3-garment")
    for src, dst in ((model, "reference.png"), (garment, "garment.png")):
        with Image.open(src) as im:
            im.convert("RGB").save(comfy.folder / "input" / dst, "PNG")
    flux("f3-tryon-preview", "virtual_try_on", "garment preview", 768,
         assets=(str(uuid4()), str(uuid4())), category="tops")
    receipt["steps"].append("f3-tryon-preview")
    _ = poster


# Owner request 2026-12-06: a 60 s flat sales ad with the owner's consented
# My model as the presenter, wearing the outfit from their mirror photo, in
# each room of the flat. Image 1 = the room (kept as the base), image 2 = the
# owner's portrait (face), image 3 = the outfit photo. Presenter stills are
# then lip-synced by the lip-sync image (LatentSync), so the face is front-on,
# mouth relaxed, and big enough in frame.
PRESENTER_INPUTS = {"person": "inputs/person.jpg", "outfit": "inputs/outfit.jpg",
                    "hall": "inputs/hall.jpg", "bedroom": "inputs/bedroom.jpg",
                    "kitchen": "inputs/kitchen.jpg"}
PRESENTER_KEEP = ("His face, red glasses, hairstyle, moustache and beard, skin tone and build must "
                  "match image 2 exactly; it must clearly be the same real person. He wears exactly "
                  "the outfit of image 3: a dark navy long-sleeve button shirt tucked in, khaki "
                  "chinos, brown leather belt, tan leather shoes. Keep the room, its furniture, "
                  "colours and lighting exactly as in image 1. He looks straight into the camera "
                  "with a warm, confident expression, lips relaxed and gently closed. Natural, "
                  "anatomically correct hands with five fingers. Photorealistic, natural light, "
                  "no text, no logos, no watermark.")
PRESENTER_VARIANTS = (
    ("presenter-hall-1", "hall",
     "Image 1 is a living room of a flat for sale. Image 2 is a real photo of a man. Image 3 "
     "shows his outfit. Add this same man to image 1 as a friendly real-estate presenter "
     "standing in the middle of the room in front of the sofas, medium shot from the knees "
     "up, facing the camera; his right hand is raised open-palm toward the room, his left "
     "arm relaxed at his side. "),
    ("presenter-hall-2", "hall",
     "Image 1 is a living room of a flat for sale. Image 2 is a real photo of a man. Image 3 "
     "shows his outfit. Add this same man to image 1 as a real-estate presenter, close medium "
     "shot from the waist up, centred, facing the camera, room softly visible behind him; "
     "both arms relaxed at his sides, hands out of frame. "),
    ("presenter-bedroom", "bedroom",
     "Image 1 is a bedroom of a flat for sale. Image 2 is a real photo of a man. Image 3 shows "
     "his outfit. Add this same man to image 1 as a real-estate presenter standing beside the "
     "bed, medium shot from the waist up, facing the camera; his left hand gestures open-palm "
     "toward the bed, his right arm relaxed at his side. "),
    ("presenter-kitchen", "kitchen",
     "Image 1 is a modular kitchen of a flat for sale. Image 2 is a real photo of a man. Image "
     "3 shows his outfit. Add this same man to image 1 as a real-estate presenter standing in "
     "the kitchen aisle, medium shot from the waist up, facing the camera; his right hand "
     "rests lightly on the black granite counter, his left arm relaxed at his side. "),
)


# Owner feedback 2026-12-07 on v1: "lip sync failed". v1 stills were full
# body (face ~60 px) and had to be cropped and upscaled 2.5x. The close set
# renders a head-and-shoulders shot natively, face large and sharp, so
# LatentSync gets a real ~250 px face. Hands stay out of frame.
# Run 598d2ebd (close set, room first, full outfit in the prompt) still came back
# full-body: the model keeps image 1's wide framing and "tan shoes" asks for legs.
# So the close set puts the portrait FIRST (its framing carries over), uses the
# outfit photo only for the shirt and never mentions trousers, belt or shoes.
PRESENTER_CLOSE_KEEP = (
    "Keep his face exactly as in image 1: same real person, red glasses, hairstyle, moustache and "
    "beard, skin tone. He wears the dark navy long-sleeve button shirt from image 2, top button "
    "open. Tight head-and-shoulders portrait framing like a TV news presenter: the frame ends at "
    "the middle of his chest, his face fills about a third of the image width, eyes in the upper "
    "third. Waist, belt, legs and hands are NOT visible. He looks straight into the camera with a "
    "warm, confident expression, lips relaxed and gently closed, mouth and teeth sharp. Behind "
    "him is the room of image 3, softly out of focus with shallow depth of field. Photorealistic "
    "85 mm portrait, natural soft light on the face, crisp focus on the eyes and lips, no text, "
    "no logos, no watermark.")
PRESENTER_CLOSE_HEAD = (
    "Image 1 is a real photo of a man. Image 2 shows his shirt. Image 3 is a room of a flat for "
    "sale. Make a sharp head-and-shoulders close-up of this same man as a friendly real-estate "
    "presenter, looking straight into the camera. ")
PRESENTER_CLOSE_VARIANTS = (
    ("presenter-close-hall-1", "hall", PRESENTER_CLOSE_HEAD + "Warm smile. "),
    ("presenter-close-hall-2", "hall", PRESENTER_CLOSE_HEAD + "Shoulders turned slightly, face "
     "still toward the camera, friendly expression. "),
    ("presenter-close-bedroom", "bedroom", PRESENTER_CLOSE_HEAD + "Calm, warm expression. "),
    ("presenter-close-kitchen", "kitchen", PRESENTER_CLOSE_HEAD + "Confident, warm expression. "),
)
# Flat ad v5 (2026-12-07): the wide bedroom still had him standing on the bed
# edge, so no walking clip could start from it. Start frames for a bedroom walk.
PRESENTER_WALK_HEAD = (
    "Image 1 is a bedroom of a flat for sale. Image 2 is a real photo of a man. Image 3 shows his "
    "outfit. Add this same man to image 1 as a friendly real-estate presenter standing on the tiled "
    "floor in the open space at the foot of the bed, a little away from it, full body visible from "
    "head to shoes, both feet flat on the floor, facing the camera as if about to walk toward it, "
    "arms relaxed at his sides. He is not on or touching the bed. ")
PRESENTER_WALK_VARIANTS = (
    ("presenter-walk-bedroom-1", "bedroom", PRESENTER_WALK_HEAD + "Warm smile. "),
    ("presenter-walk-bedroom-2", "bedroom", PRESENTER_WALK_HEAD + "Friendly expression, one hand "
     "slightly open toward the room. "),
)
PRESENTER_SETS = {"wide": PRESENTER_VARIANTS, "close": PRESENTER_CLOSE_VARIANTS, "walk": PRESENTER_WALK_VARIANTS}


def presenter_variants(env):
    name = env.get("RGAI_PRESENTER_SET") or "wide"
    if name not in PRESENTER_SETS:
        raise SessionError("Unknown presenter set")
    return PRESENTER_SETS[name]


def run_presenter(comfy, job_seed, up, receipt):
    from PIL import Image, ImageOps
    for role, blob in PRESENTER_INPUTS.items():
        data = up.get(blob, limit=8 * 1024 * 1024)
        target = comfy.folder / "input" / (role + ".png")
        target.write_bytes(data)
        with Image.open(target) as im:
            im.verify()
        with Image.open(target) as im:
            ImageOps.exif_transpose(im).convert("RGB").save(target, "PNG")
        if role in ("hall", "bedroom", "kitchen"):
            # The CPU ad assembly uses the room photos for the room tour.
            up.put("room-" + role + ".png", target.read_bytes(), "image/png")
    receipt["presenter_inputs"] = sorted(PRESENTER_INPUTS)
    done = 0
    for i, (name, room, head) in enumerate(presenter_variants(os.environ)):
        if name.startswith("presenter-close-"):
            prompt, images = head + PRESENTER_CLOSE_KEEP, ["person.png", "outfit.png", room + ".png"]
        else:
            prompt, images = head + PRESENTER_KEEP, [room + ".png", "person.png", "outfit.png"]
        graph = build_self_tryon_graph(prompt, images, seed=job_seed + i, width=768, height=1024)
        for node in graph.values():
            if node["class_type"] == "SaveImage":
                node["inputs"]["filename_prefix"] = "rgai-presenter"
        try:
            files, seconds = comfy.run(graph, "13")
        except SessionError as exc:
            receipt["outputs"][name] = {"error": str(exc)[:500]}
            continue
        data = files[0].read_bytes()
        up.put(name + ".png", data, "image/png")
        receipt["outputs"][name] = {"capability": "presenter", "room": room, "seconds": seconds,
                                    "sha256": sha256(data).hexdigest(), "bytes": len(data),
                                    "quality": _image_quality(files[0])}
        receipt["steps"].append(name)
        done += 1
    if not done:
        raise SessionError("No presenter image was produced")


def self_tryon_garment(env):
    import base64
    raw = env.get(SELF_TRYON_GARMENT_B64_ENV)
    if not raw:
        raise SessionError("Garment description missing")
    try:
        text = base64.b64decode(raw, validate=True).decode("utf-8").strip()
    except (ValueError, UnicodeDecodeError) as exc:
        raise SessionError("Invalid garment description") from exc
    if not 3 <= len(text) <= 400 or any(ord(ch) < 32 for ch in text):
        raise SessionError("Invalid garment description")
    return text


def build_self_tryon_graph(prompt, refs, *, seed, width=768, height=1024):
    """FLUX.2 Klein 4B edit with 2-3 chained reference latents.

    The first reference is the base photo; every reference is attached to
    both the positive and the (zeroed) negative conditioning, as in the
    pinned official edit template and build_comfy_garment_preview_graph.
    """
    if (not 2 <= len(refs) <= 3 or width not in (512, 768, 1024) or height not in (512, 768, 1024)
            or not prompt.strip()):
        raise SessionError("Unsupported self try-on graph")

    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}
    g = {
        "1": node("UNETLoader", unet_name=COMFY_MODELS[0], weight_dtype="default"),
        "2": node("CLIPLoader", clip_name=COMFY_MODELS[1], type="flux2", device="default"),
        "3": node("VAELoader", vae_name=COMFY_MODELS[2]),
        "4": node("CLIPTextEncode", clip=["2", 0], text=prompt.strip()),
        "5": node("ConditioningZeroOut", conditioning=["4", 0]),
        "6": node("RandomNoise", noise_seed=int(seed) % (2 ** 31)),
        "7": node("KSamplerSelect", sampler_name="euler"),
        "8": node("Flux2Scheduler", steps=4, width=width, height=height),
        "9": node("EmptyFlux2LatentImage", width=width, height=height, batch_size=1),
        "12": node("VAEDecode", samples=["11", 0], vae=["3", 0]),
        "13": node("SaveImage", images=["12", 0], filename_prefix="rgai-self-tryon"),
    }
    pos, neg = ["4", 0], ["5", 0]
    for i, name in enumerate(refs):
        base = 20 + 4 * i
        g[str(base)] = node("LoadImage", image=name)
        g[str(base + 1)] = node("VAEEncode", pixels=[str(base), 0], vae=["3", 0])
        g[str(base + 2)] = node("ReferenceLatent", conditioning=pos, latent=[str(base + 1), 0])
        g[str(base + 3)] = node("ReferenceLatent", conditioning=neg, latent=[str(base + 1), 0])
        pos, neg = [str(base + 2), 0], [str(base + 3), 0]
    g["10"] = node("CFGGuider", model=["1", 0], positive=pos, negative=neg, cfg=1.0)
    g["11"] = node("SamplerCustomAdvanced", noise=["6", 0], guider=["10", 0],
                   sampler=["7", 0], sigmas=["8", 0], latent_image=["9", 0])
    return g


def run_self_tryon(comfy, job_seed, up, receipt):
    from PIL import Image
    garment = self_tryon_garment(os.environ)
    for role, blob in SELF_TRYON_INPUTS.items():
        data = up.get(blob, limit=8 * 1024 * 1024)
        target = comfy.folder / "input" / (role + ".png")
        target.write_bytes(data)
        with Image.open(target) as im:
            im.verify()
        with Image.open(target) as im:
            im.convert("RGB").save(target, "PNG")
    receipt["self_tryon_inputs"] = sorted(SELF_TRYON_INPUTS)
    done = 0
    for i, (name, roles, head) in enumerate(SELF_TRYON_VARIANTS):
        prompt = head.format(garment=garment) + SELF_TRYON_KEEP
        graph = build_self_tryon_graph(prompt, [r + ".png" for r in roles], seed=job_seed + i)
        try:
            files, seconds = comfy.run(graph, "13")
        except SessionError as exc:
            receipt["outputs"][name] = {"error": str(exc)[:500]}
            continue
        data = files[0].read_bytes()
        up.put(name + ".png", data, "image/png")
        receipt["outputs"][name] = {"capability": "self_tryon", "refs": list(roles),
                                    "seconds": seconds, "sha256": sha256(data).hexdigest(),
                                    "bytes": len(data), "quality": _image_quality(files[0])}
        receipt["steps"].append(name)
        done += 1
    if not done:
        raise SessionError("No self try-on image was produced")


def f5_inputs(env):
    """Start image name and motion prompt. Defaults are the one-pass session's
    (the F3 poster and F5_PROMPT); the /reel GPU path passes a retailer image
    name and a prompt, base64-encoded so no shell or YAML quoting applies."""
    import base64
    import re
    name = env.get("RGAI_F5_INPUT_NAME") or "f3-poster.png"
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}[.]png", name):
        raise SessionError("Invalid F5 input name")
    raw = env.get("RGAI_F5_PROMPT_B64")
    if not raw:
        return name, F5_PROMPT
    try:
        prompt = base64.b64decode(raw, validate=True).decode("utf-8").strip()
    except (ValueError, UnicodeDecodeError) as exc:
        raise SessionError("Invalid F5 prompt") from exc
    if not 3 <= len(prompt) <= 600 or any(ord(ch) < 32 for ch in prompt):
        raise SessionError("Invalid F5 prompt")
    return name, prompt


def run_f5(comfy, job_seed, up, receipt):
    from feature5_motion.infra.feature35_comfy_api_graphs import wan22_ti2v_5b_t4_preview, T4_PREVIEW
    from PIL import Image
    input_name, prompt = f5_inputs(os.environ)
    receipt["f5_input"] = input_name
    source = up.get(input_name)
    (comfy.folder / "input" / "start.png").write_bytes(source)
    with Image.open(comfy.folder / "input" / "start.png") as im:
        im.verify()
    graph = wan22_ti2v_5b_t4_preview(prompt=prompt, seed=job_seed, approved_input_file="start.png")["prompt"]
    files, seconds = comfy.run(graph, "11")
    files = sorted(files)
    if len(files) != T4_PREVIEW["frames"]:
        raise SessionError("Unexpected frame count %d" % len(files))
    frames = []
    for i, path in enumerate(files):
        data = path.read_bytes()
        up.put("f5-frames/frame_%03d.png" % i, data, "image/png")
        frames.append(sha256(data).hexdigest())
    qualities = [_image_quality(files[i]) for i in (0, len(files) // 2, len(files) - 1)]
    receipt["outputs"]["f5-motion"] = {"seconds": seconds, "frames": len(files),
                                       "fps": T4_PREVIEW["fps"], "width": T4_PREVIEW["width"],
                                       "height": T4_PREVIEW["height"], "frame_sha256": frames,
                                       "quality_first_mid_last": qualities}
    receipt["steps"].append("f5-motion")


# Owner 2026-12-07 (flat ad v3): "I should walk and show the rooms". Mode walk
# runs Wan 2.2 TI2V 5B (T4 preview profile, ~2 s) on several staged stills in
# one execution: inputs/walk.json {"clips": [{"name": "walk-hall",
# "image": "walk-01.png", "prompt": "..."}]} plus the walk-NN.png stills.
WALK_MAX = 4
WALK_BUDGET_SECONDS = 780  # job replicaTimeout is 900 s
WALK_NAME = re.compile(r"^walk-[a-z0-9-]{1,30}$")
WALK_IMAGE = re.compile(r"^walk-[0-9]{2}\.png$")


def walk_manifest(raw):
    try:
        clips = json.loads(raw)["clips"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SessionError("Invalid walk manifest") from exc
    if not isinstance(clips, list) or not 1 <= len(clips) <= WALK_MAX:
        raise SessionError("Walk manifest needs 1-%d clips" % WALK_MAX)
    names = set()
    for c in clips:
        if not isinstance(c, dict):
            raise SessionError("Invalid walk clip")
        name, image, prompt = c.get("name"), c.get("image"), c.get("prompt")
        if not (isinstance(name, str) and WALK_NAME.fullmatch(name)) or name in names:
            raise SessionError("Invalid walk clip name")
        if not (isinstance(image, str) and WALK_IMAGE.fullmatch(image)):
            raise SessionError("Invalid walk clip image")
        if not (isinstance(prompt, str) and 3 <= len(prompt) <= 600) or any(ord(ch) < 32 for ch in prompt):
            raise SessionError("Invalid walk clip prompt")
        names.add(name)
    return clips


def run_walk(comfy, job_seed, up, receipt, t0):
    from feature5_motion.infra.feature35_comfy_api_graphs import wan22_ti2v_5b_t4_preview, T4_PREVIEW
    from PIL import Image
    clips = walk_manifest(up.get("inputs/walk.json", limit=64 * 1024))
    per, done = None, 0
    for i, c in enumerate(clips):
        name = c["name"]
        if per is not None and time.monotonic() - t0 + per * 1.1 > WALK_BUDGET_SECONDS:
            receipt["outputs"][name] = {"skipped": "time budget"}
            continue
        start = comfy.folder / "input" / "start.png"
        start.write_bytes(up.get("inputs/" + c["image"], limit=8 * 1024 * 1024))
        with Image.open(start) as im:
            im.verify()
        graph = wan22_ti2v_5b_t4_preview(prompt=c["prompt"], seed=job_seed + i, approved_input_file="start.png",
                                         output_prefix="rgai-walk-%02d" % i)["prompt"]
        try:
            files, seconds = comfy.run(graph, "11")
        except SessionError as exc:
            receipt["outputs"][name] = {"error": str(exc)[:500]}
            continue
        files = sorted(files)
        per = seconds if per is None else max(per, seconds)
        for j, path in enumerate(files):
            up.put("%s/frame_%03d.png" % (name, j), path.read_bytes(), "image/png")
        receipt["outputs"][name] = {"seconds": seconds, "frames": len(files), "fps": T4_PREVIEW["fps"],
                                    "width": T4_PREVIEW["width"], "height": T4_PREVIEW["height"],
                                    "quality_mid": _image_quality(files[len(files) // 2])}
        receipt["steps"].append(name)
        done += 1
    if not done:
        raise SessionError("No walk clip was produced")


# Owner 2026-12-07 "Lets start on A100": mode talk runs Wan 2.2 S2V-14B on the
# A100: inputs/talk.json {"clips": [{"name": "talk-hall", "image": "talk-01.png",
# "audio": "talk-01.wav", "prompt": "...", "frames": 61, "steps": 20,
# "width": 480, "height": 832}]} plus the staged stills and voice WAVs.
TALK_MAX = 3
TALK_BUDGET_SECONDS = 830  # job replicaTimeout is 900 s
TALK_NAME = re.compile(r"^talk-[a-z0-9-]{1,30}$")
TALK_IMAGE = re.compile(r"^talk-[0-9]{2}\.png$")
TALK_AUDIO = re.compile(r"^talk-[0-9]{2}\.wav$")


def talk_manifest(raw):
    try:
        clips = json.loads(raw)["clips"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SessionError("Invalid talk manifest") from exc
    if not isinstance(clips, list) or not 1 <= len(clips) <= TALK_MAX:
        raise SessionError("Talk manifest needs 1-%d clips" % TALK_MAX)
    names = set()
    for c in clips:
        if not isinstance(c, dict):
            raise SessionError("Invalid talk clip")
        name, prompt = c.get("name"), c.get("prompt")
        if not (isinstance(name, str) and TALK_NAME.fullmatch(name)) or name in names:
            raise SessionError("Invalid talk clip name")
        if not (isinstance(c.get("image"), str) and TALK_IMAGE.fullmatch(c["image"])):
            raise SessionError("Invalid talk clip image")
        if not (isinstance(c.get("audio"), str) and TALK_AUDIO.fullmatch(c["audio"])):
            raise SessionError("Invalid talk clip audio")
        if not (isinstance(prompt, str) and 3 <= len(prompt) <= 600) or any(ord(ch) < 32 for ch in prompt):
            raise SessionError("Invalid talk clip prompt")
        for key, lo, hi in (("frames", 13, 237), ("steps", 4, 40), ("width", 320, 1280), ("height", 320, 1280)):
            if key in c and not (type(c[key]) is int and lo <= c[key] <= hi):
                raise SessionError("Invalid talk clip " + key)
        names.add(name)
    return clips


def run_talk(comfy, job_seed, up, receipt, t0):
    from feature5_motion.infra.feature35_comfy_api_graphs import wan22_s2v_14b, S2V
    from PIL import Image
    clips = talk_manifest(up.get("inputs/talk.json", limit=64 * 1024))
    done = 0
    for i, c in enumerate(clips):
        name = c["name"]
        left = TALK_BUDGET_SECONDS - (time.monotonic() - t0)
        if left < 120:
            receipt["outputs"][name] = {"skipped": "time budget"}
            continue
        image = comfy.folder / "input" / c["image"]
        image.write_bytes(up.get("inputs/" + c["image"], limit=8 * 1024 * 1024))
        with Image.open(image) as im:
            im.verify()
        (comfy.folder / "input" / c["audio"]).write_bytes(up.get("inputs/" + c["audio"], limit=8 * 1024 * 1024))
        frames = c.get("frames", S2V["max_frames"])
        size = (c.get("width", 480), c.get("height", 832))
        graph = wan22_s2v_14b(prompt=c["prompt"], seed=job_seed + i, image_file=c["image"], audio_file=c["audio"],
                              width=size[0], height=size[1], frames=frames, steps=c.get("steps", S2V["steps"]),
                              output_prefix="rgai-talk-%02d" % i)["prompt"]
        try:
            files, seconds = comfy.run(graph, "14", limit_s=left - 30)
        except SessionError as exc:
            receipt["outputs"][name] = {"error": str(exc)[:500]}
            continue
        files = sorted(files)
        for j, path in enumerate(files):
            up.put("%s/frame_%03d.png" % (name, j), path.read_bytes(), "image/png")
        up.put("%s/voice.wav" % name, (comfy.folder / "input" / c["audio"]).read_bytes(), "audio/wav")
        receipt["outputs"][name] = {"seconds": seconds, "frames": len(files), "fps": S2V["fps"],
                                    "width": size[0], "height": size[1], "steps": c.get("steps", S2V["steps"]),
                                    "quality_mid": _image_quality(files[len(files) // 2])}
        receipt["steps"].append(name)
        done += 1
    if not done:
        raise SessionError("No talk clip was produced")


def main():
    mode = os.environ.get("RGAI_SESSION_MODE")
    if mode not in ("f3", "f5", "self_tryon", "presenter", "walk", "talk"):
        raise SystemExit("RGAI_SESSION_MODE must be f3, f5, self_tryon, presenter, walk or talk")
    session = _uuid(os.environ.get("RGAI_SESSION_ID"), "RGAI_SESSION_ID")
    shop = _uuid(os.environ.get("RGAI_SHOP_ID"), "RGAI_SHOP_ID")
    up = Uploader(os.environ.get("RGAI_OUT_SAS"), session)
    os.environ.pop("RGAI_OUT_SAS", None)
    seed = int(session.replace("-", ""), 16) % (2 ** 31)
    receipt = {"schema": "retailgrowth.dev.gpu-session-execution.v1", "mode": mode,
               "session_id": session, "shop_id": shop, "started_unix": int(time.time()),
               "gpu": _gpu_info(), "steps": [], "outputs": {}, "ok": False,
               "human_reviewed": False, "commercial_publishing_allowed": False}
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="rgai-gpu-") as temp:
        folder = Path(temp)
        log = folder / "comfyui.log"
        comfy = None
        try:
            from feature5_motion.shared_model_mount import check_mounted_files
            check_mounted_files(MOUNT)
            receipt["model_mount_sizes_verified"] = True
            feature = {"f5": "feature5", "walk": "feature5", "talk": "s2v"}.get(mode, "feature3")
            boot = time.monotonic()
            comfy = Comfy(folder, feature, log)
            receipt["comfy_startup_seconds"] = round(time.monotonic() - boot, 2)
            receipt["comfy_devices"] = comfy.devices
            if mode == "f3":
                run_f3(comfy, seed, shop, up, receipt)
            elif mode == "self_tryon":
                run_self_tryon(comfy, seed, up, receipt)
            elif mode == "presenter":
                run_presenter(comfy, seed, up, receipt)
            elif mode == "walk":
                run_walk(comfy, seed, up, receipt, t0)
            elif mode == "talk":
                run_talk(comfy, seed, up, receipt, t0)
            else:
                run_f5(comfy, seed, up, receipt)
            receipt["ok"] = True
        except BaseException as exc:  # noqa: BLE001 - always record why
            receipt["error"] = (type(exc).__name__ + ": " + str(exc))[:2000]
            receipt["traceback"] = traceback.format_exc()[-4000:]
        finally:
            if comfy is not None:
                comfy.close()
            receipt["execution_seconds"] = round(time.monotonic() - t0, 2)
            try:
                if log.exists():
                    up.put(mode + "-comfyui.log", log.read_bytes()[-2 * 1024 * 1024:], "text/plain")
            finally:
                up.put(mode + "-receipt.json", json.dumps(receipt, indent=2).encode(), "application/json")
    print(json.dumps({k: receipt[k] for k in ("mode", "ok", "steps", "execution_seconds")}))
    return 0 if receipt["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
