"""Worker wiring tests: fake DB-API transactions only, never hosted credentials."""
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
import json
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
        self.db.responses[worker.SUBMISSION_EXISTS]=lambda args:True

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

    def test_recovery_history_never_posts_and_requires_existing_durable_scope(self):
        fake=FakeLocalComfy(self.pkg)
        result=self.w.recover_history_once(transport=fake)
        self.assertEqual(result["state"],"COMFY_REPORTED_SUCCESS_PENDING_PRIVATE_MP4_PROBE")
        self.assertIs(result["private_import_approved"],False)
        self.assertEqual(fake.calls,[("GET","/history/"+self.token,None)])
        self.assertEqual([args for sql,args in self.db.calls if sql==worker.SUBMISSION_EXISTS],
                         [self.w.fence,self.w.fence])
        self.db.responses[worker.SUBMISSION_EXISTS]=lambda args:False
        fake.calls.clear()
        with self.assertRaises(WanCompatibilityError):
            self.w.recover_history_once(transport=fake)
        self.assertEqual(fake.calls,[])

    def test_history_revocation_after_read_denies_import(self):
        fake=FakeLocalComfy(self.pkg)
        def transport(*args):
            response=fake(*args)
            self.db.responses[worker.SUBMISSION_EXISTS]=lambda args:False
            return response
        with self.assertRaises(WanCompatibilityError):
            self.w.recover_history_once(transport=transport)
        self.assertEqual(len(fake.calls),1)

    def test_pending_history_does_not_probe_or_import(self):
        calls=[]
        def transport(*args):
            calls.append(args)
            return {}
        with patch.object(worker,"inspect_single_private_wan_output") as probe, patch.object(self.w,"import_private") as imp:
            result=self.w.recover_and_import_once(transport=transport,
                private_output_root="/private/fixture",verify_runtime_output_scope=lambda *a:True,
                output_asset_id=self.output,upload_private_once=lambda *a:None,
                read_back_private_chunks=lambda *a:())
            self.assertEqual(result["state"],"UNKNOWN_OR_PENDING")
            probe.assert_not_called()
            imp.assert_not_called()
        self.assertEqual(calls,[("GET","/history/"+self.token,None)])

    def test_recovery_ignores_history_filename_and_uses_fenced_native_probe(self):
        fake=FakeLocalComfy(self.pkg)
        inspection=NativeClipInspection("c"*64,2048,704,1280,24,121,5.04,"h264",self.pkg.lineage_sha256)
        root="/private/fixture"
        file=root+"/rgai/feature5_00001_.mp4"
        scopes=[]
        def owned(*args):
            scopes.append(args)
            return True
        def probe(**kwargs):
            self.assertEqual(kwargs["private_output_root"],root)
            self.assertTrue(kwargs["verify_existing_fenced_output_scope"](
                self.shop,self.job,self.token,self.pkg.lineage_sha256,root))
            self.assertFalse(kwargs["verify_existing_fenced_output_scope"](
                str(uuid4()),self.job,self.token,self.pkg.lineage_sha256,root))
            return file,inspection,{"approved_for_feature4":False}
        with patch.object(worker,"inspect_single_private_wan_output",side_effect=probe), patch.object(self.w,"import_private",return_value={"clip_asset_id":self.output}) as imp:
            result=self.w.recover_and_import_once(transport=fake,private_output_root=root,
                verify_runtime_output_scope=owned,output_asset_id=self.output,
                upload_private_once=lambda *a:None,read_back_private_chunks=lambda *a:())
            self.assertEqual(result["state"],"PRIVATE_IMPORTED_PENDING_HUMAN_REVIEW")
            self.assertFalse(result["private_import_approved"])
            self.assertEqual(imp.call_args.kwargs["private_file"],file)
            self.assertEqual(imp.call_args.kwargs["inspection"],inspection)
        self.assertEqual(scopes,[(self.shop,self.job,self.token,self.pkg.lineage_sha256,root)])
        self.assertTrue(all(c[0]=="GET" for c in fake.calls))

    def test_recovery_untrusted_runtime_scope_denies_before_upload(self):
        fake=FakeLocalComfy(self.pkg)
        def probe(**kwargs):
            if not kwargs["verify_existing_fenced_output_scope"](
                self.shop,self.job,self.token,self.pkg.lineage_sha256,"/foreign"):
                raise WanCompatibilityError("Runtime scope denied")
        with patch.object(worker,"inspect_single_private_wan_output",side_effect=probe), patch.object(self.w,"import_private") as imp:
            with self.assertRaises(WanCompatibilityError):
                self.w.recover_and_import_once(transport=fake,private_output_root="/foreign",
                    verify_runtime_output_scope=lambda *a:False,output_asset_id=self.output,
                    upload_private_once=lambda *a:None,read_back_private_chunks=lambda *a:())
            imp.assert_not_called()

    def test_concrete_storage_requires_exact_durable_digest_and_current_rights(self):
        raw=b"fixture only"*200
        digest=sha256(raw).hexdigest()
        key=f"{self.shop}/renders/{self.job}/{self.token}.mp4"
        origin="https://fixture.supabase.co"
        calls=[]
        class Response(BytesIO):
            def __init__(self,body,url):
                super().__init__(body)
                self.url=url
            def geturl(self):
                return self.url
            def getcode(self):
                return 200
        def transport(req,timeout):
            calls.append(req.method)
            content=json.dumps({"Key":worker.BUCKET+"/"+key}).encode() if req.method=="POST" else raw
            return Response(content,req.full_url)
        self.db.responses[worker.IMPORT_DIGEST]=lambda args:digest
        with TemporaryDirectory() as root:
            path=Path(root)/"clip.mp4"
            path.write_bytes(raw)
            path.chmod(0o600)
            def continuation(**kwargs):
                upload=kwargs["upload_private_once"]
                read=kwargs["read_back_private_chunks"]
                self.assertEqual(upload(self.shop,self.job,self.token,path,key,digest)["sha256"],digest)
                self.assertEqual(b"".join(read(self.shop,self.job,self.token,worker.BUCKET,key)),raw)
                self.db.responses[worker.IMPORT_DIGEST]=lambda args:"f"*64
                with self.assertRaises(WanCompatibilityError):
                    list(read(self.shop,self.job,self.token,worker.BUCKET,key))
                return "fixture"
            params=dict(transport=lambda *a:None,private_output_root=root,
                verify_runtime_output_scope=lambda *a:True,output_asset_id=self.output,
                storage_origin=origin,approved_storage_origin=origin,
                backend_secret="sb_secret_fixture_not_real",storage_transport=transport)
            with patch.object(self.w,"recover_and_import_once",side_effect=continuation):
                self.assertEqual(self.w.recover_with_private_storage(**params),"fixture")
            self.assertEqual(calls,["POST","GET"])
            self.assertTrue(all(args==self.w.fence+(key,) for sql,args in self.db.calls
                                if sql==worker.IMPORT_DIGEST))
            def denied(**kwargs):
                return kwargs["upload_private_once"](self.shop,self.job,self.token,path,key,digest)
            with patch.object(self.w,"recover_and_import_once",side_effect=denied):
                with self.assertRaises(WanCompatibilityError):
                    self.w.recover_with_private_storage(**params)
            self.assertEqual(calls,["POST","GET"])

    def test_concrete_storage_disabled_before_configuration_or_io(self):
        disabled=worker.SharedNativeWorker(**self.params)
        with self.assertRaises(WanCompatibilityError):
            disabled.recover_with_private_storage(transport=None,private_output_root="/fixture",
                verify_runtime_output_scope=None,output_asset_id=self.output,
                storage_origin=None,approved_storage_origin=None,backend_secret=None)
        self.assertEqual(self.db.calls,[])
