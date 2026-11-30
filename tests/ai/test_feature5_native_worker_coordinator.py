"""Worker wiring tests: fake DB-API transactions only, never hosted credentials."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from feature5_motion import native_worker_coordinator as worker
from feature5_motion.wan22_motion_adapter import compile_motion_direction, WanCompatibilityError
from feature5_motion.wan22_clip_validation import NativeClipInspection
from test_feature5_wan22_motion_adapter import fixture
from test_feature5_wan22_comfy_execution import FakeLocalComfy, private_f3_proof


class Cursor:
    def __init__(self, db):
        self.db=db
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def execute(self, sql, args):
        self.db.calls.append((sql,args))
        self.value=self.db.responses[sql](args)
    def fetchone(self):
        return (self.value,)


class Connection:
    autocommit=False
    def __init__(self, db):
        self.db=db
    def cursor(self):
        return Cursor(self.db)
    def commit(self):
        self.db.commits+=1
    def rollback(self):
        self.db.rollbacks+=1
    def close(self):
        self.db.closes+=1


class Database:
    def __init__(self):
        self.calls=[]
        self.responses={}
        self.commits=self.rollbacks=self.closes=0
    def connect(self):
        return Connection(self)


class SharedNativeWorkerTests(unittest.TestCase):
    def setUp(self):
        d,media,p,v=fixture()
        self.shop,self.campaign,self.approval,self.asset,self.job,self.token,self.credit,self.actor,self.output=(
            str(uuid4()) for _ in range(9))
        d.update(shop_id=self.shop,campaign_id=self.campaign,approval_id=self.approval)
        d["shot"].update(shop_id=self.shop,campaign_id=self.campaign,reference_media_id=self.asset)
        media.update(shop_id=self.shop,asset_id=self.asset)
        self.pkg=compile_motion_direction(dispatch=d,approved_reference=media,profile=p,
                                         installed_revisions=v,gpu_vram_gib=80)
        self.db=Database()
        self.params=dict(package=self.pkg,shop_id=self.shop,campaign_id=self.campaign,
            approval_id=self.approval,job_id=self.job,attempt_token=self.token,
            connection_factory=self.db.connect,authoritative_guard=lambda *args:"2.0000")
        self.w=worker.SharedNativeWorker(**self.params,enabled=True)
        self.row=dict(shop_id=self.shop,job_id=self.job,campaign_id=self.campaign,
            operation="premium_motion_second",credit_reservation_id=self.credit,
            binding_sha256=self.w.binding,attempt_token=self.token,
            lease_until=(datetime.now(timezone.utc)+timedelta(minutes=25)).isoformat())
        self.db.responses[worker.CURRENT]=lambda args:self.row
        self.db.responses[worker.SUBMIT]=lambda args:True
        self.db.responses[worker.IMPORT]=lambda args:True
        self.db.responses[worker.ACTOR]=lambda args:self.actor
        self.db.responses[worker.REGISTER]=lambda args:self.output
        self.db.responses[worker.SETTLE]=lambda args:True
        self.db.responses[worker.ERROR]=lambda args:True

    def test_disabled_and_foreign_scope_never_open_db(self):
        w=worker.SharedNativeWorker(**self.params)
        with self.assertRaises(WanCompatibilityError):
            w.current_claim(self.shop,self.job,self.token)
        with self.assertRaises(WanCompatibilityError):
            self.w.current_claim(str(uuid4()),self.job,self.token)
        self.assertEqual(self.db.calls,[])

    def test_submission_uses_existing_transaction_and_durable_intent(self):
        fake=FakeLocalComfy(self.pkg)
        result=self.w.submit(transport=fake,verify_current_private_first_frame=private_f3_proof,
            operator_image_legal_budget_approved=True,production_runtime_approved=True)
        self.assertEqual(result.prompt_id,self.token)
        self.assertEqual([args for sql,args in self.db.calls if sql==worker.SUBMIT],[self.w.fence])
        self.assertEqual(len([c for c in fake.calls if c[0]=="POST"]),1)
        self.assertEqual(self.db.rollbacks,0)
        self.assertEqual(self.db.commits,self.db.closes)

    def test_denied_intent_never_posts(self):
        self.db.responses[worker.SUBMIT]=lambda args:False
        fake=FakeLocalComfy(self.pkg)
        with self.assertRaises(WanCompatibilityError):
            self.w.submit(transport=fake,verify_current_private_first_frame=private_f3_proof,
                operator_image_legal_budget_approved=True,production_runtime_approved=True)
        self.assertFalse(any(c[0]=="POST" for c in fake.calls))

    def test_registration_and_settlement_single_transaction_or_rollback(self):
        inspection=NativeClipInspection("c"*64,2048,704,1280,24,121,5.04,"h264",self.pkg.lineage_sha256)
        path=f"{self.shop}/renders/{self.job}/{self.token}.mp4"
        def bridge(**kwargs):
            # This unit isolates the wiring; actual import byte readback is
            # tested separately by the real FFmpeg integration suite.
            self.assertTrue(kwargs["commit_unique_import_intent"](
                self.shop,self.job,self.token,path,inspection.sha256))
            return kwargs["commit_fenced_storage_and_settlement"](
                self.shop,self.job,self.token,self.output,self.asset,path,inspection.sha256,
                inspection.size_bytes,self.pkg.prompt_sha256,self.pkg.lineage_sha256)
        with patch.object(worker,"import_wan_into_existing_part3",side_effect=bridge):
            params=dict(inspection=inspection,private_file="/tmp/test.mp4",
                        trusted_attempt_root="/tmp",output_asset_id=self.output,
                        upload_private_once=lambda *a:None,read_back_private_chunks=lambda *a:())
            result=self.w.import_private(**params)
            self.assertEqual(result["clip_asset_id"],self.output)
            self.assertEqual(self.db.commits,2)
            self.assertEqual([sql for sql,args in self.db.calls][-3:],
                             [worker.ACTOR,worker.REGISTER,worker.SETTLE])
            self.db.responses[worker.SETTLE]=lambda args:False
            with self.assertRaises(WanCompatibilityError):
                self.w.import_private(**params)
            self.assertEqual(self.db.commits,3)
            self.assertEqual(self.db.rollbacks,1)
            self.assertEqual(self.db.closes,4)

    def test_unknown_never_asks_for_refund(self):
        self.assertTrue(self.w.hold_unknown())
        self.assertEqual(self.db.calls,[(worker.ERROR,self.w.fence+("UNKNOWN",None))])
