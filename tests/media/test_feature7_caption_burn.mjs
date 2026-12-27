import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fontRuns,buildAss,burnReviewedCaptions,CAPTION_FONTS} from '../../video-engine/feature7/caption_burn.mjs';

test('mixed Latin/Devanagari text is split into font runs; neutral marks stay in run',()=>{
  assert.deepEqual(fontRuns('Sale नमस्कार 50%'),[
    {script:'latin',text:'Sale '},{script:'devanagari',text:'नमस्कार 50%'}]);
  assert.deepEqual(fontRuns('क्ष'),[{script:'devanagari',text:'क्ष'}]);
});
test('ASS override injection, unsupported scripts and control text are refused',()=>{
  for(const t of ['{\\fs200}big','a\\Nb','வணக்கம்','مرحبا','x\u202ey','',' '.repeat(241)])
    assert.throws(()=>fontRuns(t),/not supported/);
});
test('cues must be ordered and inside the clip',()=>{
  const ok={width:1080,height:1920,duration_ms:4000};
  assert.match(buildAss({...ok,cues:[{start_ms:0,end_ms:1000,text:'hi'}]}),/Dialogue: 0,0:00:00\.00,0:00:01\.00,.*\{\\fnNoto Sans\}hi/);
  assert.throws(()=>buildAss({...ok,cues:[{start_ms:0,end_ms:5000,text:'hi'}]}));
  assert.throws(()=>buildAss({...ok,cues:[{start_ms:500,end_ms:900,text:'a'},{start_ms:800,end_ms:1000,text:'b'}]}));
});

const run=(args,encoding)=>{const p=spawnSync('ffmpeg',['-v','error','-nostdin',...args],
  {encoding,timeout:60000,maxBuffer:16*1024*1024});assert.equal(p.status,0,String(p.stderr));return p.stdout;};
// Grey frame at t: count bright caption pixels in the caption band, and its ink width.
function ink(file,t){
  const w=270,h=480,px=run(['-ss',String(t),'-i',file,'-frames:v','1','-vf','scale='+w+':'+h,'-pix_fmt','gray','-f','rawvideo','-']);
  let n=0,min=w,max=-1;
  for(let y=Math.floor(h*.55);y<Math.floor(h*.75);y++)for(let x=0;x<w;x++)
    if(px[y*w+x]>200){n++;min=Math.min(min,x);max=Math.max(max,x);}
  return {n,width:max<0?0:max-min+1};
}

test('actual libass burn: reviewed cues visible only in cue window, Devanagari shaped, audio bit-exact',()=>{
  // Qualification runner provides the OFL Noto files; never skip silently.
  const fontsdir=process.env.RG_CAPTION_FONTS;
  assert.ok(fontsdir&&Object.values(CAPTION_FONTS).every(f=>fs.existsSync(path.join(fontsdir,f.file))),
    'RG_CAPTION_FONTS with Noto Sans + Noto Sans Devanagari Bold required');
  const work=fs.mkdtempSync(path.join(os.tmpdir(),'rg-burn-'));
  try{
    run(['-f','lavfi','-i','color=0x202060:s=1080x1920:r=24:d=4','-f','lavfi','-i','sine=frequency=660:sample_rate=48000:duration=4',
      '-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-shortest',path.join(work,'clip-01.mp4')]);
    const clean=fs.readFileSync(path.join(work,'clip-01.mp4'));
    const cues=[{start_ms:0,end_ms:900,text:'क'},{start_ms:1000,end_ms:1900,text:'क्ष'},
      {start_ms:2000,end_ms:2900,text:'Sale नमस्कार'}];
    const r=burnReviewedCaptions({work,media:'clip-01.mp4',cues,fontsdir});
    const out=path.join(work,r.media);
    assert.equal(r.probe.width,1080);assert.equal(r.probe.height,1920);assert.equal(r.probe.video_codec,'h264');
    assert.deepEqual(fs.readFileSync(path.join(work,'clip-01.mp4')),clean,'reviewed clean clip changed');
    assert.deepEqual(r.fonts.map(f=>f.file).sort(),Object.values(CAPTION_FONTS).map(f=>f.file).sort());
    const ka=ink(out,.45),ksha=ink(out,1.45),mixed=ink(out,2.45),none=ink(out,3.45),src=ink(path.join(work,'clip-01.mp4'),2.45);
    assert.equal(src.n,0);assert.equal(none.n,0,'caption shown outside its cue window');
    assert.ok(ka.n>20&&ksha.n>20&&mixed.n>ka.n,'caption pixels missing');
    // HarfBuzz shapes क्ष into one conjunct; unshaped क+्+ष would be ~2x the width of क.
    assert.ok(ksha.width<ka.width*1.6,`conjunct not shaped: ${ksha.width} vs ${ka.width}`);
    // Inside safe margins (90px of 1080 => 22px of 270 on each side).
    assert.ok(mixed.width<=270-2*22);
    assert.equal(fs.readdirSync(work).sort().join(','),'clip-01.captioned.mp4,clip-01.mp4','stage not cleaned');
    console.log(JSON.stringify({status:'PASS',engine:'caption_burn',synthetic:true,ink:{ka,ksha,mixed},
      sha256:r.sha256,audio_stream_md5:r.audio_stream_md5,fonts:r.fonts,paid_model_calls:0}));
  }finally{fs.rmSync(work,{recursive:true,force:true});}
});
