// Try-on on My model (owner request 2026-12-06): the business owner picks a
// garment photo they uploaded, describes it in one line, and gets pictures of
// their own saved model wearing it, made on a GPU. The browser only queues and
// lists requests through two database RPCs that check the caller is the shop
// OWNER; a protected workflow runs the GPU and registers the PNGs. Pictures are
// fetched only through the private-media gateway, which re-checks the live
// session and ACTIVE membership on every request.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
export const SELF_TRYON_STATUSES = Object.freeze(['QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED'])
export const SELF_TRYON_TEXT_MIN = 3
export const SELF_TRYON_TEXT_MAX = 300
export const SELF_TRYON_UPLOAD_NOTE = 'Garment photo from my shop, for try-on on my own model'

export function cleanGarmentText(text) {
  return String(text || '').replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim()
}

export function selfTryOnError(cause) {
  const m = String(cause?.message || cause || '')
  if (/already in progress/i.test(m)) return 'A try-on is already being made for this business. Wait for it to finish.'
  if (/daily try-on limit/i.test(m)) return 'You have made 5 try-ons today. Try again tomorrow.'
  if (/save your model/i.test(m)) return 'Save your model above first.'
  if (/garment photos?/i.test(m)) return 'Choose one of your uploaded garment photos.'
  if (/3 to 300 characters/i.test(m)) return 'Describe the garment in 3 to 300 characters.'
  if (/not allowed|permission|42501/i.test(m)) return 'Only the business owner can make try-on pictures of their own model.'
  return 'The try-on could not be started. Try again in a moment.'
}

export function selfTryOnStatusText(row) {
  if (!row) return ''
  if (row.status === 'QUEUED') {
    return 'Waiting for the GPU' + (Number.isInteger(row.queue_position) && row.queue_position > 1
      ? ' (' + row.queue_position + ' in line)' : '') + '. It usually starts within a few minutes.'
  }
  if (row.status === 'RUNNING') return 'The GPU is making your try-on pictures. This takes about 6 to 10 minutes.'
  if (row.status === 'SUCCEEDED') return 'Your try-on pictures are ready.'
  if (row.status === 'FAILED') {
    return row.error_code === 'NOT_ALLOWED'
      ? 'This try-on could not use your model (it may have been removed). Save your model and try again.'
      : 'The GPU run did not finish. You can try again.'
  }
  return ''
}

function checkRows(rows, shopId) {
  if (!Array.isArray(rows) || rows.length > 20) throw new Error('Try-on list could not be verified')
  return rows.map(r => {
    const outs = r?.output_asset_ids
    if (!r || !UUID.test(r.id || '') || !SELF_TRYON_STATUSES.includes(r.status) || !Array.isArray(outs) ||
        outs.length > 5 || !outs.every(id => UUID.test(id || '')) ||
        (r.status === 'SUCCEEDED' && outs.length === 0) || (r.status !== 'SUCCEEDED' && outs.length > 0)) {
      throw new Error('Try-on list could not be verified')
    }
    return Object.freeze({ ...r, shop_id: shopId })
  })
}

export function createSelfTryOnApi({ origin, publishableKey, tokenProvider, fetchImpl = globalThis.fetch }) {
  const base = String(origin || '').replace(/\/+$/, '')
  if (!/^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(base) || !publishableKey || typeof tokenProvider !== 'function') {
    throw new Error('Try-on is not configured')
  }
  async function auth() {
    const token = await tokenProvider()
    if (!token) throw new Error('Sign in again to continue')
    return { apikey: publishableKey, Authorization: 'Bearer ' + token }
  }
  async function rpc(name, body) {
    const res = await fetchImpl(base + '/rest/v1/rpc/' + name, {
      method: 'POST', redirect: 'error', cache: 'no-store',
      headers: { ...(await auth()), 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
    })
    const text = await res.text()
    let data = null
    try { data = text ? JSON.parse(text) : null } catch { data = null }
    if (!res.ok) throw new Error(data?.message || 'Request failed')
    return data
  }
  // modelId null = the business's default model.
  async function request(shopId, garmentAssetId, text, modelId = null) {
    const garment = cleanGarmentText(text)
    if (!UUID.test(shopId || '') || !UUID.test(garmentAssetId || '')) throw new Error('choose one of your uploaded garment photos')
    if (modelId !== null && !UUID.test(modelId)) throw new Error('save your model first')
    if (garment.length < SELF_TRYON_TEXT_MIN || garment.length > SELF_TRYON_TEXT_MAX) throw new Error('describe the garment in 3 to 300 characters')
    const id = await rpc('self_tryon_request', { p_shop: shopId, p_garment_asset: garmentAssetId, p_garment_text: garment, p_model: modelId })
    if (!UUID.test(id || '')) throw new Error('Try-on request was not confirmed')
    return id
  }
  async function list(shopId, limit = 5) {
    if (!UUID.test(shopId || '')) throw new Error('Invalid business')
    return checkRows(await rpc('self_tryons', { p_shop: shopId, p_limit: limit }), shopId)
  }
  // A 60-second signed link to one picture, issued by the gateway after its checks.
  async function pictureLink(shopId, assetId) {
    if (!UUID.test(shopId || '') || !UUID.test(assetId || '')) throw new Error('Invalid picture')
    const url = base + '/functions/v1/private-media?' + new URLSearchParams({ shop_id: shopId, asset_id: assetId, mode: 'sign' })
    const res = await fetchImpl(url, { method: 'GET', redirect: 'error', cache: 'no-store', headers: await auth() })
    const data = res.ok ? await res.json() : null
    const link = data?.url
    if (typeof link !== 'string' || !link.startsWith(base + '/storage/v1/object/sign/retailgrowth-media/' + shopId.toLowerCase() + '/posters/') ||
        data.mime_type !== 'image/png') {
      throw new Error('The picture was denied')
    }
    return link
  }
  return Object.freeze({ request, list, pictureLink })
}
