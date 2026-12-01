"""Protected native worker invocation contract; disabled by default.

A future reviewed Azure Container Apps job or other protected runtime may
call these bounded functions. No cloud resource or queue trigger is registered
here. The independent runtime verifier must validate actual worker identity,
approved immutable runtime, GPU authorization, budget and attempt scope;
a request-body flag cannot substitute for that check.
"""
from .contracts import canonical_uuid
from .native_job_admission import NativeJobAdmission
from .wan22_motion_adapter import WanCompatibilityError
from .wan22_comfy_execution import UnknownComfyPaidAttempt, LoopbackComfyTransport
from .part3_private_import_bridge import UnknownPart3PrivateImport


class NativeWorkerInvocation:
    def __init__(self, *, admission, verify_protected_runtime, enabled=False):
        if type(admission) is not NativeJobAdmission:
            raise WanCompatibilityError("Native admission required")
        self._admission=admission
        self._verify=verify_protected_runtime
        self._enabled=enabled

    def _require(self,mode,shop,job,attempt):
        if (self._enabled is not True or not callable(self._verify)
                or self._verify(mode,shop,job,attempt) is not True):
            raise WanCompatibilityError("Protected native runtime not authorized")

    def _guarded_transport(self,mode,shop,job,attempt,transport):
        actual=LoopbackComfyTransport() if transport is None else transport
        if not callable(actual):
            raise WanCompatibilityError("Native runtime transport required")
        def call(*args,**kwargs):
            self._require(mode,shop,job,attempt)
            return actual(*args,**kwargs)
        return call

    def expire_once(self, *, shop_id, limit=10):
        """Protected maintenance only; independent of GPU authorization.

        The runtime verifier must explicitly authorize EXPIRE as a
        maintenance role scoped to this shop, without approving compute.
        """
        shop=canonical_uuid(shop_id)
        self._require("EXPIRE",shop,None,None)
        return self._admission.expire_running(shop_id=shop,limit=limit)

    def submit_once(self, *, shop_id, job_id, transport, verify_current_private_first_frame):
        shop,job=map(canonical_uuid,(shop_id,job_id))
        # Never claim a queued job just because a scheduler was triggered.
        self._require("SUBMIT",shop,job,None)
        worker=self._admission.claim(shop_id=shop,job_id=job)
        if worker is None:
            return {"state":"NOT_CLAIMED"}
        self._require("SUBMIT",shop,job,worker.attempt)
        def first_frame(*args):
            self._require("SUBMIT",shop,job,worker.attempt)
            return verify_current_private_first_frame(*args)
        try:
            receipt=worker.submit(
                transport=self._guarded_transport("SUBMIT",shop,job,worker.attempt,transport),
                verify_current_private_first_frame=first_frame,
                operator_image_legal_budget_approved=True,production_runtime_approved=True)
        except UnknownComfyPaidAttempt:
            return self._unknown(worker)
        return {"state":"SUBMITTED_PENDING_OUTPUT","attempt_token":receipt.prompt_id}

    def recover_once(self, *, shop_id, job_id, attempt_token, transport,
                     private_output_root, verify_runtime_output_scope, output_asset_id,
                     storage_origin, approved_storage_origin, backend_secret, storage_transport=None):
        shop,job,attempt=map(canonical_uuid,(shop_id,job_id,attempt_token))
        self._require("RECOVER",shop,job,attempt)
        worker=self._admission.resume_existing(shop_id=shop,job_id=job,attempt_token=attempt)
        if worker is None:
            return {"state":"NOT_RESUMABLE"}
        self._require("RECOVER",shop,job,attempt)
        def scope(*args):
            self._require("RECOVER",shop,job,attempt)
            return verify_runtime_output_scope(*args) is True
        try:
            return worker.recover_with_private_storage(
                transport=self._guarded_transport("RECOVER",shop,job,attempt,transport),
                private_output_root=private_output_root,
                verify_runtime_output_scope=scope,output_asset_id=output_asset_id,
                verify_runtime_scope=lambda:self._require("RECOVER",shop,job,attempt),
                storage_origin=storage_origin,approved_storage_origin=approved_storage_origin,
                backend_secret=backend_secret,storage_transport=storage_transport)
        except UnknownPart3PrivateImport:
            return self._unknown(worker)

    @staticmethod
    def _unknown(worker):
        # Only the existing fenced wrapper can hold the reservation. Lost ACK
        # or revoked/expired lease may prevent the write. Never claim success
        # or refund when its outcome is not independently confirmed.
        try:
            held=worker.hold_unknown() is True
        except Exception:
            held=False
        return {"state":"RECONCILIATION_REQUIRED","hold_confirmed":held}
