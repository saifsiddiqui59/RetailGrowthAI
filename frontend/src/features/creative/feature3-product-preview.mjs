import {feature3ContextKey} from './feature3-context.mjs'
const UUID4=/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const MIME=new Set(['image/png','image/jpeg','image/webp'])
const LICENSE=new Set(['owned','cc0','commercial','royalty_free'])
export const MAX_PRODUCT_PREVIEWS=5
export function feature3ProductScope({shopId,campaignId,day,persisted,assets}) {
  const scope=feature3ContextKey({shopId,campaignId,dayId:day?.id})
  if(!scope||persisted!==true||day?.shop_id!==shopId||!Array.isArray(assets)) return {key:'',ids:[]}
  const scenes=day.instagram?.reel?.storyboard
  if(!Array.isArray(scenes))return {key:scope,ids:[]}
  const allowed=new Set(assets.filter(row=>row&&row.shop_id===shopId&&
    UUID4.test(row.id||'')&&row.source==='UPLOAD'&&MIME.has(row.mime_type)&&
    LICENSE.has(row.license_name)).map(row=>row.id))
  const ids=[...new Set(scenes.map(scene=>scene?.asset_id).filter(id=>allowed.has(id)))].slice(0,MAX_PRODUCT_PREVIEWS)
  return {key:scope+'/'+ids.join(','),ids}
}
export async function loadFeature3Product({api,client,shopId,assetId,isCurrent,decode,open,release}) {
  let url
  try {
    if(!isCurrent())return null
    const before=await api.getRegisteredSource(shopId,assetId)
    if(!isCurrent())return null
    const result=await client.downloadPrivateImage(shopId,assetId)
    if(!isCurrent())return null
    if(!result?.blob||result.blob.type!==before.mime_type||
       result.blob.size<100||result.blob.size>25*1024*1024)return null
    url=open(result.blob)
    const image=await decode(url)
    if(!isCurrent())return null
    if(!image||image.complete!==true||!Number.isFinite(image.naturalWidth)||
       !Number.isFinite(image.naturalHeight)||image.naturalWidth<1||image.naturalHeight<1||
       image.naturalWidth*image.naturalHeight>24_000_000)return null
    const after=await api.getRegisteredSource(shopId,assetId)
    if(!isCurrent()||after.mime_type!==before.mime_type||after.license_name!==before.license_name)return null
    const accepted={image,url,assetId,receipt:Object.freeze({...after})}
    url=null
    return accepted
  } finally {
    if(url)release(url)
  }
}

/** Final bounded metadata recheck after the full sequential preview batch.
 * This is not a transaction or continuous rights monitor. The actual signed
 * API and backend save/render rights checks remain authoritative.
 */
export async function recheckFeature3Products({api,shopId,accepted,isCurrent}) {
  if(!Array.isArray(accepted)||accepted.length>MAX_PRODUCT_PREVIEWS||!isCurrent())return false
  const seen=new Set()
  for(const item of accepted){
    if(!item||typeof item.assetId!=='string'||!UUID4.test(item.assetId)||
       seen.has(item.assetId)||item.receipt?.shop_id!==shopId||
       item.receipt?.media_asset_id!==item.assetId||!isCurrent())return false
    seen.add(item.assetId)
    const fresh=await api.getRegisteredSource(shopId,item.assetId)
    if(!isCurrent()||fresh?.shop_id!==shopId||fresh?.media_asset_id!==item.assetId||
       fresh.mime_type!==item.receipt.mime_type||fresh.license_name!==item.receipt.license_name||
       fresh.registered!==true||fresh.private_bytes_verified!==false||
       fresh.model_reviewed!==false||fresh.gpu_eligible!==false)return false
  }
  return isCurrent()
}
