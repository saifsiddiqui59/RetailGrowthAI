"""Actual FFmpeg inset preview: source identity, decoded moving pixels and audio."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from feature7_native_render_acceptance import ROOT,generate_source
from feature7_native_broll_acceptance import fixture,frame,audio_at,digest
from feature4_review_bridge import build_feature7_review_view
from render_adapter import verify_mp4

JS=r"""
import fs from 'node:fs';
import crypto from 'node:crypto';
import {derivePrivateInsetPreview} from './video-engine/feature7/private_inset_preview.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
const expected=crypto.createHash('sha256').update(JSON.stringify({draft:p.draft,proposal:p.proposal})).digest('hex');
let calls=0;
const result=derivePrivateInsetPreview({...p,read_current_source:scope=>{
  calls++;
  if(scope.candidate_sha256!==expected)throw Error('Unregistered candidate');
  const item=p.media.find(x=>x.asset_id===scope.asset_id);
  const a={...scope,active_membership:true,role:'OWNER',job_lease_current:true,revoked_at:null,
    private_root:p.root,relative_path:item.relative_path,sha256:item.expected_sha256,
    rights_revision:item.rights_revision,source:'retailer_upload',issued_by:'trusted_server',
    active:true,rights_status:'APPROVED',media_type:'video',mime_type:'video/mp4'};
  if(p.attack==='foreign-cutaway'&&scope.asset_id==='photokurti')a.shop_id='other-shop';
  if(p.attack==='viewer')a.role='VIEWER';
  if(p.attack==='revoke-after'&&calls>2)a.revoked_at='revoked';
  if(p.attack==='wrong-digest')a.sha256='0'.repeat(64);
  return a;
}});
fs.writeFileSync(p.output,result.bytes,{flag:'wx',mode:0o600});
process.stdout.write(JSON.stringify({receipt:result.receipt,calls}));
"""

@unittest.skipUnless(all(shutil.which(x) for x in ("node","ffmpeg","ffprobe")),
                     "Actual CPU codecs and Node required")
class PrivateInsetPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix="f7-inset-tests-")
        cls.root=Path(cls.temp.name)
        cls.original=cls.root/"original.mp4"
        cls.broll=cls.root/"cutaway.mp4"
        generate_source(cls.original)
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
            "color=c=blue:s=160x288:r=24:d=2","-f","lavfi","-i",
            "color=c=cyan:s=160x288:r=24:d=2","-f","lavfi","-i",
            "sine=frequency=220:sample_rate=48000:duration=4",
            "-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map","[v]","-map","2:a:0","-c:v","libx264","-threads","2",
            "-preset","ultrafast","-pix_fmt","yuv420p","-c:a","aac",
            "-t","4",str(cls.broll)],check=True,capture_output=True,timeout=30)
        d,s,p=fixture(video_cutaway=True,cutaway_mode="inset")
        cls.draft=build_feature7_review_view(d,s)["draft"]
        cls.proposal=p
        cls.items=[{"asset_id":asset,"relative_path":file.name,
             "expected_sha256":digest(file),"rights_revision":"fixture-v1"}
             for asset,file in (("motionwalk",cls.original),("photokurti",cls.broll))]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def call(self,attack=None,mutate=None):
        import copy
        output=self.root/("preview-"+str(attack or "good")+".mp4")
        args={"draft":copy.deepcopy(self.draft),"proposal":copy.deepcopy(self.proposal),
            "root":str(self.root),"media":copy.deepcopy(self.items),
            "job_id":"fixture-inset-job","output":str(output),"attack":attack}
        if mutate: mutate(args)
        result=subprocess.run(["node","--input-type=module","-e",JS],
            cwd=ROOT,input=json.dumps(args),capture_output=True,text=True,timeout=270)
        return result,output

    def test_actual_moving_inset_preserves_main_picture_and_audio(self):
        result,output=self.call()
        self.assertEqual(result.returncode,0,result.stderr)
        receipt=json.loads(result.stdout)
        self.assertEqual(receipt["calls"],4)
        proof=verify_mp4(output,duration=15,width=1080,height=1920,fps=24)
        self.assertEqual(proof["audio_codec"],"aac")
        r=receipt["receipt"]
        self.assertEqual(r["output_sha256"],digest(output))
        self.assertEqual(r["source_sha256"],digest(self.original))
        self.assertEqual(r["cutaway_sha256"],digest(self.broll))
        self.assertEqual(r["start_ms"],5000)
        self.assertEqual(r["duration_ms"],3000)
        self.assertFalse(r["approved"])
        self.assertFalse(r["renderable"])
        self.assertTrue(r["requires_authoritative_registration"])
        def rgb(t,x,y):
            return list(frame(output,t,f"crop=32:32:{x}:{y},scale=1:1"))
        def green(v):return v[1]>max(v[0],v[2])+30
        for t in (2,6,7.5,10):
            self.assertTrue(green(rgb(t,100,300)))
        self.assertTrue(green(rgb(2,800,300)))
        b=rgb(6,800,300);self.assertGreater(b[2],max(b[:2])+30)
        c=rgb(7.5,800,300)
        self.assertGreater(c[1],c[0]+30);self.assertGreater(c[2],c[0]+30)
        self.assertTrue(green(rgb(10,800,300)))
        for t in (2,6,10):self.assertGreater(audio_at(output,t),50)
        for item in self.items:
            self.assertEqual(digest(self.root/item["relative_path"]),item["expected_sha256"])

    def test_foreign_revoked_stale_and_clock_denials(self):
        for attack,mutate in [
            ("foreign-cutaway",None),("viewer",None),("revoke-after",None),
            ("wrong-digest",None),
            ("stale",lambda a:a["proposal"].update(draft_sha256_hint="0"*64)),
            ("clock",lambda a:a["proposal"]["broll_advisory"][0].update(timeline_start_ms=100)),
            ("mode",lambda a:a["proposal"]["broll_advisory"][0].update(mode="fullscreen")),
            ("alias",lambda a:a["media"][1].update(relative_path="original.mp4")),
        ]:
            with self.subTest(attack=attack):
                result,output=self.call(attack,mutate)
                self.assertNotEqual(result.returncode,0)
                self.assertFalse(output.exists())
                self.assertEqual(result.stdout,"")

if __name__=="__main__":
    unittest.main()
