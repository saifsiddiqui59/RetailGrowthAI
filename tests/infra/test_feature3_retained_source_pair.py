"""Offline Feature3 retained-pair orchestration tests. No hosted credentials."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"ai-agents"/"src"))
sys.path.insert(0,str(ROOT/"tests"/"e2e"))
import feature3_retained_source_pair as probe


class SourcePairTests(unittest.TestCase):
    def setUp(self):
        self.shops=[probe.fixtures.expected_shop(slot,name,str(uuid4()))
                    for slot,_,name in probe.fixtures.ACCOUNTS]
        self.subjects=[({"slot":i},shop,slot,None)
                       for i,(shop,(slot,_,_)) in enumerate(zip(self.shops,probe.fixtures.ACCOUNTS))]
        self.ids=[str(uuid4()),str(uuid4())]
        self.expected=[probe.media.expected_metadata(s) for s in self.shops]
        self.tokens=["a.payload.ZZ","b.payload.ZZ"]

    def run_probe(self, request, foreign_visible=False, storage_mode='valid'):
        def shops(bearer,sid):
            own=self.shops[bearer["slot"]]
            return [own] if sid==own["id"] else []
        def metadata(bearer,expected):
            i=self.expected.index(expected)
            return [{"id":self.ids[i],**expected}] if i==bearer["slot"] or foreign_visible else []
        def storage(bearer,path):
            own=bearer["slot"]
            if path==self.expected[own]["object_path"]:
                return (200,b"wrong") if storage_mode=="changed" else (200,probe.media.png(self.subjects[own][2]))
            if storage_mode=="leak":
                return 200,b"foreign"
            if storage_mode=="outage":
                return 503,b""
            return 404,b""
        with patch.object(probe.media,"storage",side_effect=storage), \
             patch.object(probe.parity,"bearer_token",side_effect=self.tokens), \
             patch.object(probe.fixtures,"validate_memberships",return_value=True), \
             patch.object(probe.fixtures,"read_shop",side_effect=shops), \
             patch.object(probe.media,"metadata",side_effect=metadata):
            return probe.verify_retained_feature3_sources(self.subjects,request)

    def reply(self,sid,aid,token):
        if token not in self.tokens:
            return probe.UNAUTHORIZED
        i=self.tokens.index(token)
        if sid!=self.shops[i]["id"] or aid!=self.ids[i]:
            return probe.NOT_FOUND
        return 200,{"shop_id":sid,"media_asset_id":aid,"mime_type":"image/png",
                    "license_name":"owned","registered":True,
                    "private_bytes_verified":False,"model_reviewed":False,"gpu_eligible":False}

    def test_positive_own_and_reciprocal_denials(self):
        request=Mock(side_effect=self.reply)
        self.assertEqual(self.run_probe(request),
                         {"owned_metadata":2,"foreign_denied":4,"invalid_denied":4,
                          "owned_private_bytes":2,"foreign_storage_denied":2})
        self.assertEqual(request.call_count,10)
        self.assertTrue(all(c.args[1] in self.ids for c in request.call_args_list))

    def test_disabled_route_all_404_is_not_positive(self):
        request=Mock(return_value=probe.NOT_FOUND)
        with self.assertRaisesRegex(RuntimeError,"POSITIVE_SOURCE"):
            self.run_probe(request)
        self.assertEqual(request.call_count,1)

    def test_foreign_media_leak_blocks_before_requests(self):
        request=Mock()
        with self.assertRaisesRegex(RuntimeError,"MEDIA_IDENTITY_OR_RLS"):
            self.run_probe(request,foreign_visible=True)
        request.assert_not_called()

    def test_missing_changed_or_foreign_private_bytes_cannot_count_as_pass(self):
        for mode,reason in (("changed","OWN_PRIVATE_BYTES"),("leak","FOREIGN_PRIVATE_BYTES"),
                            ("outage","FOREIGN_PRIVATE_BYTES")):
            with self.subTest(mode=mode):
                request=Mock(side_effect=self.reply)
                with self.assertRaisesRegex(RuntimeError,reason):
                    self.run_probe(request,storage_mode=mode)
                request.assert_not_called()

    def test_wrong_asset_or_forged_rights_not_accepted(self):
        for field,value in (("gpu_eligible",True),("private_bytes_verified",True),
                            ("media_asset_id",str(uuid4())),("signed_url","https://invalid.test")):
            def reply(sid,aid,token):
                code,data=self.reply(sid,aid,token)
                return code,{**data,field:value}
            request=Mock(side_effect=reply)
            with self.assertRaisesRegex(RuntimeError,"POSITIVE_SOURCE"):
                self.run_probe(request)
            self.assertEqual(request.call_count,1)

    def test_foreign_route_cannot_return_success(self):
        def reply(sid,aid,token):
            code,data=self.reply(sid,aid,token)
            return (200,{}) if code==404 else (code,data)
        request=Mock(side_effect=reply)
        with self.assertRaisesRegex(RuntimeError,"FOREIGN_SOURCE"):
            self.run_probe(request)
        self.assertEqual(request.call_count,2)
