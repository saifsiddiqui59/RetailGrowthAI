/**
 * Server-only audio derivation for the reviewed fullscreen B-roll projection.
 * Reuse the existing immutable media snapshot and PCM inspector. Return
 * bytes for a separate authenticated registration transaction, NOT approval.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {withVerifiedPrivateVideoSnapshots} from './private_media_snapshot.mjs';
import {verifyPrivateVideo,resolveApprovedLocalVideo} from './media_preflight.mjs';
import {inspectOriginalPrivatePCM16Wav} from './original_wav_cpu.mjs';

const ID=/^[A-Za-z0-9_-]{1,120}$/;
const SHA=/^[a-f0-9]{64}$/;
const need=(ok,msg)=>{if(!ok)throw new Error(msg);};
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');

export function derivePrivateBrollAudio({review,root,relative_path,source_sha256,
  job_id,rights_revision,read_current_source}={}){
  const extraction=review?.original_audio_extraction;
  need(review?.version==='feature7_fullscreen_broll_review_v1'&&
    review.approved===false&&review.renderable===false&&
    review.requires_verified_original_audio_registration===true&&
    review.requires_authoritative_db_persistence===true&&
    [review.shop_id,review.campaign_id,extraction?.asset_id,job_id,rights_revision]
      .every(x=>typeof x==='string'&&ID.test(x))&&
    [review.original_draft_sha256,review.proposed_draft_sha256,source_sha256]
      .every(x=>typeof x==='string'&&SHA.test(x))&&
    Number.isInteger(extraction.start_ms)&&extraction.start_ms>=0&&
    extraction.start_ms<=600000&&[15000,30000,60000].includes(extraction.duration_ms)&&
    typeof read_current_source==='function',
    'Current trusted B-roll review, source identity and lease required');
  const scope=Object.freeze({shop_id:review.shop_id,campaign_id:review.campaign_id,
    asset_id:extraction.asset_id,job_id,original_draft_sha256:review.original_draft_sha256,
    proposed_draft_sha256:review.proposed_draft_sha256});
  const start=extraction.start_ms,duration=extraction.duration_ms;
  function current(){
    const a=read_current_source(scope);
    need(a&&Object.keys(scope).every(k=>a[k]===scope[k])&&
      a.rights_revision===rights_revision&&a.active_membership===true&&
      ['OWNER','EDITOR'].includes(a.role)&&a.job_lease_current===true&&
      a.revoked_at===null&&a.private_root===root&&a.relative_path===relative_path&&
      a.sha256===source_sha256&&a.start_ms===start&&a.duration_ms===duration&&
      a.issued_by==='trusted_server'&&a.source==='retailer_upload'&&
      a.active===true&&a.rights_status==='APPROVED'&&
      a.media_type==='video'&&a.mime_type==='video/mp4',
      'Source rights or review revision changed');
    return {...a};
  }
  const grant=current();
  const item={asset_id:scope.asset_id,relative_path,expected_sha256:source_sha256,grant};
  const work=fs.mkdtempSync(path.join(os.tmpdir(),'rg-f7-broll-audio-'));
  fs.chmodSync(work,0o700);
  try{
    const result=withVerifiedPrivateVideoSnapshots({shop_id:scope.shop_id,root,
      media:[item],analyze:scratch=>{
        const info=verifyPrivateVideo({shop_id:scope.shop_id,asset_id:scope.asset_id,
          grant,root:scratch,relative_path,expected_sha256:source_sha256});
        need(info.has_audio&&start+duration<=Math.round(info.duration_seconds*1000),
          'Missing or too-short original audio source');
        const src=resolveApprovedLocalVideo({root:scratch,relative_path});
        const wav=path.join(work,'derived.wav');
        const p=spawnSync('ffmpeg',['-nostdin','-v','error','-n','-f','mov',
          '-protocol_whitelist','file','-enable_drefs','0','-use_absolute_path','0',
          '-ss',String(start/1000),'-i',src,'-t',String(duration/1000),
          '-map','0:a:0','-vn','-ac','1','-ar','48000','-c:a','pcm_s16le',wav],
          {timeout:45000,killSignal:'SIGKILL',maxBuffer:128*1024,stdio:['ignore','pipe','pipe']});
        need(!p.error&&p.status===0,'Private CPU audio extraction failed');
        const st=fs.lstatSync(wav);
        need(st.isFile()&&!st.isSymbolicLink()&&st.size<=6000000,'Unsafe derived WAV');
        const expected=hash(fs.readFileSync(wav));
        const inspected=inspectOriginalPrivatePCM16Wav({root:work,
          relative_path:'derived.wav',expected_sha256:expected});
        need(inspected.duration_seconds===duration/1000,
          'Derived audio clock differs from review');
        return {bytes:inspected.raw_source_bytes,sha256:expected};
      }});
    current();
    return {bytes:result.bytes,receipt:Object.freeze({version:'feature7_broll_audio_derivation_v1',
      ...scope,rights_revision,source_sha256,derived_audio_sha256:result.sha256,
      start_ms:start,duration_ms:duration,mime_type:'audio/wav',
      requires_authoritative_registration:true,approved:false,renderable:false})};
  }finally{fs.rmSync(work,{recursive:true,force:true,maxRetries:2});}
}
