/**
 * Browser host adapter for the existing Feature7 review panel.
 * The authenticated F4 host supplies current server authorization and private
 * byte loaders. No route guesses, credentials, upload or self-approval.
 * The host MUST destroy this instance on session/shop/campaign changes.
 */
import {createReviewSession} from './review_actions.mjs';
import {mountFeature7ReviewPanel} from './reviewer_panel.mjs';
import {sha256Hex} from './sha256_sync.mjs';

const need=(ok,msg)=>{if(!ok)throw Error(msg);};
const SHA=/^[a-f0-9]{64}$/;
const ID=/^[A-Za-z0-9_-]{1,120}$/;
const MAX=128*1024*1024;
const clone=x=>JSON.parse(JSON.stringify(x));
const hex=buf=>Array.from(new Uint8Array(buf),x=>x.toString(16).padStart(2,'0')).join('');

export function mountPrivateReviewHost({target,review,read_current_review,
  load_private_video,submit_review_request,submit_caption_request,on_invalidated}={}){
  need(target&&typeof target.replaceChildren==='function'&&
    typeof read_current_review==='function'&&typeof load_private_video==='function'&&
    typeof submit_review_request==='function','Authorized review host callbacks required');
  // Clone before any asynchronous callback. Do not use mutable caller props.
  const snap=clone(review);
  const {draft,proposal,media_evidence,reviewer_view,caption_correction_input=null}=snap;
  createReviewSession({draft,proposal,media_evidence,reviewer_view});
  need(caption_correction_input===null||typeof submit_caption_request==='function',
    'Authorized caption request callback required');
  const scope=Object.freeze({shop_id:draft.shop_id,campaign_id:draft.campaign_id,
    reviewer_id:reviewer_view.reviewer_id,role:reviewer_view.role,
    revision:reviewer_view.revision,review_sha256_hint:sha256Hex(JSON.stringify(snap))});
  const assets=new Map();
  for(const m of media_evidence){
    need(typeof m.asset_id==='string'&&ID.test(m.asset_id)&&SHA.test(m.source_sha256),
      'Invalid private review asset');
    const previous=assets.get(m.asset_id);
    need(!previous||previous===m.source_sha256,'Conflicting source identities');
    assets.set(m.asset_id,m.source_sha256);
  }
  if(caption_correction_input!==null){
    need(caption_correction_input.shop_id===scope.shop_id&&
      assets.get(caption_correction_input.asset_id)===caption_correction_input.source_sha256,
      'Caption source differs from current review footage');
  }
  const controller=new AbortController();
  const urls=Object.create(null);
  let disposed=false,panel=null,forwarded=false,checking=false,watching=false,timer=null;
  const alive=()=>need(!disposed&&!controller.signal.aborted,'Review context expired');
  function destroy(){
    if(disposed)return;
    disposed=true;controller.abort();
    if(timer!==null)clearInterval(timer);
    globalThis.removeEventListener?.('focus',watch);
    globalThis.document?.removeEventListener('visibilitychange',watch);
    panel?.destroy();
    for(const url of Object.values(urls))URL.revokeObjectURL(url);
    target.replaceChildren();
  }
  async function current(){
    alive();
    const a=await read_current_review(scope,controller.signal);
    alive();
    need(a&&Object.keys(scope).every(k=>a[k]===scope[k])&&
      a.active_membership===true&&a.rights_current===true&&
      Array.isArray(a.assets)&&a.assets.length===assets.size&&
      [...assets].every(([id,sha])=>a.assets.filter(x=>x?.asset_id===id&&
        x.source_sha256===sha&&x.rights_current===true).length===1),
      'Review context or media rights no longer current');
  }
  // Recheck while a private preview remains mounted. On revoked rights,
  // expired session, or an unverifiable read, revoke object URLs and clear
  // the panel; never preserve cached private footage until the next click.
  async function watch(){
    if(disposed||!panel||watching||checking||forwarded)return;
    watching=true;
    try{await current();}
    catch{if(!disposed){destroy();on_invalidated?.();}}
    finally{watching=false;}
  }
  async function dispatch(packet,caption=false){
    alive();
    // One outstanding mutation across trim and caption requests. Once a write
    // is attempted, even an uncertain acknowledgement requires server reload,
    // not another POST with the same stale revision.
    if(forwarded||checking)return false;
    need(scope.role!=='VIEWER'&&packet.shop_id===scope.shop_id&&
      packet.expected_revision===scope.revision&&packet.approved===false&&
      packet.renderable===false&&packet.requires_authoritative_server_transaction===true,
      'Stale or unauthorized review request');
    need(caption?(assets.get(packet.asset_id)===packet.source_sha256&&
      packet.reviewer_id===scope.reviewer_id):packet.campaign_id===scope.campaign_id,
      'Review request scope mismatch');
    checking=true;
    try{
      try{await current();}
      catch(e){destroy();on_invalidated?.();throw e;}
      alive();
      forwarded=true;
      const send=caption?submit_caption_request:submit_review_request;
      // Do not pass an abort signal to a mutating request or retry it.
      // The server must enforce atomic current JWT/RLS rights + revision.
      const receipt=await send(packet,scope);
      alive();
      need(receipt&&receipt.accepted===true&&
        receipt.shop_id===scope.shop_id&&receipt.campaign_id===scope.campaign_id&&
        receipt.review_revision===scope.revision&&receipt.requires_server_reload===true,
        'Review acknowledgement uncertain; reload authorized review before another request');
      return true;
    }finally{checking=false;}
  }
  const ready=(async()=>{
    try{
      await current();
      let total=0;
      for(const [asset_id,source_sha256] of assets){
        const blob=await load_private_video(Object.freeze({...scope,asset_id,source_sha256}),
          controller.signal);
        alive();
        need(blob instanceof Blob&&blob.type==='video/mp4'&&blob.size>12&&
          blob.size<=MAX-total,'Invalid or oversized private MP4 preview');
        total+=blob.size;
        const bytes=await blob.arrayBuffer();
        alive();
        need(new TextDecoder().decode(bytes.slice(4,8))==='ftyp'&&
          hex(await crypto.subtle.digest('SHA-256',bytes))===source_sha256,
          'Private video bytes differ from verified source');
        alive();
        urls[asset_id]=URL.createObjectURL(blob);
      }
      await current();
      alive();
      panel=mountFeature7ReviewPanel({target,draft,proposal,media_evidence,reviewer_view,
        trusted_media_object_urls:urls,onReviewRequest:p=>dispatch(p),
        caption_correction_input,onCaptionReviewRequest:p=>dispatch(p,true)});
      timer=setInterval(watch,10000);
      globalThis.addEventListener?.('focus',watch);
      globalThis.document?.addEventListener('visibilitychange',watch);
      return true;
    }catch(e){destroy();throw e;}
  })();
  return Object.freeze({ready,destroy,getReviewSnapshot:()=>panel?.getReviewSnapshot()??null});
}
