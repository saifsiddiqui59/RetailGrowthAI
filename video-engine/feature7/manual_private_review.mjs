/** Model-independent, server-authorized manual trim preparation.
 * No ASR fallback, no invented words or silence inference. All media rights,
 * immutable source bytes and human approval requirements remain intact.
 */
import {draftHashHint} from './autobroll_semantics.mjs'
import {verifyMediaRightsEvidence} from './media_rights_evidence.mjs'
import {verifyPrivateVideo} from './media_preflight.mjs'
import {withVerifiedPrivateVideoSnapshots} from './private_media_snapshot.mjs'
const need=(ok)=>{if(!ok)throw Error('F7_MANUAL_REVIEW_DENIED')}
const num=(n,min,max)=>typeof n==='number'&&Number.isFinite(n)&&n>=min&&n<=max
export function prepareAuthoritativeManualReview({shop_id,campaign_id,draft,root,media,
 job_id,rights_key,getCurrentApprovedVideo,now_ms=Date.now()}={}){
 need(typeof getCurrentApprovedVideo==='function'&&typeof job_id==='string'&&job_id.length>0&&
   draft?.shop_id===shop_id&&draft.campaign_id===campaign_id&&[15,30,60].includes(draft.duration_seconds)&&
   Array.isArray(draft.scenes)&&Array.isArray(media)&&media.length===draft.scenes.length&&
   media.length>=1&&media.length<=12)
 const checkCurrent=(item)=>{
   const r=getCurrentApprovedVideo({shop_id,asset_id:item.asset_id})
   need(r&&r.shop_id===shop_id&&r.asset_id===item.asset_id&&r.source==='retailer_upload'&&
     r.active===true&&r.rights_status==='APPROVED'&&r.media_type==='video'&&r.mime_type==='video/mp4'&&
     typeof r.has_audio==='boolean'&&typeof r.rights_revision==='string'&&
     r.sha256===item.expected_sha256&&r.relative_path===item.relative_path)
   verifyMediaRightsEvidence({evidence:item.rights_evidence,key:rights_key,now_ms,
     expect:{shop_id,asset_id:item.asset_id,job_id,source_sha256:item.expected_sha256,
       relative_path:item.relative_path,rights_revision:r.rights_revision}})
   return Object.freeze({shop_id,asset_id:r.asset_id,source:r.source,active:r.active,
     rights_status:r.rights_status,media_type:r.media_type,mime_type:r.mime_type,
     has_audio:r.has_audio,rights_revision:r.rights_revision,sha256:r.sha256,
     relative_path:r.relative_path,issued_by:'trusted_server'})
 }
 const prepared=media.map((item,i)=>{
   const s=draft.scenes[i]
   need(item&&item.scene_index===i&&item.asset_id===s?.asset_id&&
     s.asset_type==='video'&&s.source_feature==='retailer'&&num(s.duration,.5,60)&&
     num(item.trim_start??0,0,600)&&item.whisperx_json==null&&item.asr_evidence==null&&
     (item.broll_candidates==null||item.broll_candidates.length===0))
   const offset=item.trim_start??0
   need(Math.abs(offset*1000-Math.round(offset*1000))<1e-7)
   return {asset_id:item.asset_id,scene_index:i,relative_path:item.relative_path,
     expected_sha256:item.expected_sha256,rights_evidence:item.rights_evidence,
     trim_start:offset,grant:checkCurrent(item)}
 })
 need(Math.abs(draft.scenes.reduce((a,s)=>a+s.duration,0)-draft.duration_seconds)<.001)
 const result=withVerifiedPrivateVideoSnapshots({shop_id,root,media:prepared,analyze:frozen=>{
   const evidence=[],scenes=[]
   for(const m of prepared){
     const v=verifyPrivateVideo({shop_id,asset_id:m.asset_id,grant:m.grant,root:frozen,
       relative_path:m.relative_path,expected_sha256:m.expected_sha256})
     const duration=draft.scenes[m.scene_index].duration
     need(v.has_audio===m.grant.has_audio&&v.duration_seconds<=600&&m.trim_start+duration<=v.duration_seconds+.001)
     evidence.push({scene_index:m.scene_index,asset_id:m.asset_id,source_sha256:v.sha256,
       source_duration_seconds:v.duration_seconds,local_media_verified:v.validation,
       container:'video/mp4',has_audio:v.has_audio})
     scenes.push({source_scene_index:m.scene_index,duration,trim_start:m.trim_start,mute_source:false})
   }
   return {version:'feature7_uploaded_footage_v1',source_feature:'feature7',shop_id,campaign_id,
     draft_sha256_hint:draftHashHint(draft),timeline_version:'creative_reel_v1',
     review_status:'NEEDS_REVIEW',approved:false,renderable:false,scenes,media_evidence:evidence,
     review_mode:'MANUAL_NO_ASR',transcript_evidence_verified:false,actual_cpu_model_inference_executed:false,
     captions_advisory:[],broll_advisory:[],owned_cutaways_advisory:[],silence_advisory:[],
     silence_jump_cut_advisory:[],retakes_advisory:[],audio_policy:'PRESERVE_SOURCE',
     network_calls:0,model_calls:0,warnings:['Manual trim only. No speech transcription, automatic captions or speech-based cut recommendations.']}
 }})
 for(const item of prepared)need(JSON.stringify(checkCurrent(item))===JSON.stringify(item.grant))
 return {...result,media_rights_evidence_verified:true,rights_rechecked_against_authoritative_registry:true,
   frozen_media_snapshot_verified:true}
}
