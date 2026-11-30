/** DEV-only, server-side transport. No public URL, service credential or
 * response body is returned to the browser. No retries on write uncertainty.
 * All inputs must be produced by the authenticated backend, not browser claims.
 */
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
 return Object.freeze({register,currentApprovedReview,decide});
}
