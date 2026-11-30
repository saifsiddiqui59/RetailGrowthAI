/** Reconstruct human trim requests against a CURRENT trusted server snapshot.
 * No JWT parsing, approval, persistence or dispatch here. The database adapter
 * must fetch this snapshot under current tenant/actor/rights and atomically
 * compare revision before recording an explicit human decision.
 */
import {createReviewSession,adjustTrimStart,proposeReviewDecision} from './review_actions.mjs';
import {sha256Hex} from './sha256_sync.mjs';

const need=(ok,msg)=>{if(!ok)throw Error(msg);};
const SHA=/^[a-f0-9]{64}$/;
function sorted(value){
  if(Array.isArray(value))return value.map(sorted);
  if(value!==null&&typeof value==='object')
    return Object.fromEntries(Object.keys(value).sort().map(k=>[k,sorted(value[k])]));
  return value;
}
const canonical=x=>JSON.stringify(sorted(x));
export function verifyTrimReviewRequest({request,current}={}){
  need(request&&typeof request==='object'&&!Array.isArray(request)&&
    request.version==='feature7_reviewer_request_v1'&&
    ['REQUEST_APPROVAL','REJECT_PROPOSAL'].includes(request.action)&&
    request.approved===false&&request.renderable===false&&
    current&&current.video_rights_current===true&&
    SHA.test(current.canonical_draft_sha256??'')&&
    SHA.test(current.media_snapshot_sha256??''),
    'Current trusted review and source rights required');
  const {draft,proposal,media_evidence,reviewer_view}=current;
  let session=createReviewSession({draft,proposal,media_evidence,reviewer_view});
  need(session.can_request_approval&&request.expected_revision===session.expected_revision&&
    request.shop_id===session.shop_id&&request.campaign_id===session.campaign_id&&
    Array.isArray(request.edited_proposal?.scenes)&&
    request.edited_proposal.scenes.length===session.scenes.length,
    'Stale or unauthorized review revision');
  let changed=false;
  for(let i=0;i<session.scenes.length;i++){
    const original=session.scenes[i],edit=request.edited_proposal.scenes[i];
    need(edit?.source_scene_index===original.source_scene_index&&
      typeof edit.trim_start==='number'&&Number.isFinite(edit.trim_start),
      'Scene identity or trim changed');
    if(edit.trim_start!==original.trim_start){
      session=adjustTrimStart(session,original.source_scene_index,edit.trim_start);
      changed=true;
    }
  }
  const rebuilt=proposeReviewDecision(session,{action:request.action,
    confirmed:request.reviewer_confirmation});
  // Compare the ENTIRE request, including advisory rows, not only fields that
  // are consumed by the renderer. Unknown fields and changed cues fail closed.
  need(canonical(rebuilt)===canonical(request),'Review request does not match current source');
  return Object.freeze({
    version:'feature7_verified_trim_request_v1',shop_id:session.shop_id,
    campaign_id:session.campaign_id,reviewer_id:session.reviewer_id,
    expected_revision:session.expected_revision,action:rebuilt.action,
    human_confirmation:rebuilt.reviewer_confirmation,
    canonical_draft_sha256:current.canonical_draft_sha256,
    media_snapshot_sha256:current.media_snapshot_sha256,
    candidate_sha256:sha256Hex(canonical(rebuilt.edited_proposal)),
    requires_advisory_reprojection:changed,
    requires_authoritative_server_transaction:true,
    approved:false,renderable:false
  });
}
