import test from 'node:test'
import assert from 'node:assert/strict'
import {listMyShorts,decideShort,shortLink,shortCropLabel}
 from '../../frontend/src/features/video/feature7-auto-edit.mjs'

const DEV='https://jeearzffnjbvghwjjjrf.supabase.co'
const uid=n=>'f7b00000-0000-4000-8000-'+String(n).padStart(12,'0')
const actor=uid(3),shop=uid(1),short=uid(2),req=uid(4),asset=uid(5)
const b64=o=>Buffer.from(JSON.stringify(o)).toString('base64url')
const jwt=(c={})=>'h.'+b64({role:'authenticated',sub:actor,is_anonymous:false,...c})+'.s'
const reply=(body,{ok=true}={})=>({ok,redirected:false,text:async()=>JSON.stringify(body)})
const ctx=(fetchImpl,token=jwt())=>({supabaseUrl:DEV,publishableKey:'sb_publishable_fixture_key_x',
 tokenProvider:async()=>token,actorId:actor,fetchImpl})
const row=(o={})=>({short_id:short,request_id:req,index:1,start_ms:2000,end_ms:14000,crop_mode:'FACE_TRACK',
 captions_burned:true,state:'PREVIEW',asset_id:asset,subtitles:'1\n...',...o})

test('lists only well-formed own previews through the database RPC',async()=>{
 const calls=[]
 const out=await listMyShorts({shopId:shop,...ctx(async(url,init)=>{calls.push({url,init});
  return reply([row(),row({short_id:uid(6),index:2,state:'DISCARDED',asset_id:null,subtitles:null})])})})
 assert.equal(calls[0].url,DEV+'/rest/v1/rpc/feature7_my_shorts')
 assert.deepEqual(JSON.parse(calls[0].init.body),{p_shop:shop})
 assert.deepEqual(out[0],{shortId:short,requestId:req,index:1,seconds:12,cropMode:'FACE_TRACK',
  captionsBurned:true,state:'PREVIEW',assetId:asset})
 assert.equal(out[1].assetId,null)
 assert.equal(shortCropLabel('FACE_TRACK'),'Follows the speaker')
 for(const bad of [row({crop_mode:'toString'}),row({state:'DISCARDED'}),row({index:4}),row({asset_id:'x'})])
  await assert.rejects(()=>listMyShorts({shopId:shop,...ctx(async()=>reply([bad]))}),/F7_AUTO_EDIT_DENIED/)
})

test('keep or discard sends only ids and a boolean',async()=>{
 let body
 assert.equal(await decideShort({shopId:shop,shortId:short,keep:true,
  ...ctx(async(url,init)=>{assert.equal(url,DEV+'/rest/v1/rpc/feature7_shorts_decide');body=JSON.parse(init.body);return reply(true)})}),true)
 assert.deepEqual(body,{p_shop:shop,p_short:short,p_keep:true})
 await assert.rejects(()=>decideShort({shopId:shop,shortId:short,keep:'yes',...ctx(async()=>reply(true))}),/F7_AUTO_EDIT_DENIED/)
})

test('video links come only from the gateway and only for this shop renders',async()=>{
 const signed=DEV+'/storage/v1/object/sign/retailgrowth-media/'+shop+'/renders/'+uid(7)+'/'+uid(8)+'.mp4?token=t'
 let url
 const link=await shortLink({shopId:shop,assetId:asset,download:true,
  ...ctx(async(u)=>{url=u;return reply({url:signed,mime_type:'video/mp4'})})})
 assert.ok(url.startsWith(DEV+'/functions/v1/private-media?'))
 assert.equal(new URL(link).searchParams.get('download'),'short.mp4')
 for(const bad of [{url:signed.replace(shop,uid(9)),mime_type:'video/mp4'},{url:'https://evil.example/x',mime_type:'video/mp4'},
  {url:signed,mime_type:'image/png'}])
  await assert.rejects(()=>shortLink({shopId:shop,assetId:asset,...ctx(async()=>reply(bad))}),/F7_AUTO_EDIT_DENIED/)
})
