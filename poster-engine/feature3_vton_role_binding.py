"""Service-only VTON source-role binding, no model import or execution.

Durable job IDs are sorted for SQL claim validation. They are NOT a garment/
person ordering. Use the existing freshly verified private reference handoff
to bind explicit roles. This module cannot activate a provider or grant spend.
"""
from dataclasses import replace
from hashlib import sha256

from ai_providers_v2 import InferenceJob, ProviderBlocked
from fashion_reference_v1 import plan_virtual_try_on
from feature3_worker_input_handoff import resolve_private_worker_inputs


def bind_reviewed_try_on_inputs(*, job, inputs, expected_manifest, current_readers,
                                 verify_current_paid_claim):
    """Return a role-ordered adapter-only job and exact private bytes.

    The original durable job remains unchanged. Call inside the gated provider
    worker after claim/reservation, immediately before its reviewed pipeline.
    The verifier is a trusted service callback bound to the actual paid lease,
    current source rights and spend cap, not a client or a metadata assertion.
    This function performs no provider call and does not settle/claim a job.
    """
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

    def require_try_on_use():
        row = current_readers["read_model"](job.shop_id, expected_manifest["model"]["model_id"])
        uses = row.get("approved_uses") if type(row) is dict else None
        if (type(uses) is not list or "try_on" not in uses
                or row.get("owner_shop_id") != job.shop_id
                or row.get("model_id") != expected_manifest["model"]["model_id"]
                or row.get("media_asset_id") != model
                or row.get("status") != "APPROVED" or row.get("rights_verified") is not True
                or row.get("synthetic_adult") is not True
                or type(row.get("rights_revision")) is not int
                or row["rights_revision"] != expected_manifest["model"]["rights_revision"]
                or row.get("image_sha256") != expected_manifest["sources"]["model"]["sha256"]):
            raise ProviderBlocked("Current model try-on use not authorized")

    if not current_claim(job.shop_id, ids, fingerprint):
        raise ProviderBlocked("Current paid lease not verified")
    require_try_on_use()
    fresh = resolve_private_worker_inputs(expected_manifest=expected_manifest,
        current_readers=current_readers, verify_worker_job=current_claim)
    for role, asset in (("garment", garment), ("model", model)):
        item = fresh["images"][role]
        raw = inputs[asset]
        if (type(raw) is not bytes or item["source_asset_id"] != asset
                or raw != item["image_bytes"] or sha256(raw).hexdigest() != item["sha256"]):
            raise ProviderBlocked("VTON private input changed before provider")
    require_try_on_use()
    if not current_claim(job.shop_id, ids, fingerprint):
        raise ProviderBlocked("VTON paid lease changed before provider")
    # Only the adapter copy uses garment/person order. Never use this copy to
    # write an SQL claim, reserve, settle or substitute the durable source set.
    return replace(job, source_asset_ids=(garment, model)), {garment: inputs[garment], model: inputs[model]}
