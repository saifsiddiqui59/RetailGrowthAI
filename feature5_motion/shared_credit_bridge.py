"""Server-only adapter for Feature1's shared F5/F7 credit coordinator.

No database, queue, network, provider or wallet implementation. The trusted
coordinator owns SQL transactions, actual authorization and durable intents.
Do not expose this module as a browser approval endpoint.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re

from .contracts import canonical_uuid
from .part3_native_claim_gate import SCHEMA, verify_native_wan22_claim
from .wan22_motion_adapter import PROVIDER, WanShotPackage, WanCompatibilityError

OPERATION = "premium_motion_second"
BINDING_SCHEMA = "retailgrowth.feature5-credit-binding.v1"
CLAIM_FIELDS = frozenset({
    "job_id", "shop_id", "campaign_id", "operation", "credit_reservation_id",
    "binding_sha256", "attempt_token", "lease_until",
})
HEX = re.compile(r"^[a-f0-9]{64}$")


def _uuid(value):
    if type(value) is not str:
        raise ValueError("Invalid canonical identity")
    return canonical_uuid(value)


def _hash(value):
    if type(value) is not str or not HEX.fullmatch(value):
        raise ValueError("Invalid immutable digest")
    return value


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode("utf-8")).hexdigest()


def native_credit_binding(package, *, job_id, authoritative_shop_id,
                          authoritative_campaign_id, authoritative_approval_id):
    """Compute admission binding from an independently approved package.

    The approval UUID must identify THIS approved shot, not an entire
    multi-shot campaign: Feature1's coordinator uses one job per approval.
    The upstream F4 dispatch lease embedded in lineage is part of the
    original approval identity, not the later shared worker attempt token.
    """
    try:
        if (type(package) is not WanShotPackage or package.provider != PROVIDER
                or package.task != "image_to_video"
                or package.status != "NOT_GENERATED_REVIEW_REQUIRED"
                or type(package.lineage) is not dict):
            raise ValueError("Unsupported native package")
        info = package.lineage
        job, shop, campaign, approval = map(_uuid, (
            job_id, authoritative_shop_id, authoritative_campaign_id,
            authoritative_approval_id))
        if (info["shop_id"], info["campaign_id"], info["approval_id"]) != (shop, campaign, approval):
            raise ValueError("Foreign or unapproved shot")
        if info["actual_native_request"] != [704, 1280, 24, 121] or info["provider"] != PROVIDER:
            raise ValueError("Unsupported native profile")
        for name in ("scene_id", "shot_id"):
            if type(info[name]) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", info[name]):
                raise ValueError("Invalid creative identity")
        positive = package.graph["prompt"]["4"]["inputs"]["text"]
        negative = package.graph["prompt"]["5"]["inputs"]["text"]
        if (type(positive) is not str or type(negative) is not str
                or positive != package.prompt
                or _digest({"positive": positive, "negative": negative}) != _hash(package.prompt_sha256)
                or _digest(info) != _hash(package.lineage_sha256)):
            raise ValueError("Changed original creative data")
        return _digest({
            "schema": BINDING_SCHEMA, "operation": OPERATION, "quantity": 5,
            "shop_id": shop, "job_id": job, "campaign_id": campaign,
            "approval_id": approval, "scene_id": info["scene_id"], "shot_id": info["shot_id"],
            "source_asset_id": _uuid(info["source_asset_id"]),
            "source_sha256": _hash(info["source_sha256"]),
            "staged_first_frame_sha256": _hash(info["staged_first_frame_sha256"]),
            "reference_facts_sha256": _hash(info["reference_facts_sha256"]),
            "provider": PROVIDER, "profile": [704, 1280, 24, 121],
            "prompt_sha256": package.prompt_sha256, "lineage_sha256": package.lineage_sha256,
        })
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError) as exc:
        raise WanCompatibilityError("Native credit admission binding denied") from exc


def _lease_time(value):
    if type(value) is not str or len(value) > 64:
        raise ValueError("Invalid lease")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timezone required")
    return dt.astimezone(timezone.utc)


def native_claim_from_shared_coordinator(
    *, package, job_id, authoritative_shop_id, authoritative_campaign_id,
    authoritative_approval_id, expected_attempt_token, read_current_shared_claim,
    verify_current_rights_and_budget, now=None,
):
    """Translate a fresh server-side feature57_claim/current row into native claim.

    read_current_shared_claim must reread the same durable active lease and
    credit_feature_current under trusted service transaction, not call claim
    again or return a browser receipt. verify_current_rights_and_budget must
    separately check current actor, signed shot, private source and reserved
    USD ceiling; its returned string is the authoritative reserved USD amount.
    Neither callback can be replaced by a production client payload.
    """
    try:
        if not callable(read_current_shared_claim) or not callable(verify_current_rights_and_budget):
            raise ValueError("Missing trusted readers")
        job, shop, campaign, approval, attempt = map(_uuid, (
            job_id, authoritative_shop_id, authoritative_campaign_id,
            authoritative_approval_id, expected_attempt_token))
        binding = native_credit_binding(package, job_id=job,
            authoritative_shop_id=shop, authoritative_campaign_id=campaign,
            authoritative_approval_id=approval)
        current_time = datetime.now(timezone.utc) if now is None else now
        if type(current_time) is not datetime or current_time.tzinfo is None:
            raise ValueError("Invalid trusted clock")

        def read():
            row = read_current_shared_claim(shop, job, attempt, binding)
            if type(row) is not dict or set(row) != CLAIM_FIELDS:
                raise ValueError("Shared lease missing")
            row = dict(row)
            if (tuple(_uuid(row[k]) for k in ("shop_id", "job_id", "campaign_id", "attempt_token"))
                    != (shop, job, campaign, attempt)
                    or row["operation"] != OPERATION or _hash(row["binding_sha256"]) != binding
                    or _lease_time(row["lease_until"]) <= current_time):
                raise ValueError("Foreign, expired or changed shared claim")
            _uuid(row["credit_reservation_id"])
            return row

        first = read()
        amount = verify_current_rights_and_budget(shop, job, attempt, approval, binding,
                    first["credit_reservation_id"])
        if type(amount) is not str or not re.fullmatch(r"[0-9]{1,4}(?:\\.[0-9]{1,4})?", amount):
            raise ValueError("No authoritative reserved USD amount")
        usd = Decimal(amount)
        if not usd.is_finite() or not Decimal("0") < usd <= Decimal("1000"):
            raise ValueError("Unapproved budget")
        if read() != first or native_credit_binding(package, job_id=job,
                authoritative_shop_id=shop, authoritative_campaign_id=campaign,
                authoritative_approval_id=approval) != binding:
            raise ValueError("Lease or creative binding drift")
        if now is None and _lease_time(first["lease_until"]) <= datetime.now(timezone.utc):
            raise ValueError("Lease expired during current rights check")
        info = package.lineage
        claim = {
            "schema": SCHEMA, "shop_id": shop, "job_id": job, "attempt_token": attempt,
            "source_asset_id": info["source_asset_id"], "campaign_id": campaign,
            "scene_id": info["scene_id"], "shot_id": info["shot_id"], "provider": PROVIDER,
            "mode": "image_to_video", "native_width": 704, "native_height": 1280,
            "fps": 24, "frames": 121, "duration_seconds": 5,
            "prompt_sha256": package.prompt_sha256, "lineage_sha256": package.lineage_sha256,
            "credit_reservation_id": first["credit_reservation_id"], "reserved_max_usd": float(usd),
            "lease_valid": True, "source_rights_current": True, "budget_authorized": True,
        }
        verify_native_wan22_claim(claim, package=package, shop=shop, job=job, attempt=attempt)
        return claim
    except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation, OverflowError) as exc:
        raise WanCompatibilityError("Shared native credit claim denied") from exc
