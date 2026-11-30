"""Private F5 admission and durable queue selection using shared Feature57 jobs.

No new ledger, outbox, public RPC, provider call, or scheduler. The service
must inject real verified JWT identity, locked authoritative approved package,
rights/budget proof and a reviewed internal database role. Job IDs must be
stable for the same approved shot. All operations are disabled by default.
"""
from copy import deepcopy
from decimal import Decimal
import re

from .contracts import canonical_uuid
from .shared_credit_bridge import (
    OPERATION, native_credit_binding, native_claim_from_shared_coordinator,
)
from .wan22_motion_adapter import WanCompatibilityError
from .native_worker_coordinator import SharedNativeWorker, CURRENT, SUBMISSION_EXISTS

LOCK_SHOP = "select shop_id::text from public.shop_subscriptions where shop_id=%s for update"
ADMIT = "select retail_private.feature57_admit(%s,%s,%s,%s,%s,%s,%s)::text"
CLAIM = "select retail_private.feature57_claim(%s,%s)"
JOB = """select id::text,shop_id::text,campaign_id::text,actor_id::text,
 approval_id::text,binding_sha256,status from retail_private.feature57_jobs
 where shop_id=%s and id=%s and operation='premium_motion_second' for update"""
READY = """select id::text from retail_private.feature57_jobs
 where shop_id=%s and operation='premium_motion_second' and status='QUEUED'
 and attempts<3 order by created_at,id limit %s"""
EXPIRED = """select id::text from retail_private.feature57_jobs
 where shop_id=%s and operation='premium_motion_second' and status='RUNNING'
 and lease_until<=clock_timestamp() order by lease_until,id limit %s for update"""
EXPIRY_STATE = """select status from retail_private.feature57_jobs
 where shop_id=%s and id=%s and operation='premium_motion_second'"""
_FIELDS = ("job_id","shop_id","campaign_id","actor_id","approval_id","binding_sha256","status")


class NativeJobAdmission:
    def __init__(self, *, connection_factory, verify_user, read_locked_package,
                 verify_locked_authorization, enabled=False):
        self._factory=connection_factory
        self._user=verify_user
        self._package=read_locked_package
        self._authorize=verify_locked_authorization
        self._enabled=enabled

    def _require(self):
        if self._enabled is not True or not all(callable(x) for x in
                (self._factory,self._user,self._package,self._authorize)):
            raise WanCompatibilityError("Native admission disabled")

    def _transaction(self, action):
        self._require()
        conn=self._factory()
        try:
            if getattr(conn,"autocommit",True) is not False:
                raise WanCompatibilityError("Explicit internal transaction required")
            with conn.cursor() as cur:
                result=action(cur)
            conn.commit()
            return result
        except BaseException:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()

    @staticmethod
    def _one(cur,statement,args):
        cur.execute(statement,args)
        return cur.fetchone()

    @classmethod
    def _scalar(cls,cur,statement,args):
        row=cls._one(cur,statement,args)
        if row is None:
            return None
        if not isinstance(row,(tuple,list)) or len(row)!=1:
            raise WanCompatibilityError("Malformed internal DB response")
        return row[0]

    def _lock(self,cur,shop):
        if self._scalar(cur,LOCK_SHOP,(shop,))!=shop:
            raise WanCompatibilityError("Unknown subscription scope")

    def _proof(self,cur,scope,package,binding,receipt=None):
        # The independent guard reads signed shot approval, membership,
        # source/likeness rights and actual reserved compute budget. A credit
        # receipt or caller-selected amount is not permission to spend USD.
        amount=self._authorize(cur,dict(scope),deepcopy(package),binding,receipt)
        if type(amount) is not str or not re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]{1,4})?",amount):
            raise WanCompatibilityError("Authoritative compute budget missing")
        if not Decimal("0")<Decimal(amount)<=Decimal("1000"):
            raise WanCompatibilityError("Authoritative compute budget denied")
        return amount

    def _load(self,cur,scope):
        package=deepcopy(self._package(cur,scope["shop_id"],scope["campaign_id"],scope["approval_id"]))
        binding=native_credit_binding(package,job_id=scope["job_id"],
            authoritative_shop_id=scope["shop_id"],
            authoritative_campaign_id=scope["campaign_id"],
            authoritative_approval_id=scope["approval_id"])
        return package,binding

    def admit(self, *, token, shop_id, campaign_id, approval_id, job_id):
        """Verified user's request carries identifiers only, never a package."""
        self._require()
        if type(token) is not str or not 0<len(token)<=16384:
            raise WanCompatibilityError("Verified user required")
        scope=dict(zip(_FIELDS[:5],map(canonical_uuid,
            (job_id,shop_id,campaign_id,self._user(token),approval_id))))
        def action(cur):
            self._lock(cur,scope["shop_id"])
            package,binding=self._load(cur,scope)
            self._proof(cur,scope,package,binding)
            row=self._scalar(cur,ADMIT,(scope["job_id"],scope["shop_id"],scope["campaign_id"],
                scope["actor_id"],OPERATION,scope["approval_id"],binding))
            if row!=scope["job_id"]:
                raise WanCompatibilityError("Shared admission identity denied")
            return row
        return self._transaction(action)

    def ready_jobs(self, *, shop_id, limit=10):
        """Bounded internal DB queue hint; never a lease or permission."""
        shop=canonical_uuid(shop_id)
        if type(limit) is not int or not 1<=limit<=20:
            raise WanCompatibilityError("Invalid native queue batch")
        def action(cur):
            cur.execute(READY,(shop,limit))
            rows=cur.fetchall()
            if type(rows) is not list or len(rows)>limit:
                raise WanCompatibilityError("Invalid queue result")
            ids=[]
            for row in rows:
                if not isinstance(row,(tuple,list)) or len(row)!=1:
                    raise WanCompatibilityError("Invalid queue identity")
                ids.append(canonical_uuid(row[0]))
            if len(ids)!=len(set(ids)):
                raise WanCompatibilityError("Duplicate queue identity")
            return tuple(ids)
        return self._transaction(action)

    def expire_running(self, *, shop_id, limit=10):
        """Move only locked expired RUNNING attempts to the existing UNKNOWN hold.

        The shared claim primitive already expires a RUNNING lease without
        issuing a new one. Serialize on its subscription lock, select only
        expired native rows under lock, and verify UNKNOWN before commit.
        No provider call, retry, refund, or new reservation is permitted.
        """
        shop=canonical_uuid(shop_id)
        if type(limit) is not int or not 1<=limit<=20:
            raise WanCompatibilityError("Invalid native expiry batch")
        def action(cur):
            self._lock(cur,shop)
            cur.execute(EXPIRED,(shop,limit))
            rows=cur.fetchall()
            if type(rows) is not list or len(rows)>limit:
                raise WanCompatibilityError("Invalid expiry result")
            ids=[]
            for row in rows:
                if not isinstance(row,(tuple,list)) or len(row)!=1:
                    raise WanCompatibilityError("Invalid expiry identity")
                ids.append(canonical_uuid(row[0]))
            if len(ids)!=len(set(ids)):
                raise WanCompatibilityError("Duplicate expiry identity")
            for job in ids:
                if self._scalar(cur,CLAIM,(shop,job)) is not None:
                    raise WanCompatibilityError("Expiry unexpectedly issued a claim")
                if self._scalar(cur,EXPIRY_STATE,(shop,job))!="UNKNOWN":
                    raise WanCompatibilityError("Expired native attempt not held")
            return tuple(ids)
        return self._transaction(action)

    def claim(self, *, shop_id, job_id):
        """Return a single fenced worker only after an actual committed claim.

        Caller must use a dedicated protected worker. No new claim is taken
        for running/unknown/terminal jobs. Expiry handling and uncertain
        outcomes remain the shared coordinator's responsibility.
        """
        shop,job=map(canonical_uuid,(shop_id,job_id))
        def action(cur):
            self._lock(cur,shop)
            row=self._one(cur,JOB,(shop,job))
            if row is None:
                return None
            if not isinstance(row,(tuple,list)) or len(row)!=len(_FIELDS):
                raise WanCompatibilityError("Malformed native queue row")
            scope=dict(zip(_FIELDS,row))
            if (scope["shop_id"],scope["job_id"])!=(shop,job):
                raise WanCompatibilityError("Foreign native queue row")
            if scope["status"]!="QUEUED":
                return None
            for key in _FIELDS[:5]:
                canonical_uuid(scope[key])
            package,binding=self._load(cur,scope)
            if scope["binding_sha256"]!=binding:
                raise WanCompatibilityError("Queued approved package changed")
            self._proof(cur,scope,package,binding)
            claim=self._scalar(cur,CLAIM,(shop,job))
            if claim is None:
                return None
            if type(claim) is not dict:
                raise WanCompatibilityError("Malformed shared claim")
            attempt=canonical_uuid(claim.get("attempt_token"))
            native=native_claim_from_shared_coordinator(
                package=package,job_id=job,authoritative_shop_id=shop,
                authoritative_campaign_id=scope["campaign_id"],
                authoritative_approval_id=scope["approval_id"],
                expected_attempt_token=attempt,
                read_current_shared_claim=lambda *args:self._scalar(cur,CURRENT,args),
                verify_current_rights_and_budget=lambda *args:self._proof(
                    cur,scope,package,binding,args[-1]))
            if native["credit_reservation_id"]!=claim.get("credit_reservation_id"):
                raise WanCompatibilityError("Shared claim receipt changed")
            return self._worker(scope,package,binding,attempt)
        return self._transaction(action)

    def _worker(self,scope,package,binding,attempt):
        shop,job=scope["shop_id"],scope["job_id"]
        def worker_guard(cursor,fence,receipt):
            if fence!=(shop,job,attempt,binding):
                raise WanCompatibilityError("Foreign worker scope")
            return self._proof(cursor,scope,package,binding,receipt)
        return SharedNativeWorker(package=package,shop_id=shop,
            campaign_id=scope["campaign_id"],approval_id=scope["approval_id"],
            job_id=job,attempt_token=attempt,connection_factory=self._factory,
            authoritative_guard=worker_guard,enabled=True)

    def resume_existing(self, *, shop_id, job_id, attempt_token):
        """Reconstruct a current submitted attempt without issuing a new lease.

        Only a trusted protected runtime may supply its existing attempt ID.
        Import-in-progress/UNKNOWN/terminal jobs are not replayable; their
        separate reconciliation path must establish actual terminal evidence.
        """
        shop,job,attempt=map(canonical_uuid,(shop_id,job_id,attempt_token))
        def action(cur):
            self._lock(cur,shop)
            row=self._one(cur,JOB,(shop,job))
            if row is None:
                return None
            if not isinstance(row,(tuple,list)) or len(row)!=len(_FIELDS):
                raise WanCompatibilityError("Malformed native queue row")
            scope=dict(zip(_FIELDS,row))
            if (scope["shop_id"],scope["job_id"])!=(shop,job):
                raise WanCompatibilityError("Foreign native queue row")
            if scope["status"]!="RUNNING":
                return None
            for key in _FIELDS[:5]:
                canonical_uuid(scope[key])
            package,binding=self._load(cur,scope)
            if scope["binding_sha256"]!=binding:
                raise WanCompatibilityError("Existing approved package changed")
            fence=(shop,job,attempt,binding)
            # An existing durable submission CAS must have been consumed.
            # A claimed-only job or uncertain import must never replay POST.
            if self._scalar(cur,SUBMISSION_EXISTS,fence) is not True:
                return None
            native_claim_from_shared_coordinator(
                package=package,job_id=job,authoritative_shop_id=shop,
                authoritative_campaign_id=scope["campaign_id"],
                authoritative_approval_id=scope["approval_id"],
                expected_attempt_token=attempt,
                read_current_shared_claim=lambda *args:self._scalar(cur,CURRENT,args),
                verify_current_rights_and_budget=lambda *args:self._proof(
                    cur,scope,package,binding,args[-1]))
            return self._worker(scope,package,binding,attempt)
        return self._transaction(action)
