"""Trusted trim reconstruction and existing durable local journal integration."""
import copy
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
import unittest
from test_feature7_semantic import sample,ROOT
from review_journal import CurrentReviewContext,LocalReviewJournal,ReviewStateError

JS=r"""
import fs from 'node:fs';
import {proposeUploadedFootageEdits} from './video-engine/feature7/autobroll_semantics.mjs';
import {createReviewSession,adjustTrimStart,proposeReviewDecision} from './video-engine/feature7/review_actions.mjs';
import {verifyTrimReviewRequest} from './video-engine/feature7/trim_request_verifier.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8')),draft=p.input.draft;
const proposal=proposeUploadedFootageEdits(p.input);
const current={draft,proposal,media_evidence:[{asset_id:draft.scenes[0].asset_id,
  local_media_verified:'LOCAL_BYTES_VERIFIED',source_sha256:'a'.repeat(64),
  source_duration_seconds:20}],reviewer_view:{shop_id:draft.shop_id,campaign_id:draft.campaign_id,
  reviewer_id:'reviewer-1',role:'OWNER',active_membership:true,revision:0},
  video_rights_current:true,canonical_draft_sha256:'b'.repeat(64),media_snapshot_sha256:'c'.repeat(64)};
let session=createReviewSession(current);
if(p.changed)session=adjustTrimStart(session,0,1.5);
const request=JSON.parse(JSON.stringify(proposeReviewDecision(session,{action:'REQUEST_APPROVAL',confirmed:true})));
switch(p.attack){
  case 'foreign':request.shop_id='other';break;
  case 'revision':current.reviewer_view.revision=1;break;
  case 'viewer':current.reviewer_view.role='VIEWER';break;
  case 'rights':current.video_rights_current=false;break;
  case 'hidden':request.edited_proposal.scenes[0].hidden_command=true;break;
  case 'mute':request.edited_proposal.scenes[0].mute_source=true;break;
  case 'cutaway':request.edited_proposal.broll_advisory[0].asset_id='other';break;
  case 'clock':request.edited_proposal.scenes[0].trim_start=600;break;
  case 'confirm':request.reviewer_confirmation=false;break;
  case 'digest':current.canonical_draft_sha256='invalid';break;
}
process.stdout.write(JSON.stringify(verifyTrimReviewRequest({request,current})));
"""

@unittest.skipUnless(shutil.which("node"),"Node required")
class TrustedTrimRequestTests(unittest.TestCase):
    def call(self,**kwargs):
        return subprocess.run(["node","--input-type=module","-e",JS],
            input=json.dumps({"input":sample(),**kwargs}),text=True,
            capture_output=True,cwd=ROOT,timeout=15)

    def test_reconstruct_and_mark_changed_advisory_for_reprojection(self):
        for changed in (False,True):
            r=self.call(changed=changed)
            self.assertEqual(r.returncode,0,r.stderr)
            out=json.loads(r.stdout)
            self.assertEqual(out["requires_advisory_reprojection"],changed)
            self.assertFalse(out["approved"])
            self.assertFalse(out["renderable"])
            self.assertTrue(out["requires_authoritative_server_transaction"])

    def test_forged_stale_and_hidden_fields_denied(self):
        for attack in ("foreign","revision","viewer","rights","hidden","mute",
                       "cutaway","clock","confirm","digest"):
            with self.subTest(attack=attack):
                r=self.call(attack=attack)
                self.assertNotEqual(r.returncode,0,r.stdout)
                self.assertEqual(r.stdout,"")

    def test_verified_unchanged_candidate_persisted_once_in_existing_local_journal(self):
        result=self.call()
        self.assertEqual(result.returncode,0,result.stderr)
        out=json.loads(result.stdout)
        ctx=CurrentReviewContext(out["shop_id"],out["campaign_id"],out["reviewer_id"],
                                 "OWNER",True,True,out["media_snapshot_sha256"])
        with tempfile.TemporaryDirectory() as temp:
            journal=LocalReviewJournal(Path(temp)/"review.sqlite")
            try:
                staged=journal.stage(context=ctx,draft_sha256=out["canonical_draft_sha256"],
                    candidate_sha256=out["candidate_sha256"],now_ms=1000)
                approved=journal.approve(review_id=staged["review_id"],expected_revision=0,
                    context=ctx,candidate_sha256=out["candidate_sha256"],
                    confirmed_by_human=out["human_confirmation"],now_ms=1001)
                self.assertEqual(approved["status"],"APPROVED")
                with self.assertRaises(ReviewStateError):
                    journal.approve(review_id=staged["review_id"],expected_revision=0,
                        context=ctx,candidate_sha256=out["candidate_sha256"],
                        confirmed_by_human=True,now_ms=1002)
            finally:journal.close()

if __name__=="__main__":
    unittest.main()
