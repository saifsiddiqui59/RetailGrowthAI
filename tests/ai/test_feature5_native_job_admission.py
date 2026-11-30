"""Offline DB protocol tests for admission/queue/claim; no actual GPU or DB."""
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from feature5_motion import native_job_admission as a
from feature5_motion import native_worker_coordinator as w
from feature5_motion.shared_credit_bridge import native_credit_binding, OPERATION
from feature5_motion.wan22_motion_adapter import compile_motion_direction, WanCompatibilityError
from test_feature5_wan22_motion_adapter import fixture


class Cursor:
    def __init__(self,db):
        self.db=db
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def execute(self,sql,args):
        self.db.calls.append((sql,args))
        self.value=self.db.responses[sql](args)
    def fetchone(self):
        return self.value
    def fetchall(self):
        return self.value


class Connection:
    autocommit=False
    def __init__(self,db):
        self.db=db
    def cursor(self):
        return Cursor(self.db)
    def commit(self):
        self.db.commits+=1
        if self.db.lost_ack:
            raise OSError("test-only uncertain commit")
    def rollback(self):
        self.db.rollbacks+=1
    def close(self):
        self.db.closes+=1


class DB:
    def __init__(self):
        self.calls=[]
        self.responses={}
        self.commits=self.rollbacks=self.closes=0
        self.lost_ack=False
    def connect(self):
        return Connection(self)


class NativeJobAdmissionTests(unittest.TestCase):
    def setUp(self):
        d,media,p,v=fixture()
        self.shop,self.campaign,self.approval,self.asset,self.job,self.actor,self.token,self.credit=(
            str(uuid4()) for _ in range(8))
        d.update(shop_id=self.shop,campaign_id=self.campaign,approval_id=self.approval)
        d["shot"].update(shop_id=self.shop,campaign_id=self.campaign,reference_media_id=self.asset)
        media.update(shop_id=self.shop,asset_id=self.asset)
        self.package=compile_motion_direction(dispatch=d,approved_reference=media,profile=p,
                                            installed_revisions=v,gpu_vram_gib=80)
        self.binding=native_credit_binding(self.package,job_id=self.job,
            authoritative_shop_id=self.shop,authoritative_campaign_id=self.campaign,
            authoritative_approval_id=self.approval)
        self.db=DB()
        self.amount="2.0000"
        self.guards=[]
        self.params=dict(connection_factory=self.db.connect,verify_user=lambda token:self.actor,
            read_locked_package=lambda *args:self.package,verify_locked_authorization=self.guard)
        self.admission=a.NativeJobAdmission(**self.params,enabled=True)
        self.row=(self.job,self.shop,self.campaign,self.actor,self.approval,self.binding,"QUEUED")
        self.claim=dict(job_id=self.job,shop_id=self.shop,campaign_id=self.campaign,
            operation=OPERATION,credit_reservation_id=self.credit,binding_sha256=self.binding,
            attempt_token=self.token,lease_until=(datetime.now(timezone.utc)+timedelta(minutes=25)).isoformat())
        self.db.responses.update({
            a.LOCK_SHOP:lambda args:(self.shop,),
            a.ADMIT:lambda args:(self.job,),
            a.JOB:lambda args:self.row,
            a.READY:lambda args:[(self.job,)],
            a.CLAIM:lambda args:(self.claim,),
            a.CURRENT:lambda args:(self.claim,),
            a.SUBMISSION_EXISTS:lambda args:(args==(self.shop,self.job,self.token,self.binding),),
        })
    def guard(self,cursor,scope,package,binding,receipt):
        self.guards.append((scope,binding,receipt))
        return self.amount
    def admit(self,adapter=None):
        return (adapter or self.admission).admit(token="verified-fixture",
            shop_id=self.shop,campaign_id=self.campaign,approval_id=self.approval,job_id=self.job)
    def test_admission_uses_verified_actor_and_existing_atomic_reservation(self):
        self.assertEqual(self.admit(),self.job)
        self.assertEqual(self.db.calls,[(a.LOCK_SHOP,(self.shop,)),
            (a.ADMIT,(self.job,self.shop,self.campaign,self.actor,OPERATION,self.approval,self.binding))])
        self.assertEqual(self.db.commits,1)
        self.assertEqual(self.guards[0][0]["actor_id"],self.actor)
    def test_disabled_and_revoked_budget_never_admit(self):
        with self.assertRaises(WanCompatibilityError):
            self.admit(a.NativeJobAdmission(**self.params))
        self.assertEqual(self.db.calls,[])
        self.amount=None
        with self.assertRaises(WanCompatibilityError):
            self.admit()
        self.assertEqual([sql for sql,args in self.db.calls],[a.LOCK_SHOP])
        self.assertEqual(self.db.rollbacks,1)
    def test_queue_is_bounded_shop_scoped_and_claims_existing_attempt(self):
        self.assertEqual(self.admission.ready_jobs(shop_id=self.shop,limit=1),(self.job,))
        worker=self.admission.claim(shop_id=self.shop,job_id=self.job)
        self.assertIsInstance(worker,w.SharedNativeWorker)
        self.assertEqual(worker.fence,(self.shop,self.job,self.token,self.binding))
        self.assertEqual(worker.current_claim(self.shop,self.job,self.token)["credit_reservation_id"],self.credit)
        self.assertEqual(self.guards[-1][-1],self.credit)
        self.assertEqual(self.db.commits,3)
    def test_no_reclaim_running_or_unknown_and_no_changed_binding(self):
        for status in ("RUNNING","UNKNOWN","SUCCEEDED","FAILED"):
            self.row=(*self.row[:6],status)
            self.assertIsNone(self.admission.claim(shop_id=self.shop,job_id=self.job))
        self.row=(*self.row[:5],"f"*64,"QUEUED")
        with self.assertRaises(WanCompatibilityError):
            self.admission.claim(shop_id=self.shop,job_id=self.job)
        self.assertFalse(any(sql==a.CLAIM for sql,args in self.db.calls))
    def test_claim_receipt_mismatch_rolls_back(self):
        self.db.responses[a.CURRENT]=lambda args:({**self.claim,"credit_reservation_id":str(uuid4())},)
        with self.assertRaises(WanCompatibilityError):
            self.admission.claim(shop_id=self.shop,job_id=self.job)
        self.assertEqual(self.db.commits,0)
        self.assertEqual(self.db.rollbacks,1)
    def test_uncertain_commit_not_replayed(self):
        self.db.lost_ack=True
        with self.assertRaises(OSError):
            self.admit()
        self.assertEqual(sum(sql==a.ADMIT for sql,args in self.db.calls),1)
    def test_queue_batch_invalid_and_foreign_row_denied(self):
        for limit in (True,0,21):
            with self.assertRaises(WanCompatibilityError):
                self.admission.ready_jobs(shop_id=self.shop,limit=limit)
        self.row=(self.job,str(uuid4()),*self.row[2:])
        with self.assertRaises(WanCompatibilityError):
            self.admission.claim(shop_id=self.shop,job_id=self.job)
        self.assertFalse(any(sql==a.CLAIM for sql,args in self.db.calls))

    def test_restart_reconstructs_existing_submission_without_claim(self):
        self.row=(*self.row[:6],"RUNNING")
        worker=self.admission.resume_existing(shop_id=self.shop,job_id=self.job,attempt_token=self.token)
        self.assertEqual(worker.fence,(self.shop,self.job,self.token,self.binding))
        self.assertEqual(self.guards[-1][-1],self.credit)
        self.assertFalse(any(sql in (a.CLAIM,a.ADMIT) for sql,args in self.db.calls))
    def test_restart_rejects_wrong_attempt_missing_intent_or_unknown(self):
        self.row=(*self.row[:6],"RUNNING")
        self.assertIsNone(self.admission.resume_existing(shop_id=self.shop,job_id=self.job,attempt_token=str(uuid4())))
        self.db.responses[a.SUBMISSION_EXISTS]=lambda args:(False,)
        self.assertIsNone(self.admission.resume_existing(shop_id=self.shop,job_id=self.job,attempt_token=self.token))
        self.row=(*self.row[:6],"UNKNOWN")
        self.assertIsNone(self.admission.resume_existing(shop_id=self.shop,job_id=self.job,attempt_token=self.token))
        self.assertFalse(any(sql in (a.CLAIM,a.ADMIT) for sql,args in self.db.calls))
    def test_restart_revoked_budget_denies_without_new_claim(self):
        self.row=(*self.row[:6],"RUNNING")
        self.amount=None
        with self.assertRaises(WanCompatibilityError):
            self.admission.resume_existing(shop_id=self.shop,job_id=self.job,attempt_token=self.token)
        self.assertFalse(any(sql in (a.CLAIM,a.ADMIT) for sql,args in self.db.calls))

    def test_expiry_holds_only_bounded_native_running_jobs(self):
        self.db.responses[a.EXPIRED]=lambda args:[(self.job,)]
        self.db.responses[a.CLAIM]=lambda args:(None,)
        self.db.responses[a.EXPIRY_STATE]=lambda args:("UNKNOWN",)
        self.assertEqual(self.admission.expire_running(shop_id=self.shop,limit=1),(self.job,))
        self.assertEqual(self.db.calls,[(a.LOCK_SHOP,(self.shop,)),(a.EXPIRED,(self.shop,1)),
            (a.CLAIM,(self.shop,self.job)),(a.EXPIRY_STATE,(self.shop,self.job))])
        self.assertEqual(self.db.commits,1)
        self.assertIn("status='RUNNING'",a.EXPIRED)
        self.assertIn("lease_until<=clock_timestamp()",a.EXPIRED)
        self.assertIn("for update",a.EXPIRED)

    def test_expiry_unexpected_claim_or_wrong_state_rolls_back(self):
        self.db.responses[a.EXPIRED]=lambda args:[(self.job,)]
        self.db.responses[a.CLAIM]=lambda args:(self.claim,)
        with self.assertRaises(WanCompatibilityError):
            self.admission.expire_running(shop_id=self.shop)
        self.db.responses[a.CLAIM]=lambda args:(None,)
        self.db.responses[a.EXPIRY_STATE]=lambda args:("RUNNING",)
        with self.assertRaises(WanCompatibilityError):
            self.admission.expire_running(shop_id=self.shop)
        self.assertEqual(self.db.commits,0)
        self.assertEqual(self.db.rollbacks,2)

    def test_expiry_duplicate_or_unbounded_never_calls_shared_claim(self):
        self.db.responses[a.EXPIRED]=lambda args:[(self.job,),(self.job,)]
        with self.assertRaises(WanCompatibilityError):
            self.admission.expire_running(shop_id=self.shop)
        for limit in (0,21,True):
            with self.assertRaises(WanCompatibilityError):
                self.admission.expire_running(shop_id=self.shop,limit=limit)
        self.assertFalse(any(sql==a.CLAIM for sql,args in self.db.calls))

    def test_protected_expiry_requires_separate_maintenance_permission(self):
        from feature5_motion.native_worker_invocation import NativeWorkerInvocation
        self.db.responses[a.EXPIRED]=lambda args:[]
        denied=NativeWorkerInvocation(admission=self.admission,
            verify_protected_runtime=lambda *args:False,enabled=True)
        with self.assertRaises(WanCompatibilityError):
            denied.expire_once(shop_id=self.shop)
        self.assertEqual(self.db.calls,[])
        allowed=NativeWorkerInvocation(admission=self.admission,
            verify_protected_runtime=lambda *args:args==("EXPIRE",self.shop,None,None),enabled=True)
        self.assertEqual(allowed.expire_once(shop_id=self.shop),())
        self.assertEqual(self.db.calls,[(a.LOCK_SHOP,(self.shop,)),(a.EXPIRED,(self.shop,10))])

    def test_runtime_revocation_after_durable_submit_intent_denies_provider_post(self):
        from feature5_motion.native_worker_invocation import NativeWorkerInvocation
        from test_feature5_wan22_comfy_execution import FakeLocalComfy, private_f3_proof
        runtime={"allowed":True}
        def consume(args):
            runtime["allowed"]=False
            return (True,)
        self.db.responses[w.SUBMIT]=consume
        self.db.responses[w.ERROR]=lambda args:(True,)
        inv=NativeWorkerInvocation(admission=self.admission,
            verify_protected_runtime=lambda *args:runtime["allowed"],enabled=True)
        comfy=FakeLocalComfy(self.package)
        result=inv.submit_once(shop_id=self.shop,job_id=self.job,transport=comfy,
            verify_current_private_first_frame=private_f3_proof)
        self.assertEqual(result,{"state":"RECONCILIATION_REQUIRED","hold_confirmed":True})
        self.assertFalse(any(call[0]=="POST" for call in comfy.calls))
        self.assertEqual(sum(sql==w.SUBMIT for sql,args in self.db.calls),1)
        self.assertEqual(sum(sql==w.ERROR for sql,args in self.db.calls),1)
