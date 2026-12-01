// Private media gateway for retailgrowth-media (Supabase Edge Function).
//
// Why: Supabase Smart CDN caches a per-JWT Storage authorization decision, so a
// member revoked from a shop could keep reading /object/authenticated bytes for
// up to ~60 s with the same token (Y1 run 46637771988). This gateway re-checks
// the caller on EVERY request and never lets a response be cached:
//   1. the user JWT must belong to a live, non-anonymous Supabase session
//      (GET /auth/v1/user), and
//   2. the media_assets row must be visible to that JWT under RLS, which calls
//      retail_private.has_role(shop_id, ...) and requires an ACTIVE membership.
// Only then are the bytes read with the server secret key and streamed back
// with Cache-Control: no-store. The browser never names a storage path.
//
// mode=bytes (default) streams the object. mode=sign returns a 60 s signed URL,
// issued by the server only after the same checks (render MP4 fallback).
// Feature 3 GPU outputs are excluded: they have their own current-rights route.

export const BUCKET = 'retailgrowth-media'
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const ID = '[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'
const MIME_EXT = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'video/mp4': 'mp4'}
const MAX_BYTES = {'image/png': 25 << 20, 'image/jpeg': 25 << 20, 'image/webp': 25 << 20,
  'video/mp4': 200 << 20}
const RANGE = /^bytes=(\d{1,12})-(\d{0,12})$/
const SIGN_SECONDS = 60

// Exact registered shapes only. Anything else (incl. feature3/gpu/) is refused.
export function allowedPath(shopId, path, mime) {
  if (typeof path !== 'string' || path.length > 300 || !MIME_EXT[mime]) return false
  if (path.split('/').some(p => p === '' || p === '.' || p === '..')) return false
  const ext = MIME_EXT[mime] === 'jpg' ? '(jpg|jpeg)' : MIME_EXT[mime]
  const s = shopId.toLowerCase()
  const shapes = [
    `^${s}/uploads/${ID}[.]${ext}$`,
    `^${s}/model-library/${ID}/[a-f0-9]{64}[.]png$`,
    `^${s}/posters/${ID}/${ID}[.]png$`,
    `^${s}/renders/${ID}[.]mp4$`,
    `^${s}/renders/${ID}/${ID}[.]mp4$`,
  ]
  return shapes.some(re => new RegExp(re, 'i').test(path))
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
    } catch { /* fall through to the legacy variable */ }
  }
  return env.get(legacyName) || ''
}

function serverHeaders(secret) {
  // New sb_secret_ keys go in apikey only; a legacy service_role JWT also as Bearer.
  return secret.startsWith('sb_secret_') ? {apikey: secret}
    : {apikey: secret, Authorization: 'Bearer ' + secret}
}

export function createHandler({env, fetchImpl = fetch}) {
  const origin = (env.get('SUPABASE_URL') || '').replace(/\/+$/, '')
  const publishable = firstKey(env, 'SUPABASE_PUBLISHABLE_KEYS', 'SUPABASE_ANON_KEY', 'sb_publishable_')
  const secret = firstKey(env, 'SUPABASE_SECRET_KEYS', 'SUPABASE_SERVICE_ROLE_KEY', 'sb_secret_')
  const allowedOrigins = new Set((env.get('RGAI_ALLOWED_ORIGINS') || '')
    .split(',').map(x => x.trim()).filter(x => /^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(x)))

  function cors(req) {
    const o = req.headers.get('Origin')
    const h = {'Vary': 'Origin, Authorization, Range'}
    if (o && allowedOrigins.has(o)) {
      Object.assign(h, {
        'Access-Control-Allow-Origin': o,
        'Access-Control-Allow-Methods': 'GET, OPTIONS',
        'Access-Control-Allow-Headers': 'authorization, apikey, range, x-client-info',
        'Access-Control-Expose-Headers': 'Content-Length, Content-Range, Content-Type, Accept-Ranges',
        'Access-Control-Max-Age': '600',
      })
    }
    return h
  }

  const NO_STORE = {
    'Cache-Control': 'no-store, private, max-age=0',
    'CDN-Cache-Control': 'no-store',
    'Pragma': 'no-cache',
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
  }

  function deny(req, status, code) {
    return new Response(JSON.stringify({error: code}), {status,
      headers: {...cors(req), ...NO_STORE, 'Content-Type': 'application/json'}})
  }

  async function call(url, headers, timeoutMs = 10000) {
    const ctrl = new AbortController()
    const t = setTimeout(() => ctrl.abort(), timeoutMs)
    try {
      return await fetchImpl(url, {method: 'GET', headers, redirect: 'error',
        cache: 'no-store', signal: ctrl.signal})
    } finally { clearTimeout(t) }
  }

  return async function handle(req) {
    if (!origin.startsWith('https://') || !publishable || !secret) {
      return deny(req, 503, 'MEDIA_GATEWAY_NOT_CONFIGURED')
    }
    if (req.method === 'OPTIONS') {
      return new Response(null, {status: 204, headers: {...cors(req), ...NO_STORE}})
    }
    if (req.method !== 'GET') return deny(req, 405, 'METHOD_NOT_ALLOWED')
    const url = new URL(req.url)
    const shopId = url.searchParams.get('shop_id') || ''
    const assetId = url.searchParams.get('asset_id') || ''
    const mode = url.searchParams.get('mode') || 'bytes'
    if (!UUID.test(shopId) || !UUID.test(assetId) || !['bytes', 'sign'].includes(mode) ||
        [...url.searchParams.keys()].some(k => !['shop_id', 'asset_id', 'mode'].includes(k))) {
      return deny(req, 400, 'INVALID_MEDIA_REQUEST')
    }
    const auth = req.headers.get('Authorization') || ''
    const jwt = auth.startsWith('Bearer ') ? auth.slice(7).trim() : ''
    if (!jwt || jwt.length > 8192 || jwt.split('.').length !== 3) return deny(req, 401, 'UNAUTHORIZED')
    const user = {apikey: publishable, Authorization: 'Bearer ' + jwt}

    // 1. Live session, every request (no verifier cache, no CDN decision).
    let who
    try {
      const r = await call(origin + '/auth/v1/user', user)
      if (r.status === 401 || r.status === 403) return deny(req, 401, 'UNAUTHORIZED')
      if (!r.ok) return deny(req, 503, 'AUTH_UNAVAILABLE')
      who = await r.json()
    } catch { return deny(req, 503, 'AUTH_UNAVAILABLE') }
    if (!who || !UUID.test(who.id || '') || who.is_anonymous === true ||
        (who.role && who.role !== 'authenticated')) return deny(req, 401, 'UNAUTHORIZED')

    // 2. Current membership through RLS (has_role requires an active row).
    let rows
    try {
      const q = new URLSearchParams({
        select: 'id,shop_id,storage_bucket,object_path,mime_type',
        id: 'eq.' + assetId, shop_id: 'eq.' + shopId, limit: '2'})
      const r = await call(origin + '/rest/v1/media_assets?' + q, {...user, Accept: 'application/json'})
      if (r.status === 401 || r.status === 403) return deny(req, 401, 'UNAUTHORIZED')
      if (!r.ok) return deny(req, 503, 'MEDIA_LOOKUP_UNAVAILABLE')
      rows = await r.json()
    } catch { return deny(req, 503, 'MEDIA_LOOKUP_UNAVAILABLE') }
    if (!Array.isArray(rows) || rows.length !== 1) return deny(req, 404, 'NOT_FOUND')
    const a = rows[0]
    if (!a || String(a.id).toLowerCase() !== assetId.toLowerCase() ||
        String(a.shop_id).toLowerCase() !== shopId.toLowerCase() ||
        a.storage_bucket !== BUCKET || !allowedPath(shopId, a.object_path, a.mime_type)) {
      return deny(req, 404, 'NOT_FOUND')
    }
    const objectUrlPath = a.object_path.split('/').map(encodeURIComponent).join('/')

    if (mode === 'sign') {
      let signed
      try {
        const r = await fetchImpl(origin + '/storage/v1/object/sign/' + BUCKET + '/' + objectUrlPath, {
          method: 'POST', redirect: 'error', cache: 'no-store',
          headers: {...serverHeaders(secret), 'Content-Type': 'application/json'},
          body: JSON.stringify({expiresIn: SIGN_SECONDS})})
        if (!r.ok) return deny(req, 503, 'MEDIA_SIGN_UNAVAILABLE')
        signed = await r.json()
      } catch { return deny(req, 503, 'MEDIA_SIGN_UNAVAILABLE') }
      const link = signed && (signed.signedURL || signed.signedUrl)
      const prefix = '/object/sign/' + BUCKET + '/' + objectUrlPath + '?token='
      if (typeof link !== 'string' || !link.startsWith(prefix)) return deny(req, 503, 'MEDIA_SIGN_UNAVAILABLE')
      return new Response(JSON.stringify({url: origin + '/storage/v1' + link,
        expires_in_seconds: SIGN_SECONDS, mime_type: a.mime_type}), {status: 200,
        headers: {...cors(req), ...NO_STORE, 'Content-Type': 'application/json'}})
    }

    // 3. Bytes with the server key, streamed, never cached.
    const fwd = {...serverHeaders(secret), 'Cache-Control': 'no-cache'}
    const range = req.headers.get('Range')
    if (range) {
      const m = RANGE.exec(range)
      if (!m || (m[2] && Number(m[2]) < Number(m[1]))) return deny(req, 416, 'INVALID_RANGE')
      fwd.Range = range
    }
    let r
    try {
      r = await call(origin + '/storage/v1/object/' + BUCKET + '/' + objectUrlPath, fwd, 25000)
    } catch { return deny(req, 503, 'MEDIA_READ_UNAVAILABLE') }
    if (r.status === 404 || r.status === 400) return deny(req, 404, 'NOT_FOUND')
    if (r.status === 416) return deny(req, 416, 'INVALID_RANGE')
    if ((r.status !== 200 && r.status !== 206) || !r.body) return deny(req, 503, 'MEDIA_READ_UNAVAILABLE')
    const type = (r.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase()
    if (type !== a.mime_type) return deny(req, 409, 'MEDIA_TYPE_MISMATCH')
    const length = r.headers.get('Content-Length')
    if (length !== null && (!/^\d+$/.test(length) || Number(length) > MAX_BYTES[a.mime_type])) {
      return deny(req, 413, 'MEDIA_TOO_LARGE')
    }
    const out = {...cors(req), ...NO_STORE, 'Content-Type': a.mime_type,
      'Content-Disposition': 'inline', 'Accept-Ranges': 'bytes'}
    if (length !== null) out['Content-Length'] = length
    const cr = r.headers.get('Content-Range')
    if (r.status === 206 && cr) out['Content-Range'] = cr
    return new Response(r.body, {status: r.status, headers: out})
  }
}
