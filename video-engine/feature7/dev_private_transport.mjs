/** DEV-only, server-side transport. No public URL, service credential or
 * response body is returned to the browser. No retries on write uncertainty.
 * All inputs must be produced by the authenticated backend, not browser claims.
 */
import crypto from 'node:crypto';
import {registerVerifiedPrivateVideo} from './verified_video_registration.mjs';
const DEV='https://jeearzffnjbvghwjjjrf.supabase.co';
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const SHA=/^[0-9a-f]{64}$/;
const check=(ok,code)=>{if(!ok)throw new Error(code);};
const id=x=>typeof x==='string'&&UUID.test(x);
const hash=x=>typeof x==='string'&&SHA.test(x);
const token=x=>typeof x==='string'&&x.length>=20&&x.length<=8192&&/^[A-Za-z0-9_.-]+$/.test(x);
const mediaPath=(shop,p)=>id(shop)&&typeof p==='string'&&p.startsWith(shop+'/uploads/')&&
 p.endsWith('.mp4')&&id(p.slice(shop.length+9,-4));

async function bounded(response,limit,exact=false){
 const len=response.headers.get('content-length');
 if(len!==null&&(!/^\d+$/.test(len)||Number(len)>limit||(exact&&Number(len)!==limit))){
  await response.body?.cancel();throw new Error('F7_RESPONSE_LENGTH');
 }
 check(response.body,'F7_EMPTY_RESPONSE');
 const reader=response.body.getReader();const chunks=[];let n=0;
 try{
  for(;;){const {done,value}=await reader.read();if(done)break;
   n+=value.byteLength;check(n<=limit,'F7_RESPONSE_LIMIT');chunks.push(Buffer.from(value));
  }
  check(!exact||n===limit,'F7_RESPONSE_LENGTH');return Buffer.concat(chunks,n);
 }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
}
export function createFeature7DevTransport({supabase_url,service_role_key,publishable_key,fetchImpl=fetch}){
 check(supabase_url===DEV&&token(service_role_key)&&token(publishable_key)&&
 service_role_key!==publishable_key,'F7_DEV_CONFIG_DENIED');
 async function request(route,{method='POST',payload,limit=128*1024,exact=false,userJwt}={}){
  const key=userJwt===undefined?service_role_key:publishable_key;
  const bearer=userJwt===undefined?service_role_key:userJwt;
  check(token(bearer),'F7_TOKEN_DENIED');
  let response;
  try{
   response=await fetchImpl(DEV+route,{method,redirect:'error',cache:'no-store',
    signal:AbortSignal.timeout(20000),headers:{apikey:key,authorization:'Bearer '+bearer,
      accept:exact?'video/mp4':'application/json',...(payload===undefined?{}:{'content-type':'application/json'})},
    ...(payload===undefined?{}:{body:JSON.stringify(payload)})});
   if(response.redirected||!response.ok){await response.body?.cancel();throw Error('denied');}
   const bytes=await bounded(response,limit,exact);
   if(exact)return bytes;
   return JSON.parse(bytes.toString('utf8'));
  }catch{throw new Error('F7_PRIVATE_TRANSPORT_DENIED_OR_UNCERTAIN');}
 }
 const rpc=(name,payload,userJwt)=>request('/rest/v1/rpc/'+name,{payload,userJwt});
 const readGeneration=p=>rpc('feature7_read_upload_generation',p);
 const readCurrentRights=x=>rpc('feature7_read_upload_rights',{p_shop:x.shop_id,p_actor:x.actor_id,
  p_path:x.object_path,p_object:x.object_id,p_updated:x.object_updated_at});
 async function downloadPrivateBytes(x){
  check(mediaPath(x.shop_id,x.object_path)&&id(x.actor_id)&&id(x.object_id)&&
   Number.isSafeInteger(x.max_bytes)&&x.max_bytes>=100&&x.max_bytes<=25*1024*1024,'F7_DOWNLOAD_SCOPE');
  return request('/storage/v1/object/authenticated/retailgrowth-media/'+
   x.object_path.split('/').map(encodeURIComponent).join('/'),{method:'GET',limit:x.max_bytes,exact:true});
 }
 const registerVideo=p=>rpc('feature7_register_verified_video',p);
 async function register(scope){
  return registerVerifiedPrivateVideo(scope,{readGeneration,readCurrentRights,downloadPrivateBytes,registerVideo});
 }
 async function currentApprovedReview({shop_id,campaign_id,actor_id,review_id,canonical_draft_sha256,candidate_sha256}){
  check([shop_id,campaign_id,actor_id,review_id].every(id)&&hash(canonical_draft_sha256)&&hash(candidate_sha256),'F7_REVIEW_SCOPE');
  const result=await rpc('feature7_current_approved_review',{p_shop:shop_id,p_campaign:campaign_id,
   p_actor:actor_id,p_id:review_id,p_draft:canonical_draft_sha256,p_candidate:candidate_sha256});
  check(result&&result.shop_id===shop_id&&result.campaign_id===campaign_id&&result.actor_id===actor_id&&
   result.review_id===review_id&&result.canonical_draft_sha256===canonical_draft_sha256&&
   result.candidate_sha256===candidate_sha256&&result.revision===1&&result.state==='APPROVED'&&
   result.renderable===false&&Array.isArray(result.media_snapshot)&&result.media_snapshot.length>=1&&
   result.media_snapshot.length<=12,'F7_REVIEW_NOT_CURRENT');return result;
 }
 async function decide({userJwt,review_id,revision,candidate_sha256,proposal_sha256,action,confirmed}){
  check(token(userJwt)&&userJwt!==service_role_key&&id(review_id)&&[0,1].includes(revision)&&
   hash(candidate_sha256)&&hash(proposal_sha256)&&confirmed===true&&
   ((revision===0&&['APPROVE','REJECT'].includes(action))||(revision===1&&action==='REVOKE')),'F7_DECISION_SCOPE');
  const result=await rpc('feature7_decide_private_review',{p_id:review_id,p_revision:revision,
   p_candidate:candidate_sha256,p_proposal:proposal_sha256,p_action:action,p_confirmed:true},userJwt);
  const state={APPROVE:'APPROVED',REJECT:'REJECTED',REVOKE:'REVOKED'}[action];
  check(result&&result.review_id===review_id&&result.revision===revision+1&&
   result.state===state&&result.candidate_sha256===candidate_sha256&&
   result.proposal_sha256===proposal_sha256&&result.renderable===false,'F7_DECISION_UNCONFIRMED_RECONCILE');
  return result;
 }
 // Read exact source bytes with the user's JWT through the private-media gateway,
 // never a service-role download for reviewer playback. No signed bearer URL is emitted.
 async function loadPrivateReviewSource({userJwt,shop_id,campaign_id,actor_id,review_id,asset_id,
   revision,canonical_draft_sha256,candidate_sha256}){
  check(token(userJwt)&&userJwt!==service_role_key&&
   [shop_id,campaign_id,actor_id,review_id,asset_id].every(id)&&[0,1].includes(revision)&&
   hash(canonical_draft_sha256)&&hash(candidate_sha256),'F7_PREVIEW_SCOPE');
  const read=async()=>{
   const a=await rpc('feature7_review_source',{p_id:review_id,p_asset:asset_id,p_revision:revision,
     p_draft:canonical_draft_sha256,p_candidate:candidate_sha256},userJwt);
   check(a&&a.shop_id===shop_id&&a.campaign_id===campaign_id&&a.actor_id===actor_id&&
    a.review_id===review_id&&a.asset_id===asset_id&&a.revision===revision&&
    a.canonical_draft_sha256===canonical_draft_sha256&&a.candidate_sha256===candidate_sha256&&
    mediaPath(shop_id,a.object_path)&&hash(a.source_sha256)&&
    Number.isSafeInteger(a.source_bytes)&&a.source_bytes>=100&&a.source_bytes<=25*1024*1024&&
    Number.isSafeInteger(a.rights_revision)&&a.rights_revision>=1&&id(a.object_id)&&
    typeof a.object_updated_at==='string'&&Number.isFinite(Date.parse(a.object_updated_at)),
    'F7_PREVIEW_NOT_CURRENT');
   return {object_path:a.object_path,source_sha256:a.source_sha256,source_bytes:a.source_bytes,
    rights_revision:a.rights_revision,object_id:a.object_id,object_updated_at:a.object_updated_at};
  };
  const before=await read();
  // private-media gateway: live session + ACTIVE membership per read, no-store.
  // A direct user-JWT Storage read is CDN-cached past a membership revocation.
  const bytes=await request('/functions/v1/private-media?'+new URLSearchParams({shop_id,asset_id}),
    {method:'GET',limit:before.source_bytes,exact:true,userJwt});
  try{
   check(crypto.createHash('sha256').update(bytes).digest('hex')===before.source_sha256,'F7_PREVIEW_HASH');
   check(JSON.stringify(await read())===JSON.stringify(before),'F7_PREVIEW_CHANGED');
   return bytes;
  }catch(e){bytes.fill(0);throw e;}
 }
 // This method is invoked only after the existing trusted trim/caption
 // reconstruction and canonical F4 fingerprint; it is not a browser endpoint.
 async function stageVerifiedReview({shop_id,campaign_id,actor_id,canonical_draft_sha256,
   candidate_sha256,proposal,source_ids,canonical_draft_text}){
  check(canonical_draft_text===undefined||(typeof canonical_draft_text==='string'&&
   Buffer.byteLength(canonical_draft_text)<=96000&&crypto.createHash('sha256')
    .update(canonical_draft_text,'utf8').digest('hex')===canonical_draft_sha256),'F7_STAGE_DRAFT');
  check([shop_id,campaign_id,actor_id].every(id)&&hash(canonical_draft_sha256)&&
   hash(candidate_sha256)&&Array.isArray(source_ids)&&source_ids.length>=1&&
   source_ids.length<=12&&source_ids.every(id)&&new Set(source_ids).size===source_ids.length&&
   proposal&&proposal.shop_id===shop_id&&proposal.campaign_id===campaign_id&&
   proposal.source_feature==='feature7'&&proposal.approved===false&&proposal.renderable===false&&
   Buffer.byteLength(JSON.stringify(proposal))<=96000,'F7_STAGE_SCOPE');
  const out=await rpc('feature7_stage_verified_review',{p_shop:shop_id,p_campaign:campaign_id,
   p_actor:actor_id,p_draft:canonical_draft_sha256,p_candidate:candidate_sha256,
   p_proposal:proposal,p_ids:source_ids});
  check(out&&id(out.review_id)&&out.shop_id===shop_id&&out.campaign_id===campaign_id&&
   out.candidate_sha256===candidate_sha256&&hash(out.proposal_sha256)&&out.revision===0&&
   out.state==='PENDING'&&out.approved===false&&out.renderable===false,'F7_STAGE_UNCONFIRMED_RECONCILE');
  // Server-held F4 draft for the render worker; render admission refuses a review without it.
  if(canonical_draft_text!==undefined)
   check(await rpc('feature7_attach_review_draft',{p_shop:shop_id,p_review:out.review_id,
    p_draft:canonical_draft_text})===true,'F7_STAGE_DRAFT_UNCONFIRMED_RECONCILE');
  return out;
 }
 return Object.freeze({register,currentApprovedReview,decide,loadPrivateReviewSource,stageVerifiedReview});
}
