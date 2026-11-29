import test from 'node:test'
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {feature3ProductScope,loadFeature3Product,recheckFeature3Products} from '../../frontend/src/features/creative/feature3-product-preview.mjs'
import {createFeature3Api} from '../../frontend/src/features/creative/feature3-api.mjs'
const sid='a1000000-0000-4000-8000-000000000001',cid='a1000000-0000-4000-8000-000000000002',did='a1000000-0000-4000-8000-000000000003',aid='a1000000-0000-4000-8000-000000000004'
const row={id:aid,shop_id:sid,source:'UPLOAD',mime_type:'image/png',license_name:'owned'}
const day={id:did,shop_id:sid,instagram:{reel:{storyboard:[{asset_id:aid},{asset_id:aid},{asset_id:cid}]}}}
const receipt={shop_id:sid,media_asset_id:aid,mime_type:'image/png',license_name:'owned',registered:true,private_bytes_verified:false,model_reviewed:false,gpu_eligible:false}
test('only saved day, same-shop registered uploaded storyboard assets qualify',()=>{
 const input={shopId:sid,campaignId:cid,day,persisted:true,assets:[row]}
 assert.deepEqual(feature3ProductScope(input).ids,[aid])
 for(const patch of [{persisted:false},{shopId:cid},{assets:[{...row,source:'GENERATED'}]},{assets:[{...row,shop_id:cid}]},{assets:[{...row,license_name:'unknown'}]}]){
  assert.deepEqual(feature3ProductScope({...input,...patch}).ids,[])
 }
})
test('signed source metadata rejects forged approval, URL or foreign ID',async()=>{
 for(const bad of [{...receipt,gpu_eligible:true},{...receipt,media_asset_id:cid},{...receipt,url:'https://invalid.test'}]){
  const api=createFeature3Api({baseUrl:'https://api.invalid',tokenProvider:async()=>'test',fetchImpl:async()=>({ok:true,json:async()=>bad})})
  await assert.rejects(api.getRegisteredSource(sid,aid),/Untrusted/)
 }
 const api=createFeature3Api({baseUrl:'https://api.invalid',tokenProvider:async()=>'test',fetchImpl:async(url,options)=>{
  assert.equal(url,'https://api.invalid/api/shops/'+sid+'/feature3-source-assets/'+aid)
  assert.equal(options.method,'GET')
  return {ok:true,json:async()=>receipt}
 }})
 assert.deepEqual(await api.getRegisteredSource(sid,aid),receipt)
})
test('product preview checks signed registration twice and cleans late or revoked bytes',async()=>{
 for(const mode of ['success','revoked','stale','badDimensions']){
  let current=true,checks=0,released=[],opened=0
  const result=await loadFeature3Product({shopId:sid,assetId:aid,
    api:{getRegisteredSource:async()=>{checks++;return {...receipt,license_name:mode==='revoked'&&checks===2?'cc0':'owned'}}},
    client:{downloadPrivateImage:async()=>({blob:new Blob([new Uint8Array(200)],{type:'image/png'})})},
    isCurrent:()=>current,open:()=>{opened++;return 'blob:test'},
    release:url=>released.push(url),decode:async()=>{if(mode==='stale')current=false;return {complete:true,naturalWidth:mode==='badDimensions'?100000:320,naturalHeight:400}}
  })
  assert.equal(opened,1)
  if(mode==='success'){assert.equal(result.url,'blob:test');assert.equal(checks,2);assert.deepEqual(released,[])}
  else{assert.equal(result,null);assert.deepEqual(released,['blob:test'])}
 }
})
test('host compiles and explicitly connects current private photos to editor',async()=>{
 const require=createRequire(new URL('../../frontend/package.json',import.meta.url))
 const {transformWithEsbuild}=await import(require.resolve('vite'))
 for(const file of ['Feature3ProductPreviewHost.jsx','Feature3PosterHost.jsx']){
  const source=await readFile(new URL('../../frontend/src/features/creative/'+file,import.meta.url),'utf8')
  await transformWithEsbuild(source,file,{loader:'jsx'})
  assert.doesNotMatch(source,/fetch\(|localStorage|service_role/)
 }
})

test('full preview batch rechecks each accepted source before exposing pixels',async()=>{
 const aid2='a1000000-0000-4000-8000-000000000005'
 const accepted=[{assetId:aid,receipt},{assetId:aid2,receipt:{...receipt,media_asset_id:aid2}}]
 for(const mode of ['valid','changed','foreign','stale','duplicate','unavailable']){
  let current=true,calls=[]
  const api={getRegisteredSource:async(s,id)=>{
   assert.equal(s,sid);calls.push(id)
   if(mode==='unavailable')throw Error('source unavailable')
   if(mode==='stale')current=false
   return {...receipt,media_asset_id:mode==='foreign'?cid:id,
     license_name:mode==='changed'&&id===aid?'cc0':'owned'}
  }}
  const args={api,shopId:sid,accepted:mode==='duplicate'?[accepted[0],accepted[0]]:accepted,isCurrent:()=>current}
  if(mode==='unavailable')await assert.rejects(recheckFeature3Products(args),/unavailable/)
  else assert.equal(await recheckFeature3Products(args),mode==='valid')
  assert.deepEqual(calls,mode==='valid'?[aid,aid2]:[aid])
 }
 const source=await readFile(new URL('../../frontend/src/features/creative/Feature3ProductPreviewHost.jsx',import.meta.url),'utf8')
 assert.match(source,/if\(!await recheckFeature3Products\(/)
 assert.ok(source.indexOf('await recheckFeature3Products')<source.indexOf('setState({visit,images,busy:false'))
})
