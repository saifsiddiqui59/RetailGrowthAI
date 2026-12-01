/** Retailer-side F7 render request for an APPROVED private review.
 * Lists the signed-in reviewer's own approved reviews (no media) and calls
 * public.feature7_request_edit_render with the user's own JWT. The database
 * decides authorization and holds exactly one credit; replays return the same
 * job. No service key, media URL or local approval here.
 */
const DEV='https://jeearzffnjbvghwjjjrf.supabase.co'
const ID=/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const STATUS=new Set(['QUEUED','RUNNING','UNKNOWN','SUCCEEDED','FAILED','CANCELED'])
const id=x=>typeof x==='string'&&ID.test(x)
const need=ok=>{if(!ok)throw Error('F7_RENDER_REQUEST_DENIED')}

function sub(token){
  try{const p=token.split('.');if(p.length!==3||token.length>8192)return null
    const d=p[1].replace(/-/g,'+').replace(/_/g,'/')
    const c=JSON.parse(atob(d.padEnd(Math.ceil(d.length/4)*4,'=')))
    return c?.role==='authenticated'&&c.is_anonymous!==true&&id(c.sub)?c.sub:null
  }catch{return null}
}
async function call({supabaseUrl,publishableKey,tokenProvider,actorId,fetchImpl,signal},path,init){
  need(supabaseUrl===DEV&&typeof publishableKey==='string'&&publishableKey.length>0&&
    publishableKey.length<=8192&&typeof tokenProvider==='function'&&id(actorId))
  const jwt=await tokenProvider()
  need(typeof jwt==='string'&&sub(jwt)===actorId)
  const timeout=AbortSignal.timeout(15000)
  const r=await fetchImpl(DEV+path,{...init,credentials:'omit',cache:'no-store',redirect:'error',
    signal:signal?AbortSignal.any([signal,timeout]):timeout,
    headers:{apikey:publishableKey,authorization:'Bearer '+jwt,accept:'application/json',
      ...(init.body?{'content-type':'application/json'}:{})}})
  need(r&&r.ok&&!r.redirected)
  const text=await r.text()
  need(text.length<=65536)
  return JSON.parse(text)
}

export async function listApprovedReviews({shopId,fetchImpl=fetch,...ctx}={}){
  need(id(shopId))
  const q=new URLSearchParams({select:'id,campaign_id,decided_at',shop_id:'eq.'+shopId,
    reviewer_id:'eq.'+ctx.actorId,state:'eq.APPROVED',revision:'eq.1',order:'decided_at.desc',limit:'8'})
  const rows=await call({...ctx,fetchImpl},'/rest/v1/feature7_private_reviews?'+q,{method:'GET'})
  need(Array.isArray(rows)&&rows.length<=8&&rows.every(x=>id(x?.id)&&id(x.campaign_id)))
  return rows.map(x=>({id:x.id,campaignId:x.campaign_id,decidedAt:x.decided_at}))
}

export async function requestEditRender({reviewId,confirmed,fetchImpl=fetch,...ctx}={}){
  // Spending a credit requires an explicit, separate human confirmation.
  need(id(reviewId)&&confirmed===true)
  const out=await call({...ctx,fetchImpl},'/rest/v1/rpc/feature7_request_edit_render',
    {method:'POST',body:JSON.stringify({p_review:reviewId})})
  need(out&&id(out.job_id)&&out.review_id===reviewId&&STATUS.has(out.status))
  return {jobId:out.job_id,status:out.status}
}
