/** F7 private final delivery: server-only adapter to an authoritative
 * terminal worker/job registry. This never creates a job, rights or credits.
 * No private URL is returned until bytes and current authorization agree.
 */
import {createHash} from 'node:crypto'
const ORIGIN='https://jeearzffnjbvghwjjjrf.supabase.co'
const UUID=/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const SHA=/^[a-f0-9]{64}$/
const MAX=50*1024*1024
const id=x=>typeof x==='string'&&UUID.test(x)
const hash=x=>typeof x==='string'&&SHA.test(x)
const need=(ok)=>{if(!ok)throw Error('F7_FINAL_DELIVERY_DENIED')}
const scopeKeys=['shop_id','campaign_id','actor_id','review_id','job_id']
// Use this exact versioned digest as the worker's terminal settlement evidence
// after actual native render QA and private byte readback. This only defines
// evidence, not billing, admission, settlement or a job writer.
export function finalOutputEvidenceSha256(row){
  need(row&&scopeKeys.every(k=>id(row[k]))&&id(row.output_asset_id)&&id(row.attempt_token)&&
    id(row.object_id)&&hash(row.binding_sha256)&&hash(row.output_sha256)&&
    Number.isSafeInteger(row.output_bytes)&&row.output_bytes>=100&&row.output_bytes<=MAX&&
    row.object_path===row.shop_id+'/renders/'+row.job_id+'/'+row.attempt_token+'.mp4')
  return createHash('sha256').update(['retailgrowth.feature7.final-output.v1',
    ...scopeKeys.map(k=>row[k]),row.output_asset_id,row.attempt_token,row.object_id,
    row.binding_sha256,row.output_sha256,String(row.output_bytes),row.object_path].join('\n')).digest('hex')
}
function snapshot(row,scope){
  need(row&&scopeKeys.every(k=>row[k]===scope[k])&&row.operation==='intelligent_edit'&&
    row.status==='SUCCEEDED'&&row.review_revision===1&&row.review_current===true&&
    row.rights_current===true&&row.active_membership===true&&row.private_bucket===true&&
    row.native_output_verified===true&&id(row.output_asset_id)&&id(row.attempt_token)&&
    id(row.object_id)&&typeof row.object_updated_at==='string'&&Number.isFinite(Date.parse(row.object_updated_at))&&
    hash(row.binding_sha256)&&hash(row.output_sha256)&&
    Number.isSafeInteger(row.output_bytes)&&row.output_bytes>=100&&row.output_bytes<=MAX&&
    row.mime_type==='video/mp4'&&row.object_path===scope.shop_id+'/renders/'+scope.job_id+'/'+row.attempt_token+'.mp4'&&
    hash(row.terminal_evidence_sha256)&&row.terminal_evidence_sha256===row.attempt_evidence_sha256&&
    row.terminal_evidence_sha256===finalOutputEvidenceSha256(row))
  return Object.freeze({...scope,output_asset_id:row.output_asset_id,attempt_token:row.attempt_token,
    object_id:row.object_id,object_updated_at:row.object_updated_at,binding_sha256:row.binding_sha256,
    output_sha256:row.output_sha256,output_bytes:row.output_bytes,object_path:row.object_path,
    terminal_evidence_sha256:row.terminal_evidence_sha256})
}
function signedUrl(receipt,snap){
  need(receipt&&receipt.object_path===snap.object_path&&Number.isInteger(receipt.expires_in_seconds)&&
    receipt.expires_in_seconds>=1&&receipt.expires_in_seconds<=120&&
    typeof receipt.url==='string'&&receipt.url.length<=16384)
  const u=new URL(receipt.url)
  need(u.origin===ORIGIN&&!u.username&&!u.password&&!u.hash&&
    u.pathname==='/storage/v1/object/sign/retailgrowth-media/'+snap.object_path&&
    [...u.searchParams.keys()].length===1&&Boolean(u.searchParams.get('token')))
  return u.href
}
export async function deliverPrivateFinalVideo(scope,{readCurrentOutput,readPrivateBytes,signPrivateObject}={}){
  try{
    need(scope&&scopeKeys.every(k=>id(scope[k]))&&
      typeof readCurrentOutput==='function'&&typeof readPrivateBytes==='function'&&typeof signPrivateObject==='function')
    const fixed=Object.freeze(Object.fromEntries(scopeKeys.map(k=>[k,scope[k]])))
    const current=async()=>snapshot(await readCurrentOutput(fixed),fixed)
    const before=await current()
    // Trusted storage transport must stream at most the exact byte count;
    // this second check is defense in depth and never authorizes metadata alone.
    const bytes=await readPrivateBytes(before)
    need(bytes instanceof Uint8Array&&bytes.byteLength===before.output_bytes)
    const data=Buffer.from(bytes)
    try{
      need(data.subarray(4,8).toString('ascii')==='ftyp'&&
        createHash('sha256').update(data).digest('hex')===before.output_sha256)
    }finally{data.fill(0)}
    need(JSON.stringify(await current())===JSON.stringify(before))
    const signed=await signPrivateObject(before,120)
    const url=signedUrl(signed,before)
    // A signer must not log or publish the short-lived bearer URL. If the
    // underlying authority changes during signing, withhold the receipt.
    need(JSON.stringify(await current())===JSON.stringify(before))
    return Object.freeze({shop_id:fixed.shop_id,campaign_id:fixed.campaign_id,
      job_id:fixed.job_id,review_id:fixed.review_id,output_asset_id:before.output_asset_id,
      output_sha256:before.output_sha256,expires_in_seconds:signed.expires_in_seconds,url})
  }catch{throw Error('F7_FINAL_DELIVERY_DENIED')}
}
