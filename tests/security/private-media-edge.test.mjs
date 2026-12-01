// Offline contract for the private-media Edge Function. No network.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createHandler, allowedPath } from '../../supabase/functions/private-media/handler.mjs'

const ORIGIN = 'https://proj.supabase.co'
const APP = 'https://app.example.net'
const SHOP = '11111111-1111-4111-8111-111111111111'
const OTHER = '22222222-2222-4222-8222-222222222222'
const ASSET = '33333333-3333-4333-8333-333333333333'
const USER = '44444444-4444-4444-8444-444444444444'
const UP = '55555555-5555-4555-8555-555555555555'
const JWT = 'aaa.bbb.ccc'
const PNG = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10, 1, 2])

function env(extra = {}) {
  const v = {SUPABASE_URL: ORIGIN, SUPABASE_PUBLISHABLE_KEYS: '{"default":"sb_publishable_x"}',
    SUPABASE_SECRET_KEYS: '{"default":"sb_secret_y"}', RGAI_ALLOWED_ORIGINS: APP, ...extra}
  return {get: k => v[k]}
}

function world({member = true, user = {id: USER, role: 'authenticated'}, row, object,
  authStatus = 200} = {}) {
  const calls = []
  const asset = row ?? {id: ASSET, shop_id: SHOP, storage_bucket: 'retailgrowth-media',
    object_path: `${SHOP}/uploads/${UP}.png`, mime_type: 'image/png'}
  const fetchImpl = async (url, init) => {
    calls.push({url, init})
    if (url === ORIGIN + '/auth/v1/user') {
      return new Response(JSON.stringify(user), {status: authStatus})
    }
    if (url.startsWith(ORIGIN + '/rest/v1/media_assets?')) {
      // RLS: a non-member (or revoked member) sees no rows.
      return new Response(JSON.stringify(member ? [asset] : []), {status: 200})
    }
    if (url.startsWith(ORIGIN + '/storage/v1/object/sign/')) {
      const p = url.slice((ORIGIN + '/storage/v1').length)
      return new Response(JSON.stringify({signedURL: p + '?token=t'}), {status: 200})
    }
    if (url.startsWith(ORIGIN + '/storage/v1/object/retailgrowth-media/')) {
      return object ?? new Response(PNG, {status: 200,
        headers: {'Content-Type': 'image/png', 'Content-Length': String(PNG.length)}})
    }
    return new Response('unexpected', {status: 500})
  }
  return {calls, fetchImpl}
}

function req(qs, headers = {}, method = 'GET') {
  return new Request(`${ORIGIN}/functions/v1/private-media?${qs}`, {method,
    headers: {Authorization: 'Bearer ' + JWT, Origin: APP, ...headers}})
}
const QS = `shop_id=${SHOP}&asset_id=${ASSET}`

test('member gets bytes, uncached, server key never echoed', async () => {
  const w = world()
  const res = await createHandler({env: env(), fetchImpl: w.fetchImpl})(req(QS))
  assert.equal(res.status, 200)
  assert.equal(res.headers.get('Content-Type'), 'image/png')
  assert.match(res.headers.get('Cache-Control'), /no-store/)
  assert.equal(res.headers.get('CDN-Cache-Control'), 'no-store')
  assert.equal(res.headers.get('Access-Control-Allow-Origin'), APP)
  assert.deepEqual(new Uint8Array(await res.arrayBuffer()), PNG)
  // Auth + RLS use the user JWT; only the storage read uses the server key.
  assert.equal(w.calls[0].init.headers.Authorization, 'Bearer ' + JWT)
  assert.equal(w.calls[1].init.headers.Authorization, 'Bearer ' + JWT)
  assert.equal(w.calls[2].init.headers.apikey, 'sb_secret_y')
  assert.equal(w.calls[2].init.headers.Authorization, undefined)
  for (const [k, v] of res.headers) assert.ok(!String(v).includes('sb_secret'), k)
})

test('revoked or foreign member is denied before any storage read', async () => {
  const w = world({member: false})
  const res = await createHandler({env: env(), fetchImpl: w.fetchImpl})(req(QS))
  assert.equal(res.status, 404)
  assert.equal(w.calls.filter(c => c.url.includes('/storage/')).length, 0)
})

test('membership is re-checked on every request (no decision cache)', async () => {
  let member = true
  const w = world()
  const base = w.fetchImpl
  const fetchImpl = async (url, init) => url.includes('/rest/v1/media_assets')
    ? new Response(JSON.stringify(member ? [{id: ASSET, shop_id: SHOP, storage_bucket: 'retailgrowth-media',
      object_path: `${SHOP}/uploads/${UP}.png`, mime_type: 'image/png'}] : []), {status: 200})
    : base(url, init)
  const h = createHandler({env: env(), fetchImpl})
  assert.equal((await h(req(QS))).status, 200)
  member = false
  assert.equal((await h(req(QS))).status, 404)
})

test('invalid, expired or anonymous sessions are 401', async () => {
  for (const opts of [{authStatus: 401}, {user: {id: USER, is_anonymous: true}},
    {user: {id: 'nope'}}, {user: {id: USER, role: 'service_role'}}]) {
    const w = world(opts)
    const res = await createHandler({env: env(), fetchImpl: w.fetchImpl})(req(QS))
    assert.equal(res.status, 401)
    assert.equal(w.calls.length, 1)
  }
  const w = world()
  const h = createHandler({env: env(), fetchImpl: w.fetchImpl})
  assert.equal((await h(req(QS, {Authorization: ''}))).status, 401)
  assert.equal((await h(req(QS, {Authorization: 'Bearer sb_publishable_x'}))).status, 401)
  assert.equal(w.calls.length, 0)
})

test('request shape is exact', async () => {
  const w = world()
  const h = createHandler({env: env(), fetchImpl: w.fetchImpl})
  for (const qs of ['', `shop_id=${SHOP}`, `shop_id=x&asset_id=${ASSET}`, QS + '&path=x',
    QS + '&mode=public']) assert.equal((await h(req(qs))).status, 400, qs)
  assert.equal((await h(req(QS, {}, 'POST'))).status, 405)
  assert.equal(w.calls.length, 0)
})

test('row from another shop, bucket or path shape is never served', async () => {
  const bad = [
    {shop_id: OTHER},
    {storage_bucket: 'other'},
    {object_path: `${OTHER}/uploads/${UP}.png`},
    {object_path: `${SHOP}/feature3/gpu/${UP}/${'a'.repeat(64)}.png`},
    {object_path: `${SHOP}/uploads/../${UP}.png`},
    {mime_type: 'text/html', object_path: `${SHOP}/uploads/${UP}.html`},
  ]
  for (const patch of bad) {
    const w = world({row: {id: ASSET, shop_id: SHOP, storage_bucket: 'retailgrowth-media',
      object_path: `${SHOP}/uploads/${UP}.png`, mime_type: 'image/png', ...patch}})
    const res = await createHandler({env: env(), fetchImpl: w.fetchImpl})(req(QS))
    assert.equal(res.status, 404, JSON.stringify(patch))
    assert.equal(w.calls.filter(c => c.url.includes('/storage/')).length, 0)
  }
})

test('content type drift and oversize are refused', async () => {
  let w = world({object: new Response('x', {status: 200, headers: {'Content-Type': 'text/html'}})})
  assert.equal((await createHandler({env: env(), fetchImpl: w.fetchImpl})(req(QS))).status, 409)
  w = world({object: new Response('x', {status: 200,
    headers: {'Content-Type': 'image/png', 'Content-Length': String(30 << 20)}})})
  assert.equal((await createHandler({env: env(), fetchImpl: w.fetchImpl})(req(QS))).status, 413)
})

test('range is validated and forwarded for video', async () => {
  const row = {id: ASSET, shop_id: SHOP, storage_bucket: 'retailgrowth-media',
    object_path: `${SHOP}/renders/${UP}/${ASSET}.mp4`, mime_type: 'video/mp4'}
  const w = world({row, object: new Response('ab', {status: 206, headers: {
    'Content-Type': 'video/mp4', 'Content-Length': '2', 'Content-Range': 'bytes 0-1/10'}})})
  const h = createHandler({env: env(), fetchImpl: w.fetchImpl})
  const res = await h(req(QS, {Range: 'bytes=0-1'}))
  assert.equal(res.status, 206)
  assert.equal(res.headers.get('Content-Range'), 'bytes 0-1/10')
  assert.equal(w.calls[2].init.headers.Range, 'bytes=0-1')
  assert.equal((await h(req(QS, {Range: 'bytes=5-1'}))).status, 416)
  assert.equal((await h(req(QS, {Range: 'items=0-1'}))).status, 416)
})

test('sign mode issues a 60 s server-signed link only after the checks', async () => {
  const row = {id: ASSET, shop_id: SHOP, storage_bucket: 'retailgrowth-media',
    object_path: `${SHOP}/renders/${UP}.mp4`, mime_type: 'video/mp4'}
  const w = world({row})
  const res = await createHandler({env: env(), fetchImpl: w.fetchImpl})(req(QS + '&mode=sign'))
  assert.equal(res.status, 200)
  const body = await res.json()
  assert.equal(body.expires_in_seconds, 60)
  assert.ok(body.url.startsWith(`${ORIGIN}/storage/v1/object/sign/retailgrowth-media/${SHOP}/renders/`))
  const sign = w.calls.find(c => c.url.includes('/object/sign/'))
  assert.deepEqual(JSON.parse(sign.init.body), {expiresIn: 60})
  assert.equal(sign.init.headers.apikey, 'sb_secret_y')
  const denied = world({row, member: false})
  assert.equal((await createHandler({env: env(), fetchImpl: denied.fetchImpl})(req(QS + '&mode=sign'))).status, 404)
  assert.equal(denied.calls.filter(c => c.url.includes('/object/sign/')).length, 0)
})

test('CORS only for configured origins; legacy service JWT also sent as Bearer', async () => {
  const w = world()
  const h = createHandler({env: env({SUPABASE_SECRET_KEYS: '', SUPABASE_SERVICE_ROLE_KEY: 'eyJ.legacy.jwt'}),
    fetchImpl: w.fetchImpl})
  const res = await h(req(QS, {Origin: 'https://evil.example'}))
  assert.equal(res.headers.get('Access-Control-Allow-Origin'), null)
  assert.equal(w.calls[2].init.headers.Authorization, 'Bearer eyJ.legacy.jwt')
  const pre = await h(req(QS, {}, 'OPTIONS'))
  assert.equal(pre.status, 204)
  assert.equal(pre.headers.get('Access-Control-Allow-Origin'), APP)
})

test('fails closed when not configured', async () => {
  const w = world()
  const res = await createHandler({env: env({SUPABASE_SECRET_KEYS: ''}), fetchImpl: w.fetchImpl})(req(QS))
  assert.equal(res.status, 503)
  assert.equal(w.calls.length, 0)
})

test('path allow-list', () => {
  assert.ok(allowedPath(SHOP, `${SHOP}/uploads/${UP}.png`, 'image/png'))
  assert.ok(allowedPath(SHOP, `${SHOP}/uploads/${UP}.jpg`, 'image/jpeg'))
  assert.ok(allowedPath(SHOP, `${SHOP}/uploads/${UP}.mp4`, 'video/mp4'))
  assert.ok(allowedPath(SHOP, `${SHOP}/model-library/${UP}/${'a'.repeat(64)}.png`, 'image/png'))
  assert.ok(allowedPath(SHOP, `${SHOP}/posters/${UP}/${ASSET}.png`, 'image/png'))
  assert.ok(!allowedPath(SHOP, `${SHOP}/uploads/${UP}.png`, 'video/mp4'))
  assert.ok(!allowedPath(SHOP, `${SHOP}/feature3/gpu/${UP}/x.png`, 'image/png'))
  assert.ok(!allowedPath(SHOP, `${OTHER}/uploads/${UP}.png`, 'image/png'))
})

test('frontend no longer reads the bucket directly with a user JWT', () => {
  for (const f of ['frontend/src/lib/supabase.js',
    'frontend/src/features/video/feature7-review-transport.mjs',
    'frontend/src/features/campaigns/reel-rls-fallback.mjs']) {
    const src = readFileSync(new URL('../../' + f, import.meta.url), 'utf8')
    assert.ok(!src.includes('/storage/v1/object/authenticated/'), f)
    assert.ok(!src.includes("read('POST','/storage/v1/object/sign/"), f)
  }
})
