import test from 'node:test'
import assert from 'node:assert/strict'
import {listApprovedReviews,requestEditRender} from '../../frontend/src/features/video/feature7-render-request.mjs'

const DEV='https://jeearzffnjbvghwjjjrf.supabase.co'
const uid=n=>'f7000000-0000-4000-8000-'+String(n).padStart(12,'0')
const actor=uid(3),shop=uid(1),review=uid(4),job=uid(5)
const b64=o=>Buffer.from(JSON.stringify(o)).toString('base64url')
const jwt=(c={})=>'h.'+b64({role:'authenticated',sub:actor,is_anonymous:false,...c})+'.s'
const reply=(body,{ok=true,redirected=false}={})=>({ok,redirected,text:async()=>JSON.stringify(body)})
const ctx=(fetchImpl,token=jwt())=>({supabaseUrl:DEV,publishableKey:'sb_publishable_fixture_key_x',
 tokenProvider:async()=>token,actorId:actor,fetchImpl})

test('request posts only the review id with the user JWT and returns the job',async()=>{
 const calls=[]
 const out=await requestEditRender({reviewId:review,confirmed:true,...ctx(async(url,init)=>{
  calls.push({url,init});return reply({job_id:job,status:'QUEUED',review_id:review})})})
 assert.deepEqual(out,{jobId:job,status:'QUEUED'})
 assert.equal(calls[0].url,DEV+'/rest/v1/rpc/feature7_request_edit_render')
 assert.deepEqual(JSON.parse(calls[0].init.body),{p_review:review})
 assert.equal(calls[0].init.redirect,'error')
 assert.equal(calls[0].init.credentials,'omit')
 assert.match(calls[0].init.headers.authorization,/^Bearer h\./)
})

test('no confirmation, foreign token, mismatched or null replies, redirects and errors deny',async()=>{
 const ok=async()=>reply({job_id:job,status:'QUEUED',review_id:review})
 const cases=[
  {reviewId:review,confirmed:false,...ctx(ok)},
  {reviewId:'x',confirmed:true,...ctx(ok)},
  {reviewId:review,confirmed:true,...ctx(ok,jwt({sub:uid(9)}))},
  {reviewId:review,confirmed:true,...ctx(ok,jwt({role:'anon'}))},
  {reviewId:review,confirmed:true,...ctx(async()=>reply(null))},
  {reviewId:review,confirmed:true,...ctx(async()=>reply({job_id:job,status:'QUEUED',review_id:uid(8)}))},
  {reviewId:review,confirmed:true,...ctx(async()=>reply({job_id:job,status:'APPROVED',review_id:review}))},
  {reviewId:review,confirmed:true,...ctx(async()=>reply({},{redirected:true}))},
  {reviewId:review,confirmed:true,...ctx(async()=>reply({},{ok:false}))},
  {reviewId:review,confirmed:true,...ctx(ok),supabaseUrl:'https://evil.example'},
 ]
 for(const c of cases)await assert.rejects(()=>requestEditRender(c),/F7_RENDER_REQUEST_DENIED/)
})

test('approved review listing is scoped to the user and carries no media',async()=>{
 let seen
 const rows=await listApprovedReviews({shopId:shop,...ctx(async url=>{seen=new URL(url)
  return reply([{id:review,campaign_id:uid(2),decided_at:'2026-12-01T00:00:00Z'}])})})
 assert.deepEqual(rows,[{id:review,campaignId:uid(2),decidedAt:'2026-12-01T00:00:00Z'}])
 assert.equal(seen.searchParams.get('reviewer_id'),'eq.'+actor)
 assert.equal(seen.searchParams.get('state'),'eq.APPROVED')
 assert.equal(seen.searchParams.get('select'),'id,campaign_id,decided_at')
 await assert.rejects(()=>listApprovedReviews({shopId:shop,...ctx(async()=>reply([{id:'bad'}]))}),/DENIED/)
})

test('finished edit link: DB check first, then gateway sign; never user-JWT storage signing',async()=>{
 const {getFinalOutputLink}=await import('../../frontend/src/features/video/feature7-render-request.mjs')
 const asset=uid(6),token=uid(7)
 const row={review_id:review,job_id:job,shop_id:shop,output_asset_id:asset,output_sha256:'a'.repeat(64),output_bytes:2048}
 const good=DEV+'/storage/v1/object/sign/retailgrowth-media/'+shop+'/renders/'+job+'/'+token+'.mp4?token=x'
 const make=(r,s)=>{const urls=[];return [urls,async u=>{urls.push(u);return reply(u.includes('/rpc/')?r:s)}]}
 let [urls,f]=make(row,{url:good,expires_in_seconds:60})
 const out=await getFinalOutputLink({reviewId:review,...ctx(f)})
 assert.equal(out.url,good)
 assert.equal(urls[0],DEV+'/rest/v1/rpc/feature7_my_final_output')
 assert.equal(new URL(urls[1]).pathname,'/functions/v1/private-media')
 assert.equal(new URL(urls[1]).searchParams.get('mode'),'sign')
 ;[urls,f]=make(null,null)
 assert.equal(await getFinalOutputLink({reviewId:review,...ctx(f)}),null)
 assert.equal(urls.length,1)
 const bad=[
  [{...row,review_id:uid(8)},{url:good,expires_in_seconds:60}],
  [{...row,output_bytes:'2048'},{url:good,expires_in_seconds:60}],
  [row,{url:good,expires_in_seconds:3600}],
  [row,{url:good.replace(job,uid(9)),expires_in_seconds:60}],
  [row,{url:'https://evil.example/storage/v1/object/sign/retailgrowth-media/'+shop+'/renders/'+job+'/'+token+'.mp4?token=x',expires_in_seconds:60}],
  [row,{url:good.replace(token+'.mp4',token+'.mp4/../x'),expires_in_seconds:60}],
 ]
 for(const [r,s] of bad){[,f]=make(r,s);await assert.rejects(()=>getFinalOutputLink({reviewId:review,...ctx(f)}),/DENIED/)}
})
