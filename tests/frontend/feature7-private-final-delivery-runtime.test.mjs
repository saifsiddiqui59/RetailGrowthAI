import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {deliverPrivateFinalVideo,finalOutputEvidenceSha256} from '../../video-engine/feature7/private_final_delivery.mjs'
import {createFinalDeliveryRuntime} from '../../video-engine/feature7/private_final_delivery_runtime.mjs'

const ORIGIN='https://jeearzffnjbvghwjjjrf.supabase.co'
const KEY='service-role-fixture-key-not-real'
const uid=n=>'f7000000-0000-4000-8000-'+String(n).padStart(12,'0')
const scope={shop_id:uid(1),campaign_id:uid(2),actor_id:uid(3),review_id:uid(4),job_id:uid(5)}
const bytes=Buffer.alloc(4096);bytes.write('ftyp',4)
const row={...scope,operation:'intelligent_edit',status:'SUCCEEDED',review_revision:1,review_current:true,
 rights_current:true,active_membership:true,private_bucket:true,native_output_verified:true,output_asset_id:uid(6),
 attempt_token:uid(7),object_id:uid(8),object_updated_at:'2026-12-01T00:00:00.000000Z',binding_sha256:'b'.repeat(64),
 output_sha256:createHash('sha256').update(bytes).digest('hex'),output_bytes:bytes.length,mime_type:'video/mp4',
 object_path:scope.shop_id+'/renders/'+scope.job_id+'/'+uid(7)+'.mp4'}
row.terminal_evidence_sha256=finalOutputEvidenceSha256(row)
row.attempt_evidence_sha256=row.terminal_evidence_sha256

const stream=(chunks)=>new ReadableStream({start(c){for(const x of chunks)c.enqueue(x);c.close()}})
const reply=(status,body,{headers={},redirected=false}={})=>({ok:status>=200&&status<300,status,redirected,
 headers:new Headers(headers),body:body instanceof ReadableStream?body:null,
 text:async()=>typeof body==='string'?body:JSON.stringify(body)})

function server({rpcRow=row,chunks=[bytes.subarray(0,1000),bytes.subarray(1000)],length=bytes.length,
  signed='/object/sign/retailgrowth-media/'+row.object_path+'?token=t',storageStatus=200,redirected=false}={}){
 const calls=[]
 const fetchImpl=async(url,init)=>{
  calls.push({url,method:init.method,redirect:init.redirect,auth:init.headers.authorization,body:init.body})
  assert.equal(init.redirect,'error')
  assert.equal(init.headers.apikey,KEY)
  if(url===ORIGIN+'/rest/v1/rpc/feature7_final_output'){
   assert.deepEqual(JSON.parse(init.body),{p_shop:scope.shop_id,p_campaign:scope.campaign_id,
    p_actor:scope.actor_id,p_review:scope.review_id,p_job:scope.job_id})
   return reply(200,rpcRow)
  }
  if(url===ORIGIN+'/storage/v1/object/authenticated/retailgrowth-media/'+row.object_path)
   return reply(storageStatus,stream(chunks),{headers:{'content-length':String(length)},redirected})
  if(url===ORIGIN+'/storage/v1/object/sign/retailgrowth-media/'+row.object_path){
   assert.deepEqual(JSON.parse(init.body),{expiresIn:120})
   return reply(200,{signedURL:signed})
  }
  return reply(404,'')
 }
 return {calls,fetchImpl}
}

test('runtime delivers the exact private output through RPC, capped read and signer',async()=>{
 const s=server()
 const out=await deliverPrivateFinalVideo(scope,createFinalDeliveryRuntime({serviceKey:KEY,fetchImpl:s.fetchImpl}))
 assert.equal(out.output_sha256,row.output_sha256)
 assert.equal(out.expires_in_seconds,120)
 assert.equal(out.url,ORIGIN+'/storage/v1/object/sign/retailgrowth-media/'+row.object_path+'?token=t')
 assert.equal(s.calls.filter(c=>c.url.endsWith('/rpc/feature7_final_output')).length,3)
 assert.equal(s.calls.filter(c=>c.url.includes('/object/sign/')).length,1)
 assert.ok(s.calls.every(c=>c.auth==='Bearer '+KEY))
})

test('null registry row, oversized or short stream, wrong length, redirect or HTTP error deny',async()=>{
 for(const opts of [{rpcRow:null},{chunks:[bytes,Buffer.alloc(1)]},{chunks:[bytes.subarray(0,100)]},
   {length:bytes.length+1},{redirected:true},{storageStatus:403},
   {signed:'/object/sign/retailgrowth-media/'+uid(9)+'/renders/x.mp4?token=t'},
   {signed:'https://evil.example/object/sign/retailgrowth-media/'+row.object_path}]){
  const s=server(opts)
  await assert.rejects(()=>deliverPrivateFinalVideo(scope,createFinalDeliveryRuntime({serviceKey:KEY,fetchImpl:s.fetchImpl})),
   /F7_FINAL_DELIVERY_DENIED/,JSON.stringify(Object.keys(opts)))
 }
})

test('runtime refuses another origin, missing key and unsafe paths',async()=>{
 assert.throws(()=>createFinalDeliveryRuntime({origin:'https://evil.example',serviceKey:KEY,fetchImpl:()=>{}}))
 assert.throws(()=>createFinalDeliveryRuntime({serviceKey:'',fetchImpl:()=>{}}))
 const rt=createFinalDeliveryRuntime({serviceKey:KEY,fetchImpl:async()=>{throw Error('no network')}})
 await assert.rejects(()=>rt.readPrivateBytes({object_path:'../../secret',output_bytes:200}),/RUNTIME_DENIED/)
 await assert.rejects(()=>rt.signPrivateObject({object_path:row.object_path},3600),/RUNTIME_DENIED/)
})
