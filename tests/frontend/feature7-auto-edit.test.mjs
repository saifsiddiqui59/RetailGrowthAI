import test from 'node:test'
import assert from 'node:assert/strict'
import {requestAutoEdit,listMyAutoEdits,listAutoEditCampaigns,verifyMp4,autoEditMessage}
 from '../../frontend/src/features/video/feature7-auto-edit.mjs'

const DEV='https://jeearzffnjbvghwjjjrf.supabase.co'
const uid=n=>'f7a00000-0000-4000-8000-'+String(n).padStart(12,'0')
const actor=uid(3),shop=uid(1),campaign=uid(2),req=uid(4),name=uid(5)
const b64=o=>Buffer.from(JSON.stringify(o)).toString('base64url')
const jwt=(c={})=>'h.'+b64({role:'authenticated',sub:actor,is_anonymous:false,...c})+'.s'
const reply=(body,{ok=true,redirected=false}={})=>({ok,redirected,text:async()=>JSON.stringify(body)})
const ctx=(fetchImpl,token=jwt())=>({supabaseUrl:DEV,publishableKey:'sb_publishable_fixture_key_x',
 tokenProvider:async()=>token,actorId:actor,fetchImpl})
const mp4=(size=4096,type='video/mp4')=>{const b=new Uint8Array(size);b.set([0,0,0,24,0x66,0x74,0x79,0x70]);
 return new Blob([b],{type})}

test('uploads to the shop uploads folder without upsert, then queues only ids and the path',async()=>{
 const calls=[]
 const out=await requestAutoEdit({shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:true,newId:()=>name,
  ...ctx(async(url,init)=>{calls.push({url,init});
   return calls.length===1?reply({Key:'x'}):reply({request_id:req,state:'QUEUED'})})})
 assert.deepEqual(out,{requestId:req,state:'QUEUED'})
 const path=shop+'/uploads/'+name+'.mp4'
 assert.equal(calls[0].url,DEV+'/storage/v1/object/retailgrowth-media/'+path)
 assert.equal(calls[0].init.headers['x-upsert'],'false')
 assert.equal(calls[0].init.headers['content-type'],'video/mp4')
 assert.equal(calls[0].init.redirect,'error')
 assert.equal(calls[1].url,DEV+'/rest/v1/rpc/feature7_request_owned_auto_edit')
 assert.deepEqual(JSON.parse(calls[1].init.body),{p_shop:shop,p_campaign:campaign,p_path:path,p_owner_confirmed:true})
})

test('database reasons come back as bounded codes with friendly text',async()=>{
 let n=0
 const out=await requestAutoEdit({shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:true,newId:()=>name,
  ...ctx(async()=>++n===1?reply({}):reply({error:'approve_video_plan_first'}))})
 assert.deepEqual(out,{error:'approve_video_plan_first'})
 assert.match(autoEditMessage('approve_video_plan_first'),/Approve a video plan/)
 assert.match(autoEditMessage('<script>'),/could not finish/)
 assert.match(autoEditMessage('confirm_video_ownership'),/I own this video/)
})

test('non-MP4, oversized, unconfirmed rights, foreign tokens and redirects never upload',async()=>{
 let uploads=0
 const ok=async()=>{uploads++;return reply({request_id:req,state:'QUEUED'})}
 assert.deepEqual(await requestAutoEdit({shopId:shop,campaignId:campaign,file:mp4(4096,'video/quicktime'),
  confirmedRights:true,...ctx(ok)}),{error:'unsupported_video_format'})
 assert.equal(await verifyMp4(mp4(25*1024*1024+1)),false)
 assert.equal(await verifyMp4(new Blob([new Uint8Array(4096)],{type:'video/mp4'})),false)
 assert.equal(uploads,0)
 const deny=[
  {shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:false,...ctx(ok)},
  {shopId:shop,campaignId:'x',file:mp4(),confirmedRights:true,...ctx(ok)},
  {shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:true,...ctx(ok,jwt({sub:uid(9)}))},
  {shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:true,...ctx(ok,jwt({is_anonymous:true}))},
  {shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:true,...ctx(ok),supabaseUrl:'https://evil.example'},
  {shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:true,newId:()=>name,...ctx(async()=>reply({},{redirected:true}))},
  {shopId:shop,campaignId:campaign,file:mp4(),confirmedRights:true,newId:()=>'../x',...ctx(ok)},
 ]
 for(const c of deny)await assert.rejects(()=>requestAutoEdit(c),/F7_AUTO_EDIT_DENIED/)
 assert.equal(uploads,0)
})

test('status and campaign lists validate every row',async()=>{
 const rows=[{request_id:req,campaign_id:campaign,state:'FAILED',failure:'no_speech_found',review_id:null}]
 assert.deepEqual(await listMyAutoEdits({shopId:shop,...ctx(async()=>reply(rows))}),
  [{requestId:req,campaignId:campaign,state:'FAILED',failure:'no_speech_found',reviewId:null}])
 await assert.rejects(()=>listMyAutoEdits({shopId:shop,...ctx(async()=>reply([{...rows[0],state:'APPROVED'}]))}),/DENIED/)
 await assert.rejects(()=>listMyAutoEdits({shopId:shop,...ctx(async()=>reply([{...rows[0],failure:'Bad Text'}]))}),/DENIED/)
 assert.deepEqual(await listAutoEditCampaigns({shopId:shop,...ctx(async()=>reply(
  [{campaign_id:campaign,shop_id:shop},{campaign_id:campaign,shop_id:shop}]))}),[campaign])
 await assert.rejects(()=>listAutoEditCampaigns({shopId:shop,...ctx(async()=>reply([{campaign_id:campaign,shop_id:uid(7)}]))}),/DENIED/)
})
