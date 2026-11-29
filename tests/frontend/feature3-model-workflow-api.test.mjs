import test from 'node:test'
import assert from 'node:assert/strict'
import {randomUUID} from 'node:crypto'
import {readFileSync} from 'node:fs'
import {feature3ModelWorkflowSessionKey,feature3ModelOperationGate} from '../../frontend/src/features/creative/feature3-model-workflow-scope.mjs'
import {createFeature3ModelWorkflowApi,verifyPrivateModelOriginalUploadReceipt} from '../../frontend/src/features/creative/feature3-model-workflow-api.mjs'
const shop=randomUUID(),model=randomUUID(),media=randomUUID(),event=randomUUID()
const checks={adult_synthetic:true,likeness_and_consent:true,image_license:true,
 private_media_integrity:true,visual_quality:true,approved_uses:true}
const imported={shop_id:shop,model_id:model,media_asset_id:media,status:'PENDING_REVIEW',rights_revision:1,
 rights_verified:false,evidence_verified:false,gpu_authorized:false,generation_executed:false}
const newModel={model_id:model,media_asset_id:media,source_kind:'retailer_licensed',label:'Fictional studio model',
 image_sha256:'a'.repeat(64),license_id:'REVIEWED-COMMERCIAL',license_evidence_sha256:'b'.repeat(64),
 attribution:'Test-only fictional source',approved_uses:['poster','video_reference']}
const review={decision:'APPROVE',expected_revision:1,image_sha256:'a'.repeat(64),
 evidence_revision:1,checks,notes:'Human-reviewed fictional model source'}
function api(receipt,opts={}) {
 let calls=[]
 const client=createFeature3ModelWorkflowApi({baseUrl:'https://example.test',tokenProvider:opts.tokenProvider||(()=> 'test-jwt'),
  fetchImpl:async(url,options)=>{calls.push({url,options});if(opts.fail)throw Error('503 timeout')
   const contractStatus = /\/(import|register)$/.test(url) ? 201 : 200
   return {ok:opts.status===undefined,status:opts.status||contractStatus,json:async()=>receipt}
  }})
 return {client,calls}
}
test('pending-only signed import preserves no-GPU and exact payload',async()=>{
 const {client,calls}=api(imported);const result=await client.importPendingModel(shop,newModel)
 assert.equal(result.status,'PENDING_REVIEW');assert.equal(result.gpu_authorized,false)
 assert.equal(calls.length,1);assert.match(calls[0].url,/feature3-models\/import$/)
 assert.equal(calls[0].options.redirect,'error')
 assert.equal(calls[0].options.headers.Authorization,'Bearer test-jwt')
 assert.deepEqual(Object.keys(JSON.parse(calls[0].options.body)).sort(),Object.keys(newModel).sort())
})
test('import denied forged approval or raw Storage pointer before HTTP',async()=>{
 const {client,calls}=api(imported)
 await assert.rejects(client.importPendingModel(shop,{...newModel,status:'APPROVED'}))
 await assert.rejects(client.importPendingModel(shop,{...newModel,object_path:'foreign/shop.png'}))
 assert.equal(calls.length,0)
})
test('import receipt with approved flag denied',async()=>{
 const {client}=api({...imported,rights_verified:true})
 await assert.rejects(client.importPendingModel(shop,newModel),/Untrusted/)
})
test('signed six-check reviewer approval emits durable audit only',async()=>{
 const receipt={shop_id:shop,model_id:model,status:'APPROVED',rights_revision:2,
  review_event_id:event,audit_persisted:true,gpu_enabled:false,generation_executed:false}
 const {client,calls}=api(receipt);const result=await client.reviewModel(shop,model,review)
 assert.equal(result.rights_revision,2);assert.equal(result.gpu_enabled,false)
 assert.equal(calls.length,1);assert.match(calls[0].url,/review$/)
 assert.deepEqual(JSON.parse(calls[0].options.body).checks,checks)
})
test('unverified check cannot approve and cannot dispatch',async()=>{
 const {client,calls}=api(null)
 await assert.rejects(client.reviewModel(shop,model,{...review,checks:{...checks,image_license:false}}))
 await assert.rejects(client.reviewModel(shop,model,{...review,checks:{...checks,wrong:true}}))
 assert.equal(calls.length,0)
})
test('explicit rejection records failed check and no spend',async()=>{
 const receipt={shop_id:shop,model_id:model,status:'REJECTED',rights_revision:2,
  review_event_id:event,audit_persisted:true,gpu_enabled:false,generation_executed:false}
 const {client}=api(receipt)
 const result=await client.reviewModel(shop,model,{...review,decision:'REJECT',checks:{...checks,visual_quality:false}})
 assert.equal(result.status,'REJECTED')
})
test('revocation uses signed exact current revision and reason',async()=>{
 const receipt={shop_id:shop,model_id:model,status:'REVOKED',rights_revision:4,
  review_event_id:event,audit_persisted:true,gpu_enabled:false,generation_executed:false}
 const {client,calls}=api(receipt)
 const result=await client.revokeModel(shop,model,{expected_revision:3,image_sha256:'a'.repeat(64),
  reason:'Source commercial rights have been withdrawn'})
 assert.equal(result.status,'REVOKED');assert.match(calls[0].url,/revoke$/)
})
test('foreign or inconsistent durable review receipt denied',async()=>{
 const {client}=api({shop_id:randomUUID(),model_id:model,status:'APPROVED',rights_revision:2,
  review_event_id:event,audit_persisted:true,gpu_enabled:false,generation_executed:false})
 await assert.rejects(client.reviewModel(shop,model,review),/Untrusted/)
})
test('expired session denied before any HTTP call',async()=>{
 const {client,calls}=api(imported,{tokenProvider:()=>''})
 await assert.rejects(client.importPendingModel(shop,newModel),/sign in/)
 assert.equal(calls.length,0)
})
test('browser cannot substitute service or publishable project keys for signed user',async()=>{
 for(const key of ['sb_secret_fake','sb_publishable_fake']){
  const {client,calls}=api(imported,{tokenProvider:()=>key})
  await assert.rejects(client.importPendingModel(shop,newModel),/sign in/)
  assert.equal(calls.length,0)
 }
})
test('signed model POST denies redirected, foreign or asynchronous receipts without replay',async()=>{
 const urls=['https://different.test/api/foreign','https://example.test/unexpected']
 for(const scenario of [
   {redirected:true,url:'https://example.test'},
   ...urls.map(url=>({url})),
   {status:202},
   {status:200},
   {status:204},
 ]) {
   const calls=[]
   const client=createFeature3ModelWorkflowApi({
     baseUrl:'https://example.test',tokenProvider:()=> 'test-jwt',
     fetchImpl:async(url,options)=>{
       calls.push({url,options})
       return {ok:true,status:201,redirected:false,...scenario,
               json:async()=>imported}
     },
   })
   await assert.rejects(client.importPendingModel(shop,newModel))
   assert.equal(calls.length,1,'unknown POST must never replay')
   assert.equal(calls[0].options.redirect,'error')
   assert.equal(calls[0].options.credentials,'omit')
 }
})

test('model REST status contract accepts import/register 201 and review/revoke 200 only',async()=>{
 const tested = []
 const registered={shop_id:shop,model_id:model,media_asset_id:media,
  image_sha256:'a'.repeat(64),registered:true,byte_sha_verified:false,
  license_verified:false,status:'SOURCE_REGISTERED_PENDING_EVIDENCE',gpu_authorized:false}
 const approved={shop_id:shop,model_id:model,status:'APPROVED',rights_revision:2,
  review_event_id:event,audit_persisted:true,gpu_enabled:false,generation_executed:false}
 for(const [method,body,success,wrongStatus] of [
  ['importPendingModel',newModel,imported,200],
  ['registerModelOriginal',sourceRegistration,registered,200],
  ['reviewModel',review,approved,201],
 ]) {
  const run=async status=>{
   const calls=[]
   const client=createFeature3ModelWorkflowApi({
    baseUrl:'https://example.test',tokenProvider:()=> 'test-jwt',
    fetchImpl:async(url,opts)=>{calls.push(url);return {
     ok:true,status,json:async()=>success
    }},
   })
   if(method==='reviewModel')return {run:client[method](shop,model,body),calls}
   return {run:client[method](shop,body),calls}
  }
  const good=await run(method==='reviewModel'?200:201)
  await good.run
  assert.equal(good.calls.length,1)
  const bad=await run(wrongStatus)
  await assert.rejects(bad.run,/confirmation unknown/)
  assert.equal(bad.calls.length,1)
  tested.push(method)
 }
 assert.deepEqual(tested,['importPendingModel','registerModelOriginal','reviewModel'])
})

test('signed reviewer does not apply a late revoke confirmation after session change',()=>{
 const ui=readFileSync(new URL(
   '../../frontend/src/features/creative/Feature3SignedModelWorkflow.jsx',
   import.meta.url),'utf8')
 assert.match(ui,/result=await api\.revokeModel[\s\S]*?if\(!isCurrent\(\)\)return\s+setRevision/)
 assert.match(ui,/if\(!isCurrent\(\)\)return\s+setReceipt\(result\)/)
 assert.match(ui,/const isCurrent=\(\)=>current\.current\.revision===revision/)
})

test('ambiguous 409 or 503 POST does not retry',async()=>{
 for(const opt of [{status:409},{fail:true}]) {
  const {client,calls}=api(null,opt)
  await assert.rejects(client.importPendingModel(shop,newModel))
  assert.equal(calls.length,1)
 }
})
test('untrusted base URLs cannot direct JWT to alternative origin',()=>{
 for(const baseUrl of ['http://example.test','https://example.test/path','https://user@example.test','https://example.test/?token=x']){
  assert.throws(()=>createFeature3ModelWorkflowApi({baseUrl,tokenProvider:()=> 'test'}))
 }
})

const sourceRegistration={model_id:model,image_sha256:'a'.repeat(64),
 license_name:'owned',license_url:null,attribution:'Fictional adult model generated by our own team'}
test('signed original media registration is unverified and never GPU-authorized',async()=>{
 const receipt={shop_id:shop,model_id:model,media_asset_id:media,
  image_sha256:'a'.repeat(64),registered:true,byte_sha_verified:false,
  license_verified:false,status:'SOURCE_REGISTERED_PENDING_EVIDENCE',gpu_authorized:false}
 const {client,calls}=api(receipt)
 const result=await client.registerModelOriginal(shop,sourceRegistration)
 assert.equal(result.registered,true); assert.equal(result.license_verified,false)
 assert.equal(calls.length,1)
 assert.match(calls[0].url,/feature3-model-originals\/register$/)
 assert.equal(calls[0].options.headers.Authorization,'Bearer test-jwt')
 assert.deepEqual(JSON.parse(calls[0].options.body),sourceRegistration)
})
test('original registration cannot self-certify rights, change shop or send raw object paths',async()=>{
 const receipt={shop_id:shop,model_id:model,media_asset_id:media,
  image_sha256:'a'.repeat(64),registered:true,byte_sha_verified:true,
  license_verified:true,status:'SOURCE_REGISTERED_PENDING_EVIDENCE',gpu_authorized:true}
 const {client,calls}=api(receipt)
 await assert.rejects(client.registerModelOriginal(shop,sourceRegistration),/Untrusted/)
 assert.equal(calls.length,1)
 for(const invalid of [
  {...sourceRegistration,object_path:'foreign/private'},
  {...sourceRegistration,license_name:'cc0',license_url:null},
  {...sourceRegistration,image_sha256:'bad'},
 ])await assert.rejects(client.registerModelOriginal(shop,invalid))
 assert.equal(calls.length,1)
})

test('private original Storage receipt is scoped before a separate registration POST',()=>{
 const digest='a'.repeat(64)
 const upload={shop_id:shop,model_id:model,
  object_path:shop+'/model-library/'+model+'/'+digest+'.png',
  image_sha256:digest,bytes:1024,upload_only:true,
  rights_verified:false,registered:false}
 const verified=verifyPrivateModelOriginalUploadReceipt(upload,shop,model)
 assert.equal(verified.image_sha256,digest)
 assert.equal(verified.shop_id,shop)
 assert.equal(Object.isFrozen(verified),true)
 assert.equal('object_path' in verified,false)
 for(const invalid of [
  {...upload,shop_id:randomUUID()},
  {...upload,model_id:randomUUID()},
  {...upload,object_path:shop+'/model-library/'+randomUUID()+'/'+digest+'.png'},
  {...upload,image_sha256:'b'.repeat(64)},
  {...upload,bytes:0},
  {...upload,bytes:25*1024*1024+1},
  {...upload,upload_only:false},
  {...upload,rights_verified:true},
  {...upload,registered:true},
  {...upload,approved:true},
  null,
 ])assert.throws(()=>verifyPrivateModelOriginalUploadReceipt(invalid,shop,model))
})

test('F3-11 reviewer remounts all private state after shop or signed API rotation',()=>{
 const old={name:'old signed provider'},replacement={name:'new signed provider'}
 const key=feature3ModelWorkflowSessionKey(shop,old)
 assert.equal(key,feature3ModelWorkflowSessionKey(shop,old))
 assert.notEqual(key,feature3ModelWorkflowSessionKey(randomUUID(),old))
 assert.notEqual(key,feature3ModelWorkflowSessionKey(shop,replacement))
 for(const invalid of [null,undefined,'string',42])assert.equal(feature3ModelWorkflowSessionKey(shop,invalid),null)
 assert.equal(feature3ModelWorkflowSessionKey('invalid-shop',old),null)
 const ui=readFileSync(new URL('../../frontend/src/features/creative/Feature3SignedModelWorkflow.jsx',import.meta.url),'utf8')
 assert.match(ui,/const scopeKey=feature3ModelWorkflowSessionKey\(shopId,api\)/)
 assert.match(ui,/key=\{scopeKey\+':'\+\(disabled\?'disabled':'enabled'\)\}/)
 assert.match(ui,/current\.current\.api===api/)
 assert.match(ui,/current\.current\.revision===revision/)
 assert.match(ui,/revision:prior\.revision\+1/)
 assert.ok((ui.match(/finally\{gate\.release\(ticket\);if\(isCurrent\(\)\)setBusy\(false\)\}/g)||[]).length===2)
 assert.match(ui,/if\(!isCurrent\(\)\)return \/\/ Never start a second POST/)
 assert.match(ui,/if\(!isCurrent\(\)\)return\s+if\(registration\.model_id/)
 assert.ok((ui.match(/if\(!isCurrent\(\)\)return/g)||[]).length>=4)
})
test('F3-13 signed model POST never sends malformed JWT or ambient credentials',async()=>{
 for(const token of ['bad\nInjected','bad\rInjected','my token',
    ' token','abc\tdef','untrusted\u0080jwt','é.jwt','bad\u2028token']){
   const {client,calls}=api(imported,{tokenProvider:()=>token})
   await assert.rejects(client.importPendingModel(shop,newModel),/sign in/)
   assert.equal(calls.length,0)
 }
 const {client,calls}=api(imported)
 await client.importPendingModel(shop,newModel)
 assert.equal(calls.length,1)
 assert.equal(calls[0].options.credentials,'omit')
 assert.equal(calls[0].options.referrerPolicy,'no-referrer')
 assert.equal(calls[0].options.redirect,'error')
})

test('same signed model shop is single-flight across gallery remount; other shops remain independent',()=>{
 const provider={},other={}
 const a=feature3ModelOperationGate(shop,provider)
 const first=a.begin()
 assert.ok(first)
 assert.equal(a.busy(),true)
 assert.equal(feature3ModelOperationGate(shop,provider),a)
 assert.equal(a.begin(),null)
 const foreign=feature3ModelOperationGate(randomUUID(),provider)
 const rotated=feature3ModelOperationGate(shop,other)
 const f=foreign.begin(),r=rotated.begin()
 assert.ok(f);assert.ok(r)
 assert.equal(a.release(f),false)
 assert.equal(a.release(first),true)
 const next=a.begin()
 assert.ok(next)
 assert.equal(a.release(first),false)
 assert.equal(a.release(next),true)
 assert.equal(foreign.release(f),true)
 assert.equal(rotated.release(r),true)
 assert.equal(feature3ModelOperationGate('bad',provider),null)
 const ui=readFileSync(new URL('../../frontend/src/features/creative/Feature3SignedModelWorkflow.jsx',import.meta.url),'utf8')
 assert.equal((ui.match(/gate\?\.begin\(\)/g)||[]).length,2)
 assert.ok(ui.includes('mounted.current=false'))
 assert.ok(ui.includes('current.current.disabled!==true && mounted.current'))
})
