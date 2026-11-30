/**
 * Private CPU inset video B-roll preview. Existing immutable snapshot/FFmpeg,
 * no shared F4 contract change. Derived bytes must be separately registered,
 * rights-reviewed and approved before being used as a standard F4 video asset.
 * No browser grants, arbitrary filter graph, provider calls or publishing.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {withVerifiedPrivateVideoSnapshots} from './private_media_snapshot.mjs';
import {verifyPrivateVideo,resolveApprovedLocalVideo} from './media_preflight.mjs';
import {draftHashHint} from './autobroll_semantics.mjs';

const ID=/^[A-Za-z0-9_-]{1,120}$/;
const SHA=/^[a-f0-9]{64}$/;
const need=(v,m)=>{if(!v)throw new Error(m);};
const digest=b=>crypto.createHash('sha256').update(b).digest('hex');
const ms=x=>typeof x==='number'&&Number.isFinite(x)&&x>=0&&
  x<=600&&Math.abs(x*1000-Math.round(x*1000))<.000001;
const opts=['-f','mov','-protocol_whitelist','file','-enable_drefs','0','-use_absolute_path','0'];

export function derivePrivateInsetPreview({draft,proposal,root,media,job_id,
    read_current_source}={}){
  need(draft&&[15,30,60].includes(draft.duration_seconds)&&
    Array.isArray(draft.scenes)&&draft.scenes.length===1&&
    proposal?.version==='feature7_uploaded_footage_v1'&&
    proposal.source_feature==='feature7'&&proposal.review_status==='NEEDS_REVIEW'&&
    proposal.approved===false&&proposal.renderable===false&&
    proposal.shop_id===draft.shop_id&&proposal.campaign_id===draft.campaign_id&&
    proposal.draft_sha256_hint===draftHashHint(draft)&&
    [draft.shop_id,draft.campaign_id,job_id].every(x=>typeof x==='string'&&ID.test(x))&&
    Array.isArray(proposal.scenes)&&proposal.scenes.length===1&&
    Array.isArray(proposal.broll_advisory)&&proposal.broll_advisory.length===1&&
    Array.isArray(media)&&media.length===2&&typeof read_current_source==='function',
    'Current single-source inset review and private media required');
  const scene=draft.scenes[0],edit=proposal.scenes[0],cue=proposal.broll_advisory[0];
  const total=draft.duration_seconds;
  need(scene.asset_type==='video'&&scene.source_feature==='retailer'&&
    scene.start===0&&scene.duration===total&&edit.source_scene_index===0&&
    edit.duration===total&&edit.mute_source===false&&ms(edit.trim_start)&&
    cue.mode==='inset'&&cue.source_scene_index===0&&cue.review_required===true&&
    cue.feature4_insertion_supported===false&&
    [scene.asset_id,cue.asset_id].every(x=>typeof x==='string'&&ID.test(x))&&
    scene.asset_id!==cue.asset_id,'Unreviewed inset or audio edit');
  const offset=Math.round(edit.trim_start*1000),start=cue.timeline_start_ms;
  const span=cue.source_end_ms-cue.source_start_ms;
  need([start,cue.source_start_ms,cue.source_end_ms,span].every(Number.isSafeInteger)&&
    start>=500&&span>=500&&start+span<=total*1000-500&&
    cue.source_start_ms===offset+start,'Invalid inset source/timeline clock');
  const candidate_sha256=digest(Buffer.from(JSON.stringify({draft,proposal})));
  function read(item){
    const scope=Object.freeze({shop_id:draft.shop_id,campaign_id:draft.campaign_id,
      job_id,asset_id:item.asset_id,candidate_sha256});
    const a=read_current_source(scope);
    need(a&&Object.keys(scope).every(k=>a[k]===scope[k])&&
      a.active_membership===true&&['OWNER','EDITOR'].includes(a.role)&&
      a.job_lease_current===true&&a.revoked_at===null&&
      a.private_root===root&&a.relative_path===item.relative_path&&
      a.sha256===item.expected_sha256&&a.rights_revision===item.rights_revision&&
      a.source==='retailer_upload'&&a.issued_by==='trusted_server'&&
      a.active===true&&a.rights_status==='APPROVED'&&
      a.media_type==='video'&&a.mime_type==='video/mp4',
      'Current inset source rights or review changed');
    return {...a};
  }
  const ordered=[scene.asset_id,cue.asset_id].map(id=>{
    const matches=media.filter(m=>m?.asset_id===id);
    need(matches.length===1,'Missing or duplicate inset asset');
    const item=matches[0];
    need(typeof item.expected_sha256==='string'&&SHA.test(item.expected_sha256)&&
      typeof item.rights_revision==='string'&&ID.test(item.rights_revision),
      'Exact inset media generation required');
    return {...item,grant:read(item)};
  });
  need(ordered[0].relative_path!==ordered[1].relative_path,'Aliased inset media');
  const work=fs.mkdtempSync(path.join(os.tmpdir(),'rg-f7-inset-preview-'));
  fs.chmodSync(work,0o700);
  try{
    const out=withVerifiedPrivateVideoSnapshots({shop_id:draft.shop_id,root,
      media:ordered,analyze:scratch=>{
        const info=ordered.map(item=>verifyPrivateVideo({shop_id:draft.shop_id,
          root:scratch,asset_id:item.asset_id,grant:item.grant,
          relative_path:item.relative_path,expected_sha256:item.expected_sha256}));
        need(info[0].has_audio&&offset+total*1000<=Math.round(info[0].duration_seconds*1000)&&
          span<=Math.round(info[1].duration_seconds*1000),'Missing audio or short inset source');
        const [source,cutaway]=ordered.map(item=>resolveApprovedLocalVideo({root:scratch,
          relative_path:item.relative_path}));
        const output=path.join(work,'preview.mp4');
        const begin=start/1000,end=(start+span)/1000;
        // Fixed safe upper-right rectangle, preserves original main picture.
        // Explicit audio map ignores all cutaway audio.
        const graph='[0:v]trim=duration='+total+',setpts=PTS-STARTPTS,fps=24,'+
          'scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[base];'+
          '[1:v]trim=duration='+span/1000+',fps=24,scale=360:480:force_original_aspect_ratio=increase,'+
          'crop=360:480,setsar=1,setpts=PTS-STARTPTS+'+begin+'/TB[inset];'+
          '[base][inset]overlay=672:96:eof_action=pass:repeatlast=0:enable=\'gte(t,'+begin+')*lt(t,'+end+')\',format=yuv420p[v]';
        const p=spawnSync('ffmpeg',['-nostdin','-v','error','-n','-filter_complex_threads','2',
          ...opts,'-ss',String(offset/1000),'-i',source,...opts,'-i',cutaway,
          '-filter_complex',graph,'-map','[v]','-map','0:a:0','-t',String(total),
          '-c:v','libx264','-preset','veryfast','-crf','23','-threads','2',
          '-c:a','aac','-b:a','128k','-movflags','+faststart',output],
          {timeout:240000,killSignal:'SIGKILL',maxBuffer:128*1024,stdio:['ignore','pipe','pipe']});
        need(!p.error&&p.status===0,'Bounded CPU inset rendering failed');
        const st=fs.lstatSync(output);
        need(st.isFile()&&!st.isSymbolicLink()&&st.size>12&&st.size<=128*1024*1024,
          'Unsafe derived inset output');
        const bytes=fs.readFileSync(output),sha=digest(bytes);
        const inspection=verifyPrivateVideo({shop_id:draft.shop_id,asset_id:'derived-inset-preview',
          root:work,relative_path:'preview.mp4',expected_sha256:sha,
          grant:{shop_id:draft.shop_id,asset_id:'derived-inset-preview',issued_by:'trusted_server',
            source:'retailer_upload',active:true,rights_status:'APPROVED',media_type:'video',
            mime_type:'video/mp4',relative_path:'preview.mp4',sha256:sha}});
        // Probe-only synthetic internal grant above is never returned.
        need(inspection.width===1080&&inspection.height===1920&&inspection.has_audio&&
          inspection.video_codec==='h264'&&inspection.audio_codec==='aac'&&
          Math.abs(inspection.duration_seconds-total)<.15,'Derived inset media contract mismatch');
        return {bytes,sha};
      }});
    ordered.forEach(read);
    return {bytes:out.bytes,receipt:Object.freeze({
      version:'feature7_private_inset_preview_v1',shop_id:draft.shop_id,
      campaign_id:draft.campaign_id,job_id,candidate_sha256,
      source_asset_id:scene.asset_id,source_sha256:ordered[0].expected_sha256,
      source_rights_revision:ordered[0].rights_revision,
      cutaway_asset_id:cue.asset_id,cutaway_sha256:ordered[1].expected_sha256,
      cutaway_rights_revision:ordered[1].rights_revision,
      output_sha256:out.sha,start_ms:start,duration_ms:span,
      source_trim_start_ms:offset,output_duration_seconds:total,
      original_audio_only:true,requires_authoritative_registration:true,
      requires_separate_caption_and_storyboard_review:true,approved:false,renderable:false})};
  }finally{fs.rmSync(work,{recursive:true,force:true,maxRetries:2});}
}
