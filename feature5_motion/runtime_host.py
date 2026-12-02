"""Source-only Y1 host and protected worker composition.

No registration side effect on import. No network calls until a trusted host
explicitly invokes a configured handler. The host must inject authoritative
current identity, locked creative approval, rights/budget and release/runtime
verifiers; neither a request flag nor a catalog report authorizes paid work.
"""
from __future__ import annotations

from dataclasses import dataclass
import json

from .contracts import canonical_uuid
from .native_http import NativeMotionHttp, _error
from .native_job_admission import NativeJobAdmission
from .native_worker_invocation import NativeWorkerInvocation
from .wan22_motion_adapter import WanCompatibilityError

ROUTE = "shops/{shop_id}/premium-motion/jobs"
FUNCTION_NAME = "feature5_premium_motion_jobs"


def _id(value):
    if type(value) is not str:
        raise WanCompatibilityError("Canonical F5 scope required")
    return canonical_uuid(value)


@dataclass(frozen=True)
class RuntimeFlags:
    status: bool = False
    admission: bool = False
    worker: bool = False
    maintenance: bool = False
    gpu: bool = False

    def __post_init__(self):
        if any(type(v) is not bool for v in (self.status,self.admission,self.worker,self.maintenance,self.gpu)):
            raise ValueError("Explicit boolean F5 flags required")


class MotionHost:
    """Mount GET independently from POST; GPU-off means no new reservations.

    verify_release(mode) must authenticate current protected release/ACL
    evidence for this host, not accept a browser-supplied catalog object.
    """
    def __init__(self, *, flags=RuntimeFlags(), read_status=None, admission=None, verify_release=None):
        if type(flags) is not RuntimeFlags:
            raise ValueError("F5 runtime flags required")
        self._flags = flags
        self._read = read_status
        self._admission = admission
        self._verify = verify_release

    def handle(self, *, method, headers, shop_id, query=None, body=b""):
        try:
            shop = _id(shop_id)
        except ValueError:
            return _error(400,"invalid_request")
        if method not in ("GET","POST"):
            return _error(405,"method_not_allowed")
        if type(query) is not dict or set(query) - ({"limit"} if method=="GET" else set()):
            return _error(400,"invalid_request")
        status = method=="GET"
        enabled = self._flags.status if status else (
            self._flags.admission and self._flags.worker and self._flags.gpu)
        if not enabled or not callable(self._verify):
            return _error(503,"premium_motion_disabled")
        try:
            if self._verify("STATUS" if status else "ADMISSION") is not True:
                return _error(503,"premium_motion_disabled")
            if status:
                return NativeMotionHttp(read_status=self._read,enabled=True).status(
                    method=method,headers=headers,query={"shop_id":shop,**query})
            if type(self._admission) is not NativeJobAdmission:
                return _error(503,"premium_motion_disabled")
            return NativeMotionHttp(admission=self._admission,enabled=True).submit(
                method=method,headers=headers,body=body,route_shop_id=shop)
        except Exception:
            return _error(503,"premium_motion_unavailable")


def register_motion_route(app, response_type, host_factory):
    """Explicit Azure Functions v2 registration candidate.

    Not called from function_app.py in this PR: Y1 owner must review indexing,
    vendoring, package member cap, route inventory and rollback first.
    Uses the existing anonymous host auth level; inner JWT/RLS gates apply.
    """
    if not callable(host_factory) or not callable(response_type):
        raise ValueError("Trusted F5 host factory required")

    @app.function_name(name=FUNCTION_NAME)
    @app.route(route=ROUTE,methods=["GET","POST"])
    def premium_motion_jobs(req):
        try:
            host = host_factory()
            if type(host) is not MotionHost:
                raise ValueError("Trusted F5 host required")
            result = host.handle(method=req.method,headers=dict(req.headers),
                shop_id=req.route_params.get("shop_id"),query=dict(req.params),
                body=req.get_body() if req.method=="POST" else b"")
        except Exception:
            result = _error(503,"premium_motion_unavailable")
        code,headers,payload = result
        return response_type(json.dumps(payload,separators=(",",":")),
                             status_code=code,headers=headers)

    return premium_motion_jobs


class MotionWorker:
    """One invocation per trusted scope using the existing durable DB queue.

    No new queue or ledger. No polling loop, schedule, GPU start or replay.
    The orchestration host must independently authenticate its own invocation
    and resolve the exact attempt-local storage paths and scoped credentials.
    """
    def __init__(self, *, flags=RuntimeFlags(), admission, verify_release,
                 verify_worker_scope, verify_protected_runtime,
                 verify_first_frame, resolve_recovery, transport=None):
        if type(flags) is not RuntimeFlags or type(admission) is not NativeJobAdmission:
            raise ValueError("Trusted native worker dependencies required")
        self._flags=flags
        self._admission=admission
        self._release=verify_release
        self._scope=verify_worker_scope
        self._frame=verify_first_frame
        self._resolve=resolve_recovery
        self._transport=transport
        def guarded_runtime(mode,shop,job,attempt):
            return (self._allowed(mode,shop,job,attempt)
                    and callable(verify_protected_runtime)
                    and verify_protected_runtime(mode,shop,job,attempt) is True)
        self._invocation=NativeWorkerInvocation(admission=admission,
            verify_protected_runtime=guarded_runtime,
            enabled=flags.worker or flags.maintenance)

    def _allowed(self, mode, shop, job=None, attempt=None):
        enabled = self._flags.maintenance if mode=="EXPIRE" else (
            self._flags.worker and self._flags.gpu)
        if not enabled or not callable(self._release) or not callable(self._scope):
            return False
        return self._release("WORKER") is True and self._scope(mode,shop,job,attempt) is True

    def poll_once(self, *, shop_id):
        """Use one DB-selected QUEUED job; no caller-selected billing payload."""
        shop=_id(shop_id)
        try:
            if not self._allowed("POLL",shop) or not callable(self._frame):
                return {"state":"DISABLED"}
            jobs=self._admission.ready_jobs(shop_id=shop,limit=1)
            if not jobs:
                return {"state":"EMPTY"}
            job=_id(jobs[0])
            if not self._allowed("SUBMIT",shop,job):
                return {"state":"DISABLED"}
            return self._invocation.submit_once(shop_id=shop,job_id=job,
                transport=self._transport,verify_current_private_first_frame=self._frame)
        except Exception:
            # Do not classify an unknown DB/provider ACK as retryable or refund.
            return {"state":"RECONCILIATION_REQUIRED"}

    def recover_once(self, *, shop_id,job_id,attempt_token):
        """Never submit again. All paths/keys resolved by trusted host, not event."""
        shop,job,attempt=map(_id,(shop_id,job_id,attempt_token))
        try:
            if not self._allowed("RECOVER",shop,job,attempt) or not callable(self._resolve):
                return {"state":"DISABLED"}
            args=self._resolve(shop,job,attempt)
            required={"private_output_root","verify_runtime_output_scope","output_asset_id",
                      "storage_origin","approved_storage_origin","backend_secret"}
            if type(args) is not dict or set(args)!=required or not callable(args["verify_runtime_output_scope"]):
                return {"state":"DISABLED"}
            args=dict(args)
            _id(args["output_asset_id"])
            if not self._allowed("RECOVER",shop,job,attempt):
                return {"state":"DISABLED"}
            return self._invocation.recover_once(shop_id=shop,job_id=job,attempt_token=attempt,
                transport=self._transport,**args)
        except Exception:
            return {"state":"RECONCILIATION_REQUIRED"}

    def expire_once(self, *, shop_id):
        """Explicit protected maintenance can hold expired work with GPU off."""
        shop=_id(shop_id)
        try:
            if not self._allowed("EXPIRE",shop):
                return {"state":"DISABLED"}
            expired=self._invocation.expire_once(shop_id=shop,limit=10)
            return {"state":"EXPIRED_HELD","count":len(expired)}
        except Exception:
            return {"state":"RECONCILIATION_REQUIRED"}
