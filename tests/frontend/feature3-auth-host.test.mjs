import test from 'node:test'
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {createRequire} from 'node:module'

const frontendRequire = createRequire(new URL('../../frontend/package.json', import.meta.url))
const creative = '../../frontend/src/features/creative/'
test('manual rights-scoped Feature3 host compiles, defaults off and never fetches third-party images',async()=>{
  const host=await readFile(new URL(creative+'Feature3PosterHost.jsx',import.meta.url),'utf8')
  const dashboard=await readFile(new URL('../../frontend/src/features/campaigns/CampaignDashboard.jsx',import.meta.url),'utf8')
  const {transformWithEsbuild}=await import(frontendRequire.resolve('vite'))
  await transformWithEsbuild(host,'Feature3PosterHost.jsx',{loader:'jsx'})
  await transformWithEsbuild(dashboard,'CampaignDashboard.jsx',{loader:'jsx'})
  assert.match(host,/VITE_FEATURE3_V2_ENABLED === 'true'/)
  assert.match(host,/MAX_MODEL_PREVIEWS = 5/)
  assert.match(host,/client\.downloadPrivateImage\(scope, model\.media_asset_id\)/)
  assert.match(host,/globalThis\.crypto\.subtle\.digest\('SHA-256'/)
  assert.match(host,/fingerprint !== model\.image_sha256/)
  assert.match(host,/api\.listModels\(scope\)/)
  assert.match(host,/scopedFeature3Preview/)
  assert.match(host,/scopedFeature3Preview\(preview, shopId, api\)/)
  assert.match(host,/setPreview\(\{scope, api:provider, models:accepted/)
  assert.match(host,/current/)
  assert.match(host,/isCurrent/)
  assert.match(host,/nonce\.current/)
  assert.match(host,/createFeature3PrivateModelUrlLedger/)
  assert.match(host,/previewLedger\.current\.releaseAll\(\)/)
  assert.match(host,/modelReadTicket\.current!==null/)
  assert.match(host,/cloneElement\(children/)
  assert.ok(!host.includes('fetch('))
  assert.ok(!host.includes('localStorage'))
  assert.ok(!host.includes('service_role'))
  assert.match(dashboard,/<Feature3PosterHost client=\{client\} shopId=\{shopId\}>/)
  assert.match(dashboard,/<PosterStudio key=/)
})
test('private model RLS metadata and local decode never grant provider approval',async()=>{
  const js=await readFile(new URL(creative+'feature3-api.mjs',import.meta.url),'utf8')
  assert.match(js,/model\.scope!=='shop'/)
  assert.match(js,/model\.owner_shop_id!==sid/)
  assert.match(js,/model\.status!=='APPROVED'/)
  assert.match(js,/server_document_sha256/)
  assert.ok(!js.includes('retry('))
})


test('private model previews require unchanged current signed catalog after byte download',async()=>{
  const {currentFeature3ModelCatalog,modelPreviewsStillCurrent}=await import(creative+'feature3-private-preview.mjs')
  const shop='a1000000-0000-4000-8000-000000000001'
  const row={schema:'retailgrowth.model-library.v1',model_id:'a1000000-0000-4000-8000-000000000002',
    owner_shop_id:shop,scope:'shop',status:'APPROVED',synthetic_adult:true,
    image_sha256:'a'.repeat(64),media_asset_id:'a1000000-0000-4000-8000-000000000003',
    label:'Synthetic adult fashion model',license_id:'CC0-1.0',attribution:'',approved_uses:['poster']}
  const previous=currentFeature3ModelCatalog([row],shop)
  assert.ok(previous instanceof Map)
  assert.equal(modelPreviewsStillCurrent(previous,[row],[{...row}],shop),true)
  for(const fresh of [[],[{...row,status:'REVOKED'}],[{...row,image_sha256:'b'.repeat(64)}],
    [{...row,license_id:'REVIEWED-COMMERCIAL'}],[{...row,approved_uses:['video_reference']}],
    [{...row,owner_shop_id:row.media_asset_id}],[row,row], [{...row,private_url:'https://invalid.test'}]]) {
    assert.equal(modelPreviewsStillCurrent(previous,[row],fresh,shop),false)
  }
  assert.equal(currentFeature3ModelCatalog([row,{...row,model_id:'a1000000-0000-4000-8000-000000000004'}],shop),null)
  const host=await readFile(new URL(creative+'Feature3PosterHost.jsx',import.meta.url),'utf8')
  assert.match(host,/const fresh = await api\.listModels\(scope\)/)
  assert.ok(host.indexOf('modelPreviewsStillCurrent(catalog, accepted, fresh, scope)') < host.indexOf('models:accepted'))
})
