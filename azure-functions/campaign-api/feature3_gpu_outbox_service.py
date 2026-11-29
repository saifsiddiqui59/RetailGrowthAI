"""Feature3 one-shot GPU outbox SQL transport (default OFF, no queue producer).

The real protected dispatcher supplies the service key and external Azure
Queue transport; this code alone never enqueues, provisions or starts GPU.
Lost queue acknowledgement remains uncertain. Duplicate queue envelopes are
safe only because existing feature3_claim_gpu_job is one-shot in Postgres.
"""
from __future__ import annotations

from admin_store import AdminStore
from tenant_store import StorageUnavailable, canonical_uuid
from uuid import UUID


def _dispatch_id(value, *, versions=(4,)):
    # Job and lease tokens are generated UUID4. Shop IDs can also be
    # deterministic UUID5 (retained DEV shops); never coerce an ID.
    if type(value) is not str or len(value) != 36:
        raise ValueError("Canonical dispatch UUID required")
    parsed = UUID(canonical_uuid(value))
    if parsed.version not in versions or str(parsed) != value:
        raise ValueError("Canonical dispatch UUID required")
    return value


class Feature3GPUOutboxService:
    def __init__(self, origin, service_role_key, *, transport=None):
        self.db = AdminStore(origin, service_role_key, transport=transport)

    def claim_dispatch(self, limit=5):
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError("Bounded GPU dispatch limit required")
        result = self.db.request("rpc/feature3_claim_gpu_dispatch",
                                 method="POST", data={"p_limit": limit})
        if type(result) is not list or len(result) > limit:
            raise StorageUnavailable("Untrusted dispatch claim batch; do not publish")
        validated = []
        seen = set()
        seen_tokens = set()
        for record in result:
            if type(record) is not dict or any(type(k) is not str for k in record) or set(record) != {
                    "job_id", "shop_id", "dispatch_token", "expires_in_seconds"}:
                raise StorageUnavailable("Untrusted GPU outbox lease")
            try:
                job = _dispatch_id(record["job_id"])
                shop = _dispatch_id(record["shop_id"], versions=(4, 5))
                token = _dispatch_id(record["dispatch_token"])
            except (ValueError, TypeError, AttributeError) as exc:
                raise StorageUnavailable("Invalid queued GPU claim ID") from exc
            if (record["expires_in_seconds"] != 120 or
                type(record["expires_in_seconds"]) is not int or
                job in seen or token in seen_tokens):
                # A single dispatch lease token must never identify two jobs,
                # even if a malformed service-role RPC returns distinct IDs.
                raise StorageUnavailable("Stale or repeated GPU dispatch claim")
            seen.add(job)
            seen_tokens.add(token)
            validated.append({"job_id":job, "shop_id":shop,
                              "dispatch_token":token, "expires_in_seconds":120,
                              "gpu_started":False})
        return validated

    def confirm_dispatch(self, job_id, dispatch_token, sent):
        job, token = _dispatch_id(job_id), _dispatch_id(dispatch_token)
        if type(sent) is not bool:
            raise ValueError("Observed queue transport ACK must be boolean")
        receipt = self.db.request("rpc/feature3_confirm_gpu_dispatch",
                                  method="POST", data={
            "p_job_id":job,"p_dispatch_token":token,"p_sent":sent})
        if receipt is not True:
            raise StorageUnavailable("Uncertain GPU queue ACK; inspect outbox before retry")
        return True

    def audit_recovery(self, limit=20):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("Bounded GPU recovery audit batch required")
        result = self.db.request("rpc/feature3_audit_gpu_recovery",
                                 method="POST", data={"p_limit":limit})
        if type(result) is not int or not 0 <= result <= limit:
            raise StorageUnavailable("Unknown recovery audit ACK; do not infer charges")
        return {"events_recorded":result,
                "financial_state":"UNDETERMINED_REQUIRES_OPERATOR_RECONCILIATION",
                "paid_retry_authorized":False,"gpu_started":False}
