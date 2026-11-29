import {test} from 'node:test'
import assert from 'node:assert/strict'
import {executeApprovedRenderPair} from './feature4-retained-render-pair.mjs'
const id=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`
function fixture(){
  const subjects=['a','b'].map((slot,i)=>({slot,page:{context:()=>slot},shopId:id(1+i),ownerId:id(3+i),campaignId:id(5+i),dayId:id(7+i),planId:id(9+i)}))
  const plans=new Map(subjects.map(s=>[s.slot,{plan_id:s.planId,shop_id:s.shopId,campaign_id:s.campaignId,status:'APPROVED',proposal_sha256:'a'.repeat(64),review_hash:'b'.repeat(64),proposal:{source_feature:'feature2',shop_id:s.shopId,campaign_id:s.campaignId,day_id:s.dayId,duration_seconds:30}}]))
  const history=new Map(), claims=new Set(), posts=[], checked=[], denied=[];let clock=0
  const services={verifyOwner:async()=>true,readPlan:async s=>plans.get(s.slot),findJob:async s=>history.get(s.slot)??null,
    submit:async s=>{posts.push(s.slot);const job={job_id:id(s.slot==='a'?20:21),shop_id:s.shopId,plan_id:s.planId,campaign_id:s.campaignId,status:'SUCCEEDED'};history.set(s.slot,job);return job},status:async(s,j)=>history.get(s.slot),
    checkDownload:async(s,j)=>{checked.push(s.slot);return true},denyForeign:async(s,o,j)=>{denied.push(s.slot+o.slot);return true},verifyPreviews:async()=>({a:{width:1080,height:1920,duration:30},b:{width:1080,height:1920,duration:30}})}
  const options={apiOrigin:'https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net',consent:'I_APPROVE_SYNTHETIC_FEATURE4_DEV_RENDER_TEST',verifyLiveReadiness:async()=>true,claimRender:async(shop,plan)=>{if(claims.has(plan))return false;claims.add(plan);return true},services,timeoutMs:1000,intervalMs:100,now:()=>clock,wait:async ms=>{clock+=ms}}
  return {subjects,plans,history,claims,posts,checked,denied,services,options,run:()=>executeApprovedRenderPair(subjects,options)}
}
test('two positive renders, reciprocal denial and repeat recovery without another POST',async()=>{const f=fixture();const a=await f.run();assert.deepEqual(f.posts,['a','b']);assert.deepEqual(f.checked,['a','b']);assert.deepEqual(f.denied,['ab','ba']);assert.deepEqual(await f.run(),a);assert.equal(f.posts.length,2)})
test('failed readiness or non-approved second plan prevents both submits',async()=>{for(const kind of ['guard','plan']){const f=fixture();if(kind==='guard')f.options.verifyLiveReadiness=async()=>false;else f.plans.get('b').status='DRAFT';await assert.rejects(f.run(),kind==='guard'?/LIVE_RENDER_RELEASE_NOT_PROVEN/:/APPROVED_EXACT_SOURCE_REQUIRED/);assert.equal(f.posts.length,0)}})
test('lost submit acknowledgement is not replayed',async()=>{const f=fixture();f.services.submit=async()=>{f.posts.push('a');throw Error('private error')};await assert.rejects(f.run(),/RENDER_SUBMISSION_UNCERTAIN_RECONCILE_ONLY/);await assert.rejects(f.run(),/RENDER_ALREADY_ATTEMPTED/);assert.equal(f.posts.length,1)})
test('wrong saved day, shared browser context and foreign history refused',async()=>{for(const kind of ['day','context','history']){const f=fixture();if(kind==='day')f.plans.get('b').proposal.day_id=id(90);else if(kind==='context')f.subjects[1].page.context=()=> 'a';else f.history.set('a',{job_id:id(91),shop_id:f.subjects[1].shopId,plan_id:id(92),campaign_id:id(93),status:'SUCCEEDED'});await assert.rejects(f.run());assert.equal(f.posts.length,0)}})
test('both private downloads, foreign denials and previews required',async()=>{for(const key of ['checkDownload','denyForeign','verifyPreviews']){const f=fixture();f.services[key]=async()=>false;await assert.rejects(f.run());assert.equal(f.posts.length,2)}})
test('poll timeout never resubmits',async()=>{const f=fixture();f.services.status=async s=>({...f.history.get(s.slot),status:'RUNNING'});await assert.rejects(f.run(),/RENDER_POLL_TIMEOUT/);assert.equal(f.posts.length,2)})
