"""Feature 3 opt-in GPU worker implementations; NEVER import inside HTTP Functions.

In production, invoke only after OptionalGPUProvider gates license/cost/tenant,
server-authorized asset bytes and quota/lease fencing. Model snapshot must be
pre-cached by an approved deployment and network-disabled at inference time.
"""
from __future__ import annotations

from io import BytesIO
import hashlib
import re
from pathlib import Path
from uuid import UUID

from PIL import Image, UnidentifiedImageError
from ai_providers_v2 import ProviderBlocked, _verified_png, CATEGORIES
from flux_t4_snapshot import verify_reviewed_flux_snapshot


def _image_bytes(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 25 * 1024 * 1024:
        raise ProviderBlocked("Invalid authorized source image")
    try:
        with Image.open(BytesIO(raw)) as image:
            if (image.format not in ("PNG", "JPEG", "WEBP")
                or image.width < 64 or image.height < 64
                or image.width > 8192 or image.height > 8192
                or image.width * image.height > 24_000_000
                or getattr(image, "n_frames", 1) != 1):
                raise ProviderBlocked("Unsafe image size or animation")
            return image.convert("RGB")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ProviderBlocked("Could not decode authorized source") from exc


class OfflineFluxKlein4B:
    """True Diffusers worker when preinstalled CUDA + reviewed local 4B weights.

    No package installation/model downloads happen on module import. Output
    contains imagery only: exact business words/offers MUST be placed by Pillow.
    """
    def __init__(self, weights_directory, *, approval_manifest=None, height=768, width=768, steps=4):
        self.weights = Path(weights_directory)
        self.height, self.width, self.steps = height, width, steps
        if (not self.weights.is_dir() or self.weights.is_symlink()
            or height not in (512, 768, 1024) or width not in (512, 768, 1024)
            or steps != 4):
            raise ProviderBlocked("Only approved preinstalled FLUX.2 Klein 4B weights allowed")
        # Apply the SAME complete snapshot gate to every worker instance,
        # including the durable paid adapter, not just the T4 sample entrypoint.
        # The operator must mount these reviewed bytes read-only for the entire
        # worker lifetime; the checksum pass is not a filesystem lock.
        if approval_manifest is None:
            raise ProviderBlocked("Full reviewed FLUX snapshot manifest required")
        receipt = verify_reviewed_flux_snapshot(self.weights, approval_manifest)
        if (receipt.get("weight_shards_sha256_verified") is not True
                or receipt.get("configs_sha256_verified") is not True
                or receipt.get("dependencies_operator_approved") is not True):
            raise ProviderBlocked("Complete reviewed FLUX model snapshot required")
        self._snapshot_receipt = dict(receipt)
        self.pipeline = None
        # Runtime proof is never inferred merely from a configured CUDA Docker image.
        self.actual_cuda_verified = False

    @property
    def snapshot_receipt(self):
        # Callers cannot mutate the worker's recorded verification receipt.
        return dict(self._snapshot_receipt)

    def __call__(self, job, inputs):
        self.actual_cuda_verified = False
        if job.capability not in ("text_to_image", "image_edit", "human_model", "background"):
            raise ProviderBlocked("Unsupported FLUX worker mode")
        if (type(inputs) is not dict or set(inputs) != set(job.source_asset_ids)
                or len(job.source_asset_ids) != (1 if job.capability == "image_edit" else 0)):
            raise ProviderBlocked("Exact authorized FLUX source references required")
        if job.capability != "image_edit" and inputs:
            raise ProviderBlocked("Unexpected image references")
        if not job.prompt.strip():
            raise ProviderBlocked("Approved visual brief required")
        try:
            import torch
            from diffusers import Flux2KleinPipeline
        except ImportError as exc:
            raise ProviderBlocked("Approved GPU inference dependencies not installed") from exc
        if not torch.cuda.is_available():
            raise ProviderBlocked("CUDA GPU not available")
        if self.pipeline is None:
            # Feature5 A100 was never provisioned. Feature3 prefers cheaper T4.
            # Tesla T4 (SM 7.5) has FP16 but NO native BF16: never hardcode BF16.
            capability = torch.cuda.get_device_capability()
            if not isinstance(capability, tuple) or capability[0] < 7:
                raise ProviderBlocked("Unsupported CUDA compute capability")
            has_bf16 = (capability[0] >= 8 and
                        bool(getattr(torch.cuda, "is_bf16_supported", lambda: False)()))
            gpu_dtype = torch.bfloat16 if has_bf16 else torch.float16
            available_vram = torch.cuda.get_device_properties(0).total_memory
            if available_vram < 14 * 1024 ** 3:
                raise ProviderBlocked("Insufficient CUDA memory for reviewed FLUX.2 Klein 4B")
            pipe = Flux2KleinPipeline.from_pretrained(
                str(self.weights), torch_dtype=gpu_dtype,
                local_files_only=True,
            )
            if available_vram < 20 * 1024 ** 3:
                # T4's 16GB budget needs verified Accelerate CPU offload.
                # Do NOT attempt a risky full GPU .to() as fallback.
                try:
                    pipe.enable_model_cpu_offload()
                except (AttributeError, ImportError, RuntimeError) as exc:
                    raise ProviderBlocked("T4 requires compatible CPU offload setup") from exc
            else:
                pipe.to("cuda")
            self.pipeline = pipe
        brief = job.prompt.strip()
        if job.capability == "human_model":
            brief = "Photorealistic adult fashion model, professional clothing advertisement. " + brief
        kwargs = {"prompt": brief, "height": self.height, "width": self.width,
                  "num_inference_steps": self.steps, "guidance_scale": 1.0,
                  "generator": torch.Generator(device="cuda").manual_seed(
                      int(UUID(job.job_id)) % (2 ** 31)),
                  }
        if inputs:
            kwargs["image"] = _image_bytes(next(iter(inputs.values())))
        # Reset the per-device peak after loading weights. A cached pipeline or
        # a previous request must not make a CPU-only result look GPU-executed.
        torch.cuda.synchronize(0)
        baseline = int(torch.cuda.memory_allocated(0))
        torch.cuda.reset_peak_memory_stats(0)
        output = self.pipeline(**kwargs).images[0]
        torch.cuda.synchronize(0)
        peak = int(torch.cuda.max_memory_allocated(0))
        if baseline < 0 or peak <= baseline:
            raise ProviderBlocked("CUDA pipeline did not allocate device memory during this inference")
        if not isinstance(output, Image.Image):
            raise ProviderBlocked("FLUX failed to return an image")
        buffer = BytesIO()
        output.convert("RGB").save(buffer, format="PNG")
        payload = buffer.getvalue()
        self.actual_cuda_verified = True
        return payload


def verify_try_on_runtime_artifacts(root, approval):
    """Verify an independently reviewed, offline VTON distribution.

    The reviewed image must mount the runtime read-only for its lifetime.
    A hash manifest proves byte identity, not legal rights or isolation.
    """
    if (type(approval) is not dict or set(approval) != {
            "commercial_use_approved", "component_sha", "weight_license_evidence",
            "offline_runtime_approved", "artifact_sha256"}
            or approval.get("commercial_use_approved") is not True
            or approval.get("offline_runtime_approved") is not True
            or type(approval.get("component_sha")) is not str
            or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", approval["component_sha"])
            or type(approval.get("weight_license_evidence")) is not str
            or not 1 <= len(approval["weight_license_evidence"].strip()) <= 512):
        raise ProviderBlocked("Compliant parser replacement/weights not approved")
    root = Path(root)
    if not root.is_absolute() or not root.is_dir() or root.resolve()!=root:
        raise ProviderBlocked("Exact reviewed offline VTON runtime directory required")
    inventory = approval["artifact_sha256"]
    if (type(inventory) is not dict or not 1 <= len(inventory) <= 1024
            or not all(type(name) is str and re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", name)
                       and all(part not in (".","..") for part in name.split("/"))
                       and type(digest) is str and re.fullmatch(r"[a-f0-9]{64}", digest)
                       for name,digest in inventory.items())):
        raise ProviderBlocked("Complete reviewed VTON artifact hash inventory required")
    actual = set()
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ProviderBlocked("Linked VTON runtime artifact denied")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ProviderBlocked("Nonregular VTON runtime artifact denied")
        relative = path.relative_to(root).as_posix()
        if relative not in inventory:
            raise ProviderBlocked("Unexpected unreviewed VTON runtime artifact")
        stat = path.stat()
        total += stat.st_size
        if stat.st_nlink != 1 or stat.st_size <= 0 or total > 32*1024**3:
            raise ProviderBlocked("VTON runtime artifact outside reviewed bounds")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream,"sha256").hexdigest()
        if digest != inventory[relative]:
            raise ProviderBlocked("VTON runtime artifact hash mismatch")
        actual.add(relative)
    if actual != set(inventory):
        raise ProviderBlocked("Reviewed VTON runtime artifact missing")
    return {"artifact_count":len(actual),"artifact_bytes":total,"component_sha":approval["component_sha"]}


class ReviewedTryOn:
    """One-shot adapter for an independently reviewed FASHN-compatible pipeline.

    No automatic upstream parser, package install, or weight download. The
    reviewed factory must be supplied by immutable deployment code; it receives
    only the verified local runtime root. No customer data goes to a URL.
    """
    def __init__(self, reviewed_pipeline_factory=None, *, parser_approval=None,
                 runtime_root=None):
        if not callable(reviewed_pipeline_factory) or runtime_root is None:
            raise ProviderBlocked("Compliant parser replacement/weights not approved")
        self.runtime_root = Path(runtime_root)
        self.runtime_receipt = verify_try_on_runtime_artifacts(self.runtime_root,parser_approval)
        self.pipeline_factory = reviewed_pipeline_factory
        self._used = False

    def __call__(self, job, inputs):
        if (self._used or job.capability != "virtual_try_on"
                or type(job.attempt) is not int or job.attempt != 1
                or type(job.source_asset_ids) is not tuple
                or len(job.source_asset_ids) != 2 or len(set(job.source_asset_ids)) != 2
                or job.category not in CATEGORIES or type(inputs) is not dict
                or set(inputs) != set(job.source_asset_ids)):
            raise ProviderBlocked("Exact one-shot role-bound try-on operation required")
        garment, person = (_image_bytes(inputs[key]) for key in job.source_asset_ids)
        self._used = True
        pipeline = self.pipeline_factory(self.runtime_root)
        if not callable(pipeline):
            raise ProviderBlocked("Invalid patched VTON pipeline")
        result = pipeline(person_image=person, garment_image=garment,
                          category=job.category)
        images = getattr(result,"images",None)
        if (type(images) not in (list,tuple) or len(images)!=1
                or not isinstance(images[0],Image.Image)):
            raise ProviderBlocked("Exactly one try-on candidate image required")
        image = images[0]
        if (not 256<=image.width<=8192 or not 256<=image.height<=8192
                or image.width*image.height>24_000_000
                or getattr(image,"n_frames",1)!=1):
            raise ProviderBlocked("Unsafe try-on output dimensions")
        # Fresh image strips any provider-supplied text/EXIF/ICC metadata.
        clean = Image.new("RGB",image.size)
        clean.paste(image.convert("RGB"))
        buffer = BytesIO()
        clean.save(buffer,"PNG")
        return _verified_png(buffer.getvalue())


def build_reviewed_try_on_provider(*, config, **runtime_options):
    """Compose with existing durable private output, paid claim and role gates."""
    from ai_providers_v2 import OptionalGPUProvider, FASHN_VTON_15
    if (config.name != FASHN_VTON_15.name or config.version != FASHN_VTON_15.version
            or config.capabilities != FASHN_VTON_15.capabilities
            or config.code_license != "Apache-2.0" or config.weights_license != "Apache-2.0"
            or config.max_attempts != 1):
        raise ProviderBlocked("Exact reviewed VTON one-shot provider configuration required")
    if not (config.dependency_licenses_approved and config.cost_approved and config.gpu_deployed):
        return OptionalGPUProvider(config)
    return OptionalGPUProvider(config,ReviewedTryOn(**runtime_options))


class ReviewedBackgroundRemoval:
    """Explicit licensed segmentation runner; never rembg's auto-download default."""
    def __init__(self, remove_fn=None, *, model_provenance=None):
        if (not callable(remove_fn) or not isinstance(model_provenance, dict)
            or model_provenance.get("commercial_use_approved") is not True
            or not model_provenance.get("weight_sha256")
            or not model_provenance.get("model_name")):
            raise ProviderBlocked("Background-removal model licensing incomplete")
        self.remove_fn = remove_fn

    def __call__(self, job, inputs):
        if job.capability != "background_remove" or len(inputs) != 1:
            raise ProviderBlocked("Background removal needs exactly one private source")
        original = _image_bytes(next(iter(inputs.values())))
        output = self.remove_fn(original)
        if not isinstance(output, Image.Image):
            raise ProviderBlocked("Invalid segmentation result")
        buffer = BytesIO()
        output.save(buffer, "PNG")
        return buffer.getvalue()


# Restored shared ComfyUI lane: no second Diffusers snapshot required.
COMFY_REVISION = "79cf64c21a1dba50749945ba9fe2e3a692f45438"
COMFY_TEMPLATE_REVISION = "e7cd011d4ded3411c2f481200544f0be6fdc962e"
COMFY_MOUNT = "/mnt/retailgrowth-models"
COMFY_MODELS = ("flux-2-klein-4b.safetensors", "qwen_3_4b.safetensors", "flux2-vae.safetensors")


def build_comfy_flux_graph(job, *, width=768, height=768, edit=False):
    """Native API graph, flattened from pinned official distilled templates.

    Never accepts arbitrary client graphs, filenames, custom nodes or model
    overrides. Full precision staged weights replace the edit template's FP8
    filename; actual hardware compatibility/quality remains a paid canary.
    """
    from ai_providers_v2 import FLUX_KLEIN_4B
    job.validate(FLUX_KLEIN_4B)
    if (type(width) is not int or type(height) is not int
            or width not in (512,768,1024) or height not in (512,768,1024)
            or type(edit) is not bool or edit != (job.capability=="image_edit")
            or len(job.source_asset_ids)!=(1 if edit else 0)
            or not job.prompt.strip()):
        raise ProviderBlocked("Unsupported fixed ComfyUI FLUX job")
    brief=job.prompt.strip()
    if job.capability=="human_model":
        brief="Photorealistic synthetic adult fashion model. "+brief
    def node(kind, **inputs):
        return {"class_type":kind,"inputs":inputs}
    graph={
        "1":node("UNETLoader",unet_name=COMFY_MODELS[0],weight_dtype="default"),
        "2":node("CLIPLoader",clip_name=COMFY_MODELS[1],type="flux2",device="default"),
        "3":node("VAELoader",vae_name=COMFY_MODELS[2]),
        "4":node("CLIPTextEncode",clip=["2",0],text=brief),
        "5":node("ConditioningZeroOut",conditioning=["4",0]),
        "6":node("RandomNoise",noise_seed=int(UUID(job.job_id))%(2**31)),
        "7":node("KSamplerSelect",sampler_name="euler"),
        "8":node("Flux2Scheduler",steps=4,width=width,height=height),
        "9":node("EmptyFlux2LatentImage",width=width,height=height,batch_size=1),
        "10":node("CFGGuider",model=["1",0],positive=["4",0],negative=["5",0],cfg=1.0),
        "11":node("SamplerCustomAdvanced",noise=["6",0],guider=["10",0],
                  sampler=["7",0],sigmas=["8",0],latent_image=["9",0]),
        "12":node("VAEDecode",samples=["11",0],vae=["3",0]),
        "13":node("SaveImage",images=["12",0],filename_prefix="rgai-result"),
    }
    if edit:
        graph.update({
            "14":node("LoadImage",image="reference.png"),
            "15":node("VAEEncode",pixels=["14",0],vae=["3",0]),
            "16":node("ReferenceLatent",conditioning=["4",0],latent=["15",0]),
            "17":node("ReferenceLatent",conditioning=["5",0],latent=["15",0]),
        })
        graph["10"]["inputs"].update(positive=["16",0],negative=["17",0])
    return graph


def build_comfy_garment_preview_graph(job, *, width=768, height=768):
    """Private experimental two-reference garment visualization, not fit proof.

    Source order is garment, person ONLY after the durable VTON role binder.
    Uses the same reviewed FLUX files, no separate parser or weights.
    """
    from dataclasses import replace
    if (job.capability != "virtual_try_on" or type(job.attempt) is not int
            or job.attempt != 1 or type(job.source_asset_ids) is not tuple
            or len(job.source_asset_ids)!=2 or len(set(job.source_asset_ids))!=2
            or job.category not in CATEGORIES):
        raise ProviderBlocked("Exact role-bound garment preview required")
    garment, person = job.source_asset_ids
    prompt=("Image 1 is the synthetic adult person. Image 2 is the original garment. "
            "Dress the same adult in the garment from image 2 ("+job.category+"). "
            "Preserve garment color, pattern, neckline, sleeves, length and embroidery. "
            "Retain the person and pose. Produce a private unreviewed catalog preview.")
    edited=replace(job,capability="image_edit",source_asset_ids=(person,),category=None,prompt=prompt)
    graph=build_comfy_flux_graph(edited,width=width,height=height,edit=True)
    graph.update({
        "18":{"class_type":"LoadImage","inputs":{"image":"garment.png"}},
        "19":{"class_type":"VAEEncode","inputs":{"pixels":["18",0],"vae":["3",0]}},
        "20":{"class_type":"ReferenceLatent","inputs":{"conditioning":["16",0],"latent":["19",0]}},
        "21":{"class_type":"ReferenceLatent","inputs":{"conditioning":["17",0],"latent":["19",0]}},
    })
    graph["10"]["inputs"].update(positive=["20",0],negative=["21",0])
    return graph


def _comfy_json(port, route, body=None, *, timeout=5):
    """Fixed loopback only, no proxy, redirect, secrets or arbitrary URL."""
    import json
    from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            return None
    url="http://127.0.0.1:"+str(port)+route
    data=None if body is None else json.dumps(body,separators=(",",":")).encode()
    req=Request(url,data=data,headers={"Content-Type":"application/json",
                                     "Accept":"application/json","Accept-Encoding":"identity"})
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=timeout) as response:
        if (response.geturl()!=url or response.getcode()!=200
                or response.headers.get("Content-Encoding","identity").lower()!="identity"):
            raise ProviderBlocked("Unexpected ComfyUI response")
        raw=response.read(1024*1024+1)
    if len(raw)>1024*1024:
        raise ProviderBlocked("Oversized ComfyUI response")
    from flux_t4_snapshot import _load_strict_json
    out=_load_strict_json(raw.decode("utf-8"))
    if type(out) is not dict:
        raise ProviderBlocked("Malformed ComfyUI response")
    return out


class ComfyFluxKlein4B:
    """One private, supervised process per durable job, using existing share.

    Construct only in the reviewed GPU image; no launch on import/construct.
    The outer OptionalGPUProvider enforces current rights, claim, quota and
    private settlement. The operator must isolate the container network,
    verify its immutable image and read-only mount, and use an approved cost
    quote. No actual CUDA/quality evidence is inferred from a PNG response.
    """
    def __init__(self, *, comfy_root, model_root=COMFY_MOUNT,
                 runtime_approval=None, width=768,height=768,timeout_seconds=240,
                 garment_preview=False):
        import os
        if (type(runtime_approval) is not dict
                or runtime_approval.get("comfy_revision")!=COMFY_REVISION
                or runtime_approval.get("dependency_use_approved") is not True
                or runtime_approval.get("private_container_isolation") is not True
                or runtime_approval.get("readonly_mount_verified") is not True
                or type(timeout_seconds) is not int or not 30<=timeout_seconds<=720
                or width not in (512,768,1024) or height not in (512,768,1024)):
            raise ProviderBlocked("Reviewed isolated ComfyUI runtime required")
        self.root=Path(comfy_root)
        self.models=Path(model_root)
        if (not self.root.is_absolute() or self.root.is_symlink()
                or not (self.root/"main.py").is_file() or (self.root/"main.py").is_symlink()
                or not self.models.is_absolute() or self.models.is_symlink()
                or self.models!=Path(COMFY_MOUNT)):
            raise ProviderBlocked("Exact private ComfyUI model mount required")
        # Reuse the existing six-file inventory and secure manifest/stat
        # verifier; no model transfer and no automatic 34 GB rehash.
        from feature5_motion.shared_model_mount import (
            read_private_manifest,validate_manifest,check_mounted_files,PreflightError)
        try:
            revisions=validate_manifest(read_private_manifest(self.models/"models-sha256-manifest.json"))
            check_mounted_files(self.models)
        except (PreflightError,OSError,ValueError) as exc:
            raise ProviderBlocked("Existing shared model manifest/mount invalid") from exc
        # An approved image must not contain alternate checkpoints or a
        # default extra-model-path config that can shadow the shared names.
        if (self.root/"extra_model_paths.yaml").exists() or (self.root/"extra_model_paths.yaml").is_symlink():
            raise ProviderBlocked("Unexpected ComfyUI default model configuration")
        for path in (self.root/"models").rglob("*"):
            if path.is_symlink() or (path.is_file() and path.suffix.lower() in
                    (".safetensors",".bin",".pt",".pth",".ckpt",".gguf")):
                raise ProviderBlocked("Unexpected bundled checkpoint or linked model directory")
        if type(garment_preview) is not bool:
            raise ProviderBlocked("Explicit garment preview mode required")
        self.garment_preview=garment_preview
        self.width,self.height,self.timeout_seconds=width,height,timeout_seconds
        self._used=False
        self._model_receipt={"manifest_metadata_verified":True,
            "mounted_sizes_verified":True,"model_bodies_rehashed":False,
            "revisions":dict(revisions),"gpu_execution_verified":False}

    @property
    def model_receipt(self):
        from copy import deepcopy
        return deepcopy(self._model_receipt)

    def __call__(self,job,inputs):
        import os,signal,socket,subprocess,sys,tempfile,time
        from uuid import uuid4
        from urllib.error import URLError
        from ai_providers_v2 import _verified_png
        if self._used:
            raise ProviderBlocked("One isolated ComfyUI job per runner")
        edit=job.capability=="image_edit"
        preview=job.capability=="virtual_try_on"
        if preview:
            if not getattr(self,"garment_preview",False):
                raise ProviderBlocked("Separate garment preview mode required")
            graph=build_comfy_garment_preview_graph(job,width=self.width,height=self.height)
        else:
            graph=build_comfy_flux_graph(job,width=self.width,height=self.height,edit=edit)
        if type(inputs) is not dict or set(inputs)!=set(job.source_asset_ids):
            raise ProviderBlocked("Unexpected private ComfyUI input set")
        self._used=True
        with tempfile.TemporaryDirectory(prefix="rgai-f3-comfy-") as temp:
            folder=Path(temp)
            for name in ("input","output","temp","user","home"):
                (folder/name).mkdir(mode=0o700)
            if preview:
                for asset,name in ((job.source_asset_ids[1],"reference.png"),(job.source_asset_ids[0],"garment.png")):
                    source=_image_bytes(inputs[asset])
                    source.thumbnail((1024,1024),Image.Resampling.LANCZOS)
                    source.save(folder/"input"/name,"PNG")
            if edit:
                source=_image_bytes(inputs[job.source_asset_ids[0]])
                source.thumbnail((1024,1024),Image.Resampling.LANCZOS)
                source.save(folder/"input"/"reference.png","PNG")
            # Only the F3 paths are visible to the F3 process. No model copies.
            config=folder/"models.yaml"
            config.write_text("retailgrowth_feature3:\n"
                "  base_path: /mnt/retailgrowth-models/feature3\n"
                "  is_default: true\n"
                "  diffusion_models: diffusion_models\n"
                "  text_encoders: text_encoders\n"
                "  vae: vae\n",encoding="utf-8")
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1",0))
                port=sock.getsockname()[1]
            command=[sys.executable,str(self.root/"main.py"),"--listen","127.0.0.1",
                "--port",str(port),"--disable-auto-launch","--disable-all-custom-nodes","--offline",
                "--extra-model-paths-config",str(config),"--input-directory",str(folder/"input"),
                "--output-directory",str(folder/"output"),"--temp-directory",str(folder/"temp"),
                "--user-directory",str(folder/"user")]
            # Do not hand database, storage or provider credentials to ComfyUI.
            env={key:value for key,value in os.environ.items() if key in (
                "PATH","LD_LIBRARY_PATH","CUDA_VISIBLE_DEVICES","NVIDIA_VISIBLE_DEVICES",
                "NVIDIA_DRIVER_CAPABILITIES","LANG","LC_ALL")}
            env.update(HOME=str(folder/"home"),HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",
                       HF_DATASETS_OFFLINE="1",PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1")
            deadline=time.monotonic()+self.timeout_seconds
            process=subprocess.Popen(command,cwd=self.root,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                start_new_session=True)
            def remaining():
                seconds=deadline-time.monotonic()
                if seconds<=0 or process.poll() is not None:
                    raise ProviderBlocked("ComfyUI worker exited or exceeded deadline")
                return min(5,seconds)
            try:
                while True:
                    try:
                        status=_comfy_json(port,"/system_stats",timeout=remaining())
                    except (OSError,URLError):
                        time.sleep(0.25)
                        continue
                    if type(status.get("devices")) is not list or not any(
                        type(d) is dict and d.get("type")=="cuda" for d in status["devices"]):
                        raise ProviderBlocked("ComfyUI did not report a CUDA device")
                    break
                # POST exactly once. A lost ACK is uncertain and NEVER retried.
                ack=_comfy_json(port,"/prompt",{"prompt":graph,"client_id":str(uuid4())},
                                timeout=remaining())
                prompt_id=ack.get("prompt_id")
                try:
                    if type(prompt_id) is not str or str(UUID(prompt_id))!=prompt_id or ack.get("node_errors")!={}:
                        raise ValueError()
                except (ValueError,TypeError,AttributeError) as exc:
                    raise ProviderBlocked("ComfyUI prompt ACK unconfirmed") from exc
                while True:
                    history=_comfy_json(port,"/history/"+prompt_id,timeout=remaining())
                    if history=={}:
                        time.sleep(0.25)
                        continue
                    if set(history)!={prompt_id} or type(history[prompt_id]) is not dict:
                        raise ProviderBlocked("Foreign ComfyUI history")
                    record=history[prompt_id]
                    state=record.get("status")
                    if type(state) is not dict or state.get("completed") is not True or state.get("status_str")!="success":
                        raise ProviderBlocked("ComfyUI inference not confirmed successful")
                    outputs=record.get("outputs")
                    if type(outputs) is not dict or set(outputs)!={"13"}:
                        raise ProviderBlocked("Unexpected ComfyUI output nodes")
                    images=outputs["13"].get("images") if type(outputs["13"]) is dict else None
                    if type(images) is not list or len(images)!=1 or type(images[0]) is not dict:
                        raise ProviderBlocked("Exactly one private PNG required")
                    item=images[0]
                    import re
                    name=item.get("filename")
                    if (item.get("type")!="output" or item.get("subfolder")!=""
                            or type(name) is not str or not re.fullmatch(r"rgai-result_[0-9]{5}_.png",name)):
                        raise ProviderBlocked("Untrusted ComfyUI output path")
                    path=folder/"output"/name
                    # The worker owns this isolated directory. No symlink or
                    # unbounded read; canonicalize the PNG to strip graph metadata.
                    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
                    with os.fdopen(fd,"rb") as stream:
                        import stat
                        info=os.fstat(stream.fileno())
                        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 64<info.st_size<=25*1024*1024:
                            raise ProviderBlocked("Invalid private ComfyUI file")
                        raw=stream.read(25*1024*1024+1)
                    raw=_verified_png(raw)
                    with Image.open(BytesIO(raw)) as im:
                        if im.size!=(self.width,self.height):
                            raise ProviderBlocked("Unexpected generated dimensions")
                        out=BytesIO()
                        im.convert("RGB").save(out,"PNG")
                    return _verified_png(out.getvalue())
            finally:
                # Always terminate the private process group, including after
                # timeout or uncertain ACK; never reuse caches across tenants.
                try:
                    os.killpg(process.pid,signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid,signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait(timeout=5)


def build_comfy_flux_provider(*, config, **runtime_options):
    """Compose with the existing one-shot durable provider, default OFF."""
    from ai_providers_v2 import OptionalGPUProvider, FLUX_KLEIN_4B
    if (config.name!="flux2-klein-4b-comfyui" or config.code_license!="GPL-3.0"
            or config.weights_license!="Apache-2.0" or config.capabilities!=FLUX_KLEIN_4B.capabilities
            or config.max_attempts!=1):
        raise ProviderBlocked("Exact reviewed ComfyUI FLUX provider configuration required")
    # Disabled config stays disabled without reading a real mount or spawning.
    if not (config.dependency_licenses_approved and config.cost_approved and config.gpu_deployed):
        return OptionalGPUProvider(config)
    if config.max_execution_seconds<runtime_options.get("timeout_seconds",240)+10:
        raise ProviderBlocked("Durable time budget must cover worker cleanup")
    return OptionalGPUProvider(config,ComfyFluxKlein4B(**runtime_options))


def build_comfy_garment_preview_provider(*, config, **runtime_options):
    """Optional private FLUX garment edit; never claims specialist VTON fidelity."""
    from ai_providers_v2 import OptionalGPUProvider
    if (config.name!="flux2-klein-4b-garment-preview" or config.code_license!="GPL-3.0"
            or config.weights_license!="Apache-2.0" or config.capabilities!=frozenset({"virtual_try_on"})
            or config.max_attempts!=1 or "garment_preview" in runtime_options):
        raise ProviderBlocked("Exact reviewed private garment preview configuration required")
    if not (config.dependency_licenses_approved and config.cost_approved and config.gpu_deployed):
        return OptionalGPUProvider(config)
    if config.max_execution_seconds<runtime_options.get("timeout_seconds",240)+10:
        raise ProviderBlocked("Durable time budget must cover worker cleanup")
    return OptionalGPUProvider(config,ComfyFluxKlein4B(garment_preview=True,**runtime_options))
