/** Prevent decoded tenant-owned images reaching another shop on the
 * intervening paint before React effect teardown. Does not grant RLS rights.
 */
export function scopedFeature3Preview(preview, shopId, currentApi = null) {
  if (!preview || preview.scope !== shopId ||
      (currentApi !== null && preview.api !== currentApi) ||
      !Array.isArray(preview.models) || !preview.imageMap ||
      typeof preview.imageMap !== 'object') {
    return {models:[], imageMap:{}, busy:false, message:''}
  }
  return preview
}


/** Release one failed, previously opened private model preview immediately.
 * Successful candidates stay owned by the host's scoped unmount/reload cleanup.
 * No remote URL or signed Storage link is ever eligible for release.
 */
export function discardFailedPrivateModelPreview(opened, url, revokeURL = value => URL.revokeObjectURL(value)) {
  if (!Array.isArray(opened) || typeof url !== 'string' || !url.startsWith('blob:') ||
      typeof revokeURL !== 'function') throw Error('Only local model-preview Blob cleanup allowed')
  const index = opened.indexOf(url)
  if (index < 0) return false
  // Preserve the ownership ledger on revoke failure so caller cleanup can
  // retry without losing the only reference to a private local URL.
  revokeURL(url)
  opened.splice(index, 1)
  return true
}


/** Per-browser-session model preview URL ledger.
 * Revoke failures keep exact URL ownership for later retries without allowing
 * those pixels to remain in an authorized React presentation state.
 * Never caches media bytes, JWTs, signed links or external image origins.
 */
export function createFeature3PrivateModelUrlLedger(
  revokeURL = url => URL.revokeObjectURL(url)
) {
  if (typeof revokeURL !== 'function') throw Error('Private URL cleanup required')
  const owned = new Set()
  const valid = value => typeof value === 'string' &&
    value.startsWith('blob:') && value.length < 4096 &&
    !/[\s\x00-\x1f\x7f]/.test(value)
  const releaseOne = url => {
    if(!owned.has(url))return false
    revokeURL(url)
    owned.delete(url)
    return true
  }
  const releaseMany = urls => {
    if(!Array.isArray(urls))throw Error('Owned private URL list required')
    let failed=false
    for(const url of new Set(urls)) {
      if(!owned.has(url))continue
      try {releaseOne(url)} catch {failed=true}
    }
    if(failed)throw Error('Private model preview cleanup pending')
    return owned.size
  }
  return Object.freeze({
    track(url) {
      if(!valid(url) || owned.has(url))throw Error('Only new local private Blob URLs allowed')
      owned.add(url)
      return url
    },
    release:releaseOne,
    releaseMany,
    releaseAll() {return releaseMany([...owned])},
    pendingCount() {return owned.size},
    owns(url) {return owned.has(url)},
  })
}

/** A current model catalog read is metadata only, but a changed or absent
 * approved row must hide its decoded pixels before they reach the editor.
 * The backend still independently verifies rights on every actual save/use.
 */
const MODEL_UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const MODEL_FIELDS = new Set(['schema','model_id','owner_shop_id','scope','status',
  'synthetic_adult','image_sha256','media_asset_id','label','license_id','attribution','approved_uses'])
function modelPreviewIdentity(row, shopId) {
  if (!row || typeof row !== 'object' || Array.isArray(row) ||
      Object.keys(row).length !== MODEL_FIELDS.size ||
      Object.keys(row).some(key => !MODEL_FIELDS.has(key)) ||
      row.schema !== 'retailgrowth.model-library.v1' || row.scope !== 'shop' ||
      row.owner_shop_id !== shopId || row.status !== 'APPROVED' || row.synthetic_adult !== true ||
      typeof row.model_id !== 'string' || !MODEL_UUID.test(row.model_id) ||
      typeof row.media_asset_id !== 'string' || !MODEL_UUID.test(row.media_asset_id) ||
      typeof row.image_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(row.image_sha256) ||
      typeof row.label !== 'string' || !row.label.trim() || row.label.length > 64 ||
      typeof row.attribution !== 'string' || row.attribution.length > 200 ||
      !['CC0-1.0','CC-BY-4.0','REVIEWED-COMMERCIAL'].includes(row.license_id) ||
      (row.license_id === 'CC-BY-4.0' && !row.attribution.trim()) ||
      !Array.isArray(row.approved_uses) || row.approved_uses.length !== 1 ||
      row.approved_uses[0] !== 'poster') return null
  return JSON.stringify([row.model_id,row.media_asset_id,row.image_sha256,row.label,
    row.license_id,row.attribution])
}
export function currentFeature3ModelCatalog(rows, shopId) {
  if (typeof shopId !== 'string' || !MODEL_UUID.test(shopId) ||
      !Array.isArray(rows) || rows.length > 50) return null
  const models = new Map(), assets = new Set()
  for (const row of rows) {
    const identity = modelPreviewIdentity(row,shopId)
    if (!identity || models.has(row.model_id) || assets.has(row.media_asset_id)) return null
    models.set(row.model_id,identity)
    assets.add(row.media_asset_id)
  }
  return models
}
export function modelPreviewsStillCurrent(previous, accepted, fresh, shopId) {
  const catalog = currentFeature3ModelCatalog(fresh,shopId)
  return previous instanceof Map && catalog instanceof Map && Array.isArray(accepted) &&
    accepted.every(row => {
      const identity = modelPreviewIdentity(row,shopId)
      return identity !== null && previous.get(row.model_id) === identity &&
        catalog.get(row.model_id) === identity
    })
}
