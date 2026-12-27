/**
 * Review-bound independent Shorts previews and transcript-derived SRT sidecars.
 * Local lab only: server-owned grant, review digests, immutable private media,
 * and trusted runtime paths are prerequisites. No publication or billing.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {validateReviewedHighlight,renderReviewedHighlightPreview} from './highlight_preview.mjs';
import {normalizeWhisperx} from './transcript_adapter.mjs';
import {verifyTranscriptEvidence} from './transcript_evidence.mjs';
import {verifyPrivateVideo} from './media_preflight.mjs';
import {buildCaptions} from './autobroll_semantics.mjs';
import {burnReviewedCaptions} from './caption_burn.mjs';

const check=(ok,msg)=>{if(!ok)throw new Error(msg);};
const sha=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const timestamp=ms=>[
  Math.floor(ms/3600000),Math.floor(ms/60000)%60,Math.floor(ms/1000)%60
].map(n=>String(n).padStart(2,'0')).join(':')+','+String(ms%1000).padStart(3,'0');

export function captionsForReviewedInterval({words,start_ms,end_ms,asset_id}){
  check(Array.isArray(words)&&words.length<=3000&&Number.isSafeInteger(start_ms)&&
    Number.isSafeInteger(end_ms)&&start_ms>=0&&end_ms>start_ms&&end_ms<=600000&&
    end_ms-start_ms<=60000,'Invalid caption interval');
  let last=0;
  for(const w of words){
    check(w&&typeof w.word==='string'&&w.word.length>0&&[...w.word].length<=80&&
      !/[\u0000-\u001f\u007f-\u009f<>\u202a-\u202e\u2066-\u2069]/u.test(w.word)&&
      Number.isSafeInteger(w.startMs)&&Number.isSafeInteger(w.endMs)&&w.startMs>=last&&
      w.endMs>w.startMs&&w.endMs<=600000,'Unsafe or unordered caption words');
    last=w.endMs;
  }
  const selected=words.filter(w=>w.startMs<end_ms&&w.endMs>start_ms);
  check(selected.length>0&&selected.every(w=>w.startMs>=start_ms&&w.endMs<=end_ms),
    'Clip cuts through a timed word or contains no speech');
  const cues=buildCaptions(selected,asset_id).map(page=>({
    start_ms:page.startMs-start_ms,end_ms:page.endMs-start_ms,text:page.words.map(w=>w.text).join(' ')
  }));
  check(cues.length>0&&cues.length<=120,'Missing or oversized subtitle track');
  let previous=0;
  for(const cue of cues){
    check(cue.start_ms>=previous&&cue.end_ms>cue.start_ms&&cue.end_ms<=end_ms-start_ms&&
      cue.text.length>0&&cue.text.length<=240&&!/[<>\r\n]/u.test(cue.text),'Invalid caption cue');
    previous=cue.end_ms;
  }
  const srt=cues.map((c,i)=>String(i+1)+'\n'+timestamp(c.start_ms)+' --> '+timestamp(c.end_ms)+'\n'+c.text+'\n').join('\n');
  return {cues,srt,sha256:sha(srt)};
}

// OSS-09: languages whose script caption_burn can draw; others stay SRT-only.
const BURNABLE=new Set(['en','hi','mr']);
const LANGS=new Set(['en','hi','mr','te','ta','bn','kn','gu']);
const TR_FIELDS=['version','review_id','shop_id','job_id','asset_id','transcript_sha256','source_srt_sha256',
  'target_language','target_texts','translator','issued_at_ms','expires_at_ms'];

/**
 * Human-reviewed caption translation for one reviewed clip. Same cue count and
 * timing as the source SRT; text only. `translator` records who drafted it
 * (human or a free local model) — this module never calls a provider.
 */
export function translatedCaptions({translation,trusted_translation_sha256,captions,shop_id,job_id,asset_id,
  transcript_sha256,now_ms=Date.now()}){
  check(translation&&typeof translation==='object'&&Object.keys(translation).length===TR_FIELDS.length&&
    TR_FIELDS.every(k=>Object.hasOwn(translation,k))&&typeof trusted_translation_sha256==='string'&&
    crypto.createHash('sha256').update(JSON.stringify(translation)).digest('hex')===trusted_translation_sha256,
    'Independently persisted translation review required');
  const t=translation;
  check(t.version==='feature7_caption_translation_review_v1'&&t.shop_id===shop_id&&t.job_id===job_id&&
    t.asset_id===asset_id&&t.transcript_sha256===transcript_sha256&&t.source_srt_sha256===captions.sha256&&
    LANGS.has(t.target_language)&&['human','local_model_reviewed'].includes(t.translator),
    'Translation review is foreign, stale or for another clip');
  check([t.issued_at_ms,t.expires_at_ms,now_ms].every(Number.isSafeInteger)&&t.issued_at_ms<=now_ms&&
    now_ms<=t.expires_at_ms&&t.expires_at_ms-t.issued_at_ms<=86400000,'Expired translation review');
  check(Array.isArray(t.target_texts)&&t.target_texts.length===captions.cues.length&&t.target_texts.every(x=>
    typeof x==='string'&&x.length>0&&x.length<=240&&x===x.trim()&&!/[<>\r\n{}\\\u0000-\u001f\u202a-\u202e\u2066-\u2069]/u.test(x)),
    'Translated text must match cue count and be plain text');
  const cues=captions.cues.map((c,i)=>({...c,text:t.target_texts[i]}));
  const srt=cues.map((c,i)=>String(i+1)+'\n'+timestamp(c.start_ms)+' --> '+timestamp(c.end_ms)+'\n'+c.text+'\n').join('\n');
  return {language:t.target_language,cues,srt,sha256:sha(srt),burnable:BURNABLE.has(t.target_language)};
}

export function prepareReviewedBatch(input={}){
  const {selections,advisory,shop_id,job_id,asset_id,expected_sha256,whisperx_json,
    asr_evidence,asr_key,expected_asr_model_id}=input;
  check(Array.isArray(selections)&&selections.length>=1&&selections.length<=3,'One to three independently reviewed clips required');
  check(typeof expected_asr_model_id==='string'&&expected_asr_model_id.length>0,'Pinned ASR model required');
  const now_ms=Date.now();
  const plans=selections.map(s=>{
    check(s&&Object.keys(s).length===2&&Object.hasOwn(s,'review')&&Object.hasOwn(s,'trusted_review_sha256'),'Invalid selection fields');
    const clip=validateReviewedHighlight({...input,...s,now_ms});
    return {...s,clip};
  });
  check(new Set(plans.map(p=>p.review.review_id)).size===plans.length,'Duplicate review');
  const sorted=[...plans].sort((a,b)=>a.clip.start-b.clip.start);
  check(sorted.every((p,i)=>i===0||p.clip.start>=sorted[i-1].clip.end)&&
    plans.reduce((s,p)=>s+p.review.end_ms-p.review.start_ms,0)<=60000,'Overlapping or over-budget batch');
  const transcript=normalizeWhisperx({asset_id,shop_id,source_sha256:expected_sha256,
    source_duration_seconds:advisory.source_duration_ms/1000,transcript:whisperx_json});
  check(transcript.transcript_sha256===advisory.transcript_sha256,'Transcript differs from reviewed advisory');
  verifyTranscriptEvidence({evidence:asr_evidence,key:asr_key,now_ms,expect:{shop_id,job_id,asset_id,
    source_sha256:expected_sha256,transcript_sha256:transcript.transcript_sha256,model_id:expected_asr_model_id}});
  const translations=input.translations??[];
  check(Array.isArray(translations)&&translations.length<=plans.length,'Too many translations');
  const out=plans.map(p=>{
    const captions=captionsForReviewedInterval({words:transcript.words,start_ms:p.review.start_ms,end_ms:p.review.end_ms,asset_id});
    const mine=translations.filter(x=>x?.translation?.review_id===p.review.review_id);
    check(mine.length<=1,'Duplicate translation for clip');
    const translated=mine.length?translatedCaptions({...mine[0],captions,shop_id,job_id,asset_id,
      transcript_sha256:transcript.transcript_sha256,now_ms}):null;
    return {...p,captions,translated};
  });
  check(translations.every(x=>out.some(p=>p.translated&&p.review.review_id===x?.translation?.review_id)),
    'Translation for a clip that is not in this batch');
  return out;
}

export function renderReviewedShortsBatch(input={}){
  const plans=prepareReviewedBatch(input);
  const {preview_root,root,grant,shop_id,asset_id,relative_path,expected_sha256}=input;
  const source={root,grant,shop_id,asset_id,relative_path,expected_sha256};
  verifyPrivateVideo(source);
  check(typeof preview_root==='string'&&path.isAbsolute(preview_root),'Absolute private output root required');
  const st=fs.lstatSync(preview_root);
  check(st.isDirectory()&&!st.isSymbolicLink(),'Private output directory required');
  const base=fs.realpathSync(preview_root),origin=fs.realpathSync(root);
  check(base!==origin&&!base.startsWith(origin+path.sep),'Output cannot be inside original media root');
  const work=fs.mkdtempSync(path.join(base,'shorts-'));
  try{
    const clips=[];
    for(const [index,p] of plans.entries()){
      const result=renderReviewedHighlightPreview({...input,review:p.review,
        trusted_review_sha256:p.trusted_review_sha256,preview_root:work,now_ms:Date.now()});
      check(p.captions.cues.at(-1).end_ms<=Math.floor(result.output_probe.duration_seconds*1000),
        'Rendered video is shorter than reviewed captions');
      const name='clip-'+String(index+1).padStart(2,'0');
      const media=name+'.mp4',subtitles=name+'.srt';
      fs.renameSync(result.file_path,path.join(work,media));
      fs.rmSync(path.dirname(path.dirname(result.file_path)),{recursive:true,force:true});
      fs.writeFileSync(path.join(work,subtitles),p.captions.srt,{flag:'wx',mode:0o600});
      check(sha(fs.readFileSync(path.join(work,media)))===result.output_probe.sha256&&
        sha(fs.readFileSync(path.join(work,subtitles)))===p.captions.sha256,'Output integrity mismatch');
      // Optional OSS-05 burned-in preview; the clean clip and SRT stay the reviewed originals.
      const burned=input.caption_burn?burnReviewedCaptions({work,media,cues:p.captions.cues,
        fontsdir:input.caption_burn.fontsdir,ffmpeg:input.caption_burn.ffmpeg,ffprobe:input.ffprobe}):null;
      let translated=null;
      if(p.translated){
        const lang=p.translated.language,file=name+'.'+lang+'.srt';
        fs.writeFileSync(path.join(work,file),p.translated.srt,{flag:'wx',mode:0o600});
        check(sha(fs.readFileSync(path.join(work,file)))===p.translated.sha256,'Translated subtitle integrity mismatch');
        const burnedT=input.caption_burn&&p.translated.burnable?burnReviewedCaptions({work,media,cues:p.translated.cues,
          fontsdir:input.caption_burn.fontsdir,ffmpeg:input.caption_burn.ffmpeg,ffprobe:input.ffprobe,label:lang}):null;
        translated={language:lang,subtitles:file,subtitle_sha256:p.translated.sha256,burned:burnedT};
      }
      clips.push({media,subtitles,burned,translated,review_sha256:p.trusted_review_sha256,
        start_ms:p.review.start_ms,end_ms:p.review.end_ms,output_probe:result.output_probe,
        subtitle_sha256:p.captions.sha256,subtitle_count:p.captions.cues.length});
    }
    // Recheck all local evidence and review expiry after the complete batch.
    // This is not a live database membership or revocation check.
    prepareReviewedBatch(input);
    verifyPrivateVideo(source);
    const receipt={version:'feature7_private_shorts_batch_v1',status:'PRIVATE_PREVIEW_ONLY',
      shop_id,asset_id,job_id:input.job_id,source_sha256:expected_sha256,
      advisory_sha256:input.advisory.advisory_sha256,clips,paid_model_calls:0,
      subtitles:input.caption_burn?'BURNED_PREVIEW_AND_SRT_SIDECAR_REVIEW_REQUIRED':'SRT_SIDECAR_REVIEW_REQUIRED',
      publishable:false};
    fs.writeFileSync(path.join(work,'receipt.json'),JSON.stringify(receipt,null,2)+'\n',{flag:'wx',mode:0o600});
    return {...receipt,private_directory:work};
  }catch(e){
    fs.rmSync(work,{recursive:true,force:true});
    throw e;
  }
}
