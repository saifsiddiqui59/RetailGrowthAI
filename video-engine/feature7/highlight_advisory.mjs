/**
 * Feature7 CPU highlight suggestions, never an executable edit or approval.
 * Independently implemented from existing in-repo analysis primitives.
 * Call only from a trusted worker with current RLS rights + verified ASR.
 * No paid provider, emotion inference, face recognition or virality claims.
 */
import crypto from 'node:crypto';
import {verifyPrivateVideo,resolveApprovedLocalVideo} from './media_preflight.mjs';
import {normalizeWhisperx} from './transcript_adapter.mjs';
import {verifyTranscriptEvidence} from './transcript_evidence.mjs';
import {analyzeLocalAudioActivity} from './audio_activity.mjs';
import {analyzeLocalSceneChangesCPU,analyzeLocalVisualActivity} from './visual_activity.mjs';

export class HighlightError extends Error {}
const requireOk=(ok,msg)=>{if(!ok)throw new HighlightError(msg);};
const sha=o=>crypto.createHash('sha256').update(JSON.stringify(o)).digest('hex');
const clamp=x=>Math.max(0,Math.min(1,x));
const rounded=x=>Math.round(x*1000)/1000;
const boundary=/[.!?।॥…！？]$/u;
const token=/[\p{L}\p{N}]/u;
const overlap=(a,b,c,d)=>Math.max(0,Math.min(b,d)-Math.max(a,c));

/** Internal pure ranking of already verified evidence, not an authorization boundary. */
export function rankHighlightWindows({words,duration_seconds,audio_activity,visual_activity,scene_changes,
  min_seconds=8,max_seconds=30,max_clips=5}={}){
  requireOk(Number.isFinite(duration_seconds)&&duration_seconds>=.5&&duration_seconds<=600&&
    Number.isInteger(min_seconds)&&min_seconds>=4&&min_seconds<=20&&Number.isInteger(max_seconds)&&
    max_seconds>=min_seconds&&max_seconds<=60&&Number.isInteger(max_clips)&&max_clips>=1&&max_clips<=10,
    'Invalid bounded highlight policy');
  const duration=Math.round(duration_seconds*1000);
  requireOk(Array.isArray(words)&&words.length<=3000,'Invalid transcript');
  let last=0;
  for(const w of words){
    requireOk(w&&typeof w.word==='string'&&w.word.length>0&&w.word.length<=160&&
      Number.isSafeInteger(w.startMs)&&Number.isSafeInteger(w.endMs)&&
      w.startMs>=last&&w.endMs>w.startMs&&w.endMs<=duration,'Overlapping or invalid word timeline');
    last=w.endMs;
  }
  const intervals=(items)=>{
    requireOk(Array.isArray(items)&&items.length<=3000,'Invalid activity intervals');
    let end=0;
    for(const item of items){
      requireOk(item&&Number.isFinite(item.start_seconds)&&Number.isFinite(item.end_seconds)&&
        item.start_seconds>=end&&item.end_seconds>item.start_seconds&&item.end_seconds<=duration_seconds+.001,
        'Unordered or out-of-bounds activity');
      end=item.end_seconds;
    }
    return items;
  };
  requireOk(audio_activity?.classification==='AUDIO_ACTIVITY_NOT_SPEECH'&&
    visual_activity?.classification==='VISUAL_QUALITY_ADVISORY_ONLY'&&
    scene_changes?.classification==='SCENE_CHANGE_REVIEW_ADVISORY_ONLY','Existing CPU evidence required');
  const active=intervals(audio_activity.non_silent_intervals),black=intervals(visual_activity.black_intervals);
  const changes=scene_changes.scene_change_seconds;
  requireOk(Array.isArray(changes)&&changes.length<=64&&changes.every((x,i)=>Number.isFinite(x)&&x>=0&&
    x<=duration_seconds&&(i===0||x>changes[i-1])),'Invalid scene change evidence');
  // Sentence/gap boundaries only, never split a timed word. Candidate search is
  // bounded: at most 3,000 starts, 3,000 ends, 60 seconds and 10 returned clips.
  const starts=[],ends=[];
  for(let i=0;i<words.length;i++){
    if(i===0||boundary.test(words[i-1].word)||words[i].startMs-words[i-1].endMs>=650)starts.push(i);
    if(i===words.length-1||boundary.test(words[i].word)||words[i+1].startMs-words[i].endMs>=650)ends.push(i);
  }
  const candidates=[];
  // Each sentence start receives at most the first three eligible end choices.
  // Prefix count avoids scoring silent/no lexical windows as speech.
  const counts=[0];
  for(const w of words)counts.push(counts.at(-1)+(token.test(w.word)?1:0));
  for(const i of starts){
    let eligible=0;
    for(const j of ends){
      if(j<i)continue;
      const a=words[i].startMs,b=words[j].endMs,span=(b-a)/1000;
      if(span<min_seconds)continue;
      if(span>max_seconds)break;
      const n=counts[j+1]-counts[i];
      if(n<5)continue;
      const aSec=a/1000,bSec=b/1000;
      const activeRatio=clamp(active.reduce((s,x)=>s+overlap(aSec,bSec,x.start_seconds,x.end_seconds),0)/span);
      const blackRatio=clamp(black.reduce((s,x)=>s+overlap(aSec,bSec,x.start_seconds,x.end_seconds),0)/span);
      if(activeRatio<.25||blackRatio>.25)continue;
      const cuts=changes.filter(x=>x>aSec&&x<bSec).length;
      const lexicalRate=n/span;
      // Heuristic pacing: penalize extremely slow/fast speech; do not claim
      // actual intelligibility, emotion, semantic quality or viral potential.
      const pace=clamp(1-Math.abs(lexicalRate-2.2)/2.2);
      const completeness=boundary.test(words[j].word)?1:.5;
      const variation=clamp(cuts/Math.max(1,span/5));
      const score=Math.round(100*(.35*activeRatio+.25*pace+.20*completeness+.20*variation)*(1-blackRatio));
      candidates.push({start_ms:a,end_ms:b,score,signals:{word_count:n,
        words_per_second:rounded(lexicalRate),non_silent_ratio:rounded(activeRatio),
        black_ratio:rounded(blackRatio),scene_changes:cuts,terminal_punctuation:completeness===1}});
      if(++eligible>=3)break;
    }
  }
  candidates.sort((a,b)=>b.score-a.score||a.start_ms-b.start_ms||a.end_ms-b.end_ms);
  const selected=[];
  for(const candidate of candidates){
    // Prevent duplicate near-identical cuts; disjoint clips only.
    if(selected.some(c=>overlap(c.start_ms,c.end_ms,candidate.start_ms,candidate.end_ms)>0))continue;
    selected.push(candidate);
    if(selected.length===max_clips)break;
  }
  return selected;
}

export function proposeVerifiedHighlights({shop_id,job_id,asset_id,root,relative_path,
  grant,expected_sha256,whisperx_json,asr_evidence,asr_key,expected_asr_model_id,
  now_ms=Date.now(),enabled=false,min_seconds=8,max_seconds=30,max_clips=5}={}){
  requireOk(enabled===true&&typeof expected_asr_model_id==='string'&&expected_asr_model_id.length>0,
    'Explicit CPU highlight opt-in and pinned ASR model required');
  const source={shop_id,asset_id,grant,root,relative_path,expected_sha256};
  const before=verifyPrivateVideo(source);
  requireOk(before.has_audio&&grant.has_audio===true,'Approved audio-video required');
  const transcript=normalizeWhisperx({asset_id,shop_id,source_sha256:before.sha256,
    source_duration_seconds:before.duration_seconds,transcript:whisperx_json});
  verifyTranscriptEvidence({evidence:asr_evidence,key:asr_key,now_ms,expect:{
    shop_id,asset_id,job_id,source_sha256:before.sha256,
    transcript_sha256:transcript.transcript_sha256,model_id:expected_asr_model_id}});
  const path=resolveApprovedLocalVideo({root,relative_path});
  const audio_activity=analyzeLocalAudioActivity({path,duration_seconds:before.duration_seconds,has_audio:true});
  const visual_activity=analyzeLocalVisualActivity({path,duration_seconds:before.duration_seconds});
  const scene_changes=analyzeLocalSceneChangesCPU({path,duration_seconds:before.duration_seconds});
  const candidates=rankHighlightWindows({words:transcript.words,duration_seconds:before.duration_seconds,
    audio_activity,visual_activity,scene_changes,min_seconds,max_seconds,max_clips});
  const after=verifyPrivateVideo(source);
  requireOk(before.sha256===after.sha256&&before.duration_seconds===after.duration_seconds&&
    before.bytes===after.bytes,'Source changed during analysis');
  const body={version:'feature7_highlight_advisory_v1',shop_id,job_id,asset_id,
    source_sha256:before.sha256,transcript_sha256:transcript.transcript_sha256,
    source_duration_ms:Math.round(before.duration_seconds*1000),
    policy:{min_seconds,max_seconds,max_clips},candidates,
    score_type:'HEURISTIC_REVIEW_PRIORITY_NOT_VIRALITY',status:'NEEDS_REVIEW',
    approved:false,renderable:false,preserve_original_audio:true,
    paid_model_calls:0,requires_human_review:true};
  return {...body,advisory_sha256:sha(body)};
}
