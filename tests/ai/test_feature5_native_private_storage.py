"""No network or real credentials: exercise exact private Storage callbacks."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from feature5_motion.native_private_storage import NativePrivateStorage
from feature5_motion.part3_private_import_bridge import BUCKET, UnknownPart3PrivateImport
from feature5_motion.wan22_motion_adapter import WanCompatibilityError


class Response(BytesIO):
    def __init__(self, raw, url):
        super().__init__(raw)
        self.url=url
    def geturl(self):
        return self.url
    def getcode(self):
        return 200


class PrivateStorageTests(TestCase):
    def setUp(self):
        self.shop,self.job,self.attempt=[str(uuid4()) for _ in range(3)]
        self.key=f"{self.shop}/renders/{self.job}/{self.attempt}.mp4"
        self.raw=b"fixture-only"*200
        self.digest=sha256(self.raw).hexdigest()
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"clip.mp4"
        self.path.write_bytes(self.raw)
        self.path.chmod(0o600)
        self.calls=[]
        self.allowed=True
        self.fail=False
        self.bad_origin=False
        self.origin="https://fixture.supabase.co"
        self.params=dict(origin=self.origin,approved_origin=self.origin,
            backend_secret="sb_secret_test_only_not_real",verify_current_import=self.guard,
            transport=self.transport,enabled=True)
        self.store=NativePrivateStorage(**self.params)

    def guard(self,*args):
        return self.allowed and args==(self.shop,self.job,self.attempt,BUCKET,self.key)

    def transport(self,req,timeout):
        self.calls.append(req)
        if self.fail:
            raise TimeoutError("fixture")
        raw=json.dumps({"Key":BUCKET+"/"+self.key}).encode() if req.method=="POST" else self.raw
        return Response(raw,"https://foreign.invalid" if self.bad_origin else req.full_url)

    def upload(self,store=None):
        return (store or self.store).upload_private_once(self.shop,self.job,self.attempt,self.path,self.key,self.digest)

    def read(self):
        return b"".join(self.store.read_back_private_chunks(self.shop,self.job,self.attempt,BUCKET,self.key))

    def test_nonoverwriting_upload_and_separate_actual_byte_stream(self):
        self.assertEqual(self.upload()["sha256"],self.digest)
        self.assertEqual(self.read(),self.raw)
        self.assertEqual([r.method for r in self.calls],["POST","GET"])
        self.assertEqual(self.calls[0].get_header("X-upsert"),"false")
        self.assertEqual(self.calls[0].get_header("Content-type"),"video/mp4")
        with self.assertRaises(UnknownPart3PrivateImport):
            self.upload()
        self.assertEqual(len(self.calls),2)

    def test_disabled_and_revoked_guard_deny_before_network(self):
        with self.assertRaises(WanCompatibilityError):
            self.upload(NativePrivateStorage(**{**self.params,"enabled":False}))
        self.allowed=False
        with self.assertRaises(WanCompatibilityError):
            self.upload()
        self.assertEqual(self.calls,[])

    def test_wrong_key_and_changed_bytes_never_upload(self):
        with self.assertRaises(WanCompatibilityError):
            self.store.upload_private_once(self.shop,self.job,self.attempt,self.path,"foreign/clip.mp4",self.digest)
        self.path.write_bytes(b"x"*len(self.raw))
        with self.assertRaises(WanCompatibilityError):
            self.upload()
        self.assertEqual(self.calls,[])

    def test_uncertain_ack_cannot_retry(self):
        self.fail=True
        with self.assertRaises(UnknownPart3PrivateImport):
            self.upload()
        self.fail=False
        with self.assertRaises(UnknownPart3PrivateImport):
            self.upload()
        self.assertEqual(len(self.calls),1)

    def test_redirected_response_is_never_accepted(self):
        self.bad_origin=True
        with self.assertRaises(UnknownPart3PrivateImport):
            self.upload()
        with self.assertRaises(UnknownPart3PrivateImport):
            self.read()

    def test_origin_must_match_reviewed_project(self):
        for origin in ("http://fixture.supabase.co","https://evil.supabase.co",
                       "https://fixture.supabase.co.evil.invalid"):
            with self.subTest(origin=origin),self.assertRaises(WanCompatibilityError):
                NativePrivateStorage(**{**self.params,"origin":origin})

    def test_revocation_after_stream_denies_complete_readback(self):
        self.upload()
        stream=self.store.read_back_private_chunks(self.shop,self.job,self.attempt,BUCKET,self.key)
        self.assertEqual(next(stream),self.raw)
        self.allowed=False
        with self.assertRaises(UnknownPart3PrivateImport):
            next(stream)
