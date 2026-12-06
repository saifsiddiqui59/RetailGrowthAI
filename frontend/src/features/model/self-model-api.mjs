// "My model": the business owner's own face/body as a private try-on model.
// The browser uploads the owner's photos privately (the normal upload path,
// declared as owned), then saves the model through database RPCs that check
// the caller is the shop OWNER, that each photo is their own upload to this
// shop and that the consent box was ticked. The newest saved model becomes
// the shop's default for try-on. Object paths never reach the browser.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
export const SELF_MODEL_ROLES = Object.freeze([
  { id: 'face', label: 'Face (clear, front-facing)' },
  { id: 'body', label: 'Full body' },
  { id: 'hand', label: 'Hand (for rings, watches)' },
])
export const SELF_MODEL_MAX_PHOTOS = 10
export const SELF_MODEL_LABEL_MAX = 40
export const SELF_MODEL_UPLOAD_NOTE = 'Photo of myself, taken by me or for me, for my own try-on model'

export function cleanLabel(text) {
  return String(text || '').replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim()
}

// What the save button needs: 1-10 distinct photos with a known role, at
// least one face, a 1-40 character name and the consent box ticked.
export function selfModelProblem({ label, photos, consent }) {
  const name = cleanLabel(label)
  if (!Array.isArray(photos) || photos.length === 0) return 'Add at least one photo of yourself.'
  if (photos.length > SELF_MODEL_MAX_PHOTOS) return 'Use at most 10 photos.'
  const ids = new Set()
  for (const p of photos) {
    if (!p || !UUID.test(p.asset || '') || ids.has(p.asset)) return 'Choose your photos again.'
    if (!SELF_MODEL_ROLES.some(r => r.id === p.role)) return 'Mark each photo as face, full body or hand.'
    ids.add(p.asset)
  }
  if (!photos.some(p => p.role === 'face')) return 'Add at least one clear face photo.'
  if (name.length < 1 || name.length > SELF_MODEL_LABEL_MAX) return 'Name your model in 1 to 40 characters.'
  if (consent !== true) return 'Tick the consent box to save your model.'
  return ''
}

export function selfModelError(cause) {
  const m = String(cause?.message || cause || '')
  if (/only the business owner/i.test(m) || /42501|not allowed/i.test(m)) return 'Only the business owner can save or change their own model.'
  if (/consent/i.test(m)) return 'Tick the consent box to save your model.'
  if (/already has 3/i.test(m)) return 'This business already has 3 own models. Remove one first.'
  if (/face photo/i.test(m)) return 'Add at least one clear face photo.'
  if (/uploaded to this business/i.test(m)) return 'Use photos of yourself that you uploaded here.'
  if (/only once/i.test(m)) return 'Each photo can be added only once.'
  if (/face, body or hand/i.test(m)) return 'Mark each photo as face, full body or hand.'
  return 'Your model could not be saved. Try again in a moment.'
}

function checkModels(rows) {
  if (!Array.isArray(rows) || rows.length > 20) throw new Error('Your models could not be verified')
  return rows.map(r => {
    if (!r || !UUID.test(r.id || '') || typeof r.label !== 'string' || !['ACTIVE', 'REVOKED'].includes(r.status) ||
        !Array.isArray(r.photos) || r.photos.some(p => !p || !UUID.test(p.asset || '') ||
          !SELF_MODEL_ROLES.some(x => x.id === p.role)) ||
        JSON.stringify(r).includes('object_path')) {
      throw new Error('Your models could not be verified')
    }
    return Object.freeze({ ...r, is_default: r.is_default === true && r.status === 'ACTIVE' })
  })
}

export function createSelfModelApi({ origin, publishableKey, tokenProvider, fetchImpl = globalThis.fetch }) {
  const base = String(origin || '').replace(/\/+$/, '')
  if (!/^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(base) || !publishableKey || typeof tokenProvider !== 'function') {
    throw new Error('My model is not configured')
  }
  async function rpc(name, body) {
    const token = await tokenProvider()
    if (!token) throw new Error('Sign in again to continue')
    const res = await fetchImpl(base + '/rest/v1/rpc/' + name, {
      method: 'POST', redirect: 'error', cache: 'no-store',
      headers: { apikey: publishableKey, Authorization: 'Bearer ' + token,
        'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
    })
    const text = await res.text()
    let data = null
    try { data = text ? JSON.parse(text) : null } catch { data = null }
    if (!res.ok) throw new Error(data?.message || 'Request failed')
    return data
  }
  async function consent() {
    const c = await rpc('self_model_consent', {})
    if (!c || c.version !== 'v1' || typeof c.text !== 'string' || c.text.length < 40) {
      throw new Error('The consent statement could not be read')
    }
    return Object.freeze({ version: c.version, text: c.text })
  }
  async function list(shopId) {
    if (!UUID.test(shopId || '')) throw new Error('Invalid business')
    return checkModels(await rpc('self_models', { p_shop: shopId }))
  }
  async function save(shopId, { label, photos, consent: ticked, consentVersion }) {
    if (!UUID.test(shopId || '')) throw new Error('Invalid business')
    const problem = selfModelProblem({ label, photos, consent: ticked })
    if (problem) throw new Error(problem)
    const id = await rpc('self_model_save', {
      p_shop: shopId, p_label: cleanLabel(label),
      p_photos: photos.map(p => ({ asset: p.asset, role: p.role })),
      p_consent: true, p_consent_version: consentVersion,
    })
    if (!UUID.test(id || '')) throw new Error('Your model was not confirmed')
    return id
  }
  async function revoke(shopId, modelId) {
    if (!UUID.test(shopId || '') || !UUID.test(modelId || '')) throw new Error('Invalid model')
    return (await rpc('self_model_revoke', { p_shop: shopId, p_model: modelId })) === true
  }
  async function makeDefault(shopId, modelId) {
    if (!UUID.test(shopId || '') || !UUID.test(modelId || '')) throw new Error('Invalid model')
    return (await rpc('self_model_set_default', { p_shop: shopId, p_model: modelId })) === true
  }
  return Object.freeze({ consent, list, save, revoke, makeDefault })
}
