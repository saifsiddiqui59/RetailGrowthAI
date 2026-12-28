/**
 * Burned-in caption preview for an already reviewed private clip (OSS-05).
 * Input cues come from captionsForReviewedInterval (reviewed source words,
 * clip-relative). Fixed safe style, local OFL Noto fonts, libass+HarfBuzz
 * shaping, original audio stream copied bit-exact. Preview only: no approval,
 * publication or billing. Latin + Devanagari only; anything else is refused
 * (no silent tofu) and stays on the SRT sidecar.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';

export class CaptionBurnError extends Error {}
const check=(ok,msg)=>{if(!ok)throw new CaptionBurnError(msg);};
const sha=b=>crypto.createHash('sha256').update(b).digest('hex');

// Ubuntu fonts-noto-core (SIL OFL 1.1). Noto Sans Devanagari has no Latin letters,
// so each run is tagged with the font for its script.
export const CAPTION_FONTS=Object.freeze({
  latin:{family:'Noto Sans',file:'NotoSans-Bold.ttf',postscript:'NotoSans-Bold'},
  devanagari:{family:'Noto Sans Devanagari',file:'NotoSansDevanagari-Bold.ttf',postscript:'NotoSansDevanagari-Bold'}
});
// Same vertical anchor as AutoBroll DEFAULT_TOP (58%): clear of top UI and bottom action bar.
const TOP_PCT=58,FONT_PX=72,MARGIN_X=90;
const ALLOWED=/^[\p{Script=Latin}\p{Script=Devanagari}\p{Nd}\p{P}\p{Zs}\u200c\u200d\u20b9%+=&$#@*]+$/u;
const DEVA=/[\p{Script=Devanagari}\u200c\u200d]/u;
const NEUTRAL=/[\p{Nd}\p{P}\p{Zs}\u20b9%+=&$#@*]/u;

const assTime=ms=>{
  const cs=Math.round(ms/10);
  return Math.floor(cs/360000)+':'+String(Math.floor(cs/6000)%60).padStart(2,'0')+':'+
    String(Math.floor(cs/100)%60).padStart(2,'0')+'.'+String(cs%100).padStart(2,'0');
};

/** Splits text into font runs; neutral characters stay in the current run. */
export function fontRuns(text){
  check(typeof text==='string'&&text.length>0&&text.length<=240&&ALLOWED.test(text)&&!/[{}\\]/.test(text),
    'Caption text not supported for burn-in (Latin/Devanagari only; sidecar only)');
  const runs=[];
  for(const ch of text){
    const script=DEVA.test(ch)?'devanagari':NEUTRAL.test(ch)&&runs.length?runs.at(-1).script:'latin';
    if(runs.length&&runs.at(-1).script===script)runs.at(-1).text+=ch;
    else runs.push({script,text:ch});
  }
  return runs;
}

export function buildAss({cues,width,height,duration_ms}){
  check(Number.isSafeInteger(width)&&Number.isSafeInteger(height)&&width>0&&height>0&&
    Number.isSafeInteger(duration_ms)&&duration_ms>0,'Invalid caption canvas');
  check(Array.isArray(cues)&&cues.length>=1&&cues.length<=120,'Invalid cue list');
  let prior=0;
  const events=cues.map(c=>{
    check(c&&Number.isSafeInteger(c.start_ms)&&Number.isSafeInteger(c.end_ms)&&c.start_ms>=prior&&
      c.end_ms>c.start_ms&&c.end_ms<=duration_ms,'Overlapping or out-of-clip cue');
    prior=c.end_ms;
    const body=fontRuns(c.text).map(r=>'{\\fn'+CAPTION_FONTS[r.script].family+'}'+r.text).join('');
    return 'Dialogue: 0,'+assTime(c.start_ms)+','+assTime(c.end_ms)+',Default,,0,0,0,,'+body;
  });
  const marginV=Math.round(height*TOP_PCT/100);
  return ['[Script Info]','ScriptType: v4.00+','PlayResX: '+width,'PlayResY: '+height,'WrapStyle: 0',
    'ScaledBorderAndShadow: yes','','[V4+ Styles]',
    'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
    'Style: Default,'+CAPTION_FONTS.latin.family+','+FONT_PX+',&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,0,8,'+
      MARGIN_X+','+MARGIN_X+','+marginV+',1',
    '','[Events]','Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',...events,''].join('\n');
}

const probe=(ffprobe,file)=>{
  const p=spawnSync(ffprobe,['-v','error','-show_streams','-show_format','-of','json',file],
    {encoding:'utf8',timeout:30000,maxBuffer:1024*1024});
  check(p.status===0,'ffprobe failed');
  const j=JSON.parse(p.stdout),v=j.streams.find(s=>s.codec_type==='video'),a=j.streams.find(s=>s.codec_type==='audio');
  check(v&&a,'Video and audio streams required');
  return {width:v.width,height:v.height,video_codec:v.codec_name,audio_codec:a.codec_name,
    duration_seconds:Number(j.format.duration),fps:v.r_frame_rate};
};
const audioMd5=(ffmpeg,file)=>{
  const p=spawnSync(ffmpeg,['-v','error','-nostdin','-i',file,'-map','0:a:0','-c','copy','-f','md5','-'],
    {encoding:'utf8',timeout:30000});
  check(p.status===0&&/^MD5=[a-f0-9]{32}\s*$/.test(p.stdout),'Audio digest failed');
  return p.stdout.trim().slice(4);
};

/**
 * Renders `<name>.captioned.mp4` next to a reviewed clip inside a private work dir.
 * fontsdir: trusted absolute dir holding the CAPTION_FONTS files (regular files).
 */
export function burnReviewedCaptions({work,media,cues,fontsdir,ffmpeg='ffmpeg',ffprobe='ffprobe',label=null}={}){
  check(typeof work==='string'&&path.isAbsolute(work)&&typeof media==='string'&&
    /^[a-z0-9-]{1,40}\.mp4$/.test(media)&&typeof fontsdir==='string'&&path.isAbsolute(fontsdir),
    'Trusted private paths required');
  check(label===null||/^[a-z]{2}$/.test(label),'Invalid caption label');
  const input=path.join(work,media),st=fs.lstatSync(input);
  check(st.isFile()&&!st.isSymbolicLink(),'Reviewed clip required');
  const before=probe(ffprobe,input),inputSha=sha(fs.readFileSync(input));
  const name=media.replace(/\.mp4$/,''),stage=fs.mkdtempSync(path.join(work,'.burn-'));
  try{
    fs.mkdirSync(path.join(stage,'fonts'),{mode:0o700});
    const fonts=Object.values(CAPTION_FONTS).map(f=>{
      const src=path.join(fontsdir,f.file),s=fs.lstatSync(src);
      check(s.isFile()&&!s.isSymbolicLink()&&s.size>0&&s.size<=5*1024*1024,'Missing caption font '+f.file);
      fs.copyFileSync(src,path.join(stage,'fonts',f.file),fs.constants.COPYFILE_EXCL);
      return {file:f.file,sha256:sha(fs.readFileSync(path.join(stage,'fonts',f.file)))};
    });
    const ass=buildAss({cues,width:before.width,height:before.height,
      duration_ms:Math.floor(before.duration_seconds*1000)});
    fs.writeFileSync(path.join(stage,'captions.ass'),ass,{flag:'wx',mode:0o600});
    fs.copyFileSync(input,path.join(stage,'in.mp4'),fs.constants.COPYFILE_EXCL);
    // Fixed relative names: no user text or path is ever placed in the filter graph.
    const run=spawnSync(ffmpeg,['-v','verbose','-nostdin','-i','in.mp4','-vf','ass=captions.ass:fontsdir=fonts',
      '-map','0:v:0','-map','0:a:0','-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p',
      '-threads','2','-c:a','copy','-movflags','+faststart','out.mp4'],
      {cwd:stage,encoding:'utf8',timeout:240000,maxBuffer:8*1024*1024,
        env:{PATH:'/usr/local/bin:/usr/bin:/bin',HOME:stage,TMPDIR:stage,LANG:'C.UTF-8',LC_ALL:'C.UTF-8'}});
    check(run.status===0,'Caption burn failed: '+String(run.stderr??'').slice(-800));
    const log=String(run.stderr);
    check(/HarfBuzz/.test(log),'Complex-script shaper unavailable');
    const picked=[...log.matchAll(/fontselect: \(([^,]+), \d+, \d+\) -> ([^,]+),/g)].map(m=>[m[1],m[2]]);
    const wanted=new Map(Object.values(CAPTION_FONTS).map(f=>[f.family,f.postscript]));
    check(picked.length>0&&picked.every(([fam,ps])=>wanted.get(fam)===ps),'Unexpected font substitution');
    const out=path.join(stage,'out.mp4'),after=probe(ffprobe,out);
    check(after.width===before.width&&after.height===before.height&&after.video_codec==='h264'&&
      after.audio_codec===before.audio_codec&&after.fps===before.fps&&
      Math.abs(after.duration_seconds-before.duration_seconds)<=.1,'Captioned output does not match clip');
    const audio=audioMd5(ffmpeg,input);
    check(audioMd5(ffmpeg,out)===audio,'Original audio not preserved bit-exact');
    check(sha(fs.readFileSync(input))===inputSha,'Reviewed clip changed during burn');
    const target=name+(label?'.'+label:'')+'.captioned.mp4';
    fs.renameSync(out,path.join(work,target));
    const bytes=fs.readFileSync(path.join(work,target));
    return {media:target,sha256:sha(bytes),bytes:bytes.length,ass_sha256:sha(ass),fonts,
      audio_stream_md5:audio,probe:after,style:{top_pct:TOP_PCT,font_px:FONT_PX,margin_x:MARGIN_X}};
  }finally{
    fs.rmSync(stage,{recursive:true,force:true});
  }
}
