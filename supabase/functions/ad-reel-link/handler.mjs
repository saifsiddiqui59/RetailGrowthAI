// Long ad reel link (Supabase Edge Function). Reels over 1 minute live in a
// private, reels-only Azure Blob container (owner 2026-12-06). On every
// request this function:
//   1. checks the caller's live, non-anonymous Supabase session
//      (GET /auth/v1/user), then
//   2. asks the database, AS THE CALLER, for the reel's blob path
//      (rpc ad_reel_link: OWNER/EDITOR/VIEWER of that shop, finished reel), and
//   3. returns a read-only service SAS for that ONE blob, valid 30 minutes
//      (long enough to watch a 15-minute reel), never cached.
// The browser never names a storage path; the account key stays here.
//
// POST ?shop_id=... wakes the video worker for a script or video that shop has
// waiting (owner 2026-12-29: the 2-minute timer is off, so pressing the button
// starts the work). Same session check; the queue SAS can only read and add.

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const BLOB = /^([0-9a-f-]{36})\/renders\/([0-9a-f-]{36})\.mp4$/
export const SAS_VERSION = '2022-11-02'
export const LINK_MINUTES = 30

const QUEUE_URL = /^https:\/\/[a-z0-9]{3,24}\.queue\.core\.windows\.net\/[a-z0-9-]{3,63}$/
const WAKE_MAX = 2  // the worker job runs at most 2 at once
const WAKE_TTL = 6 * 3600  // a message may wait behind two 50-minute videos

const enc = new TextEncoder()
const b64 = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes)))
const iso = d => d.toISOString().replace(/\.\d{3}Z$/, 'Z')

// Service SAS for one blob (string-to-sign of version 2020-12-06 and later).
export async function blobSas({account, key, container, blob, start, expiry, disposition = ''}) {
  const resource = `/blob/${account}/${container}/${blob}`
  const fields = ['r', iso(start), iso(expiry), resource, '', '', 'https', SAS_VERSION, 'b', '', '',
    '', disposition, '', '', '']
  const raw = Uint8Array.from(atob(key), c => c.charCodeAt(0))
  const hmac = await crypto.subtle.importKey('raw', raw, {name: 'HMAC', hash: 'SHA-256'}, false, ['sign'])
  const sig = b64(await crypto.subtle.sign('HMAC', hmac, enc.encode(fields.join('\n'))))
  const q = new URLSearchParams({sv: SAS_VERSION, spr: 'https', st: iso(start), se: iso(expiry), sr: 'b', sp: 'r'})
  if (disposition) q.set('rscd', disposition)
  q.set('sig', sig)
  return q.toString()
}

function firstKey(env, jsonName, legacyName, prefix) {
  const raw = env.get(jsonName)
  if (raw) {
    try {
      const parsed = JSON.parse(raw)
      const values = parsed && typeof parsed === 'object' ? Object.values(parsed) : []
      const hit = (parsed.default && String(parsed.default)) ||
        values.find(v => typeof v === 'string' && v.startsWith(prefix))
      if (hit) return hit
    } catch { /* fall through */ }
  }
  return env.get(legacyName) || ''
}

export function createHandler({env, fetchImpl = fetch, now = () => new Date()}) {
  const origin = (env.get('SUPABASE_URL') || '').replace(/\/+$/, '')
  const publishable = firstKey(env, 'SUPABASE_PUBLISHABLE_KEYS', 'SUPABASE_ANON_KEY', 'sb_publishable_')
  const account = env.get('RGAI_REELS_ACCOUNT') || ''
  const key = env.get('RGAI_REELS_KEY') || ''
  const container = env.get('RGAI_REELS_CONTAINER') || 'ad-reels'
  const allowedOrigins = new Set((env.get('RGAI_ALLOWED_ORIGINS') || '')
    .split(',').map(x => x.trim()).filter(x => /^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(x)))
  const NO_STORE = {'Cache-Control': 'no-store, private, max-age=0', 'CDN-Cache-Control': 'no-store',
    'Pragma': 'no-cache', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer'}

  function cors(req) {
    const o = req.headers.get('Origin')
    const h = {'Vary': 'Origin, Authorization'}
    if (o && allowedOrigins.has(o)) {
      Object.assign(h, {'Access-Control-Allow-Origin': o, 'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers': 'authorization, apikey, x-client-info', 'Access-Control-Max-Age': '600'})
    }
    return h
  }
  const reply = (req, status, body) => new Response(JSON.stringify(body), {status,
    headers: {...cors(req), ...NO_STORE, 'Content-Type': 'application/json'}})

  async function call(url, init) {
    const ctrl = new AbortController()
    const t = setTimeout(() => ctrl.abort(), 10000)
    try {
      return await fetchImpl(url, {...init, redirect: 'error', cache: 'no-store', signal: ctrl.signal})
    } finally { clearTimeout(t) }
  }

  // One wake message, only while this shop (asked AS THE CALLER) has work queued.
  async function wake(req, user, shopId) {
    const queue = env.get('RGAI_WAKE_QUEUE_URL') || ''
    const sas = env.get('RGAI_WAKE_QUEUE_SAS') || ''
    if (!QUEUE_URL.test(queue) || !sas.includes('sig=')) return reply(req, 503, {error: 'WAKE_NOT_CONFIGURED'})
    try {
      const r = await call(origin + '/rest/v1/rpc/long_videos', {method: 'POST',
        headers: {...user, 'Content-Type': 'application/json', Accept: 'application/json'},
        body: JSON.stringify({p_shop: shopId, p_limit: 5})})
      if (!r.ok) return reply(req, 404, {error: 'SHOP_NOT_FOUND'})
      const rows = await r.json()
      if (!Array.isArray(rows) || !rows.some(v => v?.status === 'QUEUED' || v?.reel?.status === 'QUEUED')) {
        return reply(req, 200, {woken: false})
      }
    } catch { return reply(req, 503, {error: 'DATABASE_UNAVAILABLE'}) }
    try {
      const headers = {'x-ms-version': '2021-08-06'}
      const meta = await call(`${queue}?comp=metadata&${sas}`, {method: 'GET', headers})
      const count = Number(meta.headers.get('x-ms-approximate-messages-count') ?? NaN)
      if (!meta.ok || !Number.isInteger(count)) return reply(req, 503, {error: 'WAKE_UNAVAILABLE'})
      if (count >= WAKE_MAX) return reply(req, 200, {woken: true})
      const put = await call(`${queue}/messages?messagettl=${WAKE_TTL}&${sas}`, {method: 'POST',
        headers: {...headers, 'Content-Type': 'application/xml'},
        body: `<QueueMessage><MessageText>${btoa('ad-reel')}</MessageText></QueueMessage>`})
      return put.ok ? reply(req, 200, {woken: true}) : reply(req, 503, {error: 'WAKE_UNAVAILABLE'})
    } catch { return reply(req, 503, {error: 'WAKE_UNAVAILABLE'}) }
  }

  return async function handle(req) {
    if (!origin.startsWith('https://') || !publishable || !/^[a-z0-9]{3,24}$/.test(account) ||
        key.length < 40 || !/^[a-z0-9-]{3,63}$/.test(container)) {
      return reply(req, 503, {error: 'REEL_LINK_NOT_CONFIGURED'})
    }
    if (req.method === 'OPTIONS') return new Response(null, {status: 204, headers: {...cors(req), ...NO_STORE}})
    const waking = req.method === 'POST'
    if (!waking && req.method !== 'GET') return reply(req, 405, {error: 'METHOD_NOT_ALLOWED'})
    const url = new URL(req.url)
    const shopId = url.searchParams.get('shop_id') || ''
    const reelId = url.searchParams.get('reel_id') || ''
    const download = url.searchParams.get('download') || '0'
    const allowed = waking ? ['shop_id'] : ['shop_id', 'reel_id', 'download']
    if (!UUID.test(shopId) || (!waking && !UUID.test(reelId)) || !['0', '1'].includes(download) ||
        [...url.searchParams.keys()].some(k => !allowed.includes(k))) {
      return reply(req, 400, {error: 'INVALID_REEL_REQUEST'})
    }
    const auth = req.headers.get('Authorization') || ''
    const jwt = auth.startsWith('Bearer ') ? auth.slice(7).trim() : ''
    if (!jwt || jwt.length > 8192 || jwt.split('.').length !== 3) return reply(req, 401, {error: 'UNAUTHORIZED'})
    const user = {apikey: publishable, Authorization: 'Bearer ' + jwt}
    let who
    try {
      const r = await call(origin + '/auth/v1/user', {method: 'GET', headers: user})
      if (r.status === 401 || r.status === 403) return reply(req, 401, {error: 'UNAUTHORIZED'})
      if (!r.ok) return reply(req, 503, {error: 'AUTH_UNAVAILABLE'})
      who = await r.json()
    } catch { return reply(req, 503, {error: 'AUTH_UNAVAILABLE'}) }
    if (!who || !UUID.test(who.id || '') || who.is_anonymous === true ||
        (who.role && who.role !== 'authenticated')) return reply(req, 401, {error: 'UNAUTHORIZED'})
    if (waking) return wake(req, user, shopId)
    let path
    try {
      const r = await call(origin + '/rest/v1/rpc/ad_reel_link', {method: 'POST',
        headers: {...user, 'Content-Type': 'application/json', Accept: 'application/json'},
        body: JSON.stringify({p_shop: shopId, p_reel: reelId})})
      if (!r.ok) return reply(req, 404, {error: 'REEL_NOT_FOUND'})
      path = await r.json()
    } catch { return reply(req, 503, {error: 'DATABASE_UNAVAILABLE'}) }
    const m = typeof path === 'string' ? BLOB.exec(path) : null
    if (!m || m[1].toLowerCase() !== shopId.toLowerCase() || m[2].toLowerCase() !== reelId.toLowerCase()) {
      return reply(req, 404, {error: 'REEL_NOT_FOUND'})
    }
    const t = now()
    const sas = await blobSas({account, key, container, blob: path, start: new Date(t.getTime() - 5 * 60000),
      expiry: new Date(t.getTime() + LINK_MINUTES * 60000),
      disposition: download === '1' ? 'attachment; filename="ad-reel.mp4"' : ''})
    return reply(req, 200, {url: `https://${account}.blob.core.windows.net/${container}/${path}?${sas}`,
      mime_type: 'video/mp4', expires_in: LINK_MINUTES * 60})
  }
}
