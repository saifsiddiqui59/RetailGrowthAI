"""Feature3 -> Feature4/5 private worker-only media bytes and ephemeral files.

This is NOT an HTTP endpoint, browser download, signed URL, user-driven asset
export, or paid inference runner. Inject *trusted* tenant/RLS readers and a
current durable worker-claim callback; no callback can be supplied by a browser.
All inputs are rechecked against the existing fashion_reference_v1 authority.
"""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from fashion_reference_v1 import (
    FashionReferenceDenied, prepare_fashion_references,
    resolve_first_frame, _approved_asset,
)

_PURPOSES = frozenset(("editing", "image_to_video"))
_FIELDS = frozenset((
    "read_asset", "authorize_asset", "read_private_bytes",
    "read_garment_metadata", "read_model", "read_review",
))
_MIME = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}


def _reject():
    raise FashionReferenceDenied("Private Feature3 worker input no longer authorized")


def _ids(bundle):
    return tuple(sorted({
        item["source_asset_id"] for item in bundle["sources"].values()
        if isinstance(item, dict)
    }))


def _fresh(expected_manifest, readers, purpose):
    if (not isinstance(expected_manifest, dict) or
        expected_manifest.get("schema") != "retailgrowth.fashion-reference-bundle.v1" or
        expected_manifest.get("purpose") != purpose or
        not isinstance(readers, dict) or set(readers) != _FIELDS or
        not all(callable(value) for value in readers.values())):
        _reject()
    sources = expected_manifest.get("sources")
    if (not isinstance(sources, dict) or set(sources) !=
        {"garment", "model", "first_frame"} or
        not isinstance(sources.get("garment"), dict)):
        _reject()
    model = expected_manifest.get("model")
    if model is not None and not isinstance(model, dict):
        _reject()
    frame = sources.get("first_frame")
    if not isinstance(frame, dict):
        _reject()
    options = {
        "shop_id": expected_manifest.get("shop_id"),
        "garment_asset_id": sources["garment"].get("source_asset_id"),
        "purpose": purpose,
        "model_asset_id": sources["model"].get("source_asset_id")
            if isinstance(sources.get("model"), dict) else None,
        "model_id": model.get("model_id") if model else None,
        "try_on_asset_id": frame.get("source_asset_id")
            if expected_manifest.get("try_on_review") is not None else None,
        **readers,
    }
    actual = prepare_fashion_references(**options)
    if actual != expected_manifest or actual.get("gpu_authorized") is not False or \
            actual.get("output_approved") is not False:
        _reject()
    return actual, options


def _final_read(fresh, role, readers):
    ref = fresh["sources"][role]
    if ref is None:
        return None
    shop, asset = fresh["shop_id"], ref["source_asset_id"]
    # Reuse the *same* strict registered-source boundary as the initial
    # manifest: current grant, immutable image bytes and tenant-owned
    # role-specific private object path must all be checked BEFORE the
    # final worker read. Checking only bucket, SHA and asset ID allowed a
    # transient swapped object_path to reach read_private_bytes first.
    source_role = role
    if role == "first_frame":
        source_role = "garment" if ref.get("source") == "UPLOAD" else "try_on"
    current, raw = _approved_asset(
        shop, asset, source_role, fresh["purpose"],
        read_asset=readers["read_asset"],
        authorize_asset=readers["authorize_asset"],
        read_private_bytes=readers["read_private_bytes"],
        expected_model_id=(fresh["model"]["model_id"] if role == "model" else None))
    # Match the *entire* normalized rights/identity snapshot. A transient
    # license or attribution substitution can preserve shop, SHA, revision
    # and dimensions; checking only those fields would accept private bytes
    # under a different source grant if a later read reverted to the original.
    # Future approval/rights fields are automatically covered as well.
    if current != ref:
        _reject()
    return {"source_asset_id": asset, "sha256": current["sha256"],
            "mime_type": current["mime_type"],
            "dimensions": current["dimensions"], "image_bytes": raw}


def resolve_private_worker_inputs(*, expected_manifest, current_readers,
                                  verify_worker_job):
    """Return private bytes only in a trusted Feature4/5 worker process.

    A current lease and all source IDs must be authorized. This performs a
    second authoritative source refresh AFTER the worker callback, so a
    rights revocation during a pending job blocks delivery.
    """
    if not callable(verify_worker_job):
        _reject()
    purpose = expected_manifest.get("purpose") if isinstance(expected_manifest, dict) else None
    if purpose not in _PURPOSES:
        _reject()
    fresh, options = _fresh(expected_manifest, current_readers, purpose)
    if verify_worker_job(fresh["shop_id"], _ids(fresh),
                         fresh["reference_fingerprint"]) is not True:
        _reject()
    # Resolve the Feature5 first frame via the preexisting leased worker gate;
    # it independently rechecks rights and actual private PNG/JPG bytes.
    if purpose == "image_to_video":
        first = resolve_first_frame(
            expected_manifest=fresh, current_readers=current_readers,
            verify_worker_job=verify_worker_job)
        # Private read here is in-process only, with identical image identity.
        if first["source_asset_id"] != fresh["sources"]["first_frame"]["source_asset_id"]:
            _reject()
    else:
        first = None
    # Re-read all currently approved sources, never trust the browser manifest.
    refs = {
        "garment": _final_read(fresh, "garment", current_readers),
        "model": _final_read(fresh, "model", current_readers),
        "first_frame": _final_read(fresh, "first_frame", current_readers),
    }
    if first is not None and refs["first_frame"]["image_bytes"] != first["image_bytes"]:
        _reject()
    # A second authoritative identity/rights refresh fences revocation or
    # changed product metadata after any byte stream has been fetched.
    if prepare_fashion_references(**options) != fresh:
        _reject()
    # A claim can expire while private images are read. Recheck the current
    # durable worker lease after the last byte/rights verification, not only
    # before staging; never return bytes for a revoked or replaced worker.
    if verify_worker_job(fresh["shop_id"], _ids(fresh),
                         fresh["reference_fingerprint"]) is not True:
        _reject()
    # The final trusted lease read may invoke a callback whose completion
    # races a product-rights revocation. Require an additional authoritative
    # private rights/bytes snapshot AFTER that lease check; never hand the
    # already decoded bytes to a worker if this snapshot changed.
    _fresh(expected_manifest, current_readers, purpose)
    return {
        "schema": "retailgrowth.feature3-worker-private-inputs.v1",
        "shop_id": fresh["shop_id"], "purpose": purpose,
        "source_fingerprint": fresh["reference_fingerprint"],
        "garment_identity": fresh["garment"],
        "images": refs, "rights_checked": True,
        "recheck_before_next_job": True,
        "output_approved": False, "gpu_authorized": False,
        "provider_call_permitted": False,
    }


@contextmanager
def temporary_private_worker_inputs(*, expected_manifest, current_readers,
                                    verify_worker_job, trusted_temp_root=None):
    """Scoped private FFmpeg image folder. Deleted even if render raises.

    Caller must provide a trusted worker-only directory or leave it None for
    an OS temp directory. Never pass an HTTP-controlled destination or upload.
    """
    payload = resolve_private_worker_inputs(
        expected_manifest=expected_manifest, current_readers=current_readers,
        verify_worker_job=verify_worker_job)
    with tempfile.TemporaryDirectory(prefix="retailgrowth-f3-worker-",
                                     dir=trusted_temp_root) as folder:
        os.chmod(folder, 0o700)
        exported = {}
        for role, image in payload["images"].items():
            if image is None:
                continue
            filename = role + _MIME[image["mime_type"]]
            path = Path(folder) / filename
            path.write_bytes(image["image_bytes"])
            os.chmod(path, 0o600)
            exported[role] = {
                "relative_path": filename,
                "sha256": image["sha256"], "mime_type": image["mime_type"],
                "source_asset_id": image["source_asset_id"],
            }
        metadata = {
            "schema": "retailgrowth.feature3-worker-file-handoff.v1",
            "shop_id": payload["shop_id"],
            "purpose": payload["purpose"],
            "source_fingerprint": payload["source_fingerprint"],
            "images": exported, "rights_checked": True,
            "expires_when_context_closes": True,
            "publish_approved": False, "provider_call_permitted": False,
        }
        path = Path(folder) / "manifest.json"
        path.write_text(json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8")
        os.chmod(path, 0o600)
        # Writing private files can outlast a lease; check again immediately
        # before exposing the temporary paths to the worker. No retries on
        # uncertain or revoked lease outcomes.
        staged_ids = tuple(sorted({image["source_asset_id"]
                                   for image in payload["images"].values()
                                   if image is not None}))
        if verify_worker_job(payload["shop_id"], staged_ids,
                             payload["source_fingerprint"]) is not True:
            _reject()
        # File staging may span a rights revocation. Even a still-valid
        # lease must not expose private paths after an independent grant,
        # garment revision or immutable byte proof changes during staging.
        _fresh(expected_manifest, current_readers, payload["purpose"])
        try:
            yield {"temporary_directory": folder, "manifest": metadata}
        finally:
            # TemporaryDirectory cleans up all private bytes and manifest.
            # The caller must not retain paths beyond this context.
            pass


def _require_vton_uses(manifest, readers):
    """Separate purpose-specific source and model grants from video reference."""
    shop=manifest["shop_id"]
    for role in ("garment","model"):
        source=manifest["sources"][role]
        current,_=_approved_asset(shop,source["source_asset_id"],role,"try_on",
            read_asset=readers["read_asset"],authorize_asset=readers["authorize_asset"],
            read_private_bytes=readers["read_private_bytes"],
            expected_model_id=manifest["model"]["model_id"] if role=="model" else None)
        if current!=source:
            _reject()
    row=readers["read_model"](shop,manifest["model"]["model_id"])
    uses=row.get("approved_uses") if type(row) is dict else None
    if (type(uses) is not list or "try_on" not in uses
            or row.get("owner_shop_id")!=shop
            or row.get("model_id")!=manifest["model"]["model_id"]
            or row.get("media_asset_id")!=manifest["sources"]["model"]["source_asset_id"]
            or row.get("status")!="APPROVED" or row.get("rights_verified") is not True
            or row.get("synthetic_adult") is not True
            or type(row.get("rights_revision")) is not int
            or row["rights_revision"]!=manifest["model"]["rights_revision"]
            or row.get("image_sha256")!=manifest["sources"]["model"]["sha256"]):
        from ai_providers_v2 import ProviderBlocked
        raise ProviderBlocked("Current model try-on use not authorized")


def prepare_vton_reservation_reference(*, shop_id, garment_asset_id, model_asset_id,
                                       model_id, current_readers):
    """Backend-only reservation preparation; no reserve, claim, or GPU call.

    Accept source IDs, not a client-supplied manifest. The service must inject
    genuine current DB/Storage authorities and separately authorize the actor
    and spend before calling its existing atomic reserve RPC. No new route.
    """
    from fashion_reference_v1 import plan_virtual_try_on
    if (type(current_readers) is not dict or set(current_readers)!=_FIELDS
            or not all(callable(fn) for fn in current_readers.values())):
        _reject()
    readers=dict(current_readers)
    options=dict(shop_id=shop_id,garment_asset_id=garment_asset_id,
                 model_asset_id=model_asset_id,model_id=model_id,
                 purpose="image_to_video",**readers)
    manifest=prepare_fashion_references(**options)
    plan_virtual_try_on(manifest=manifest)
    if len(_ids(manifest))!=2:
        _reject()
    _require_vton_uses(manifest,readers)
    if prepare_fashion_references(**options)!=manifest:
        _reject()
    _require_vton_uses(manifest,readers)
    return manifest


def bind_reviewed_try_on_inputs(*, job, inputs, expected_manifest, current_readers,
                                 verify_current_paid_claim):
    """Return a role-ordered adapter-only job and exact private bytes.

    The original durable job remains unchanged. Call inside the gated provider
    worker after claim/reservation, immediately before its reviewed pipeline.
    The verifier is a trusted service callback bound to the actual paid lease,
    current source rights and spend cap, not a client or a metadata assertion.
    This function performs no provider call and does not settle/claim a job.
    """
    # Keep provider-specific types local: CPU and motion consumers of this
    # existing module must not import a provider merely to resolve media.
    from dataclasses import replace
    from ai_providers_v2 import InferenceJob, ProviderBlocked
    from fashion_reference_v1 import plan_virtual_try_on

    if (type(job) is not InferenceJob or job.capability != "virtual_try_on"
            or type(job.attempt) is not int or job.attempt != 1
            or not callable(verify_current_paid_claim)
            or not isinstance(expected_manifest, dict)
            or expected_manifest.get("shop_id") != job.shop_id
            or expected_manifest.get("purpose") != "image_to_video"
            or expected_manifest.get("gpu_authorized") is not False
            or expected_manifest.get("output_approved") is not False):
        raise ProviderBlocked("Current service-owned VTON job required")
    task = plan_virtual_try_on(manifest=expected_manifest)
    garment, model = task["garment_asset_id"], task["model_asset_id"]
    ids = tuple(sorted({garment, model}))
    fingerprint = expected_manifest["reference_fingerprint"]
    if (len(ids) != 2 or type(job.source_asset_ids) is not tuple
            or job.source_asset_ids != ids or job.category != task["category"]
            or type(inputs) is not dict or set(inputs) != set(ids)):
        raise ProviderBlocked("VTON job/source role or category mismatch")

    def current_claim(shop, source_ids, reference):
        return (shop == job.shop_id and source_ids == ids
                and reference == fingerprint
                and verify_current_paid_claim(shop, job.job_id, 1, ids, fingerprint) is True)


    if not current_claim(job.shop_id, ids, fingerprint):
        raise ProviderBlocked("Current paid lease not verified")
    _require_vton_uses(expected_manifest, current_readers)
    fresh = resolve_private_worker_inputs(expected_manifest=expected_manifest,
        current_readers=current_readers, verify_worker_job=current_claim)
    for role, asset in (("garment", garment), ("model", model)):
        item = fresh["images"][role]
        raw = inputs[asset]
        if (type(raw) is not bytes or item["source_asset_id"] != asset
                or raw != item["image_bytes"] or sha256(raw).hexdigest() != item["sha256"]):
            raise ProviderBlocked("VTON private input changed before provider")
    _require_vton_uses(expected_manifest, current_readers)
    if not current_claim(job.shop_id, ids, fingerprint):
        raise ProviderBlocked("VTON paid lease changed before provider")
    # Only the adapter copy uses garment/person order. Never use this copy to
    # write an SQL claim, reserve, settle or substitute the durable source set.
    return replace(job, source_asset_ids=(garment, model)), {garment: inputs[garment], model: inputs[model]}
