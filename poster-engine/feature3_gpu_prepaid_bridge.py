"""Feature3: bridge existing pre-reserved Postgres GPU jobs to OptionalGPUProvider.

All injected functions must be trustworthy server-owned, NOT browser callbacks.
This file has no cloud dependency, environment access, model download or GPU
activation. The actual SQL/queue/Storage adapter remains to be implemented.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4
import math

from ai_providers_v2 import ProviderBlocked


def _uuid4(value):
    try:
        parsed = UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ProviderBlocked("Invalid durable GPU claim identity") from exc
    if parsed.version != 4 or str(parsed) != str(value):
        raise ProviderBlocked("Noncanonical/nonrandom GPU claim identity")
    return str(parsed)


def _amount(value, *, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ProviderBlocked("Missing trusted GPU price")
    try:
        price = Decimal(str(value))
    except InvalidOperation as exc:
        raise ProviderBlocked("Malformed GPU price") from exc
    if not price.is_finite() or price < 0:
        raise ProviderBlocked("Invalid GPU measured charge")
    if maximum is not None and price > Decimal(str(maximum)):
        raise ProviderBlocked("Measured GPU charge exceeds reserved cap")
    return price


class PrepaidGPUJobCallbacks:
    """Adapt a *previously reserved* job to the adapter's fenced callbacks.

    SQL reserve+outbox must have committed BEFORE the dispatcher sends the job.
    The worker cannot create a second reservation. It verifies the authoritative
    existing reservation after a successful one-shot SQL claim instead.

    All DB/Storage/provider services are supplied by the service-only caller.
    """
    def __init__(self, *, provider, claim_rpc, read_authorization,
                 resolve_private_inputs, read_prepaid_reservation,
                 register_private_output, trusted_meter_usd, finish_rpc,
                 read_try_on_reference=None):
        if not all(callable(value) for value in (
            claim_rpc, read_authorization, resolve_private_inputs,
            read_prepaid_reservation, register_private_output,
            trusted_meter_usd, finish_rpc
        )):
            raise ProviderBlocked("Durable DB, current rights and cost meter required")
        self.provider = provider
        self._claim_rpc = claim_rpc
        self._authorize = read_authorization
        self._inputs = resolve_private_inputs
        self._read_reservation = read_prepaid_reservation
        self._output = register_private_output
        self._meter = trusted_meter_usd
        self._finish = finish_rpc
        if read_try_on_reference is not None and not callable(read_try_on_reference):
            raise ProviderBlocked("Trusted VTON reference reader required")
        self._try_on_reference = read_try_on_reference

    def execute(self, job):
        """Run *one* guarded attempt. No replay on lost claim or settlement ACK."""
        # Validate the one-shot boundary before even consulting a provider.
        # bool and float compare equal to integer 1 in Python, but are not
        # authoritative SQL attempt numbers.
        if type(getattr(job, "attempt", None)) is not int or job.attempt != 1:
            raise ProviderBlocked("Feature3 SQL only permits one GPU attempt")
        status = self.provider.status()
        # This is a paid-execution gate, not a truthiness test. A malformed
        # adapter must never turn "false", 1 or an absent field into consent.
        if type(status) is not dict or status.get("enabled") is not True:
            raise ProviderBlocked("Feature3 paid GPU provider remains disabled")
        if job.capability == "virtual_try_on" and self._try_on_reference is None:
            raise ProviderBlocked("Trusted VTON reference reader required before claim")
        claim_token = str(uuid4())
        reservation_id = None
        reserved_amount = None
        output_asset_id = None
        reservation_uncertain = False

        def claim(shop, job_id, attempt):
            record = self._claim_rpc(job_id, claim_token)
            # Python dict equality treats True == 1 and 1.0 == 1.
            # SQL claim attempt is a durable one-shot integer, not a truthy flag.
            if (not isinstance(record, dict)
                    or type(record.get("attempt")) is not int
                    or record != {
                        "shop_id": shop, "job_id": job_id,
                        "attempt": attempt, "claim_token": claim_token,
                    }):
                raise ProviderBlocked("Durable GPU claim token/shop mismatch")
            return record

        def reauthorize(shop, job_id, token, ids):
            return self._authorize(shop, job_id, token, ids) is True

        def reserve(shop, job_id, attempt, estimate_usd, token):
            nonlocal reservation_id, reserved_amount
            record = self._read_reservation(shop, job_id, attempt, token)
            if not isinstance(record, dict) or set(record) != {
                "reservation_id", "shop_id", "job_id", "attempt",
                "claim_token", "reserved_usd",
            } or record.get("shop_id") != shop or record.get("job_id") != job_id or (
                type(record.get("attempt")) is not int
                or record.get("attempt") != attempt
                or record.get("claim_token") != token
            ):
                raise ProviderBlocked("Existing paid GPU reservation not authoritative")
            reservation_id = _uuid4(record["reservation_id"])
            reserved_amount = _amount(record["reserved_usd"],
                                      maximum=self.provider.config.max_cost_usd_per_job)
            if reserved_amount < _amount(estimate_usd) or reserved_amount <= 0:
                raise ProviderBlocked("Existing reservation does not cover quote")
            amount = float(reserved_amount)
            if not math.isfinite(amount):
                raise ProviderBlocked("Unrepresentable GPU reservation")
            return {**record, "reserved_usd": amount}

        def require_current_reservation(shop, job_id):
            # Reuse the same reservation identity and amount at every paid
            # VTON role check and before staging output. Never reserve again.
            nonlocal reservation_uncertain
            try:
                late = self._read_reservation(shop, job_id, job.attempt, claim_token)
                if (type(late) is not dict or set(late) != {
                        "reservation_id", "shop_id", "job_id", "attempt",
                        "claim_token", "reserved_usd",
                    } or late.get("shop_id") != shop or late.get("job_id") != job_id
                    or type(late.get("attempt")) is not int
                    or late["attempt"] != job.attempt
                    or late.get("claim_token") != claim_token
                    or _uuid4(late["reservation_id"]) != reservation_id
                    or _amount(late["reserved_usd"],
                               maximum=self.provider.config.max_cost_usd_per_job)
                       != reserved_amount):
                    raise ProviderBlocked("Pre-output GPU reservation changed; reconcile")
            except Exception:
                # A changed or unreadable durable reservation is not a
                # confirmed failure or permission to settle a different row.
                reservation_uncertain = True
                raise

        def prepare_try_on(durable_job, inputs, token):
            from feature3_worker_input_handoff import bind_reviewed_try_on_inputs
            if durable_job != job or token != claim_token or reservation_id is None:
                raise ProviderBlocked("VTON binding requires the current prepaid claim")
            # This service callback loads the immutable job-pinned reference,
            # never a request/body manifest or a replacement current selection.
            reference = self._try_on_reference(job.shop_id, job.job_id, token)
            if (type(reference) is not tuple or len(reference) != 2
                    or type(reference[0]) is not dict or type(reference[1]) is not dict):
                raise ProviderBlocked("Job-pinned VTON reference unavailable")
            manifest, readers = reference
            fingerprint = manifest.get("reference_fingerprint")

            def verify_paid(shop, job_id, attempt, ids, digest):
                if ((shop, job_id, attempt, ids, digest) !=
                        (job.shop_id, job.job_id, job.attempt, job.source_asset_ids, fingerprint)
                        or not isinstance(digest, str) or len(digest) != 64):
                    return False
                require_current_reservation(shop, job_id)
                return reauthorize(shop, job_id, token, ids)

            return bind_reviewed_try_on_inputs(
                job=job, inputs=inputs, expected_manifest=manifest,
                current_readers=readers, verify_current_paid_claim=verify_paid,
            )

        def write_output(shop, job_id, image, metadata):
            nonlocal output_asset_id
            require_current_reservation(shop, job_id)
            receipt = self._output(shop, job_id, image, metadata)
            if isinstance(receipt, dict):
                try:
                    output_asset_id = _uuid4(receipt["media_asset_id"])
                except (TypeError, KeyError, ValueError, ProviderBlocked):
                    output_asset_id = None
            return receipt

        def settle(res_id, wall, completed, token):
            if reservation_uncertain:
                raise ProviderBlocked("GPU reservation uncertain; operator reconciliation required")
            if reservation_id is None or res_id != reservation_id or reserved_amount is None:
                raise ProviderBlocked("No trusted pre-paid GPU reservation for settlement")
            # The operator meter is mandatory. Wall seconds alone cannot prove
            # billable cloud seconds or cold-start charges.
            measured = _amount(self._meter(job.job_id, token, wall, completed),
                               maximum=reserved_amount)
            if completed and output_asset_id is None:
                raise ProviderBlocked("Cannot settle success without registered output media")
            accepted = self._finish(job.job_id, token, str(measured),
                                    output_asset_id if completed else None)
            if accepted is not True:
                raise ProviderBlocked("SQL settlement not confirmed; never auto-retry")
            return {"shop_id": job.shop_id, "job_id": job.job_id,
                    "attempt": job.attempt, "claim_token": token, "finalized": True}

        return self.provider.execute(
            job, claim_job=claim, reauthorize=reauthorize,
            resolve_assets=self._inputs, reserve_usage=reserve,
            write_private_output=write_output, finalize_usage=settle,
            **({"prepare_try_on": prepare_try_on} if job.capability == "virtual_try_on" else {}),
        )
