import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {produceShorts} from '../../video-engine/feature7/shorts_producer.mjs';
import {normalizeWhisperx} from '../../video-engine/feature7/transcript_adapter.mjs';
import {sealTranscriptEvidence} from '../../video-engine/feature7/transcript_evidence.mjs';

const shop_id='testshop',job_id='testjob',asset_id='clip';
const run=args=>{const p=spawnSync('ffmpeg',['-v','error','-nostdin','-y',...args],{timeout:120000});assert.equal(p.status,0,String(p.stderr));};

test('refuses untrusted runtime paths before touching media',()=>{
  assert.throws(()=>produceShorts({scope:{},cfg:{out_dir:'relative'}}),/Trusted Shorts runtime/);
});

test('actual private Shorts: highlights -> framed 9:16 previews with burned captions and SRT',()=>{
  const {RG_PREVIEW_PYTHON:python,RG_FACE_MODEL:face_model,RG_CAPTION_FONTS:fontsdir,RG_PREVIEW_FFPROBE:ffprobe}=process.env;
  assert.ok(python&&face_model&&fontsdir&&ffprobe,'Qualification runtime required (never skipped silently)');
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'rg-shorts-'));
  try{
    const root=path.join(temp,'src'),out_dir=path.join(temp,'out');fs.mkdirSync(root);fs.mkdirSync(out_dir);
    const parts=[];
    for(const [c,f] of [['red',440],['blue',880],['green',660]]){
      const p=path.join(temp,c+'.mp4');parts.push(p);
      run(['-f','lavfi','-i','color='+c+':s=640x360:r=24:d=10','-f','lavfi','-i','sine=frequency='+f+':sample_rate=48000:duration=10',
        '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest',p]);
    }
    const relative_path='source.mp4',source=path.join(root,relative_path);
    run([...parts.flatMap(p=>['-i',p]),'-filter_complex','[0:v][0:a][1:v][1:a][2:v][2:a]concat=n=3:v=1:a=1[v][a]',
      '-map','[v]','-map','[a]','-c:v','libx264','-c:a','aac','-pix_fmt','yuv420p',source]);
    const expected_sha256=crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex');
    // Two sentences per 10 s segment, English then Hindi, so captions use both fonts.
    const words=[];
    for(let s=0;s<3;s++)for(let k=0;k<16;k++){
      const t=s*10+k*.6;words.push({word:k===7||k===15?'सेल.':(k%2?'new':'offer'),start:t,end:t+.5});
    }
    const whisperx_json={segments:[{words}]};
    const n=normalizeWhisperx({asset_id,shop_id,source_sha256:expected_sha256,source_duration_seconds:30,transcript:whisperx_json});
    const asr_key=crypto.randomBytes(32),now_ms=Date.now(),expected_asr_model_id='synthetic-fixture';
    const asr_evidence=sealTranscriptEvidence({key:asr_key,now_ms,data:{shop_id,asset_id,job_id,source_sha256:expected_sha256,
      transcript_sha256:n.transcript_sha256,model_id:expected_asr_model_id,issued_at_ms:now_ms,expires_at_ms:now_ms+300000}});
    const grant={shop_id,asset_id,issued_by:'trusted_server',source:'retailer_upload',active:true,rights_status:'APPROVED',
      media_type:'video',mime_type:'video/mp4',relative_path,sha256:expected_sha256,has_audio:true};
    const r=produceShorts({scope:{shop_id,job_id,asset_id,root,relative_path,grant,expected_sha256,whisperx_json,
      asr_evidence,asr_key,expected_asr_model_id,now_ms},cfg:{out_dir,python,face_model,fontsdir,ffprobe}});
    assert.equal(r.publishable,false);assert.equal(r.paid_model_calls,0);
    assert.ok(r.shorts.length>=1&&r.shorts.length<=3);
    for(const s of r.shorts){
      assert.equal(s.crop_mode,'CENTER','no face in fixture: labelled centre crop');
      assert.equal(s.captions_burned,true);
      const file=path.join(out_dir,s.media);
      assert.equal(crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'),s.media_sha256);
      const probe=JSON.parse(spawnSync(ffprobe,['-v','error','-show_streams','-of','json',file],{encoding:'utf8'}).stdout);
      const v=probe.streams.find(x=>x.codec_type==='video');
      assert.equal(v.width,1080);assert.equal(v.height,1920);
      assert.match(fs.readFileSync(path.join(out_dir,s.subtitles),'utf8'),/00:00:00,000 --> /);
    }
    assert.equal(crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex'),expected_sha256);
    console.log(JSON.stringify({status:'PASS',engine:'feature7_shorts_producer',synthetic:true,shorts:r.shorts}));
  }finally{fs.rmSync(temp,{recursive:true,force:true});}
});
