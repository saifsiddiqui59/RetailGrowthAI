import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {proposeVerifiedHighlights} from '../../video-engine/feature7/highlight_advisory.mjs';
import {normalizeWhisperx} from '../../video-engine/feature7/transcript_adapter.mjs';
import {sealTranscriptEvidence} from '../../video-engine/feature7/transcript_evidence.mjs';
import {validateReviewedHighlight,renderReviewedHighlightPreview} from '../../video-engine/feature7/highlight_preview.mjs';
import {captionsForReviewedInterval,prepareReviewedBatch,renderReviewedShortsBatch,translatedCaptions} from '../../video-engine/feature7/highlight_batch.mjs';
const sha=o=>crypto.createHash('sha256').update(JSON.stringify(o)).digest('hex');
const source_sha256='1'.repeat(64),transcript_sha256='2'.repeat(64),shop_id='testshop',job_id='testjob',asset_id='clip';
const now_ms=100000;
function reviewFixture(overrides={}){
  const body={version:'feature7_highlight_advisory_v1',shop_id,job_id,asset_id,source_sha256,transcript_sha256,
    source_duration_ms:12000,candidates:[{start_ms:4000,end_ms:8000,score:78}],
    status:'NEEDS_REVIEW',approved:false,renderable:false,preserve_original_audio:true,paid_model_calls:0,...overrides};
  const advisory={...body,advisory_sha256:sha(body)};
  const review={version:'feature7_highlight_preview_review_v1',decision:'APPROVED_PREVIEW_ONLY',review_id:'review1',
    shop_id,job_id,asset_id,source_sha256:body.source_sha256,transcript_sha256:body.transcript_sha256,
    advisory_sha256:advisory.advisory_sha256,start_ms:4000,end_ms:8000,crop_mode:'CENTER_CROP_9_16_ACCEPTED',
    issued_at_ms:now_ms,expires_at_ms:now_ms+60000};
  return {advisory,review,trusted_review_sha256:sha(review),shop_id,job_id,asset_id,
    expected_sha256:body.source_sha256,now_ms,execution:'github_standard_public_cpu',enabled:true};
}
test('only exact reviewed candidate can enter preview',()=>{
  assert.deepEqual(validateReviewedHighlight(reviewFixture()),{asset_id,start:4,end:8,crop_mode:'CENTER_CROP_9_16_ACCEPTED'});
});
test('explicit face-track review is a separate accepted crop mode',()=>{
  const i=reviewFixture();i.review.crop_mode='FACE_TRACK_9_16_ACCEPTED';i.trusted_review_sha256=sha(i.review);
  assert.equal(validateReviewedHighlight(i).crop_mode,'FACE_TRACK_9_16_ACCEPTED');
});
test('rejects tampered advisory or stale review digest',()=>{
  const i=reviewFixture();i.advisory.candidates[0].end_ms=9000;
  assert.throws(()=>validateReviewedHighlight(i));
  const j=reviewFixture();j.review.end_ms=9000;
  assert.throws(()=>validateReviewedHighlight(j));
});
test('rejects non-candidate, foreign tenant, revoked consent and expired review',()=>{
  for(const patch of [{start_ms:3000},{shop_id:'foreign'},{crop_mode:'UNREVIEWED'},{decision:'PUBLISH'},{expires_at_ms:now_ms-1}]){
    const i=reviewFixture();Object.assign(i.review,patch);i.trusted_review_sha256=sha(i.review);
    assert.throws(()=>validateReviewedHighlight(i));
  }
});
test('rejects disabled, cloud compute or wrong source',()=>{
  for(const patch of [{enabled:false},{execution:'azure_cpu'},{expected_sha256:'3'.repeat(64)}]){
    assert.throws(()=>validateReviewedHighlight({...reviewFixture(),...patch}));
  }
});
test('subtitle cues use clip-relative time and preserve Indic words',()=>{
  const words=[{word:'नमस्कार',startMs:4000,endMs:4500},{word:'मित्रांनो.',startMs:4500,endMs:5000}];
  const c=captionsForReviewedInterval({words,start_ms:4000,end_ms:8000,asset_id});
  assert.match(c.srt,/00:00:00,000 --> 00:00:01,000/);
  assert.match(c.srt,/नमस्कार मित्रांनो(?:\n|\r)/);
  assert.equal(c.sha256,crypto.createHash('sha256').update(c.srt).digest('hex'));
});
test('subtitle generation rejects clipped words and malformed trailing data',()=>{
  const words=[{word:'hello',startMs:3900,endMs:4500}];
  assert.throws(()=>captionsForReviewedInterval({words,start_ms:4000,end_ms:8000,asset_id}));
  assert.throws(()=>captionsForReviewedInterval({words:[{word:'<b>',startMs:4000,endMs:4500}],start_ms:4000,end_ms:8000,asset_id}));
});
function translationFixture(captions,patch={},texts){
  const translation={version:'feature7_caption_translation_review_v1',review_id:'review1',shop_id,job_id,asset_id,
    transcript_sha256,source_srt_sha256:captions.sha256,target_language:'hi',
    target_texts:texts??captions.cues.map(()=>'नमस्ते दोस्तों'),translator:'human',issued_at_ms:now_ms,expires_at_ms:now_ms+60000,...patch};
  return {translation,trusted_translation_sha256:sha(translation),captions,shop_id,job_id,asset_id,transcript_sha256,now_ms};
}
test('reviewed translation keeps source timing and writes target SRT',()=>{
  const captions=captionsForReviewedInterval({words:[{word:'hello',startMs:4000,endMs:4500},{word:'friends.',startMs:4500,endMs:5000}],start_ms:4000,end_ms:8000,asset_id});
  const t=translatedCaptions(translationFixture(captions));
  assert.equal(t.language,'hi');assert.equal(t.burnable,true);
  assert.deepEqual(t.cues.map(c=>[c.start_ms,c.end_ms]),captions.cues.map(c=>[c.start_ms,c.end_ms]));
  assert.match(t.srt,/00:00:00,000 --> 00:00:01,000\nनमस्ते दोस्तों\n/);
  assert.equal(translatedCaptions(translationFixture(captions,{target_language:'ta'},['வணக்கம்'])).burnable,false);
});
test('translation refused when stale, foreign, expired, miscounted, unsafe or tampered',()=>{
  const captions=captionsForReviewedInterval({words:[{word:'hello.',startMs:4000,endMs:4500}],start_ms:4000,end_ms:8000,asset_id});
  for(const [patch,texts] of [[{source_srt_sha256:'9'.repeat(64)}],[{shop_id:'foreign'}],[{expires_at_ms:now_ms-1}],
    [{},['a','b']],[{},['{\\fs90}x']],[{},['<b>x']],[{target_language:'fr'}],[{translator:'paid_api'}]])
    assert.throws(()=>translatedCaptions(translationFixture(captions,patch,texts)));
  const i=translationFixture(captions);i.translation.target_texts=['changed'];
  assert.throws(()=>translatedCaptions(i));
});
const run=(cmd,args,encoding)=>{const p=spawnSync(cmd,args,{encoding,timeout:45000,maxBuffer:2*1024*1024});
  assert.equal(p.status,0,String(p.stderr));return p.stdout;};

test('real signed highlight -> independently reviewed single clip -> pinned Kajiyama output',()=>{
  // Integration runner sets all four paths only after checking exact upstream
  // commits. Never synthesize success or skip this CI integration silently.
  const {RG_PREVIEW_PYTHON:python,RG_PREVIEW_CLI:cli,RG_PREVIEW_ENGINE:engine_root,RG_PREVIEW_FFPROBE:ffprobe}=process.env;
  assert.ok(python&&cli&&engine_root&&ffprobe,'Pinned qualification runtime required');
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'rg-reviewed-preview-'));
  try{
    const root=path.join(temp,'source'),preview_root=path.join(temp,'preview');fs.mkdirSync(root);fs.mkdirSync(preview_root);
    const relative_path='source.mp4',source=path.join(root,relative_path);
    // Distinct colors and tones prove the selected middle window, not merely duration.
    const inputs=[];
    for(const [color,freq] of [['red',440],['blue',880],['green',660]]){
      const p=path.join(temp,color+'.mp4');inputs.push(p);
      run('ffmpeg',['-v','error','-nostdin','-f','lavfi','-i','color='+color+':s=320x240:r=24:d=4',
        '-f','lavfi','-i','sine=frequency='+freq+':sample_rate=48000:duration=4','-c:v','libx264','-threads','2',
        '-pix_fmt','yuv420p','-c:a','aac','-shortest',p]);
    }
    run('ffmpeg',['-v','error','-nostdin',...inputs.flatMap(p=>['-i',p]),'-filter_complex',
      '[0:v][0:a][1:v][1:a][2:v][2:a]concat=n=3:v=1:a=1[v][a]','-map','[v]','-map','[a]',
      '-c:v','libx264','-threads','2','-c:a','aac','-pix_fmt','yuv420p',source]);
    const expected_sha256=crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex');
    const words=Array.from({length:24},(_,i)=>({word:i%8===7?'finish.':['red','blue','green'][Math.floor(i/8)],start:i*.5,end:i%8===7?(i+1)*.5:i*.5+.45}));
    const whisperx_json={segments:[{words}]};
    const normalized=normalizeWhisperx({asset_id,shop_id,source_sha256:expected_sha256,source_duration_seconds:12,transcript:whisperx_json});
    const asr_key=crypto.randomBytes(32),expected_asr_model_id='synthetic-fixture',now_ms=Date.now();
    const asr_evidence=sealTranscriptEvidence({key:asr_key,now_ms,data:{shop_id,asset_id,job_id,
      source_sha256:expected_sha256,transcript_sha256:normalized.transcript_sha256,model_id:expected_asr_model_id,
      issued_at_ms:now_ms,expires_at_ms:now_ms+600000}});
    const grant={shop_id,asset_id,issued_by:'trusted_server',source:'retailer_upload',active:true,rights_status:'APPROVED',
      media_type:'video',mime_type:'video/mp4',relative_path,sha256:expected_sha256,has_audio:true};
    const scope={shop_id,asset_id,job_id,root,relative_path,grant,expected_sha256,whisperx_json,
      asr_key,asr_evidence,expected_asr_model_id,now_ms,enabled:true,min_seconds:4,max_seconds:4,max_clips:3};
    const advisory=proposeVerifiedHighlights(scope);
    assert.ok(advisory.candidates.some(c=>c.start_ms===4000&&c.end_ms===8000));
    const review={version:'feature7_highlight_preview_review_v1',decision:'APPROVED_PREVIEW_ONLY',
      review_id:'synthetic-review',shop_id,job_id,asset_id,source_sha256:expected_sha256,
      transcript_sha256:advisory.transcript_sha256,advisory_sha256:advisory.advisory_sha256,start_ms:4000,end_ms:8000,
      crop_mode:'CENTER_CROP_9_16_ACCEPTED',issued_at_ms:now_ms,expires_at_ms:now_ms+600000};
    // Synthetic independent review fixture only; never a real customer approval.
    const input={...scope,advisory,review,trusted_review_sha256:sha(review),preview_root,python,cli,engine_root,ffprobe,
      execution:'github_standard_public_cpu'};
    assert.throws(()=>renderReviewedHighlightPreview({...input,grant:{...grant,active:false}}));
    assert.deepEqual(fs.readdirSync(preview_root),[]);
    const result=renderReviewedHighlightPreview(input);
    assert.equal(result.status,'PRIVATE_PREVIEW_ONLY');assert.equal(result.publishable,false);
    assert.equal(result.output_probe.width,1080);assert.equal(result.output_probe.height,1920);
    const pixels=run('ffmpeg',['-v','error','-ss','1','-i',result.file_path,'-frames:v','1','-vf','scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-']);
    assert.ok(pixels[2]>180&&pixels[0]<60&&pixels[1]<60,'middle blue scene not selected');
    const pcm=run('ffmpeg',['-v','error','-ss','1','-i',result.file_path,'-t','0.5','-vn','-ac','1','-ar','48000','-f','s16le','-']);
    let crossings=0,prior=pcm.readInt16LE(0);for(let i=2;i<pcm.length;i+=2){let v=pcm.readInt16LE(i);if((v<0)!==(prior<0))crossings++;prior=v;}
    const frequency=crossings*48000/pcm.length;
    assert.ok(Math.abs(frequency-880)<50,'original middle tone not preserved');
    assert.equal(crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex'),expected_sha256);
    // OSS-06: reviewer chose face tracking, the synthetic source has no face -> refused, no centre fallback.
    assert.ok(process.env.RG_FACE_MODEL,'Pinned face model required');
    const faceReview={...review,review_id:'face-review',crop_mode:'FACE_TRACK_9_16_ACCEPTED'};
    const beforeFace=fs.readdirSync(preview_root).sort();
    assert.throws(()=>renderReviewedHighlightPreview({...input,review:faceReview,trusted_review_sha256:sha(faceReview)}),
      /choose centre crop explicitly|Pinned face model/);
    assert.throws(()=>renderReviewedHighlightPreview({...input,review:faceReview,trusted_review_sha256:sha(faceReview),
      face_model:process.env.RG_FACE_MODEL}),/choose centre crop explicitly/);
    assert.deepEqual(fs.readdirSync(preview_root).sort(),beforeFace);
    const first={...review,review_id:'first',start_ms:0,end_ms:4000};
    const third={...review,review_id:'third',start_ms:8000,end_ms:12000};
    const selections=[first,third].map(review=>({review,trusted_review_sha256:sha(review)}));
    const batchInput={...input,selections};
    assert.throws(()=>prepareReviewedBatch({...batchInput,selections:[selections[0],selections[0]]}));
    assert.throws(()=>prepareReviewedBatch({...batchInput,whisperx_json:{segments:[{words:[{word:'forged',start:0,end:1}]}]}}));
    const beforeBatch=fs.readdirSync(preview_root).sort();
    assert.throws(()=>renderReviewedShortsBatch({...batchInput,grant:{...grant,active:false}}));
    assert.deepEqual(fs.readdirSync(preview_root).sort(),beforeBatch);
    assert.throws(()=>renderReviewedShortsBatch({...batchInput,cli:'/bin/false'}));
    assert.deepEqual(fs.readdirSync(preview_root).sort(),beforeBatch);
    const batch=renderReviewedShortsBatch(batchInput);
    assert.equal(batch.clips.length,2);assert.equal(batch.publishable,false);
    assert.equal(fs.readdirSync(batch.private_directory).length,5);
    for(const [i,c] of batch.clips.entries()){
      const media=path.join(batch.private_directory,c.media),srt=fs.readFileSync(path.join(batch.private_directory,c.subtitles),'utf8');
      assert.match(srt,/00:00:00,000 --> /);
      assert.ok(c.subtitle_count>0);
      assert.match(srt,i===0?/\bred\b/:/\bgreen\b/);
      assert.doesNotMatch(srt,i===0?/\b(?:blue|green)\b/:/\b(?:red|blue)\b/);
      const subtitleProbe=run('ffprobe',['-v','error','-show_streams','-of','json',path.join(batch.private_directory,c.subtitles)],'utf8');
      assert.equal(JSON.parse(subtitleProbe).streams[0].codec_name,'subrip');
      assert.equal(c.subtitle_sha256,crypto.createHash('sha256').update(srt).digest('hex'));
      const pcm=run('ffmpeg',['-v','error','-ss','1','-i',media,'-t','0.5','-vn','-ac','1','-ar','48000','-f','s16le','-']);
      let n=0,prior=pcm.readInt16LE(0);for(let k=2;k<pcm.length;k+=2){const v=pcm.readInt16LE(k);if((v<0)!==(prior<0))n++;prior=v;}
      const f=n*48000/pcm.length;assert.ok(Math.abs(f-[440,660][i])<50,'Wrong source audio in batch');
      assert.equal(c.output_probe.width,1080);assert.equal(c.output_probe.height,1920);
      assert.ok(Math.abs(c.output_probe.duration_seconds-4)<.25);
    }
    assert.equal(crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex'),expected_sha256);
    // OSS-05: same reviewed batch with burned-in caption previews next to the clean clips and SRTs.
    assert.ok(process.env.RG_CAPTION_FONTS,'Caption font directory required');
    // OSS-09: a human-reviewed Hindi translation for the first clip only.
    const firstCaptions=prepareReviewedBatch(batchInput)[0].captions;
    const translation={version:'feature7_caption_translation_review_v1',review_id:'first',shop_id,job_id,asset_id,
      transcript_sha256:advisory.transcript_sha256,source_srt_sha256:firstCaptions.sha256,target_language:'hi',
      target_texts:firstCaptions.cues.map((_,k)=>k%2?'लाल रंग':'नमस्ते'),translator:'human',
      issued_at_ms:now_ms,expires_at_ms:now_ms+600000};
    const translations=[{translation,trusted_translation_sha256:sha(translation)}];
    assert.throws(()=>prepareReviewedBatch({...batchInput,translations:[{...translations[0],trusted_translation_sha256:'0'.repeat(64)}]}));
    const burnedBatch=renderReviewedShortsBatch({...batchInput,translations,caption_burn:{fontsdir:process.env.RG_CAPTION_FONTS}});
    assert.equal(burnedBatch.subtitles,'BURNED_PREVIEW_AND_SRT_SIDECAR_REVIEW_REQUIRED');
    assert.equal(fs.readdirSync(burnedBatch.private_directory).length,9);
    const tr=burnedBatch.clips[0].translated;
    assert.equal(tr.language,'hi');assert.equal(burnedBatch.clips[1].translated,null);
    assert.match(fs.readFileSync(path.join(burnedBatch.private_directory,tr.subtitles),'utf8'),/नमस्ते/);
    assert.equal(tr.burned.media,'clip-01.hi.captioned.mp4');assert.equal(tr.burned.probe.height,1920);
    for(const c of burnedBatch.clips){
      const file=path.join(burnedBatch.private_directory,c.burned.media);
      assert.equal(c.burned.sha256,crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'));
      assert.equal(c.burned.probe.width,1080);assert.equal(c.burned.probe.height,1920);
      const clean=run('ffmpeg',['-v','error','-ss','0.3','-i',path.join(burnedBatch.private_directory,c.media),'-frames:v','1','-vf','scale=270:480','-pix_fmt','gray','-f','rawvideo','-']);
      const burned=run('ffmpeg',['-v','error','-ss','0.3','-i',file,'-frames:v','1','-vf','scale=270:480','-pix_fmt','gray','-f','rawvideo','-']);
      let changed=0;for(let k=270*264;k<270*360;k++)if(Math.abs(burned[k]-clean[k])>60)changed++;
      assert.ok(changed>20,'burned caption not visible in caption band');
    }
    console.log(JSON.stringify({status:'PASS',engine:'reviewed_shorts_batch_burned_captions',synthetic:true,
      clips:burnedBatch.clips.map(c=>c.burned),paid_model_calls:0}));
    console.log(JSON.stringify({status:'PASS',engine:'reviewed_shorts_batch',synthetic:true,clips:batch.clips,paid_model_calls:0}));
    console.log(JSON.stringify({status:'PASS',engine:'reviewed_highlight_preview',synthetic:true,
      selected_ms:[4000,8000],audio_hz:frequency,proof:result.output_probe,paid_model_calls:0}));
  }finally{fs.rmSync(temp,{recursive:true,force:true});}
});
