"""Actual CPU MP4 -> native worker recovery -> private byte settlement.

The FFmpeg/ffprobe/Pillow media job must execute this test (no skip).
DB, Comfy and Storage are in-process fixtures; never real provider, GPU,
signed tenant identity, private cloud bytes or genuine model inference.
"""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ai"))
import test_feature5_native_job_admission as fixture
from test_feature5_wan22_real_cpu_private_intake import private_root, encode_native_synthetic, CAN_RENDER
from test_feature5_wan22_comfy_execution import FakeLocalComfy, private_f3_proof
from feature5_motion import native_job_admission as a
from feature5_motion import native_worker_coordinator as w
from feature5_motion.native_worker_invocation import NativeWorkerInvocation
from feature5_motion.wan22_motion_adapter import WanCompatibilityError


class Response(BytesIO):
    def __init__(self,raw,url):
        super().__init__(raw)
        self.url=url
    def geturl(self):
        return self.url
    def getcode(self):
        return 200


class NativeWorkerFullCPUAcceptance(unittest.TestCase):
    def test_real_cpu_recovery_import_and_no_replay(self):
        self.assertTrue(CAN_RENDER,"Real native CPU acceptance requires FFmpeg and ffprobe")
        f=fixture.NativeJobAdmissionTests()
        f.setUp()
        output=str(uuid4())
        phase={"value":None,"digest":None}
        origin="https://fixture.supabase.co"
        key=f"{f.shop}/renders/{f.job}/{f.token}.mp4"
        def record_submit(args):
            if phase["value"] is not None:
                return (False,)
            phase["value"]="SUBMISSION_INTENT"
            return (True,)
        def record_import(args):
            if phase["value"]!="SUBMISSION_INTENT":
                return (False,)
            self.assertEqual(args[:4],(f.shop,f.job,f.token,f.binding))
            self.assertEqual(args[4],key)
            phase.update(value="IMPORT_INTENT",digest=args[5])
            return (True,)
        def settle(args):
            self.assertEqual(phase["value"],"IMPORT_INTENT")
            self.assertEqual(args[:6],(f.shop,f.job,f.token,f.binding,output,phase["digest"]))
            phase["value"]="SETTLED"
            return (True,)
        f.db.responses.update({
            w.SUBMIT:record_submit,
            w.SUBMISSION_EXISTS:lambda args:(phase["value"]=="SUBMISSION_INTENT" and args==(f.shop,f.job,f.token,f.binding),),
            w.IMPORT:record_import,
            w.IMPORT_DIGEST:lambda args:(phase["digest"] if phase["value"]=="IMPORT_INTENT" and args[-1]==key else None,),
            w.ACTOR:lambda args:(f.actor,),
            w.REGISTER:lambda args:(output,),
            w.SETTLE:settle,
        })
        comfy=FakeLocalComfy(f.package)
        inv=NativeWorkerInvocation(admission=f.admission,
            verify_protected_runtime=lambda mode,shop,job,attempt:
                shop==f.shop and job==f.job and attempt in (None,f.token),enabled=True)
        with self.assertRaises(WanCompatibilityError):
            NativeWorkerInvocation(admission=f.admission,verify_protected_runtime=lambda *x:True).submit_once(
                shop_id=f.shop,job_id=f.job,transport=comfy,verify_current_private_first_frame=private_f3_proof)
        self.assertEqual(f.db.calls,[])
        self.assertEqual(inv.submit_once(shop_id=f.shop,job_id=f.job,transport=comfy,
            verify_current_private_first_frame=private_f3_proof)["attempt_token"],f.token)
        f.row=(*f.row[:6],"RUNNING")
        with TemporaryDirectory(prefix="f5-native-worker-cpu-") as td:
            clip=encode_native_synthetic(private_root(td))
            raw=clip.read_bytes()
            stored={}
            calls=[]
            def storage(req,timeout):
                calls.append(req.method)
                self.assertTrue(req.full_url.endswith("/"+key))
                if req.method=="POST":
                    self.assertEqual(req.get_header("X-upsert"),"false")
                    self.assertNotIn(key,stored)
                    stored[key]=req.data
                    return Response(json.dumps({"Key":w.BUCKET+"/"+key}).encode(),req.full_url)
                return Response(stored[key],req.full_url)
            params=dict(shop_id=f.shop,job_id=f.job,attempt_token=f.token,transport=comfy,
                private_output_root=td,verify_runtime_output_scope=lambda shop,job,token,lineage,root:
                    (shop,job,token,lineage,root)==(f.shop,f.job,f.token,f.package.lineage_sha256,str(Path(td).resolve())),
                output_asset_id=output,storage_origin=origin,approved_storage_origin=origin,
                backend_secret="sb_secret_fixture_only_not_real",storage_transport=storage)
            result=inv.recover_once(**params)
            self.assertEqual(result["state"],"PRIVATE_IMPORTED_PENDING_HUMAN_REVIEW")
            self.assertFalse(result["private_import_approved"])
            self.assertEqual(result["storage_receipt"]["media_sha256"],sha256(raw).hexdigest())
            self.assertEqual(stored[key],raw)
            self.assertEqual(phase["value"],"SETTLED")
            f.row=(*f.row[:6],"SUCCEEDED")
            self.assertEqual(inv.recover_once(**params),{"state":"NOT_RESUMABLE"})
            self.assertEqual(calls,["POST","GET"])
        self.assertEqual(sum(method=="POST" for method,*_ in comfy.calls),1)
        self.assertEqual(sum(sql==a.CLAIM for sql,args in f.db.calls),1)
        self.assertEqual(sum(sql==w.SETTLE for sql,args in f.db.calls),1)
        self.assertEqual(f.db.rollbacks,0)
        print("PASS real CPU FFmpeg native worker recovery, exact fixture byte readback, single settlement; not Wan inference")
