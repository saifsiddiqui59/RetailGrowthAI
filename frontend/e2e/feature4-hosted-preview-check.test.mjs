import test from 'node:test'
import assert from 'node:assert/strict'
import {validatePreviewSnapshot, verifyTwoRecoveredPreviews} from './feature4-hosted-preview-check.mjs'
const shop='11111111-1111-4111-8111-111111111111'
const job='33333333-3333-4333-8333-333333333333'
const lease='44444444-4444-4444-8444-444444444444'
const valid={src:'https://jeearzffnjbvghwjjjrf.supabase.co/storage/v1/object/sign/retailgrowth-media/'+shop+'/renders/'+job+'/'+lease+'.mp4?token=fixture-not-real',readyState:1,width:1080,height:1920,duration:30}
test('private preview returns no token',()=>assert.deepEqual(validatePreviewSnapshot(valid,shop,job,30),{width:1080,height:1920,duration:30}))
test('foreign tenant, public or off-origin preview denied',()=>{
  for(const src of [valid.src.replace(shop,'22222222-2222-4222-8222-222222222222'),valid.src.replace('/sign/','/public/'),valid.src.replace('jeearzffnjbvghwjjjrf.supabase.co','foreign.example'),valid.src.split('?')[0]]) assert.throws(()=>validatePreviewSnapshot({...valid,src},shop,job,30),/FOREIGN_OR_PUBLIC_PREVIEW/)
})
test('not loaded, wrong shape or duration denied',()=>{
  for(const delta of [{readyState:0},{width:720},{height:1280},{duration:20},{duration:NaN}]) assert.throws(()=>validatePreviewSnapshot({...valid,...delta},shop,job,30),/INVALID_PREVIEW_MEDIA/)
})

test('same shop but wrong job, noncanonical lease, duplicate token denied',()=>{
  for (const src of [valid.src.replace(job,'55555555-5555-4555-8555-555555555555'),valid.src.replace(lease,'other'),valid.src+'&token=second']) {
    assert.throws(()=>validatePreviewSnapshot({...valid,src},shop,job,30),/FOREIGN_OR_PUBLIC_PREVIEW/)
  }
})
const id=i=>String(i).repeat(8)+'-'+String(i).repeat(4)+'-4'+String(i).repeat(3)+'-8'+String(i).repeat(3)+'-'+String(i).repeat(12)
function subjects() {
  const a={},b={}
  return [{slot:'a',page:{context:()=>a},shopId:id(1),planId:id(2),jobId:id(3),duration:30},
          {slot:'b',page:{context:()=>b},shopId:id(4),planId:id(5),jobId:id(6),duration:30}]
}
test('two positive distinct shop previews; redact callback extra fields',async()=>{
  const s=subjects(), calls=[]
  const out=await verifyTwoRecoveredPreviews(s,async(page,ids)=>{
    calls.push(ids.jobId); return {width:1080,height:1920,duration:30,src:'do not retain'}
  })
  assert.deepEqual(calls,s.map(x=>x.jobId))
  assert.deepEqual(out,{a:{width:1080,height:1920,duration:30},b:{width:1080,height:1920,duration:30}})
})
test('shared browser or duplicate job rejected before any preview',async()=>{
  for(const key of ['shopId','jobId','planId','page']) {
    const s=subjects(); s[1][key]=s[0][key]
    await assert.rejects(verifyTwoRecoveredPreviews(s,()=>assert.fail()),/DISTINCT_PREVIEW_SUBJECTS_REQUIRED/)
  }
  const s=subjects(); s[1].page={context:s[0].page.context}
  await assert.rejects(verifyTwoRecoveredPreviews(s,()=>assert.fail()),/DISTINCT_BROWSER_CONTEXTS_REQUIRED/)
})
test('second shop failure cannot be accepted',async()=>{
  const s=subjects(); let count=0
  await assert.rejects(verifyTwoRecoveredPreviews(s,async()=>{
    if(++count===2) throw Error('second private preview denied')
    return {width:1080,height:1920,duration:30}
  }),/second private preview denied/)
})
