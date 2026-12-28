/**
 * "Shorts from my video" (OFF by default): inside the existing F7 auto-edit job,
 * after the verified CPU transcript, pick up to 3 highlight windows (OSS-03) and
 * render each as a PRIVATE 9:16 preview: follow the face (OSS-06) or a labelled
 * centre/fit crop, captions burned from the reviewed transcript words (OSS-05)
 * plus an SRT. Nothing is published, charged or approved here; the retailer
 * keeps or discards each preview before any download.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {proposeVerifiedHighlights} from './highlight_advisory.mjs';
import {normalizeWhisperx} from './transcript_adapter.mjs';
import {captionsForReviewedInterval} from './highlight_batch.mjs';
import {burnReviewedCaptions} from './caption_burn.mjs';

export class ShortsError extends Error {}
const need=(ok,msg)=>{if(!ok)throw new ShortsError(msg);};
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const FRAMER=fileURLToPath(new URL('../face_framing.py',import.meta.url));
export const MAX_SHORTS=3;

/** cfg: {out_dir, python, face_model, fontsdir, ffmpeg, ffprobe} — trusted worker paths. */
export function produceShorts({scope,cfg,frame=framePreview}){
  need(cfg&&['out_dir','python','face_model','fontsdir','ffprobe'].every(k=>typeof cfg[k]==='string'&&path.isAbsolute(cfg[k])),
    'Trusted Shorts runtime required');
  const st=fs.lstatSync(cfg.out_dir);
  need(st.isDirectory()&&!st.isSymbolicLink()&&fs.readdirSync(cfg.out_dir).length===0,'Empty private output dir required');
  const advisory=proposeVerifiedHighlights({...scope,enabled:true,min_seconds:8,max_seconds:30,max_clips:MAX_SHORTS});
  const words=normalizeWhisperx({asset_id:scope.asset_id,shop_id:scope.shop_id,source_sha256:scope.expected_sha256,
    source_duration_seconds:advisory.source_duration_ms/1000,transcript:scope.whisperx_json}).words;
  const source=path.join(scope.root,scope.relative_path);
  const shorts=[];
  for(const [i,c] of advisory.candidates.slice(0,MAX_SHORTS).entries()){
    const name='short-'+String(i+1).padStart(2,'0');
    const framed=frame({source,start_ms:c.start_ms,end_ms:c.end_ms,out:path.join(cfg.out_dir,name+'.mp4'),cfg});
    const captions=captionsForReviewedInterval({words,start_ms:c.start_ms,end_ms:c.end_ms,asset_id:scope.asset_id});
    fs.writeFileSync(path.join(cfg.out_dir,name+'.srt'),captions.srt,{flag:'wx',mode:0o600});
    let media=name+'.mp4',burned=false;
    try{
      media=burnReviewedCaptions({work:cfg.out_dir,media:name+'.mp4',cues:captions.cues,fontsdir:cfg.fontsdir,
        ffmpeg:cfg.ffmpeg,ffprobe:cfg.ffprobe}).media;
      burned=true;
    }catch(e){
      // Unsupported script: keep the clean clip; the SRT still carries the words.
      if(!/not supported for burn-in/.test(e.message))throw e;
    }
    const bytes=fs.readFileSync(path.join(cfg.out_dir,media));
    shorts.push({index:i+1,start_ms:c.start_ms,end_ms:c.end_ms,score:c.score,crop_mode:framed.crop_mode,
      media,media_sha256:sha(bytes),media_bytes:bytes.length,subtitles:name+'.srt',subtitle_sha256:captions.sha256,
      captions_burned:burned});
  }
  need(shorts.length>0,'no_highlight_found');
  return {version:'feature7_shorts_v1',status:'PRIVATE_PREVIEW_ONLY',advisory_sha256:advisory.advisory_sha256,
    source_sha256:scope.expected_sha256,shorts,paid_model_calls:0,publishable:false};
}

function framePreview({source,start_ms,end_ms,out,cfg}){
  const ffmpeg=cfg.ffmpeg||path.join(path.dirname(cfg.ffprobe),'ffmpeg');
  const r=spawnSync(cfg.python,['-I',FRAMER],{input:JSON.stringify({source,start_ms,end_ms,model_path:cfg.face_model,
    out,ffmpeg,ffprobe:cfg.ffprobe}),encoding:'utf8',timeout:360000,maxBuffer:1024*1024,cwd:cfg.out_dir,
    env:{PATH:'/usr/local/bin:/usr/bin:/bin',HOME:cfg.out_dir,TMPDIR:cfg.out_dir,LANG:'C.UTF-8',
      OMP_NUM_THREADS:'2',OPENBLAS_NUM_THREADS:'2',CUDA_VISIBLE_DEVICES:''}});
  need(r.status===0,'framing_failed');
  const out_=JSON.parse(r.stdout);
  need(['FACE_TRACK','CENTER','FIT'].includes(out_.crop_mode),'framing_failed');
  return out_;
}
