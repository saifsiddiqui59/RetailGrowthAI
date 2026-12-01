/**
 * Actual DEV signed reviewer transport for an already staged F7 record.
 * No service credentials, no public/signed source URL, no auto-stage, no
 * approval of a browser-edited proposal. The F4 caller must supply the exact
 * trusted draft and durable binding from its server-side review producer.
 */
import {sha256Hex} from '../../../../video-engine/feature7/sha256_sync.mjs'
const DEV='https://jeearzffnjbvghwjjjrf.supabase.co'
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const SHA=/^[a-f0-9]{64}$/
const validId=x=>typeof x==='string'&&UUID.test(x)
const validHash=x=>typeof x==='string'&&SHA.test(x)
const need=(ok,msg)=>{if(!ok)throw Error(msg)}
const same=(a,b)=>stable(a)===stable(b)
function stable(x){
  if(Array.isArray(x))return '['+x.map(stable).join(',')+']'
  if(x!==null&&typeof x==='object')return '{'+Object.keys(x).sort().map(k=>JSON.stringify(k)+':'+stable(x[k])).join(',')+'}'
  return JSON.stringify(x)
}
function claims(token){
  try {
    const parts=token.split('.')
    if(parts.length!==3||token.length>8192)return null
    const payload=parts[1].replace(/-/g,'+').replace(/_/g,'/')
    return JSON.parse(atob(payload.padEnd(Math.ceil(payload.length/4)*4,'=')))
  }catch{return null}
}
async function readBounded(response,max,exact=false){
  const declared=response.headers.get('content-length')
  if(declared!==null&&(!/^\d+$/.test(declared)||Number(declared)>max||
     (exact&&Number(declared)!==max))){await response.body?.cancel();throw Error('F7 response length')}
  need(response.body,'F7 empty response')
  const reader=response.body.getReader(),chunks=[]
  let size=0
  try{
    for(;;){
      const {done,value}=await reader.read()
      if(done)break
      size+=value.byteLength
      need(size<=max,'F7 response too large')
      chunks.push(value)
    }
    need(!exact||size===max,'F7 byte size changed')
    return new Blob(chunks)
  }finally{await reader.cancel().catch(()=>{});reader.releaseLock()}
}
export function createFeature7ReviewAdapter({enabled=false,supabaseUrl,publishableKey,tokenProvider,
  review,binding,fetchImpl=fetch}={}){
  if(enabled!==true)return null
  const publicClaims=typeof publishableKey==='string'?claims(publishableKey):null
  need(supabaseUrl===DEV&&typeof publishableKey==='string'&&publishableKey.length<=8192&&
    (/^sb_publishable_[A-Za-z0-9_-]{12,}$/.test(publishableKey)||publicClaims?.role==='anon')&&
    typeof tokenProvider==='function','F7 DEV public transport configuration denied')
  const snap=JSON.parse(JSON.stringify(review))
  const b=Object.freeze({...binding})
  const v=snap.reviewer_view, draft=snap.draft
  need(v&&draft&&[draft.shop_id,draft.campaign_id,v.reviewer_id,b.review_id].every(validId)&&
    ['OWNER','EDITOR'].includes(v.role)&&v.active_membership===true&&v.revision===0&&
    v.shop_id===draft.shop_id&&v.campaign_id===draft.campaign_id&&
    [b.canonical_draft_sha256,b.candidate_sha256,b.proposal_sha256].every(validHash)&&
    snap.caption_correction_input==null&&snap.proposal?.approved===false&&snap.proposal?.renderable===false&&
    Array.isArray(snap.media_evidence)&&snap.media_evidence.length>=1&&snap.media_evidence.length<=12,
    'F7 exact staged review required')
  const assets=new Map()
  for(const item of snap.media_evidence){
    need(validId(item.asset_id)&&validHash(item.source_sha256)&&
      (!assets.has(item.asset_id)||assets.get(item.asset_id)===item.source_sha256),'F7 media identity mismatch')
    assets.set(item.asset_id,item.source_sha256)
  }
  const scope=Object.freeze({shop_id:draft.shop_id,campaign_id:draft.campaign_id,
    reviewer_id:v.reviewer_id,role:v.role,revision:0,review_sha256_hint:sha256Hex(JSON.stringify(snap))})
  const checkScope=s=>need(s&&Object.keys(scope).every(k=>s[k]===scope[k]),'F7 stale review scope')
  let attempted=false
  async function request(path,{body,signal,max=128*1024,exact=false}={}){
    const token=await tokenProvider(),jwt=typeof token==='string'?claims(token):null
    need(jwt?.role==='authenticated'&&jwt.sub===scope.reviewer_id&&jwt.is_anonymous!==true,
      'F7 current signed actor required')
    const timeout=AbortSignal.timeout(20000)
    const combined=signal?AbortSignal.any([signal,timeout]):timeout
    const response=await fetchImpl(DEV+path,{method:body===undefined?'GET':'POST',
      cache:'no-store',credentials:'omit',redirect:'error',signal:combined,headers:{apikey:publishableKey,
      authorization:'Bearer '+token,accept:exact?'video/mp4':'application/json',
      ...(body===undefined?{}:{'content-type':'application/json'})},
      ...(body===undefined?{}:{body:JSON.stringify(body)})})
    if(response.redirected||!response.ok){await response.body?.cancel();throw Error('F7 signed request denied or uncertain')}
    const blob=await readBounded(response,max,exact)
    return exact?new Blob([blob],{type:'video/mp4'}):JSON.parse(await blob.text())
  }
  const rpc=(name,body,signal)=>request('/rest/v1/rpc/'+name,{body,signal})
  async function row(signal){
    const q=new URLSearchParams({select:'id,shop_id,campaign_id,reviewer_id,canonical_draft_sha256,candidate_sha256,proposal_sha256,proposal,source_ids,revision,state',
      id:'eq.'+b.review_id,shop_id:'eq.'+scope.shop_id,campaign_id:'eq.'+scope.campaign_id,
      reviewer_id:'eq.'+scope.reviewer_id,limit:'2'})
    const rows=await request('/rest/v1/feature7_private_reviews?'+q,{signal})
    const r=Array.isArray(rows)&&rows.length===1?rows[0]:null
    need(r&&r.id===b.review_id&&r.shop_id===scope.shop_id&&r.campaign_id===scope.campaign_id&&
      r.reviewer_id===scope.reviewer_id&&r.canonical_draft_sha256===b.canonical_draft_sha256&&
      r.candidate_sha256===b.candidate_sha256&&r.proposal_sha256===b.proposal_sha256&&
      r.state==='PENDING'&&r.revision===0&&same(r.proposal,snap.proposal)&&
      Array.isArray(r.source_ids)&&r.source_ids.length===assets.size&&
      new Set(r.source_ids).size===assets.size&&r.source_ids.every(id=>assets.has(id)),
      'F7 durable review no longer current')
    const membershipQuery=new URLSearchParams({select:'role,active',shop_id:'eq.'+scope.shop_id,
      user_id:'eq.'+scope.reviewer_id,limit:'2'})
    const memberships=await request('/rest/v1/shop_memberships?'+membershipQuery,{signal})
    need(Array.isArray(memberships)&&memberships.length===1&&memberships[0].active===true&&
      memberships[0].role===scope.role,'F7 membership changed')
    return r
  }
  async function source(asset_id,signal){
    const a=await rpc('feature7_review_source',{p_id:b.review_id,p_asset:asset_id,p_revision:0,
      p_draft:b.canonical_draft_sha256,p_candidate:b.candidate_sha256},signal)
    const path=a?.object_path
    need(a&&a.review_id===b.review_id&&a.shop_id===scope.shop_id&&a.campaign_id===scope.campaign_id&&
      a.actor_id===scope.reviewer_id&&a.asset_id===asset_id&&a.revision===0&&
      a.canonical_draft_sha256===b.canonical_draft_sha256&&a.candidate_sha256===b.candidate_sha256&&
      a.source_sha256===assets.get(asset_id)&&typeof path==='string'&&
      path.startsWith(scope.shop_id+'/uploads/')&&path.endsWith('.mp4')&&validId(path.slice(scope.shop_id.length+9,-4))&&
      Number.isSafeInteger(a.source_bytes)&&a.source_bytes>=100&&a.source_bytes<=25*1024*1024&&
      Number.isSafeInteger(a.rights_revision)&&a.rights_revision>=1&&validId(a.object_id)&&
      typeof a.object_updated_at==='string'&&Number.isFinite(Date.parse(a.object_updated_at)),
      'F7 private source authorization changed')
    return a
  }
  async function current(s,signal){
    checkScope(s)
    await row(signal)
    for(const id of assets.keys())await source(id,signal)
    return {...scope,active_membership:true,rights_current:true,
      assets:[...assets].map(([asset_id,source_sha256])=>({asset_id,source_sha256,rights_current:true}))}
  }
  async function load(s,signal){
    checkScope(s)
    need(assets.has(s.asset_id)&&assets.get(s.asset_id)===s.source_sha256,'F7 foreign asset')
    await row(signal)
    const a=await source(s.asset_id,signal)
    // Private-media gateway: live session + ACTIVE membership on every read, no CDN cache.
    const blob=await request('/functions/v1/private-media?'+new URLSearchParams({shop_id:scope.shop_id,
      asset_id:s.asset_id}),{signal,max:a.source_bytes,exact:true})
    const bytes=await blob.arrayBuffer()
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),x=>x.toString(16).padStart(2,'0')).join('')
    need(hash===a.source_sha256,'F7 private bytes changed')
    await row(signal)
    need(same(await source(s.asset_id,signal),a),'F7 source changed while reading')
    return blob
  }
  async function submit(packet,s){
    checkScope(s)
    need(!attempted&&packet?.shop_id===scope.shop_id&&packet.campaign_id===scope.campaign_id&&
      packet.expected_revision===0&&packet.approved===false&&packet.renderable===false&&
      packet.requires_authoritative_server_transaction===true&&same(packet.edited_proposal,snap.proposal),
      'F7 edited proposal must be re-staged by trusted worker; no approval recorded')
    const action=packet.action==='REQUEST_APPROVAL'&&packet.reviewer_confirmation===true?'APPROVE':
      packet.action==='REJECT_PROPOSAL'?'REJECT':null
    need(action,'F7 explicit decision required')
    await current(s)
    need(!attempted,'F7 decision already attempted')
    attempted=true
    const r=await rpc('feature7_decide_private_review',{p_id:b.review_id,p_revision:0,
      p_candidate:b.candidate_sha256,p_proposal:b.proposal_sha256,p_action:action,p_confirmed:true})
    need(r&&r.review_id===b.review_id&&r.shop_id===scope.shop_id&&r.campaign_id===scope.campaign_id&&
      r.revision===1&&r.state===(action==='APPROVE'?'APPROVED':'REJECTED')&&
      r.candidate_sha256===b.candidate_sha256&&r.proposal_sha256===b.proposal_sha256&&
      r.renderable===false,'F7 decision uncertain; reload authoritative revision')
    return {accepted:true,shop_id:scope.shop_id,campaign_id:scope.campaign_id,
      review_revision:0,requires_server_reload:true}
  }
  return Object.freeze({read_current_review:current,load_private_video:load,submit_review_request:submit})
}
