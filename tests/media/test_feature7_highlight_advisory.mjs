import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {rankHighlightWindows,proposeVerifiedHighlights} from '../../video-engine/feature7/highlight_advisory.mjs';
import {normalizeWhisperx} from '../../video-engine/feature7/transcript_adapter.mjs';
import {sealTranscriptEvidence} from '../../video-engine/feature7/transcript_evidence.mjs';

const words=Array.from({length:24},(_,i)=>({word:i%8===7?'finish.':'word',startMs:i*500,endMs:i*500+450}));
const activity={classification:'AUDIO_ACTIVITY_NOT_SPEECH',non_silent_intervals:[{start_seconds:0,end_seconds:12}]};
const visual={classification:'VISUAL_QUALITY_ADVISORY_ONLY',black_intervals:[]};
const scenes={classification:'SCENE_CHANGE_REVIEW_ADVISORY_ONLY',scene_change_seconds:[4,8]};
const args={words,duration_seconds:12,audio_activity:activity,visual_activity:visual,scene_changes:scenes,min_seconds:4,max_seconds:4,max_clips:3};
// 8 words at 0.5s spacing end at 3.95s; widen each sentence boundary to 4s.
words.forEach((w,i)=>{if(i%8===7)w.endMs=(i+1)*500;});

test('ranks disjoint whole-word windows deterministically',()=>{
  const r=rankHighlightWindows(args);
  assert.equal(r.length,3);
  assert.deepEqual(r,rankHighlightWindows(args));
  for(const c of r){assert.equal(c.end_ms-c.start_ms,4000);assert.ok(c.score>=0&&c.score<=100);}
  assert.deepEqual(r.map(x=>x.start_ms).sort((a,b)=>a-b),[0,4000,8000]);
});
test('audio silence and black footage do not receive recommendations',()=>{
  assert.deepEqual(rankHighlightWindows({...args,audio_activity:{...activity,non_silent_intervals:[]}}),[]);
  assert.deepEqual(rankHighlightWindows({...args,visual_activity:{...visual,black_intervals:[{start_seconds:0,end_seconds:12}]}}),[]);
});
test('malformed trailing timing is rejected, even outside selected window',()=>{
  assert.throws(()=>rankHighlightWindows({...args,words:[...words,{word:'bad',startMs:11999,endMs:13000}]}));
});
test('rejects overlapping evidence and unqualified policy',()=>{
  assert.throws(()=>rankHighlightWindows({...args,audio_activity:{...activity,non_silent_intervals:[{start_seconds:0,end_seconds:8},{start_seconds:7,end_seconds:10}]}}));
  assert.throws(()=>rankHighlightWindows({...args,max_clips:100}));
  assert.throws(()=>rankHighlightWindows({...args,scene_changes:{...scenes,scene_change_seconds:[8,4]}}));
});
test('actual FFmpeg + existing private preflight + signed ASR produces advisory',()=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'rg-highlights-'));
  try{
    const source=path.join(root,'test.mp4');
    const p=spawnSync('ffmpeg',['-v','error','-nostdin','-f','lavfi','-i','color=red:s=320x240:r=24:d=4',
      '-f','lavfi','-i','color=blue:s=320x240:r=24:d=4','-f','lavfi','-i','color=green:s=320x240:r=24:d=4',
      '-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=12',
      '-filter_complex','[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]','-map','[v]','-map','3:a',
      '-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-shortest',source],{timeout:30000,encoding:'utf8'});
    assert.equal(p.status,0,p.stderr);
    const expected_sha256=crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex');
    const shop_id='synthetic-shop',asset_id='testasset',job_id='testjob',relative_path='test.mp4';
    const whisperx_json={segments:[{words:words.map(w=>({word:w.word,start:w.startMs/1000,end:w.endMs/1000}))}]};
    const normalized=normalizeWhisperx({asset_id,shop_id,source_sha256:expected_sha256,
      source_duration_seconds:12,transcript:whisperx_json});
    const asr_key=crypto.randomBytes(32),now_ms=Date.now(),expected_asr_model_id='synthetic-fixture';
    const asr_evidence=sealTranscriptEvidence({key:asr_key,now_ms,data:{shop_id,asset_id,job_id,
      source_sha256:expected_sha256,transcript_sha256:normalized.transcript_sha256,
      model_id:expected_asr_model_id,issued_at_ms:now_ms,expires_at_ms:now_ms+60000}});
    const grant={shop_id,asset_id,issued_by:'trusted_server',source:'retailer_upload',active:true,
      rights_status:'APPROVED',media_type:'video',mime_type:'video/mp4',relative_path,sha256:expected_sha256,has_audio:true};
    const input={shop_id,asset_id,job_id,root,relative_path,grant,expected_sha256,whisperx_json,
      asr_key,asr_evidence,expected_asr_model_id,now_ms,enabled:true,min_seconds:4,max_seconds:4,max_clips:3};
    const result=proposeVerifiedHighlights(input);
    assert.equal(result.candidates.length,3);assert.equal(result.renderable,false);assert.equal(result.approved,false);
    assert.equal(result.paid_model_calls,0);assert.match(result.advisory_sha256,/^[a-f0-9]{64}$/);
    assert.equal(result.source_sha256,expected_sha256);
    assert.throws(()=>proposeVerifiedHighlights({...input,enabled:false}));
    assert.throws(()=>proposeVerifiedHighlights({...input,grant:{...grant,active:false}}));
    assert.throws(()=>proposeVerifiedHighlights({...input,shop_id:'foreign-shop'}));
    assert.throws(()=>proposeVerifiedHighlights({...input,expected_asr_model_id:'other-model'}));
    assert.throws(()=>proposeVerifiedHighlights({...input,now_ms:now_ms+61000}));
    assert.throws(()=>proposeVerifiedHighlights({...input,whisperx_json:{segments:[{words:[{word:'forged',start:0,end:1}]}]}}));
    fs.appendFileSync(source,Buffer.from([1]));
    assert.throws(()=>proposeVerifiedHighlights(input));
    console.log(JSON.stringify({status:'PASS',engine:'feature7_highlight_advisory',synthetic_transcript:true,
      source_duration_ms:result.source_duration_ms,candidates:result.candidates,paid_model_calls:0}));
  }finally{fs.rmSync(root,{recursive:true,force:true});}
});
