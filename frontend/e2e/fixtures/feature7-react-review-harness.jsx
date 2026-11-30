// Test-only actual React mount, bootstrapped by Vite's ordinary index.html.
import React from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import Feature7ReviewerMount from '../../src/features/video/Feature7ReviewerMount.jsx'
import { proposeUploadedFootageEdits } from '../../../video-engine/feature7/autobroll_semantics.mjs'

export async function mountFixture(role='EDITOR') {
  const holder=document.createElement('div')
  document.getElementById('root')?.setAttribute('hidden','')
  document.body.appendChild(holder)
  const root=createRoot(holder)
  const shop='browser-offline-shop',campaign='browser-test',asset='offline_video_a'
  const draft={shop_id:shop,campaign_id:campaign,duration_seconds:15,
    scenes:[{asset_id:asset,asset_type:'video',source_feature:'retailer',duration:15,start:0}]}
  const proposal=proposeUploadedFootageEdits({shop_id:shop,campaign_id:campaign,draft,
    footage:[{scene_index:0,asset_id:asset,source_duration_seconds:20,has_audio:true,
      transcription_status:'verified_server',transcript_sha256:'a'.repeat(64),
      words:[{word:'Hello',startMs:1000,endMs:1300},{word:'world.',startMs:1400,endMs:1800}],
      broll_candidates:[]}],
    grants:[{asset_id:asset,shop_id:shop,issued_by:'trusted_server',source:'retailer_upload',
      rights_status:'APPROVED',active:true,media_type:'video',has_audio:true}]})
  const bytes=new Uint8Array([0,0,0,20,102,116,121,112,105,115,111,109,0,0,0,0,0,0,0,0])
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
    x=>x.toString(16).padStart(2,'0')).join('')
  const reviewer_view={shop_id:shop,campaign_id:campaign,reviewer_id:'local-reviewer',
    active_membership:true,role,revision:3}
  const review={draft,proposal,reviewer_view,media_evidence:[{asset_id:asset,
    local_media_verified:'LOCAL_BYTES_VERIFIED',source_sha256:hash,source_duration_seconds:20}]}
  window.__calls=[];window.__writes=[]
  const adapter={
    read_current_review:async scope=>{
      window.__calls.push('current')
      return {...scope,active_membership:true,rights_current:true,
        assets:[{asset_id:asset,source_sha256:hash,rights_current:true}]}
    },
    load_private_video:async ()=>{
      window.__calls.push('load')
      return new Blob([bytes],{type:'video/mp4'})
    },
    submit_review_request:async (packet,scope)=>{
      window.__writes.push(packet)
      return {accepted:true,shop_id:scope.shop_id,campaign_id:scope.campaign_id,
        review_revision:scope.revision,requires_server_reload:true}
    },
  }
  let props={review,adapter,shopId:shop,campaignId:campaign,
    userId:reviewer_view.reviewer_id,role}
  window.__changeScope=change=>{
    props={...props,...change}
    flushSync(()=>root.render(<Feature7ReviewerMount {...props}/>))
  }
  window.__dispose=()=>{root.unmount();holder.remove()}
  window.__changeScope({})
}
