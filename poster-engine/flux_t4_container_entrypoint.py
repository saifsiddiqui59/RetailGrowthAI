"""Isolated one-shot FLUX.2 Klein 4B Azure T4 job. NOT a public web API.

Only consumes already-authorized, private, immutable, operator-staged model
weights and a private bounded job request. Never downloads weights at runtime,
connects to a tenant database, reserves arbitrary GPU spend, or publishes
outputs. Model outputs remain DRAFT/unreviewed until reviewed and registered.
"""
from __future__ import annotations
import argparse
import json
import os
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from time import monotonic
from uuid import UUID

from ai_providers_v2 import InferenceJob, ProviderBlocked, _verified_png
from gpu_worker_v2 import OfflineFluxKlein4B, ComfyFluxKlein4B, COMFY_MOUNT
from flux_t4_snapshot import _load_strict_json

MAX_JOB_BYTES = 4096
MAX_SECONDS = 600
MAX_CONTAINER_SECONDS = 900


def _verify_one_shot_budget():
    """No GPU job without an operator's complete estimated all-in compute rate.

    This cannot cap Azure storage/egress or billing outside the container
    lifetime; those require a separate resource budget and cleanup review.
    """
    if os.environ.get("RETAIL_FLUX_PAID_ONE_SHOT_APPROVED") != "1":
        raise ProviderBlocked("Protected FLUX one-shot spend approval is absent")
    try:
        rate = Decimal(os.environ["RETAIL_FLUX_TOTAL_RATE_USD_PER_SECOND"])
        cap = Decimal(os.environ["RETAIL_FLUX_MAX_USD_PER_RUN"])
    except (KeyError, InvalidOperation) as exc:
        raise ProviderBlocked("Verified Azure GPU+CPU+RAM price and spend cap required") from exc
    if (not rate.is_finite() or not cap.is_finite() or rate <= 0 or cap <= 0
        or cap > Decimal("2.50") or rate * MAX_CONTAINER_SECONDS > cap):
        raise ProviderBlocked("FLUX worst-case GPU job exceeds approved spending estimate")
    return str(rate * MAX_CONTAINER_SECONDS)


def _private_dir(value):
    path = Path(value)
    if not path.is_absolute() or path.is_symlink():
        raise ProviderBlocked("An absolute private output path is required")
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise ProviderBlocked("Output must be a new or empty private directory")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path.resolve(strict=True)


def _read_job(path):
    if not path.is_absolute() or not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_JOB_BYTES:
        raise ProviderBlocked("A bounded private job JSON file is required")
    data = _load_strict_json(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or set(data) !=
        {"schema", "shop_id", "job_id", "capability", "prompt"}
        or data["schema"] != "retailgrowth.feature3.flux-single-sample.v1"
        or data["capability"] not in ("text_to_image", "human_model")
        or not isinstance(data["prompt"], str) or not 5 <= len(data["prompt"].strip()) <= 500
        or any(term in data["prompt"].lower() for term in ("child model", "underage model", "minor model"))
    ):
        raise ProviderBlocked("Invalid, non-adult or excessive FLUX job")
    try:
        if str(UUID(data["shop_id"])) != data["shop_id"] or str(UUID(data["job_id"])) != data["job_id"]:
            raise ValueError("Invalid scope")
    except (TypeError, KeyError, ValueError) as exc:
        raise ProviderBlocked("Scoped job UUIDs are required") from exc
    return InferenceJob(
        shop_id=data["shop_id"], job_id=data["job_id"],
        capability=data["capability"], prompt=data["prompt"],
    )


def run_one(*, weights, approval, request, output):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["DIFFUSERS_OFFLINE"] = "1"
    maximum_estimated_compute_usd = _verify_one_shot_budget()
    job = _read_job(Path(request))
    # The worker verifies every approved shard/config before any CUDA import.
    # Reuse its receipt rather than hashing the multi-GB snapshot twice.
    worker = OfflineFluxKlein4B(weights, approval_manifest=approval, height=512, width=512)
    manifest = worker.snapshot_receipt
    if (manifest.get("weight_shards_sha256_verified") is not True
            or manifest.get("configs_sha256_verified") is not True
            or manifest.get("dependencies_operator_approved") is not True):
        raise ProviderBlocked("All FLUX shard/config digests must be verified before GPU billing")
    dest = _private_dir(output)
    t0 = monotonic()
    payload = _verified_png(worker(job, {}))
    seconds = monotonic() - t0
    # A mocked Pillow PNG is NOT real inference. Fail closed unless the
    # concrete CUDA worker confirmed actual GPU execution and synchronization.
    if getattr(worker, "actual_cuda_verified", False) is not True:
        raise ProviderBlocked("FLUX runtime CUDA inference has not been verified")
    if seconds > MAX_SECONDS:
        raise ProviderBlocked("FLUX exceeded the approved per-execution time")
    output_file = dest / "flux-unreviewed.png"
    if output_file.exists():
        raise ProviderBlocked("Immutable output already exists")
    with output_file.open("xb") as fd:
        fd.write(payload)
    receipt = {
        "schema": "retailgrowth.feature3.flux-t4-result.v1",
        "shop_id": job.shop_id, "job_id": job.job_id,
        "repository": manifest["repository"], "revision_sha": manifest["revision_sha"],
        "image_sha256": sha256(payload).hexdigest(),
        "generation_executed": True, "actual_cuda_verified": True,
        "human_reviewed": False, "registered_private_media": False,
        "commercial_publishing_allowed": False,
        "image_size": len(payload), "inference_seconds": round(seconds, 3),
        "operator_estimated_max_process_compute_usd": maximum_estimated_compute_usd,
    }
    with (dest / "unreviewed-receipt.json").open("x", encoding="utf-8") as fd:
        json.dump(receipt, fd, indent=2)
    return receipt


def run_one_comfy(*, weights, approval, request, output):
    """Explicit synthetic DEV canary, not the durable retailer queue worker.

    Reuse the shared mounted ComfyUI model inventory. The canary does not
    register media, claim actual CUDA proof, or publish anything. The
    protected shared GPU admission authority is external and must serialize
    Feature3 and Feature5 starts; environment flags are not a distributed lock.
    """
    if (os.environ.get("RETAIL_FEATURE35_LEASE_PROTOCOL_ACTIVE")!="YES"
            or os.environ.get("RETAIL_FEATURE3_GPU_ENABLED")!="1"
            or os.environ.get("RETAIL_FEATURE3_COMFY_SHARED_MODELS_APPROVED")!="YES"
            or os.environ.get("RETAIL_FEATURE3_FLUX_START_APPROVED")!="YES"
            or os.environ.get("RETAIL_FEATURE35_EXCLUSIVE_ADMISSION_APPROVED")!="YES"):
        raise ProviderBlocked("Explicit protected shared GPU canary gates absent")
    worst=_verify_one_shot_budget()
    if Decimal(worst)>Decimal("2.50"):
        raise ProviderBlocked("Shared FLUX canary exceeds $2.50 estimate")
    if Path(weights)!=Path(COMFY_MOUNT):
        raise ProviderBlocked("Existing shared model mount required")
    job=_read_job(Path(request))
    path=Path(approval)
    if (not path.is_absolute() or path.is_symlink() or not path.is_file()
            or not 0<path.stat().st_size<=16384):
        raise ProviderBlocked("Bounded reviewed runtime approval required")
    approved=_load_strict_json(path.read_text(encoding="utf-8"))
    if type(approved) is not dict or set(approved)!={
            "comfy_revision","dependency_use_approved","private_container_isolation",
            "readonly_mount_verified","synthetic_dev_canary_only"} or approved.get(
            "synthetic_dev_canary_only") is not True:
        raise ProviderBlocked("Synthetic DEV-only reviewed runtime required")
    dest=_private_dir(output)
    worker=ComfyFluxKlein4B(comfy_root="/opt/ComfyUI",model_root=weights,
                          runtime_approval=approved,width=512,height=512,
                          timeout_seconds=MAX_SECONDS-10)
    t0=monotonic()
    payload=_verified_png(worker(job,{}))
    seconds=monotonic()-t0
    if seconds>MAX_SECONDS:
        raise ProviderBlocked("ComfyUI exceeded the approved canary deadline")
    with (dest/"flux-unreviewed.png").open("xb") as fd:
        fd.write(payload)
    receipt={"schema":"retailgrowth.feature3.comfyui-dev-canary.v1",
        "shop_id":job.shop_id,"job_id":job.job_id,
        "image_sha256":sha256(payload).hexdigest(),"image_size":len(payload),
        "inference_seconds":round(seconds,3),"generation_executed":True,
        "runtime_reported_cuda_device":True,"actual_cuda_verified":False,
        "model_receipt":worker.model_receipt,"human_reviewed":False,
        "registered_private_media":False,"commercial_publishing_allowed":False,
        "operator_estimated_max_process_compute_usd":worst}
    with (dest/"unreviewed-receipt.json").open("x",encoding="utf-8") as fd:
        json.dump(receipt,fd,indent=2)
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime",choices=("comfyui","diffusers"),default="diffusers")
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    a = parser.parse_args()
    runner=run_one_comfy if a.runtime=="comfyui" else run_one
    print(json.dumps(runner(weights=a.weights, approval=a.approval,
                            request=a.request, output=a.output)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
