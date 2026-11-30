"""Feature5 worker-side wiring to the existing shared job/credit transactions.

This is an inert server module, not an HTTP route or Azure trigger. The
deployment owner must inject a dedicated trusted DB connection and actual
signed approval, current rights, budget and private Storage readers. No
service credential is embedded; no public client can construct this worker.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json

from .contracts import canonical_uuid
from .shared_credit_bridge import native_credit_binding, native_claim_from_shared_coordinator
from .wan22_motion_adapter import WanCompatibilityError
from .wan22_comfy_execution import WanPrivateComfyDispatcher, SubmittedWanAttempt
from .wan22_private_result_intake import inspect_single_private_wan_output
from .part3_private_import_bridge import import_wan_into_existing_part3, BUCKET
from .native_private_storage import NativePrivateStorage


# Fixed parameterized statements; never accept a client-chosen function name.
CURRENT = "select retail_private.feature5_current_claim(%s,%s,%s,%s)"
SUBMIT = "select retail_private.feature5_record_submission(%s,%s,%s,%s)"
IMPORT = "select retail_private.feature5_record_import(%s,%s,%s,%s,%s,%s)"
SETTLE = "select retail_private.feature5_settle_private(%s,%s,%s,%s,%s,%s,%s,%s)"
ERROR = "select retail_private.feature5_finish_error(%s,%s,%s,%s,%s,%s)"
SUBMISSION_EXISTS = """select exists(select 1 from retail_private.feature5_native_intents
 where shop_id=%s and job_id=%s and attempt_token=%s and binding_sha256=%s
 and phase='SUBMISSION_INTENT')"""
IMPORT_DIGEST = """select media_sha256 from retail_private.feature5_native_intents
 where shop_id=%s and job_id=%s and attempt_token=%s and binding_sha256=%s
 and phase='IMPORT_INTENT' and object_path=%s"""
ACTOR = "select actor_id from retail_private.feature57_jobs where shop_id=%s and id=%s and operation='premium_motion_second'"
REGISTER = """insert into public.media_assets
 (id,shop_id,created_by,storage_bucket,object_path,mime_type,source)
 values(%s,%s,%s,'retailgrowth-media',%s,'video/mp4','GENERATED')
 on conflict do nothing returning id"""


class SharedNativeWorker:
    """One approved shot and claimed attempt; default disabled.

    connection_factory returns a fresh non-autocommit DB-API connection with
    the reviewed private worker transaction permissions. The guard receives
    the cursor, immutable scope and current DB claim and must read actual
    signed approval, source rights and a reserved USD ceiling in that same
    transaction. It returns a bounded decimal string or raises. Storage I/O
    is outside DB transactions; consumed intents are never automatically retried.
    """

    def __init__(self, *, package, shop_id, campaign_id, approval_id, job_id,
                 attempt_token, connection_factory, authoritative_guard,
                 enabled=False):
        self._package = deepcopy(package)
        self.shop = canonical_uuid(shop_id)
        self.job = canonical_uuid(job_id)
        self.attempt = canonical_uuid(attempt_token)
        self.campaign = canonical_uuid(campaign_id)
        self.approval = canonical_uuid(approval_id)
        self._factory = connection_factory
        self._guard = authoritative_guard
        self._enabled = enabled
        self._scope = dict(job_id=self.job, authoritative_shop_id=self.shop,
                           authoritative_campaign_id=self.campaign,
                           authoritative_approval_id=self.approval)
        self.binding = native_credit_binding(self._package, **self._scope)

    @property
    def fence(self):
        return (self.shop, self.job, self.attempt, self.binding)

    @staticmethod
    def _one(cursor, statement, args):
        cursor.execute(statement, args)
        row = cursor.fetchone()
        return row[0] if row is not None else None

    def _transaction(self, action):
        if self._enabled is not True or not callable(self._factory) or not callable(self._guard):
            raise WanCompatibilityError("Native worker disabled")
        conn = self._factory()
        try:
            if getattr(conn, "autocommit", True) is not False:
                raise WanCompatibilityError("Native worker requires a real transaction")
            with conn.cursor() as cursor:
                result = action(cursor)
            conn.commit()
            return result
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _current(self, cursor):
        # All reads and the authoritative guard run in the same transaction.
        # The shared function holds the existing subscription/job locks.
        return native_claim_from_shared_coordinator(
            package=self._package, **self._scope, expected_attempt_token=self.attempt,
            read_current_shared_claim=lambda *args: self._one(cursor, CURRENT, args),
            verify_current_rights_and_budget=lambda *args: self._guard(
                cursor, self.fence, args[-1]))

    def current_claim(self, shop, job, attempt):
        if (shop, job, attempt) != self.fence[:3]:
            raise WanCompatibilityError("Foreign native worker scope")
        return self._transaction(self._current)

    def _matches(self, shop, job, attempt, lineage, prompt):
        return ((shop, job, attempt) == self.fence[:3]
                and lineage == self._package.lineage_sha256
                and prompt == self._package.prompt_sha256)

    def _record_submission(self, shop, job, attempt, lineage, prompt):
        if not self._matches(shop, job, attempt, lineage, prompt):
            return False
        def action(cursor):
            self._current(cursor)
            return self._one(cursor, SUBMIT, self.fence) is True
        return self._transaction(action)

    def submit(self, *, transport, verify_current_private_first_frame,
               operator_image_legal_budget_approved=False,
               production_runtime_approved=False):
        dispatcher = WanPrivateComfyDispatcher(transport, enabled=self._enabled)
        def paid(shop, job, attempt, lineage, prompt):
            if not self._matches(shop, job, attempt, lineage, prompt):
                return False
            self.current_claim(shop, job, attempt)
            return True
        return dispatcher.submit_once(package=deepcopy(self._package),
            job_id=self.job, attempt_token=self.attempt,
            verify_existing_fenced_paid_claim=paid,
            verify_current_private_first_frame=verify_current_private_first_frame,
            record_unique_submission_intent=self._record_submission,
            read_current_part3_native_claim=self.current_claim,
            operator_image_legal_budget_approved=operator_image_legal_budget_approved,
            production_runtime_approved=production_runtime_approved)

    def _verify_submission_scope(self, shop, job, attempt):
        # Never use provider history to manufacture a durable intent. The
        # current claim and intent must both exist before and after external IO.
        if (shop, job, attempt) != self.fence[:3]:
            return False
        def action(cursor):
            self._current(cursor)
            return self._one(cursor, SUBMISSION_EXISTS, self.fence) is True
        return self._transaction(action)

    def recover_history_once(self, *, transport):
        """Restart-safe read-only recovery of this existing submitted attempt.

        No POST, lease reacquisition, sleep or automatic billing retry. A
        missing history result remains pending; provider success alone never
        authorizes private import, settlement or publication.
        """
        dispatcher = WanPrivateComfyDispatcher(transport, enabled=self._enabled)
        receipt = SubmittedWanAttempt(self.attempt, self.job, self.shop)
        result = dispatcher.reconcile_existing_attempt(
            receipt=receipt,
            verify_existing_submission_for_reconciliation=self._verify_submission_scope)
        if self._verify_submission_scope(*self.fence[:3]) is not True:
            raise WanCompatibilityError("Native recovery scope changed after history")
        return result

    def recover_and_import_once(self, *, transport, private_output_root,
                                verify_runtime_output_scope, output_asset_id,
                                upload_private_once, read_back_private_chunks):
        """Continue a durable attempt through real MP4 intake and private import.

        Trusted runtime resolver must verify the exact isolated attempt root.
        History paths and filenames are NEVER used. Only the existing importer
        can consume the upload CAS and atomically settle after byte readback.
        Pending/failed history returns without writes; no resubmission.
        """
        if not callable(verify_runtime_output_scope):
            raise WanCompatibilityError("Trusted runtime output scope required")
        asset = canonical_uuid(output_asset_id)
        history = self.recover_history_once(transport=transport)
        if history["state"] != "COMFY_REPORTED_SUCCESS_PENDING_PRIVATE_MP4_PROBE":
            return {"state": history["state"], "private_import_approved": False}

        def scope(shop, job, attempt, lineage, root):
            if (shop, job, attempt) != self.fence[:3] or lineage != self._package.lineage_sha256:
                return False
            if self._verify_submission_scope(shop, job, attempt) is not True:
                return False
            return verify_runtime_output_scope(shop, job, attempt, lineage, root) is True

        path, inspection, pending = inspect_single_private_wan_output(
            shot=deepcopy(self._package), private_output_root=private_output_root,
            job_id=self.job, attempt_token=self.attempt,
            verify_existing_fenced_output_scope=scope)
        # The native probe is still pending human review, not publishable.
        if pending.get("approved_for_feature4") is not False:
            raise WanCompatibilityError("Native intake must remain pending review")
        receipt = self.import_private(
            inspection=inspection, private_file=path,
            trusted_attempt_root=private_output_root, output_asset_id=asset,
            upload_private_once=upload_private_once,
            read_back_private_chunks=read_back_private_chunks)
        return {"state": "PRIVATE_IMPORTED_PENDING_HUMAN_REVIEW",
                "private_import_approved": False, "storage_receipt": receipt}

    def recover_with_private_storage(self, *, transport, private_output_root,
                                     verify_runtime_output_scope, output_asset_id,
                                     storage_origin, approved_storage_origin,
                                     backend_secret, storage_transport=None, verify_runtime_scope=None):
        """Compose the existing recovery/import with concrete private Storage.

        All configuration is trusted server configuration, not a request body.
        Bind upload/readback to the exact digest already committed by the
        import CAS. No direct upload on restart, replay, or existing intent.
        """
        if self._enabled is not True:
            raise WanCompatibilityError("Native worker disabled")
        expected_path = f"{self.shop}/renders/{self.job}/{self.attempt}.mp4"
        expected = None

        def guard(shop, job, attempt, bucket, path):
            if ((shop,job,attempt) != self.fence[:3] or bucket != BUCKET
                    or path != expected_path or expected is None):
                return False
            if verify_runtime_scope is not None:
                verify_runtime_scope()
            def action(cursor):
                self._current(cursor)
                return self._one(cursor, IMPORT_DIGEST, self.fence+(path,)) == expected
            return self._transaction(action)

        storage = NativePrivateStorage(
            origin=storage_origin, approved_origin=approved_storage_origin,
            backend_secret=backend_secret, verify_current_import=guard,
            transport=storage_transport, enabled=True)

        def upload(shop, job, attempt, path, key, digest):
            nonlocal expected
            if expected is not None:
                raise WanCompatibilityError("Native Storage attempt already consumed")
            expected = digest
            return storage.upload_private_once(shop,job,attempt,path,key,digest)

        return self.recover_and_import_once(
            transport=transport, private_output_root=private_output_root,
            verify_runtime_output_scope=verify_runtime_output_scope,
            output_asset_id=output_asset_id, upload_private_once=upload,
            read_back_private_chunks=storage.read_back_private_chunks)

    def import_private(self, *, inspection, private_file, trusted_attempt_root,
                       output_asset_id, upload_private_once, read_back_private_chunks):
        asset = canonical_uuid(output_asset_id)
        source = self._package.lineage["source_asset_id"]

        def check(shop, job, attempt, source_id, lineage, media_hash):
            if (source_id != source or media_hash != inspection.sha256
                    or not self._matches(shop, job, attempt, lineage,
                                         self._package.prompt_sha256)):
                return False
            self.current_claim(shop, job, attempt)
            return True

        def record(shop, job, attempt, path, digest):
            if (shop, job, attempt) != self.fence[:3] or digest != inspection.sha256:
                return False
            def action(cursor):
                self._current(cursor)
                return self._one(cursor, IMPORT, self.fence+(path,digest)) is True
            return self._transaction(action)

        def settle(shop, job, attempt, output, source_id, path, digest, size, prompt, lineage):
            if (output != asset or source_id != source or digest != inspection.sha256
                    or size != inspection.size_bytes
                    or path != f"{shop}/renders/{job}/{attempt}.mp4"
                    or not self._matches(shop, job, attempt, lineage, prompt)):
                raise WanCompatibilityError("Foreign private settlement")
            receipt = {"shop_id":shop,"job_id":job,"attempt_token":attempt,
                "clip_asset_id":asset,"source_asset_id":source,"model_provider":self._package.provider,
                "bucket":BUCKET,"path":path,"private":True,"status":"SUCCEEDED",
                "source_feature":"feature5","prompt_sha256":prompt,"lineage_sha256":lineage,
                "media_sha256":digest,"bytes":size,"ledger_status":"SETTLED","rights_approved":True}
            evidence = sha256(json.dumps(receipt,sort_keys=True,separators=(",",":"),
                                        allow_nan=False).encode()).hexdigest()
            def action(cursor):
                self._current(cursor)
                actor = self._one(cursor, ACTOR, (shop,job))
                if actor is None:
                    raise WanCompatibilityError("Missing authoritative job actor")
                # Registration and existing shared credit settlement must
                # both commit or both roll back. No overwrite or duplicate.
                registered = self._one(cursor, REGISTER, (asset,shop,str(actor),path))
                if str(registered) != asset:
                    raise WanCompatibilityError("Private media registration conflict")
                if self._one(cursor, SETTLE, self.fence+(asset,digest,size,evidence)) is not True:
                    raise WanCompatibilityError("Private settlement denied")
                return receipt
            return self._transaction(action)

        return import_wan_into_existing_part3(package=deepcopy(self._package),
            inspection=inspection, private_file=private_file,
            trusted_attempt_root=trusted_attempt_root, job_id=self.job,
            attempt_token=self.attempt, output_asset_id=asset,
            check_current_paid_claim_and_source=check, commit_unique_import_intent=record,
            upload_private_once=upload_private_once, read_back_private_chunks=read_back_private_chunks,
            commit_fenced_storage_and_settlement=settle, current_rights_approved=True)

    def hold_unknown(self):
        """Never refund or retry an ambiguous attempt; if lease expired, the
        shared coordinator's expiry handling preserves the credit hold."""
        return self._transaction(lambda cursor: self._one(
            cursor, ERROR, self.fence+("UNKNOWN",None)) is True)
