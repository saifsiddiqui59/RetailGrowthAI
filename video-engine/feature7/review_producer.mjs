/**
 * Feature7 "Auto-edit this video" review producer (F4 CPU worker, backend-only).
 *
 * stdin: one JSON job prepared by review_producer_job.py from service-role
 * database reads (never browser input):
 *   {shop_id,campaign_id,actor_id,request_id,role,f4_view,
 *    video:{asset_id,root,relative_path,sha256,rights_revision,has_audio},
 *    asr:{python_bin,model_dir,model_manifest,threads}}
 * stdout: {request:{...feature7_stage_verified_review inputs...},summary:{...}}
 *
 * Real CPU faster-whisper transcript (signed with a per-job key that never
 * leaves this process) -> the existing evidence-bound private review engine
 * (captions, pause trims, retakes) -> the existing persisted-review assembly.
 * Nothing is approved, rendered, charged or uploaded here.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import {transcribePrivateVideoWithFasterWhisperCPU} from './faster_whisper_cpu.mjs';
import {sealMediaRightsEvidence} from './media_rights_evidence.mjs';
import {prepareAuthoritativePrivateReview} from './authoritative_private_review.mjs';
import {assemblePersistedReview} from './persisted_review_producer.mjs';
import {produceShorts} from './shorts_producer.mjs';

const ID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const SHA=/^[0-9a-f]{64}$/;
export class ReviewProducerError extends Error {}
const need=(ok,code)=>{if(!ok)throw new ReviewProducerError(code);};

export function produceReview(job,{now_ms=Date.now(),transcribe=transcribePrivateVideoWithFasterWhisperCPU,shorts=produceShorts}={}){
  need(job&&[job.shop_id,job.campaign_id,job.actor_id,job.request_id].every(x=>typeof x==='string'&&ID.test(x))&&
    ['OWNER','EDITOR'].includes(job.role),'producer_identity');
  const v=job.video,asr=job.asr;
  need(v&&ID.test(v.asset_id??'')&&SHA.test(v.sha256??'')&&typeof v.root==='string'&&
    typeof v.relative_path==='string'&&/^[A-Za-z0-9_-]{1,80}\.mp4$/.test(v.relative_path)&&
    typeof v.rights_revision==='string'&&v.has_audio===true,'producer_video');
  need(asr&&typeof asr.python_bin==='string'&&typeof asr.model_dir==='string'&&
    typeof asr.model_manifest==='string','producer_asr_runtime');
  const view=job.f4_view;
  need(view?.draft?.shop_id===job.shop_id&&view.draft.campaign_id===job.campaign_id&&
    Array.isArray(view.draft.scenes)&&view.draft.scenes.length===1&&
    view.draft.scenes[0].asset_id===v.asset_id,'producer_draft');
  const job_id=job.request_id;
  const current=Object.freeze({shop_id:job.shop_id,asset_id:v.asset_id,source:'retailer_upload',
    issued_by:'trusted_server',rights_status:'APPROVED',active:true,media_type:'video',
    mime_type:'video/mp4',rights_revision:v.rights_revision,sha256:v.sha256,
    relative_path:v.relative_path,has_audio:true});
  // Per-job keys: evidence is sealed and verified inside this one process.
  const asrKey=crypto.randomBytes(32),rightsKey=crypto.randomBytes(32);
  const t=transcribe({shop_id:job.shop_id,asset_id:v.asset_id,job_id,grant:current,
    root:v.root,relative_path:v.relative_path,expected_sha256:v.sha256,evidence_key:asrKey,
    model_dir:asr.model_dir,model_manifest:asr.model_manifest,python_bin:asr.python_bin,
    language:'auto',threads:asr.threads??2,timeout_ms:540000,now_ms});
  need(t?.transcription_status==='real_local_cpu_decoder_output'&&Array.isArray(t.words)&&
    t.words.length>0,'no_speech_found');
  const whisperx={segments:[{words:t.words.map(w=>({word:w.word,start:w.startMs/1000,end:w.endMs/1000}))}]};
  const rights=sealMediaRightsEvidence({key:rightsKey,now_ms,data:{shop_id:job.shop_id,
    asset_id:v.asset_id,job_id,source_sha256:v.sha256,rights_revision:v.rights_revision,
    media_type:'video',mime_type:'video/mp4',relative_path:v.relative_path,
    issued_at_ms:now_ms,expires_at_ms:now_ms+5*60*1000}});
  const verifiedProposal=prepareAuthoritativePrivateReview({
    shop_id:job.shop_id,campaign_id:job.campaign_id,draft:view.draft,root:v.root,
    media:[{scene_index:0,asset_id:v.asset_id,relative_path:v.relative_path,
      expected_sha256:v.sha256,rights_evidence:rights,asr_evidence:t.evidence,
      whisperx_json:whisperx}],
    broll_grants:[],job_id,asr_key:asrKey,rights_key:rightsKey,
    expected_asr_model_id:t.model_id,now_ms,getCurrentApprovedVideo:()=>current});
  const {request}=assemblePersistedReview({f4View:view,verifiedProposal,actor_id:job.actor_id,role:job.role});
  const gaps=(verifiedProposal.silence_jump_cut_advisory??[])
    .flatMap(g=>g.removable_gap_candidates??[]);
  // Optional private Shorts previews (worker flag); never blocks the auto-edit review.
  let shortsResult=null;
  if(job.shorts){
    try{
      shortsResult=shorts({cfg:job.shorts,scope:{shop_id:job.shop_id,job_id,asset_id:v.asset_id,root:v.root,
        relative_path:v.relative_path,grant:current,expected_sha256:v.sha256,whisperx_json:whisperx,
        asr_evidence:t.evidence,asr_key:asrKey,expected_asr_model_id:t.model_id,now_ms}});
    }catch(e){
      shortsResult={error:/^[a-z_]{1,40}$/.test(e?.message??'')?e.message:'shorts_failed'};
    }
  }
  return {request,shorts:shortsResult,summary:{language:t.language,word_count:t.words.length,
    pause_trim_candidates:gaps.length,decode_wall_seconds:t.actual_decode_wall_seconds,
    realtime_factor:t.actual_decode_realtime_factor,model_revision:t.model_revision}};
}

if(import.meta.url===`file://${process.argv[1]}`){
  try{
    const job=JSON.parse(fs.readFileSync(0,'utf8'));
    process.stdout.write(JSON.stringify(produceReview(job)));
  }catch(e){
    // Only a bounded reason code leaves the process; never media or transcript text.
    const code=e instanceof ReviewProducerError&&/^[a-z_]{1,40}$/.test(e.message)?e.message:'review_engine_failed';
    process.stderr.write('F7_PRODUCER_FAILED:'+code+'\n');
    process.exit(3);
  }
}
