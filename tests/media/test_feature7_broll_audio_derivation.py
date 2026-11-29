"""Real CPU derivation of a trimmed private source; no hosted approval."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from feature7_native_render_acceptance import ROOT,generate_source
from feature7_native_broll_acceptance import fixture,prepared

JS=r"""
import fs from 'node:fs';
import crypto from 'node:crypto';
import {derivePrivateBrollAudio} from './video-engine/feature7/broll_audio_derivation.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
let calls=0;
const read_current_source=scope=>{
  calls++;
  const a={...scope,...p.grant};
  if(p.attack==='foreign')a.shop_id='foreign-shop';
  if(p.attack==='viewer')a.role='VIEWER';
  if(p.attack==='bad-clock')a.start_ms+=100;
  if(p.attack==='revoked-after'&&calls>1)a.revoked_at='revoked';
  if(p.attack==='stale-review')a.proposed_draft_sha256='0'.repeat(64);
  return a;
};
const result=derivePrivateBrollAudio({...p,read_current_source});
const digest=crypto.createHash('sha256').update(result.bytes).digest('hex');
if(digest!==result.receipt.derived_audio_sha256)throw Error('Audio identity mismatch');
process.stdout.write(JSON.stringify({receipt:result.receipt,bytes:result.bytes.length,calls}));
"""


@unittest.skipUnless(all(shutil.which(x) for x in ("node","ffmpeg","ffprobe")),
                     "Actual CPU codecs and Node required")
class PrivateBrollAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix="f7-broll-private-")
        cls.root=Path(cls.tmp.name)
        cls.source=cls.root/"video.mp4"
        generate_source(cls.source)
        cls.sha=hashlib.sha256(cls.source.read_bytes()).hexdigest()
        d,s,p=fixture()
        _,cls.review,_=prepared(d,s,p)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def call(self,attack=None):
        grant={"private_root":str(self.root),"relative_path":"video.mp4",
            "sha256":self.sha,"rights_revision":"fixture-v1","active_membership":True,
            "role":"OWNER","job_lease_current":True,"revoked_at":None,
            "start_ms":5000,"duration_ms":15000,"issued_by":"trusted_server",
            "source":"retailer_upload","active":True,"rights_status":"APPROVED",
            "media_type":"video","mime_type":"video/mp4"}
        args={"root":str(self.root),"relative_path":"video.mp4",
              "source_sha256":self.sha,"job_id":"test-broll-job",
              "rights_revision":"fixture-v1","review":self.review,"grant":grant,
              "attack":attack}
        return subprocess.run(["node","--input-type=module","-e",JS],cwd=ROOT,
            input=json.dumps(args),capture_output=True,text=True,timeout=65)

    def test_actual_private_audio_derivation_binds_source_and_review(self):
        result=self.call()
        self.assertEqual(result.returncode,0,result.stderr)
        out=json.loads(result.stdout)
        receipt=out["receipt"]
        self.assertEqual(receipt["source_sha256"],self.sha)
        self.assertEqual(receipt["proposed_draft_sha256"],self.review["proposed_draft_sha256"])
        self.assertEqual(receipt["start_ms"],5000)
        self.assertEqual(receipt["duration_ms"],15000)
        self.assertGreater(out["bytes"],1440000)
        self.assertEqual(out["calls"],2)
        self.assertFalse(receipt["approved"])
        self.assertFalse(receipt["renderable"])
        self.assertTrue(receipt["requires_authoritative_registration"])
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),self.sha)

    def test_denied_roles_and_revoked_source_never_return_audio(self):
        for attack in ("foreign","viewer","bad-clock","revoked-after","stale-review"):
            with self.subTest(attack=attack):
                result=self.call(attack)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(result.stdout,"")
                self.assertIn("Source rights or review revision changed",result.stderr)

if __name__=="__main__":
    unittest.main()
