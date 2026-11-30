"""Candidate service orchestration; real FFmpeg bytes, fixture-only RPC and rights."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
JS = r"""
import fs from 'node:fs';
import {registerVerifiedPrivateVideo} from './video-engine/feature7/verified_video_registration.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
let reads=0, rights=0, writes=0, downloads=0, args;
const scope={shop_id:'f7000000-0000-4000-8000-000000000001',
 actor_id:'f7010000-0000-4000-8000-000000000001'};
scope.object_path=scope.shop_id+'/uploads/f7200000-0000-4000-8000-000000000001.mp4';
const g={...scope,object_id:'f7300000-0000-4000-8000-000000000001',
 object_updated_at:'2026-11-30T00:00:00Z',source_bytes:p.size};
try{
 const result=await registerVerifiedPrivateVideo(scope,{
 readGeneration:async()=>{reads++;return {...g,...(p.mode==='generation'&&reads===2?{object_updated_at:'2026-11-30T00:00:01Z'}:{})};},
 readCurrentRights:async x=>{rights++;return {...x,active_membership:p.mode!=='foreign',
 role:'OWNER',rights_status:p.mode==='revoked'&&rights===2?'REVOKED':'APPROVED',
 source_sha256:p.sha,rights_evidence_sha256:'b'.repeat(64),rights_revision:1,
 attribution:'Synthetic rights fixture'};},
 downloadPrivateBytes:async x=>{downloads++;if(x.max_bytes!==p.size)throw Error('wrong cap');
 const b=fs.readFileSync(p.file);if(p.mode==='tamper')b[20]^=1;return b;},
 registerVideo:async x=>{writes++;args=x;if(p.mode==='uncertain')throw Error('timeout');
 return 'f7400000-0000-4000-8000-000000000001';}});
 console.log(JSON.stringify({result,reads,rights,writes,downloads,args}));
}catch(e){console.log(JSON.stringify({error:e.message,reads,rights,writes,downloads}));}
"""
@unittest.skipUnless(all(shutil.which(x) for x in ('node','ffmpeg','ffprobe')), 'Requires native media tools')
class Feature7VerifiedRegistrationTests(unittest.TestCase):
    def test_verified_bytes_and_denials(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'source.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',
                'color=c=green:s=160x288:r=10:d=1','-c:v','libx264','-pix_fmt','yuv420p',str(f)],
                check=True,capture_output=True,timeout=30)
            data=f.read_bytes()
            for mode,writes,error in [('ok',1,None),('foreign',0,'F7_RIGHTS_DENIED'),
                 ('tamper',0,'F7_DOWNLOAD_HASH_MISMATCH'),('generation',0,'F7_GENERATION_CHANGED'),
                 ('revoked',0,'F7_RIGHTS_DENIED'),('uncertain',1,'F7_REGISTRATION_UNCERTAIN_RECONCILE')]:
                with self.subTest(mode=mode):
                    p=subprocess.run(['node','--input-type=module','-e',JS],cwd=ROOT,
                      input=json.dumps({'file':str(f),'size':len(data),'sha':hashlib.sha256(data).hexdigest(),'mode':mode}),
                      text=True,capture_output=True,check=True,timeout=30)
                    row=json.loads(p.stdout)
                    self.assertEqual(row['writes'],writes)
                    self.assertEqual(row.get('error'),error)
                    if mode=='ok':
                        self.assertFalse(row['result']['approved'])
                        self.assertFalse(row['result']['renderable'])
                        self.assertEqual(row['args']['p_sha'],hashlib.sha256(data).hexdigest())
                        self.assertEqual(row['args']['p_expected_object_id'],'f7300000-0000-4000-8000-000000000001')
                        self.assertEqual(row['reads'],2)
                        self.assertEqual(row['rights'],2)
                    if mode=='foreign': self.assertEqual(row['downloads'],0)

if __name__=='__main__':
    unittest.main()
