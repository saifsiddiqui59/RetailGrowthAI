"""Actual private MP4/ffprobe with no speech model, mock rights registry only."""
import hashlib,json,shutil,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
JS=r"""
import fs from 'node:fs'
import {sealMediaRightsEvidence} from './video-engine/feature7/media_rights_evidence.mjs'
import {prepareAuthoritativeManualReview} from './video-engine/feature7/manual_private_review.mjs'
import {createReviewSession,proposeReviewDecision} from './video-engine/feature7/review_actions.mjs'
import {assemblePersistedReview} from './video-engine/feature7/persisted_review_producer.mjs'
const p=JSON.parse(fs.readFileSync(0,'utf8')), key=Buffer.alloc(32,17)
const [shop,campaign,actor,asset,job]=[1,2,3,4,5].map(n=>'f7000000-0000-4000-8000-'+String(n).padStart(12,'0'))
const now=1700000000000, draft={shop_id:shop,campaign_id:campaign,duration_seconds:15,
 scenes:[{asset_id:asset,asset_type:'video',source_feature:'retailer',start:0,duration:15}]}
const current={shop_id:shop,asset_id:asset,source:'retailer_upload',active:true,
 rights_status:'APPROVED',media_type:'video',mime_type:'video/mp4',has_audio:true,
 relative_path:'private.mp4',sha256:p.sha,rights_revision:'1'}
const evidence=sealMediaRightsEvidence({key,now_ms:now,data:{shop_id:shop,asset_id:asset,job_id:job,
 source_sha256:p.sha,rights_revision:'1',media_type:'video',mime_type:'video/mp4',
 relative_path:'private.mp4',issued_at_ms:now,expires_at_ms:now+60000}})
let reads=0
const proposal=prepareAuthoritativeManualReview({shop_id:shop,campaign_id:campaign,draft,root:p.root,
 job_id:job,now_ms:p.attack==='expired'?now+61000:now,rights_key:key,
 media:[{scene_index:0,asset_id:asset,relative_path:'private.mp4',
 expected_sha256:p.attack==='tamper'?'f'.repeat(64):p.sha,rights_evidence:evidence,
 trim_start:p.attack==='trim'?5:1, ...(p.attack==='fake_asr'?{whisperx_json:{segments:[]}}:{})}],
 getCurrentApprovedVideo:()=>{reads++;return {...current,
 active:p.attack!=='revoked'&&!(p.attack==='revoked_during'&&reads>1),
 shop_id:p.attack==='foreign'?campaign:shop}}})
const out=assemblePersistedReview({f4View:{draft,canonical_draft_sha256:'a'.repeat(64),
 approved:false,renderable:false,requires_authoritative_db_persistence:true},
 verifiedProposal:proposal,actor_id:actor,role:'OWNER'})
const packet=proposeReviewDecision(createReviewSession(out.review),{action:'REQUEST_APPROVAL',confirmed:true})
console.log(JSON.stringify({proposal,packet,reads}))
"""
@unittest.skipUnless(all(shutil.which(x) for x in ("node","ffmpeg","ffprobe")),"CPU codecs required")
class ManualPrivateReviewTests(unittest.TestCase):
    def test_real_bytes_no_asr_and_denials(self):
        with tempfile.TemporaryDirectory() as folder:
            clip=Path(folder)/"private.mp4"
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","color=s=160x288:r=10:d=16",
                "-f","lavfi","-i","sine=frequency=440:sample_rate=16000:duration=16",
                "-c:v","libx264","-preset","ultrafast","-threads","1","-c:a","aac","-t","16",str(clip)],
                check=True,capture_output=True,timeout=60)
            sha=hashlib.sha256(clip.read_bytes()).hexdigest()
            for attack in ("ok","foreign","revoked","revoked_during","expired","tamper","trim","fake_asr"):
                with self.subTest(attack=attack):
                    r=subprocess.run(["node","--input-type=module","-e",JS],cwd=ROOT,
                       input=json.dumps({"root":folder,"sha":sha,"attack":attack}),text=True,capture_output=True,timeout=45)
                    if attack!="ok":
                        self.assertNotEqual(r.returncode,0)
                        self.assertEqual(r.stdout,"")
                        continue
                    self.assertEqual(r.returncode,0,r.stderr)
                    data=json.loads(r.stdout);p=data["proposal"]
                    self.assertEqual(p["review_mode"],"MANUAL_NO_ASR")
                    self.assertEqual(p["model_calls"],0)
                    self.assertEqual(p["captions_advisory"],[])
                    self.assertFalse(p["transcript_evidence_verified"])
                    self.assertFalse(data["packet"]["approved"])
                    self.assertFalse(p["scenes"][0]["mute_source"])
                    self.assertEqual(data["reads"],2)
            self.assertEqual(hashlib.sha256(clip.read_bytes()).hexdigest(),sha)
