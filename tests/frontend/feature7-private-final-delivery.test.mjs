import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {deliverPrivateFinalVideo,finalOutputEvidenceSha256} from '../../video-engine/feature7/private_final_delivery.mjs'
const uid=n=>'f7000000-0000-4000-8000-'+String(n).padStart(12,'0')
const scope={shop_id:uid(1),campaign_id:uid(2),actor_id:uid(3),review_id:uid(4),job_id:uid(5)}
const bytes=Buffer.alloc(120);bytes.write('ftyp',4)
const row={...scope,operation:'intelligent_edit',status:'SUCCEEDED',review_revision:1,review_current:true,
 rights_current:true,active_membership:true,private_bucket:true,native_output_verified:true,output_asset_id:uid(6),
 attempt_token:uid(7),object_id:uid(8),object_updated_at:'2026-11-30T00:00:00Z',binding_sha256:'b'.repeat(64),
 output_sha256:createHash('sha256').update(bytes).digest('hex'),output_bytes:bytes.length,mime_type:'video/mp4',
 object_path:scope.shop_id+'/renders/'+scope.job_id+'/'+uid(7)+'.mp4'}
row.terminal_evidence_sha256=finalOutputEvidenceSha256(row)
row.attempt_evidence_sha256=row.terminal_evidence_sha256
function fixture({change={},driftAt=0,badBytes=false,wrongPath=false}={}){
 let reads=0,signs=0
 return {counts:()=>({reads,signs}),deps:{
  readCurrentOutput:async()=>{reads++;return {...row,...change,...(reads===driftAt?{rights_current:false}:{})}},
  readPrivateBytes:async()=>badBytes?Buffer.alloc(bytes.length):Buffer.from(bytes),
  signPrivateObject:async(snap,ttl)=>{signs++;assert.equal(ttl,120)
    return {object_path:snap.object_path,expires_in_seconds:120,url:'https://jeearzffnjbvghwjjjrf.supabase.co/storage/v1/object/sign/retailgrowth-media/'+(wrongPath?uid(9)+'/renders/'+scope.job_id+'/'+uid(7)+'.mp4':snap.object_path)+'?token=fixture'}}
 }}
}
test('exact verified terminal output can be delivered after three authority reads',async()=>{
 const f=fixture();const result=await deliverPrivateFinalVideo(scope,f.deps)
 assert.equal(result.output_sha256,row.output_sha256);assert.equal(result.output_asset_id,row.output_asset_id)
 assert.deepEqual(f.counts(),{reads:3,signs:1})
})
test('foreign, revoked, running, unverified, changed bytes or generation deny before signing',async()=>{
 for(const opts of [{change:{shop_id:uid(9)}},{change:{review_current:false}},
 {change:{status:'RUNNING'}},{change:{native_output_verified:false}},
 {change:{object_path:'other'}},{change:{terminal_evidence_sha256:'a'.repeat(64)}},
 {change:{attempt_evidence_sha256:'a'.repeat(64)}},{change:{object_id:uid(9)}},
 {change:{output_sha256:'f'.repeat(64)}},{badBytes:true},{driftAt:2}]){
   const f=fixture(opts);await assert.rejects(()=>deliverPrivateFinalVideo(scope,f.deps),/F7_FINAL_DELIVERY_DENIED/)
   assert.equal(f.counts().signs,0)
 }
})
test('foreign signed path or post-sign revocation never returned',async()=>{
 for(const opts of [{wrongPath:true},{driftAt:3}]){
  const f=fixture(opts);await assert.rejects(()=>deliverPrivateFinalVideo(scope,f.deps),/F7_FINAL_DELIVERY_DENIED/)
  assert.equal(f.counts().signs,1)
 }
})
