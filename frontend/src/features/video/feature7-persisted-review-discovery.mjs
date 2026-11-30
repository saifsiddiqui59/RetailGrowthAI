/** Signed, bounded discovery of the selected tenant's persisted F7 drafts.
 * Only actual database rows with the trusted worker's complete review_draft
 * envelope may mount. Legacy rows without the envelope remain unavailable.
 * No service key, mutations, untrusted external links, or local auto-approval.
 */
import {createReviewSession} from '../../../../video-engine/feature7/review_actions.mjs'
import {draftHashHint} from '../../../../video-engine/feature7/autobroll_semantics.mjs'
const DEV='https://jeearzffnjbvghwjjjrf.supabase.co'
const ID=/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const SHA=/^[a-f0-9]{64}$/
const id=x=>typeof x==='string'&&ID.test(x)
const hash=x=>typeof x==='string'&&SHA.test(x)
const need=ok=>{if(!ok)throw Error('F7_PERSISTED_REVIEW_DENIED')}
export function reconstructPersistedReview(row,{shopId,actorId,role,nowMs=Date.now()}={}){
  need(id(shopId)&&id(actorId)&&['OWNER','EDITOR'].includes(role)&&row&&
    row.shop_id===shopId&&row.reviewer_id===actorId&&id(row.id)&&id(row.campaign_id)&&
    row.state==='PENDING'&&row.revision===0&&Number.isFinite(Date.parse(row.expires_at))&&
    Date.parse(row.expires_at)>nowMs&&[row.canonical_draft_sha256,row.candidate_sha256,row.proposal_sha256].every(hash))
  const p=row.proposal,draft=p?.review_draft
  need(draft&&draft.shop_id===shopId&&draft.campaign_id===row.campaign_id&&
    p.draft_sha256_hint===draftHashHint(draft)&&Array.isArray(row.source_ids)&&
    row.source_ids.length>=1&&row.source_ids.length<=12&&new Set(row.source_ids).size===row.source_ids.length&&
    row.source_ids.every(id)&&Array.isArray(draft.scenes)&&draft.scenes.every(s=>row.source_ids.includes(s.asset_id))&&
    row.source_ids.every(x=>draft.scenes.some(s=>s.asset_id===x))&&
    Array.isArray(p.media_evidence)&&p.media_evidence.every(e=>hash(e.source_sha256)))
  const reviewer_view={shop_id:shopId,campaign_id:row.campaign_id,reviewer_id:actorId,
    role,active_membership:true,revision:0}
  const review={draft,proposal:p,media_evidence:p.media_evidence,reviewer_view}
  createReviewSession(review)
  return {id:row.id,campaignId:row.campaign_id,review,
    binding:{review_id:row.id,canonical_draft_sha256:row.canonical_draft_sha256,
      candidate_sha256:row.candidate_sha256,proposal_sha256:row.proposal_sha256}}
}
function claims(token){
  try{const p=token.split('.');if(p.length!==3||token.length>8192)return null
    const data=p[1].replace(/-/g,'+').replace(/_/g,'/')
    return JSON.parse(atob(data.padEnd(Math.ceil(data.length/4)*4,'=')))
  }catch{return null}
}
export async function discoverPersistedReviews({shopId,actorId,role,supabaseUrl,publishableKey,
  tokenProvider,signal,fetchImpl=fetch}={}){
  need(supabaseUrl===DEV&&id(shopId)&&id(actorId)&&['OWNER','EDITOR'].includes(role)&&
    typeof publishableKey==='string'&&publishableKey.length<=8192&&
    (/^sb_publishable_[A-Za-z0-9_-]{12,}$/.test(publishableKey)||claims(publishableKey)?.role==='anon')&&typeof tokenProvider==='function')
  const jwt=await tokenProvider(),c=typeof jwt==='string'?claims(jwt):null
  need(c?.sub===actorId&&c.role==='authenticated'&&c.is_anonymous!==true)
  const q=new URLSearchParams({select:'id,shop_id,campaign_id,reviewer_id,canonical_draft_sha256,candidate_sha256,proposal_sha256,proposal,source_ids,revision,state,expires_at',
    shop_id:'eq.'+shopId,reviewer_id:'eq.'+actorId,state:'eq.PENDING',revision:'eq.0',
    expires_at:'gt.'+new Date().toISOString(),order:'created_at.desc',limit:'8'})
  const timeout=AbortSignal.timeout(15000)
  const r=await fetchImpl(DEV+'/rest/v1/feature7_private_reviews?'+q,{method:'GET',credentials:'omit',
    cache:'no-store',redirect:'error',signal:signal?AbortSignal.any([signal,timeout]):timeout,
    headers:{apikey:publishableKey,authorization:'Bearer '+jwt,accept:'application/json'}})
  need(r.ok&&!r.redirected&&r.body)
  const reader=r.body.getReader(),parts=[];let n=0
  try{
    for(;;){const {done,value}=await reader.read();if(done)break
      n+=value.byteLength;need(n<=1024*1024);parts.push(value)}
  }finally{await reader.cancel().catch(()=>{});reader.releaseLock()}
  const rows=JSON.parse(await new Blob(parts).text())
  need(Array.isArray(rows)&&rows.length<=8)
  // Existing rows from before the producer upgrade cannot be reconstructed.
  // A malformed upgraded row is a hard denial, not an invented review.
  return rows.filter(x=>x?.proposal?.review_draft!=null).map(x=>reconstructPersistedReview(x,{shopId,actorId,role}))
}
