/**
 * Review-bound local highlight preview (experimental CPU only).
 * The caller MUST be a trusted server, with a current grant and a separately
 * persisted human review digest. This module cannot approve its own suggestions.
 * No public endpoint, tenant auth, DB write, credit settlement or publication.
 * Private immutable staging and whole-container no-egress/kill are required
 * before hosted use; subprocess timeouts alone are not a sandbox.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {verifyPrivateVideo,resolveApprovedLocalVideo} from './media_preflight.mjs';

export class HighlightPreviewError extends Error {}
const check=(ok,msg)=>{if(!ok)throw new HighlightPreviewError(msg);};
const digest=o=>crypto.createHash('sha256').update(JSON.stringify(o)).digest('hex');
const hashFile=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const SHA=/^[a-f0-9]{64}$/;
const KEY=/^[A-Za-z0-9_-]{1,80}$/;
const MAX_BYTES=50*1024*1024;
// Reviewer picks one explicitly; a face-track failure never falls back to centre.
const CROP_MODES=['CENTER_CROP_9_16_ACCEPTED','FACE_TRACK_9_16_ACCEPTED'];
const exact=(o,keys)=>o&&typeof o==='object'&&!Array.isArray(o)&&
  Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));
const driver=fileURLToPath(new URL('../highlight_preview_driver.py',import.meta.url));

export function validateReviewedHighlight({advisory,review,trusted_review_sha256,shop_id,job_id,asset_id,
  expected_sha256,now_ms=Date.now(),execution,enabled=false}={}){
  check(enabled===true&&['local_cpu','github_standard_public_cpu'].includes(execution),
    'Explicit approved CPU preview required');
  check([shop_id,job_id,asset_id].every(x=>typeof x==='string'&&KEY.test(x))&&
    typeof expected_sha256==='string'&&SHA.test(expected_sha256),'Trusted source identity required');
  check(advisory&&typeof advisory==='object'&&!Array.isArray(advisory),'Missing advisory');
  const {advisory_sha256,...body}=advisory;
  check(typeof advisory_sha256==='string'&&SHA.test(advisory_sha256)&&digest(body)===advisory_sha256&&
    body.version==='feature7_highlight_advisory_v1'&&body.status==='NEEDS_REVIEW'&&body.approved===false&&
    body.renderable===false&&body.preserve_original_audio===true&&body.paid_model_calls===0&&
    body.shop_id===shop_id&&body.job_id===job_id&&body.asset_id===asset_id&&body.source_sha256===expected_sha256&&
    SHA.test(body.transcript_sha256??'')&&Number.isSafeInteger(body.source_duration_ms)&&
    body.source_duration_ms>0&&body.source_duration_ms<=600000,'Invalid or foreign advisory');
  check(exact(review,['version','decision','review_id','shop_id','job_id','asset_id','source_sha256',
    'transcript_sha256','advisory_sha256','start_ms','end_ms','crop_mode','issued_at_ms','expires_at_ms'])&&
    typeof trusted_review_sha256==='string'&&SHA.test(trusted_review_sha256)&&digest(review)===trusted_review_sha256,
    'Independently persisted review digest required');
  check(review.version==='feature7_highlight_preview_review_v1'&&review.decision==='APPROVED_PREVIEW_ONLY'&&
    typeof review.review_id==='string'&&KEY.test(review.review_id)&&
    review.shop_id===shop_id&&review.job_id===job_id&&review.asset_id===asset_id&&
    review.source_sha256===expected_sha256&&review.transcript_sha256===body.transcript_sha256&&
    review.advisory_sha256===advisory_sha256&&CROP_MODES.includes(review.crop_mode),
    'Review scope or explicit crop consent mismatch');
  check([now_ms,review.issued_at_ms,review.expires_at_ms].every(Number.isSafeInteger)&&
    review.issued_at_ms>=0&&review.issued_at_ms<=now_ms&&now_ms<=review.expires_at_ms&&
    review.expires_at_ms>review.issued_at_ms&&review.expires_at_ms-review.issued_at_ms<=600000,
    'Expired or invalid preview review');
  check(Number.isSafeInteger(review.start_ms)&&Number.isSafeInteger(review.end_ms)&&review.start_ms>=0&&
    review.end_ms<=body.source_duration_ms&&review.end_ms-review.start_ms>=4000&&review.end_ms-review.start_ms<=60000,
    'Invalid reviewed interval');
  check(Array.isArray(body.candidates)&&body.candidates.length>=1&&body.candidates.length<=10&&
    body.candidates.filter(c=>c&&c.start_ms===review.start_ms&&c.end_ms===review.end_ms).length===1,
    'Selected interval is not an exact reviewed recommendation');
  return Object.freeze({asset_id,start:review.start_ms/1000,end:review.end_ms/1000,crop_mode:review.crop_mode});
}

export function renderReviewedHighlightPreview(input={}){
  const clip=validateReviewedHighlight(input);
  const {shop_id,job_id,asset_id,grant,root,relative_path,expected_sha256,preview_root,
    python,cli,engine_root,ffprobe,execution,face_model=null}=input;
  const source={shop_id,asset_id,grant,root,relative_path,expected_sha256};
  const before=verifyPrivateVideo(source);
  check(before.has_audio&&grant.has_audio===true&&before.bytes<=MAX_BYTES&&
    Math.round(before.duration_seconds*1000)===input.advisory.source_duration_ms,
    'Current source does not match reviewed preview');
  check([preview_root,python,cli,engine_root,ffprobe].every(p=>typeof p==='string'&&path.isAbsolute(p)),
    'Trusted absolute runtime configuration required');
  check(fs.lstatSync(preview_root).isDirectory()&&!fs.lstatSync(preview_root).isSymbolicLink(),
    'Private preview directory required');
  const destination=fs.realpathSync(preview_root);
  check(destination!==fs.realpathSync(root)&&!destination.startsWith(fs.realpathSync(root)+path.sep),
    'Preview output must be separate from original media');
  const work=fs.mkdtempSync(path.join(destination,'highlight-'));
  try{
    fs.mkdirSync(path.join(work,'in'),{mode:0o700});
    fs.mkdirSync(path.join(work,'out'),{mode:0o700});
    const staged=path.join(work,'in',asset_id+'.mp4');
    fs.copyFileSync(resolveApprovedLocalVideo({root,relative_path}),staged,fs.constants.COPYFILE_EXCL);
    check(fs.statSync(staged).size===before.bytes&&hashFile(staged)===expected_sha256,'Staged source mismatch');
    const face=clip.crop_mode==='FACE_TRACK_9_16_ACCEPTED';
    check(!face||(typeof face_model==='string'&&path.isAbsolute(face_model)),'Pinned face model path required');
    const payload={workspace:work,asset_id,source_sha256:expected_sha256,
      clip:{asset_id:clip.asset_id,start:clip.start,end:clip.end},crop_mode:clip.crop_mode,face_model,
      job_id,cli,engine_root,ffprobe,execution};
    const outcome=spawnSync(python,['-I',driver],{cwd:work,input:JSON.stringify(payload),encoding:'utf8',
      timeout:360000,maxBuffer:1024*1024,
      env:{PATH:'/usr/bin:/bin',HOME:work,TMPDIR:work,LANG:'C.UTF-8',LC_ALL:'C.UTF-8',
        OMP_NUM_THREADS:'2',OPENBLAS_NUM_THREADS:'2',CUDA_VISIBLE_DEVICES:''}});
    check(!outcome.error&&outcome.status===0,'CPU preview failed: '+String(outcome.stderr??'').slice(-1200));
    const report=JSON.parse(outcome.stdout);
    const out=path.join(work,'out','final.mp4'),st=fs.lstatSync(out),p=report.output_probe;
    check(report.backend===(face?'yunet_ffmpeg_face_track':'kajiyama_local_evaluation')&&report.file_path===out&&
      st.isFile()&&!st.isSymbolicLink()&&st.nlink===1&&st.size>0&&st.size<=MAX_BYTES&&p&&
      p.bytes===st.size&&p.sha256===hashFile(out)&&p.width===1080&&p.height===1920&&p.fps===24&&
      p.video_codec==='h264'&&p.audio_codec==='aac'&&Math.abs(p.duration_seconds-(clip.end-clip.start))<=.25,
      'Invalid preview media proof');
    check(hashFile(staged)===expected_sha256&&verifyPrivateVideo(source).sha256===expected_sha256,
      'Source changed during preview');
    return {status:'PRIVATE_PREVIEW_ONLY',file_path:out,output_probe:p,review_sha256:input.trusted_review_sha256,
      advisory_sha256:input.advisory.advisory_sha256,source_sha256:expected_sha256,
      start_ms:input.review.start_ms,end_ms:input.review.end_ms,paid_model_calls:0,
      crop_mode:clip.crop_mode,face_track:face?report.plan:null,publishable:false,final_render:false};
  }catch(e){
    fs.rmSync(work,{recursive:true,force:true});
    throw e;
  }
}
