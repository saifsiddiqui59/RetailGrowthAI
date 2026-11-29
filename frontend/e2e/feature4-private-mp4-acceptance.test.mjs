import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile, stat } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { exactPrivateMp4Url, verifyProbe, verifyPrivateMp4 } from './feature4-private-mp4-acceptance.mjs'
const shopId='11111111-1111-4111-8111-111111111111',jobId='22222222-2222-4222-8222-222222222222',lease='33333333-3333-4333-8333-333333333333'
const context={shopId,jobId}
const url='https://jeearzffnjbvghwjjjrf.supabase.co/storage/v1/object/sign/retailgrowth-media/'+shopId+'/renders/'+jobId+'/'+lease+'.mp4?token=fixture-not-real'
const bytes=new Uint8Array(11000).fill(7)
const good={streams:[{codec_type:'video',codec_name:'h264',width:1080,height:1920},{codec_type:'audio',codec_name:'aac'}],format:{duration:'30'}}
const response=(body=bytes,headers={'content-type':'video/mp4','content-length':String(bytes.length)},status=200)=>new Response(body,{headers,status})
test('exact signed object belongs to selected shop and job',()=>{
  assert.equal(exactPrivateMp4Url(url,shopId,jobId),url)
  for(const u of [url.replace(shopId,lease),url.replace(jobId,lease),url.replace('/sign/','/public/'),url.replace('jeearzffnjbvghwjjjrf.supabase.co','evil.invalid'),url+'&token=x',url+'&download=x',url.split('?')[0],url.replace(lease,'invalid')]) assert.throws(()=>exactPrivateMp4Url(u,shopId,jobId),/INVALID_MP4_SCOPE/)
})
test('actual probe contract requires H264 AAC 1080x1920 duration and unique streams',()=>{
  assert.equal(verifyProbe(good,30),true)
  for(const p of [{...good,streams:[good.streams[0]]},{...good,streams:[...good.streams,good.streams[0]]},{...good,format:{duration:'3'}},{...good,streams:[{...good.streams[0],width:720},good.streams[1]]},{...good,streams:[good.streams[0],{...good.streams[1],codec_name:'opus'}]}]) assert.throws(()=>verifyProbe(p,30),/INVALID_MP4_PROBE/)
})
test('bounded private download, no credentials, private file and cleanup',async()=>{
  let path,calls=0
  const result=await verifyPrivateMp4(url,30,context,{fetchImpl:async(u,options)=>{
    calls++;assert.equal(u,url);assert.equal(options.redirect,'error');assert.equal(options.credentials,'omit');assert.equal(options.headers,undefined);return response()
  },probe:async(p,d)=>{path=p;assert.equal(d,30);assert.equal((await stat(p)).mode&0o777,0o600);assert.deepEqual(await readFile(p),Buffer.from(bytes));return true}})
  assert.equal(result,true);assert.equal(calls,1);assert.equal(existsSync(path),false)
})
test('no fetch on foreign job',async()=>{
  await assert.rejects(verifyPrivateMp4(url,30,{shopId,jobId:lease},{fetchImpl:()=>assert.fail()}),/INVALID_MP4_SCOPE/)
})
test('reject wrong MIME, response status, oversize declaration, short and mismatched length before probing',async()=>{
  for(const r of [response(bytes,{'content-type':'text/html'}),response(null,{},403),response(bytes,{'content-type':'video/mp4','content-length':String(81*1024*1024)}),response(new Uint8Array(5),{'content-type':'video/mp4'}),response(bytes,{'content-type':'video/mp4','content-length':'12000'})]) await assert.rejects(verifyPrivateMp4(url,30,context,{fetchImpl:async()=>r,probe:()=>assert.fail()}),/PRIVATE_MP4_ACCEPTANCE_FAILED/)
})
test('decoder or network failure is redacted and temp file removed',async()=>{
  let path
  await assert.rejects(verifyPrivateMp4(url,30,context,{fetchImpl:async()=>response(),probe:p=>{path=p;throw Error(url)}}),/^Error: PRIVATE_MP4_ACCEPTANCE_FAILED$/)
  assert.equal(existsSync(path),false)
  await assert.rejects(verifyPrivateMp4(url,30,context,{fetchImpl:()=>{throw Error(url)}}),/^Error: PRIVATE_MP4_ACCEPTANCE_FAILED$/)
})
