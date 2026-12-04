// Premium motion (GPU) reels for "Create a reel" (Feature 5, DEV).
// The browser only queues and lists requests through two database RPCs that
// check the caller's own shop role; a protected workflow runs the GPU and
// registers the MP4. Bytes are fetched only through the private-media gateway,
// which re-checks the live session and ACTIVE membership on every request.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
export const GPU_REEL_STATUSES = Object.freeze(['QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED'])
export const GPU_REEL_PROMPT_MIN = 3
export const GPU_REEL_PROMPT_MAX = 300

export function cleanMotionLine(text) {
  return String(text || '').replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim()
}

export function gpuReelError(cause) {
  const m = String(cause?.message || cause || '')
  if (/already in progress/i.test(m)) return 'A premium motion reel is already being made for this business. Wait for it to finish.'
  if (/daily premium motion limit/i.test(m)) return 'You have made 3 premium motion reels today. Try again tomorrow.'
  if (/uploaded images/i.test(m)) return 'Choose one of your own uploaded photos.'
  if (/3 to 300 characters/i.test(m)) return 'Describe the motion in 3 to 300 characters.'
  if (/not allowed|permission|42501/i.test(m)) return 'Only an owner or editor of this business can make premium motion reels.'
  return 'The premium motion reel could not be started. Try again in a moment.'
}

export function gpuReelStatusText(row) {
  if (!row) return ''
  if (row.status === 'QUEUED') {
    return 'Waiting for the GPU' + (Number.isInteger(row.queue_position) && row.queue_position > 1
      ? ' (' + row.queue_position + ' in line)' : '') + '. It usually starts within 10 minutes.'
  }
  if (row.status === 'RUNNING') return 'The GPU is animating your photo. This takes about 10 to 15 minutes.'
  if (row.status === 'SUCCEEDED') return 'Your premium motion reel is ready.'
  if (row.status === 'FAILED') {
    return row.error_code === 'WORKER_LOST' || row.error_code === 'GPU_EXECUTION_FAILED'
      ? 'The GPU run did not finish. You can try again.'
      : 'This premium motion reel could not be made. You can try again.'
  }
  return ''
}

function checkRows(rows, shopId) {
  if (!Array.isArray(rows) || rows.length > 20) throw new Error('Premium motion list could not be verified')
  return rows.map(r => {
    if (!r || !UUID.test(r.id || '') || !GPU_REEL_STATUSES.includes(r.status) ||
        (r.output_asset_id != null && !UUID.test(r.output_asset_id)) ||
        (r.status === 'SUCCEEDED' && !r.output_asset_id)) {
      throw new Error('Premium motion list could not be verified')
    }
    return Object.freeze({ ...r, shop_id: shopId })
  })
}

export function createGpuReelApi({ origin, publishableKey, tokenProvider, fetchImpl = globalThis.fetch }) {
  const base = String(origin || '').replace(/\/+$/, '')
  if (!/^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(base) || !publishableKey || typeof tokenProvider !== 'function') {
    throw new Error('Premium motion is not configured')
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
  async function request(shopId, sourceAssetId, line) {
    const prompt = cleanMotionLine(line)
    if (!UUID.test(shopId || '') || !UUID.test(sourceAssetId || '')) throw new Error('choose one of your uploaded images')
    if (prompt.length < GPU_REEL_PROMPT_MIN || prompt.length > GPU_REEL_PROMPT_MAX) throw new Error('describe the motion in 3 to 300 characters')
    const id = await rpc('feature5_gpu_reel_request', { p_shop: shopId, p_source_asset: sourceAssetId, p_prompt: prompt })
    if (!UUID.test(id || '')) throw new Error('Premium motion request was not confirmed')
    return id
  }
  async function list(shopId, limit = 10) {
    if (!UUID.test(shopId || '')) throw new Error('Invalid business')
    return checkRows(await rpc('feature5_gpu_reels', { p_shop: shopId, p_limit: limit }), shopId)
  }
  // A 60-second signed link, issued by the gateway only after its checks.
  async function downloadLink(shopId, assetId) {
    if (!UUID.test(shopId || '') || !UUID.test(assetId || '')) throw new Error('Invalid reel')
    const url = base + '/functions/v1/private-media?' + new URLSearchParams({ shop_id: shopId, asset_id: assetId, mode: 'sign' })
    const res = await fetchImpl(url, { method: 'GET', redirect: 'error', cache: 'no-store', headers: await auth() })
    const data = res.ok ? await res.json() : null
    const link = data?.url
    if (typeof link !== 'string' || !link.startsWith(base + '/storage/v1/object/sign/retailgrowth-media/' + shopId.toLowerCase() + '/renders/') ||
        data.mime_type !== 'video/mp4') {
      throw new Error('The reel download was denied')
    }
    const u = new URL(link)
    u.searchParams.set('download', 'premium-motion-reel.mp4')
    return u.toString()
  }
  return Object.freeze({ request, list, downloadLink })
}
