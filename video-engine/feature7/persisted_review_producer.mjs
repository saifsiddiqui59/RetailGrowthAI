/** Actual source-worker to durable F7 review producer.
 * Backend-only. The F4 canonical bridge and media worker must produce the
 * current inputs, never pass browser draft/hash/rights directly.
 */
import {prepareAuthoritativePrivateReview} from './authoritative_private_review.mjs'
import {createReviewSession} from './review_actions.mjs'
import {draftHashHint} from './autobroll_semantics.mjs'
import {createHash} from 'node:crypto'
const ID=/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const SHA=/^[a-f0-9]{64}$/
const need=ok=>{if(!ok)throw Error('F7_STAGE_CURRENT_REVIEW_DENIED')}
const hash=x=>createHash('sha256').update(JSON.stringify(x)).digest('hex')
export function assemblePersistedReview({f4View,verifiedProposal,actor_id,role}={}){
 const draft=f4View?.draft
 need(draft&&[draft.shop_id,draft.campaign_id,actor_id].every(x=>typeof x==='string'&&ID.test(x))&&
  ['OWNER','EDITOR'].includes(role)&&SHA.test(f4View.canonical_draft_sha256??'')&&
  f4View.approved===false&&f4View.renderable===false&&f4View.requires_authoritative_db_persistence===true&&
  verifiedProposal?.media_rights_evidence_verified===true&&
  verifiedProposal.rights_rechecked_against_authoritative_registry===true&&
  verifiedProposal.frozen_media_snapshot_verified===true&&verifiedProposal.transcript_evidence_verified===true&&
  verifiedProposal.approved===false&&verifiedProposal.renderable===false&&
  verifiedProposal.draft_sha256_hint===draftHashHint(draft))
 const proposal=JSON.parse(JSON.stringify({...verifiedProposal,review_draft:draft}))
 const view={shop_id:draft.shop_id,campaign_id:draft.campaign_id,reviewer_id:actor_id,
  role,active_membership:true,revision:0}
 const review={draft:proposal.review_draft,proposal,media_evidence:proposal.media_evidence,reviewer_view:view}
 createReviewSession(review)
 const ids=[...new Set(draft.scenes.map(s=>s.asset_id))]
 need(ids.length>=1&&ids.length<=12&&ids.every(x=>ID.test(x))&&Buffer.byteLength(JSON.stringify(proposal))<=96000)
 return {review,request:{shop_id:draft.shop_id,campaign_id:draft.campaign_id,actor_id,
  canonical_draft_sha256:f4View.canonical_draft_sha256,candidate_sha256:hash(proposal),
  proposal,source_ids:ids}}
}
export async function stageAuthoritativeF4Review({f4View,actor_id,role,workerInput,transport}={}){
 need(typeof transport?.stageVerifiedReview==='function'&&f4View?.draft&&workerInput)
 // Override identity and draft with server-derived F4 values. The existing
 // private worker verifies actual bytes, signed ASR and current rights.
 const verifiedProposal=prepareAuthoritativePrivateReview({...workerInput,
  shop_id:f4View.draft.shop_id,campaign_id:f4View.draft.campaign_id,draft:f4View.draft})
 const {review,request}=assemblePersistedReview({f4View,verifiedProposal,actor_id,role})
 const row=await transport.stageVerifiedReview(request)
 need(row?.shop_id===request.shop_id&&row.campaign_id===request.campaign_id&&
  row.candidate_sha256===request.candidate_sha256&&ID.test(row.review_id??'')&&
  SHA.test(row.proposal_sha256??'')&&row.revision===0&&row.state==='PENDING'&&
  row.approved===false&&row.renderable===false)
 return {review,binding:{review_id:row.review_id,canonical_draft_sha256:request.canonical_draft_sha256,
  candidate_sha256:request.candidate_sha256,proposal_sha256:row.proposal_sha256},approved:false,renderable:false}
}
