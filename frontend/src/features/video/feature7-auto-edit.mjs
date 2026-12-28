/** Retailer-side F7 "Auto-edit this video" (DEV only, user JWT only).
 * Uploads one private MP4 to the shop's own uploads/ folder (Storage RLS
 * checks owner, MIME and size), then asks public.feature7_request_owned_auto_edit
 * to queue it with the retailer's "I own this video" declaration, which the
 * database records as the owner-rights basis for that exact upload. The database checks membership, the APPROVED video plan, the
 * exact uploaded object and the daily limit; the CPU worker does the rest.
 * No service key, no media URL, no render and no credit here.
 */
const DEV='https://jeearzffnjbvghwjjjrf.supabase.co'
const ID=/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const STATES=new Set(['QUEUED','RUNNING','STAGED','FAILED'])
const REASON=/^[a-z_]{1,40}$/
const MAX=25*1024*1024
const id=x=>typeof x==='string'&&ID.test(x)
const need=ok=>{if(!ok)throw Error('F7_AUTO_EDIT_DENIED')}

export const AUTO_EDIT_MESSAGES={
 approve_video_plan_first:'Approve a video plan for this campaign first.',
 video_not_uploaded:'The video upload was not found. Upload it again.',
 video_already_used:'This video was already sent for auto-editing.',
 campaign_unavailable:'This campaign cannot be edited right now.',
 daily_limit_reached:'You have reached today’s auto-edit limit. Try again tomorrow.',
 confirm_video_ownership:'Tick “I own this video” to auto-edit it. Upload it again if you changed it.',
 no_speech_found:'We could not hear any speech in this video.',
 no_speech_audio:'This video has no sound track.',
 video_length_15_to_120_seconds:'Videos must be 15 to 120 seconds long.',
 unsupported_video_format:'Use an MP4 recorded with H.264 or HEVC.',
}
export const autoEditMessage=code=>AUTO_EDIT_MESSAGES[code]||'Auto-edit could not finish this video. Try another one.'

function sub(token){
 try{const p=token.split('.');if(p.length!==3||token.length>8192)return null
  const d=p[1].replace(/-/g,'+').replace(/_/g,'/')
  const c=JSON.parse(atob(d.padEnd(Math.ceil(d.length/4)*4,'=')))
  return c?.role==='authenticated'&&c.is_anonymous!==true&&id(c.sub)?c.sub:null
 }catch{return null}
}
async function auth({supabaseUrl,publishableKey,tokenProvider,actorId}){
 need(supabaseUrl===DEV&&typeof publishableKey==='string'&&publishableKey.length>0&&
  publishableKey.length<=8192&&typeof tokenProvider==='function'&&id(actorId))
 const jwt=await tokenProvider()
 need(typeof jwt==='string'&&sub(jwt)===actorId)
 return jwt
}
async function call(ctx,path,init){
 const jwt=await auth(ctx)
 const r=await ctx.fetchImpl(DEV+path,{...init,credentials:'omit',cache:'no-store',redirect:'error',
  signal:AbortSignal.timeout(15000),
  headers:{apikey:ctx.publishableKey,authorization:'Bearer '+jwt,accept:'application/json',
   ...(init.body?{'content-type':'application/json'}:{})}})
 need(r&&r.ok&&!r.redirected)
 const text=await r.text()
 need(text.length<=65536)
 return JSON.parse(text)
}

/** MP4 check from real bytes: 'ftyp' box at offset 4, 100 B to 25 MB. */
export async function verifyMp4(file){
 if(!file||typeof file.slice!=='function'||file.type!=='video/mp4'||
  !Number.isSafeInteger(file.size)||file.size<100||file.size>MAX)return false
 const b=new Uint8Array(await file.slice(0,12).arrayBuffer())
 return b[4]===0x66&&b[5]===0x74&&b[6]===0x79&&b[7]===0x70
}

/** Campaigns with an APPROVED video plan (RLS limits rows to the user's shops). */
export async function listAutoEditCampaigns({shopId,fetchImpl=fetch,...ctx}={}){
 need(id(shopId))
 const q=new URLSearchParams({select:'campaign_id,shop_id,created_at',shop_id:'eq.'+shopId,
  state:'eq.APPROVED',order:'created_at.desc',limit:'10'})
 const rows=await call({...ctx,fetchImpl},'/rest/v1/feature4_creative_plans?'+q,{method:'GET'})
 need(Array.isArray(rows)&&rows.length<=10&&rows.every(r=>r&&r.shop_id===shopId&&id(r.campaign_id)))
 return [...new Set(rows.map(r=>r.campaign_id))]
}

export async function listMyAutoEdits({shopId,fetchImpl=fetch,...ctx}={}){
 need(id(shopId))
 const rows=await call({...ctx,fetchImpl},'/rest/v1/rpc/feature7_my_auto_edits',
  {method:'POST',body:JSON.stringify({p_shop:shopId})})
 need(Array.isArray(rows)&&rows.length<=20&&rows.every(r=>r&&id(r.request_id)&&id(r.campaign_id)&&
  STATES.has(r.state)&&(r.failure==null||REASON.test(r.failure))&&(r.review_id==null||id(r.review_id))))
 return rows.map(r=>({requestId:r.request_id,campaignId:r.campaign_id,state:r.state,
  failure:r.failure??null,reviewId:r.review_id??null}))
}

/** Upload the private MP4, then queue it. Returns {requestId,state} or {error}. */
export async function requestAutoEdit({shopId,campaignId,file,confirmedRights,
 newId=()=>crypto.randomUUID(),fetchImpl=fetch,...ctx}={}){
 need(id(shopId)&&id(campaignId)&&confirmedRights===true)
 if(!await verifyMp4(file))return {error:'unsupported_video_format'}
 const name=newId()
 need(id(name))
 const path=shopId+'/uploads/'+name+'.mp4'
 const jwt=await auth(ctx)
 const up=await fetchImpl(DEV+'/storage/v1/object/retailgrowth-media/'+path,{method:'POST',
  credentials:'omit',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(120000),
  headers:{apikey:ctx.publishableKey,authorization:'Bearer '+jwt,'content-type':'video/mp4','x-upsert':'false'},
  body:file})
 need(up&&up.ok&&!up.redirected)
 const out=await call({...ctx,fetchImpl},'/rest/v1/rpc/feature7_request_owned_auto_edit',
  {method:'POST',body:JSON.stringify({p_shop:shopId,p_campaign:campaignId,p_path:path,p_owner_confirmed:true})})
 need(out&&typeof out==='object')
 if(typeof out.error==='string'&&REASON.test(out.error))return {error:out.error}
 need(id(out.request_id)&&out.state==='QUEUED')
 return {requestId:out.request_id,state:'QUEUED'}
}

/* "Shorts from my video" (VITE_FEATURE7_SHORTS_ENABLED, OFF by default): up to
 * three PRIVATE 9:16 previews the worker made from the retailer's own upload.
 * The database lists only the caller's own requests; Keep/Discard is the
 * retailer's choice; video links come only from the private-media gateway. */
const SHORT_STATES=new Set(['PREVIEW','KEPT','DISCARDED'])
const CROPS={FACE_TRACK:'Follows the speaker',CENTER:'Centre crop',FIT:'Full frame'}
export const shortCropLabel=c=>CROPS[c]||'Centre crop'

export async function listMyShorts({shopId,fetchImpl=fetch,...ctx}={}){
 need(id(shopId))
 const rows=await call({...ctx,fetchImpl},'/rest/v1/rpc/feature7_my_shorts',
  {method:'POST',body:JSON.stringify({p_shop:shopId})})
 need(Array.isArray(rows)&&rows.length<=30&&rows.every(r=>r&&id(r.short_id)&&id(r.request_id)&&
  [1,2,3].includes(r.index)&&Number.isSafeInteger(r.start_ms)&&Number.isSafeInteger(r.end_ms)&&
  r.end_ms>r.start_ms&&Object.hasOwn(CROPS,r.crop_mode)&&typeof r.captions_burned==='boolean'&&SHORT_STATES.has(r.state)&&
  (r.state==='DISCARDED'?r.asset_id==null:id(r.asset_id))))
 return rows.map(r=>({shortId:r.short_id,requestId:r.request_id,index:r.index,
  seconds:Math.round((r.end_ms-r.start_ms)/1000),cropMode:r.crop_mode,captionsBurned:r.captions_burned,
  state:r.state,assetId:r.asset_id??null}))
}

export async function decideShort({shopId,shortId,keep,fetchImpl=fetch,...ctx}={}){
 need(id(shopId)&&id(shortId)&&typeof keep==='boolean')
 return await call({...ctx,fetchImpl},'/rest/v1/rpc/feature7_shorts_decide',
  {method:'POST',body:JSON.stringify({p_shop:shopId,p_short:shortId,p_keep:keep})})===true
}

/** A 60-second signed link from the private-media gateway, after its own checks. */
export async function shortLink({shopId,assetId,download=false,fetchImpl=fetch,...ctx}={}){
 need(id(shopId)&&id(assetId))
 const out=await call({...ctx,fetchImpl},'/functions/v1/private-media?'+
  new URLSearchParams({shop_id:shopId,asset_id:assetId,mode:'sign'}),{method:'GET'})
 need(out&&out.mime_type==='video/mp4'&&typeof out.url==='string'&&
  out.url.startsWith(DEV+'/storage/v1/object/sign/retailgrowth-media/'+shopId+'/renders/'))
 const u=new URL(out.url)
 if(download)u.searchParams.set('download','short.mp4')
 return u.toString()
}
