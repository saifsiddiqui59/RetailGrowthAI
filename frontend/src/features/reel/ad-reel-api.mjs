// One-click "Make my ad reel" (DEV). The browser only reads the price, queues
// and lists requests through database RPCs that check the caller's own shop
// role and reserve the credits up front; a protected CPU workflow writes the
// script, voices it, adds captions and music and registers the MP4. Bytes are
// fetched only through the private-media gateway, which re-checks the live
// session and ACTIVE membership on every request.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
export const AD_REEL_STATUSES = Object.freeze(['QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED'])
export const AD_REEL_STEPS = Object.freeze([
  { id: 'QUEUED', label: 'Waiting to start' },
  { id: 'SCRIPT', label: 'Improving your prompt and writing the script' },
  { id: 'VOICE', label: 'Recording the voice' },
  { id: 'MUSIC', label: 'Adding music' },
  { id: 'RENDER', label: 'Adding captions and rendering the video' },
  { id: 'DONE', label: 'Ready to download' },
])
// Reel lengths in seconds. Longer reels are made as 30-second parts from up
// to 20 photos; reels over 1 minute are stored in Azure Blob and played
// through the ad-reel-link function (a 30-minute link to that one file).
export const AD_REEL_LENGTHS = Object.freeze([
  { seconds: 30, label: '30 seconds' }, { seconds: 60, label: '1 minute' }, { seconds: 180, label: '3 minutes' },
  { seconds: 300, label: '5 minutes' }, { seconds: 600, label: '10 minutes' }, { seconds: 900, label: '15 minutes' },
])
export const AD_REEL_LIVE_MAX = 900
export const AD_REEL_MAX_PHOTOS = 20
const PER_PART = new Set(['campaign_copy', 'voiceover', 'feature4_cpu_render'])

// Credits for a reel of this length: "Improve your prompt" once, every other
// step once per 30-second part (the server reserves exactly this).
export function lengthQuote(quote, seconds) {
  if (!quote || !AD_REEL_LENGTHS.some(x => x.seconds === seconds)) return null
  const parts = seconds / 30
  const steps = quote.steps.map(s => ({ ...s, credits: PER_PART.has(s.operation) ? s.credits * parts : s.credits }))
  const total = steps.reduce((sum, s) => sum + s.credits, 0)
  return { ...quote, steps, total, parts, enough: quote.metered !== true || quote.balance == null || quote.balance >= total }
}

// Suggested number of photos: about one per 20 seconds, at most 20.
export function suggestedPhotos(seconds) {
  return Math.min(AD_REEL_MAX_PHOTOS, Math.max(1, Math.ceil(seconds / 20)))
}

export const AD_REEL_LINE_MIN = 3
export const AD_REEL_LINE_MAX = 300

const AD_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const AD_IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])
// Any licence the upload form offers. The ad reel is made only for this shop
// from its own upload; the server re-checks shop and source.
const AD_LICENSES = new Set(['owned', 'cc0', 'royalty_free', 'commercial'])

// Photos the ad reel can start from: this shop's own uploads (not generated
// posters) in PNG/JPEG/WebP, newest first as listed.
export function eligibleAdReelImages(assets, shopId) {
  if (!Array.isArray(assets) || typeof shopId !== 'string' || !AD_UUID.test(shopId)) return []
  return assets.filter(item => item && item.shop_id === shopId && typeof item.id === 'string' &&
    AD_UUID.test(item.id) && item.source === 'UPLOAD' && AD_IMAGE_TYPES.has(item.mime_type) &&
    AD_LICENSES.has(item.license_name))
}

export function cleanAdLine(text) {
  return String(text || '').replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim()
}

export function adReelError(cause) {
  const m = String(cause?.message || cause || '')
  if (/CREDITS_EXHAUSTED/i.test(m)) return 'Not enough credits left for an ad reel this period.'
  if (/SUBSCRIPTION_REQUIRED/i.test(m)) return 'This business’s trial or subscription is not active.'
  if (/already being made/i.test(m)) return 'An ad reel is already being made for this business. Wait for it to finish.'
  if (/daily ad reel limit/i.test(m)) return 'You have made 5 ad reels today. Try again tomorrow.'
  if (/busy today/i.test(m)) return 'Ad reels are busy today. Try again tomorrow.'
  if (/premium motion reel is already in progress/i.test(m)) return 'An AI motion shot is already being made for this business. Untick AI motion shot or wait for it to finish.'
  if (/daily premium motion limit/i.test(m)) return 'You have made 3 AI motion shots today. Untick AI motion shot or try again tomorrow.'
  if (/longer than 1 minute/i.test(m)) return 'Reels longer than 1 minute are coming soon. Choose 30 seconds or 1 minute.'
  if (/choose a reel length/i.test(m)) return 'Choose a reel length.'
  if (/1 to 20/i.test(m)) return 'Choose 1 to 20 of your own uploaded photos.'
  if (/uploaded photos/i.test(m)) return 'Choose one of your own uploaded photos.'
  if (/3 to 300 characters/i.test(m)) return 'Describe your ad in 3 to 300 characters.'
  if (/not allowed|permission|42501/i.test(m)) return 'Only an owner or editor of this business can make ad reels.'
  return 'The ad reel could not be started. Try again in a moment.'
}

export function stepIndex(step) {
  return AD_REEL_STEPS.findIndex(s => s.id === step)
}

export function adReelStatusText(row) {
  if (!row) return ''
  if (row.status === 'QUEUED') {
    return 'Waiting to start' + (Number.isInteger(row.queue_position) && row.queue_position > 1
      ? ' (' + row.queue_position + ' in line)' : '') + '. It usually starts within about 2 minutes.'
  }
  if (row.status === 'RUNNING') {
    return 'Making your ad reel. This takes about ' + (row.script?.parts > 1 ? '20 to 30' : '10 to 15') +
      ' minutes. You can leave this page.'
  }
  if (row.status === 'SUCCEEDED') return 'Your ad reel is ready.'
  if (row.status === 'FAILED') {
    return 'This ad reel could not be finished. Credits for the unfinished steps were returned. You can try again.'
  }
  return ''
}

// Price shown before the retailer presses the button.
export function quoteSummary(quote) {
  if (!quote || !Array.isArray(quote.steps)) return null
  const steps = quote.steps.filter(s => s && typeof s.label === 'string' && Number.isInteger(s.credits))
  if (steps.length !== quote.steps.length || !Number.isInteger(quote.total)) return null
  return {
    metered: quote.metered === true,
    steps,
    total: quote.total,
    balance: Number.isInteger(quote.balance) ? quote.balance : null,
    enough: quote.metered !== true || !Number.isInteger(quote.balance) || quote.balance >= quote.total,
  }
}

function checkRows(rows, shopId) {
  if (!Array.isArray(rows) || rows.length > 20) throw new Error('Ad reel list could not be verified')
  return rows.map(r => {
    if (!r || !UUID.test(r.id || '') || !AD_REEL_STATUSES.includes(r.status) || stepIndex(r.step) < 0 ||
        (r.output_asset_id != null && !UUID.test(r.output_asset_id))) {
      throw new Error('Ad reel list could not be verified')
    }
    return Object.freeze({ ...r, shop_id: shopId })
  })
}

export function createAdReelApi({ origin, publishableKey, tokenProvider, fetchImpl = globalThis.fetch }) {
  const base = String(origin || '').replace(/\/+$/, '')
  if (!/^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(base) || !publishableKey || typeof tokenProvider !== 'function') {
    throw new Error('Ad reels are not configured')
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
  async function quote(shopId) {
    if (!UUID.test(shopId || '')) throw new Error('Invalid business')
    const q = quoteSummary(await rpc('ad_reel_quote', { p_shop: shopId }))
    if (!q) throw new Error('The ad reel price could not be read')
    return q
  }
  // Extra credits for the optional GPU AI motion shot (about 2 s, opens the reel).
  async function motionQuote(shopId) {
    if (!UUID.test(shopId || '')) throw new Error('Invalid business')
    const q = await rpc('ad_reel_motion_quote', { p_shop: shopId })
    if (!q || !Number.isInteger(q.credits) || q.credits < 0) throw new Error('The AI motion price could not be read')
    return { credits: q.credits, seconds: Number.isInteger(q.seconds) ? q.seconds : 2 }
  }
  // photos: one asset id, or 1 to 20 in order (the first opens the reel).
  async function request(shopId, photos, line, voice = 'female', motion = false, seconds = 30) {
    const text = cleanAdLine(line)
    const ids = Array.isArray(photos) ? photos : [photos]
    if (!UUID.test(shopId || '') || ids.length < 1 || ids.length > AD_REEL_MAX_PHOTOS ||
        !ids.every(x => UUID.test(x || '')) || new Set(ids).size !== ids.length) {
      throw new Error('choose one of your uploaded photos')
    }
    if (text.length < AD_REEL_LINE_MIN || text.length > AD_REEL_LINE_MAX) throw new Error('describe your ad in 3 to 300 characters')
    if (!['female', 'male'].includes(voice)) throw new Error('choose a female or male voice')
    if (!AD_REEL_LENGTHS.some(x => x.seconds === seconds)) throw new Error('choose a reel length')
    if (seconds > AD_REEL_LIVE_MAX) throw new Error('reels longer than 1 minute are coming soon')
    const id = seconds === 30 && ids.length === 1
      ? await rpc(motion === true ? 'ad_reel_request_motion' : 'ad_reel_request', { p_shop: shopId, p_source_asset: ids[0], p_line: text, p_voice: voice })
      : await rpc('ad_reel_request_length', { p_shop: shopId, p_photos: ids, p_line: text, p_voice: voice, p_seconds: seconds, p_motion: motion === true })
    if (!UUID.test(id || '')) throw new Error('Ad reel request was not confirmed')
    return id
  }
  async function list(shopId, limit = 10) {
    if (!UUID.test(shopId || '')) throw new Error('Invalid business')
    return checkRows(await rpc('ad_reels', { p_shop: shopId, p_limit: limit }), shopId)
  }
  // A long reel (over 1 minute, no media asset): a 30-minute link to that one
  // file in Azure Blob, issued by ad-reel-link after its session and
  // membership checks.
  async function longLink(shopId, reelId, download) {
    if (!UUID.test(shopId || '') || !UUID.test(reelId || '')) throw new Error('Invalid reel')
    const url = base + '/functions/v1/ad-reel-link?' + new URLSearchParams({ shop_id: shopId, reel_id: reelId, download: download ? '1' : '0' })
    const res = await fetchImpl(url, { method: 'GET', redirect: 'error', cache: 'no-store', headers: await auth() })
    const data = res.ok ? await res.json() : null
    let u = null
    try { u = new URL(data?.url) } catch { u = null }
    if (!u || u.protocol !== 'https:' || !/^[a-z0-9]{3,24}\.blob\.core\.windows\.net$/.test(u.hostname) ||
        u.pathname !== '/ad-reels/' + shopId.toLowerCase() + '/renders/' + reelId.toLowerCase() + '.mp4' ||
        data.mime_type !== 'video/mp4') {
      throw new Error('The ad reel download was denied')
    }
    return u.toString()
  }
  // The reel's video link: a short reel from the private-media gateway (60 s
  // signed link), a long reel from ad-reel-link. Pass the row from list().
  async function reelLink(shopId, row, download = false) {
    if (row && !row.output_asset_id && row.status === 'SUCCEEDED') return longLink(shopId, row.id, download)
    return videoLink(shopId, row?.output_asset_id, download)
  }
  // A 60-second signed link, issued by the gateway only after its checks.
  async function videoLink(shopId, assetId, download = false) {
    if (!UUID.test(shopId || '') || !UUID.test(assetId || '')) throw new Error('Invalid reel')
    const url = base + '/functions/v1/private-media?' + new URLSearchParams({ shop_id: shopId, asset_id: assetId, mode: 'sign' })
    const res = await fetchImpl(url, { method: 'GET', redirect: 'error', cache: 'no-store', headers: await auth() })
    const data = res.ok ? await res.json() : null
    const link = data?.url
    if (typeof link !== 'string' || !link.startsWith(base + '/storage/v1/object/sign/retailgrowth-media/' + shopId.toLowerCase() + '/renders/') ||
        data.mime_type !== 'video/mp4') {
      throw new Error('The ad reel download was denied')
    }
    const u = new URL(link)
    if (download) u.searchParams.set('download', 'ad-reel.mp4')
    return u.toString()
  }
  return Object.freeze({ quote, motionQuote, request, list, videoLink, reelLink })
}
