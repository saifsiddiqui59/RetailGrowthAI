/** Server-only Supabase runtime for F7 private final delivery.
 *
 * Supplies the three readers deliverPrivateFinalVideo() requires:
 *   readCurrentOutput -> service-role RPC public.feature7_final_output
 *   readPrivateBytes  -> authenticated Storage read, capped at the exact size
 *   signPrivateObject -> Storage signed URL (<=120 s) for that exact object
 * The service key never leaves this module, redirects are refused, and no
 * response body, URL or key is logged. Browser code must never import this.
 */
const ORIGIN='https://jeearzffnjbvghwjjjrf.supabase.co'
const BUCKET='retailgrowth-media'
const MAX=50*1024*1024
const PATH=/^[a-f0-9-]{36}\/renders\/[a-f0-9-]{36}\/[a-f0-9-]{36}\.mp4$/
const need=(ok)=>{if(!ok)throw Error('F7_FINAL_DELIVERY_RUNTIME_DENIED')}
const encodePath=p=>p.split('/').map(encodeURIComponent).join('/')

export function createFinalDeliveryRuntime({origin=ORIGIN,serviceKey,fetchImpl=globalThis.fetch,timeoutMs=20000}={}){
  need(origin===ORIGIN&&typeof serviceKey==='string'&&serviceKey.length>=20&&
    typeof fetchImpl==='function'&&Number.isInteger(timeoutMs)&&timeoutMs>=1000&&timeoutMs<=60000)
  const headers=extra=>({apikey:serviceKey,authorization:'Bearer '+serviceKey,...extra})
  const call=async(path,init)=>{
    const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),timeoutMs)
    try{
      const res=await fetchImpl(origin+path,{...init,redirect:'error',signal:ctl.signal})
      need(res&&res.ok===true&&res.status>=200&&res.status<300&&!res.redirected)
      return res
    }finally{clearTimeout(timer)}
  }
  const json=async(path,body)=>{
    const res=await call(path,{method:'POST',headers:headers({'content-type':'application/json'}),
      body:JSON.stringify(body)})
    const text=await res.text()
    need(text.length<=65536)
    return JSON.parse(text)
  }
  return Object.freeze({
    async readCurrentOutput(scope){
      return json('/rest/v1/rpc/feature7_final_output',{p_shop:scope.shop_id,
        p_campaign:scope.campaign_id,p_actor:scope.actor_id,p_review:scope.review_id,p_job:scope.job_id})
    },
    async readPrivateBytes(snap){
      need(PATH.test(snap?.object_path)&&Number.isSafeInteger(snap.output_bytes)&&
        snap.output_bytes>=100&&snap.output_bytes<=MAX)
      const res=await call('/storage/v1/object/authenticated/'+BUCKET+'/'+encodePath(snap.object_path),
        {method:'GET',headers:headers({})})
      const declared=Number(res.headers?.get?.('content-length'))
      need(!Number.isFinite(declared)||declared===snap.output_bytes)
      need(res.body&&typeof res.body.getReader==='function')
      const reader=res.body.getReader(),out=new Uint8Array(snap.output_bytes)
      let n=0
      try{
        for(;;){
          const {done,value}=await reader.read()
          if(done)break
          need(value instanceof Uint8Array&&n+value.byteLength<=snap.output_bytes)
          out.set(value,n); n+=value.byteLength
        }
      }catch(e){out.fill(0);try{await reader.cancel()}catch{};throw e}
      if(n!==snap.output_bytes){out.fill(0);need(false)}
      return out
    },
    async signPrivateObject(snap,expiresIn){
      need(PATH.test(snap?.object_path)&&Number.isInteger(expiresIn)&&expiresIn>=1&&expiresIn<=120)
      const body=await json('/storage/v1/object/sign/'+BUCKET+'/'+encodePath(snap.object_path),{expiresIn})
      need(body&&typeof body.signedURL==='string'&&body.signedURL.startsWith('/object/sign/'+BUCKET+'/'))
      return {object_path:snap.object_path,expires_in_seconds:expiresIn,url:origin+'/storage/v1'+body.signedURL}
    }
  })
}
