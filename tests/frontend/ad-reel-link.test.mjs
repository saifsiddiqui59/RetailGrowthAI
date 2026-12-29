import test from 'node:test'
import assert from 'node:assert/strict'
import { blobSas, createHandler } from '../../supabase/functions/ad-reel-link/handler.mjs'

const SHOP = '9c000000-0000-4000-8000-000000000001'
const REEL = '9c300000-0000-4000-8000-000000000001'
const KEY = Buffer.from('k'.repeat(64)).toString('base64')
const PATH = SHOP + '/renders/' + REEL + '.mp4'
const ENV = { SUPABASE_URL: 'https://jeearzffnjbvghwjjjrf.supabase.co', SUPABASE_ANON_KEY: 'sb_publishable_x',
  RGAI_REELS_ACCOUNT: 'rgaireelsabc', RGAI_REELS_KEY: KEY, RGAI_REELS_CONTAINER: 'ad-reels',
  RGAI_ALLOWED_ORIGINS: 'https://purple-dune-06b5da200.2.azurestaticapps.net' }
const env = over => ({ get: k => ({ ...ENV, ...over })[k] })
const req = (q, jwt = 'a.b.c') => new Request('https://x.supabase.co/functions/v1/ad-reel-link?' + q,
  { headers: jwt ? { Authorization: 'Bearer ' + jwt } : {} })

function fakeFetch({ user = { id: '9c010000-0000-4000-8000-000000000001' }, path = PATH, rpcStatus = 200 } = {}) {
  const calls = []
  return { calls, fetchImpl: async (url, init) => {
    calls.push({ url, init })
    if (url.endsWith('/auth/v1/user')) return new Response(JSON.stringify(user), { status: user ? 200 : 401 })
    return new Response(JSON.stringify(path), { status: rpcStatus })
  } }
}

test('SAS for one blob matches the Azure string-to-sign (checked against the Python SDK layout)', async () => {
  const q = new URLSearchParams(await blobSas({ account: 'rgaireelsabc', key: KEY, container: 'ad-reels', blob: PATH,
    start: new Date('2026-12-06T08:00:00Z'), expiry: new Date('2026-12-06T08:35:00Z'),
    disposition: 'attachment; filename="ad-reel.mp4"' }))
  assert.equal(q.get('sig'), 'gdyEvWaEN3zA4sg8x1WzKpMV9cahs6VrPA97sVfFlD4=')
  assert.equal(q.get('sp'), 'r'); assert.equal(q.get('sr'), 'b'); assert.equal(q.get('spr'), 'https')
})

test('member gets a 30-minute read link to exactly this reel, asked as the caller', async () => {
  const { calls, fetchImpl } = fakeFetch()
  const handle = createHandler({ env: env(), fetchImpl, now: () => new Date('2026-12-06T08:00:00Z') })
  const res = await handle(req('shop_id=' + SHOP + '&reel_id=' + REEL))
  assert.equal(res.status, 200)
  assert.match(res.headers.get('cache-control'), /no-store/)
  const body = await res.json()
  const u = new URL(body.url)
  assert.equal(u.origin + u.pathname, 'https://rgaireelsabc.blob.core.windows.net/ad-reels/' + PATH)
  assert.equal(u.searchParams.get('se'), '2026-12-06T08:30:00Z')
  assert.equal(u.searchParams.get('rscd'), null)
  assert.equal(calls[1].url, ENV.SUPABASE_URL + '/rest/v1/rpc/ad_reel_link')
  assert.equal(calls[1].init.headers.Authorization, 'Bearer a.b.c')  // the caller's JWT, never a server key
  assert.deepEqual(JSON.parse(calls[1].init.body), { p_shop: SHOP, p_reel: REEL })
  const dl = await (await createHandler({ env: env(), fetchImpl: fakeFetch().fetchImpl })(
    req('shop_id=' + SHOP + '&reel_id=' + REEL + '&download=1'))).json()
  assert.match(new URL(dl.url).searchParams.get('rscd'), /attachment/)
})

test('fails closed: no config, bad input, no or dead session, not a member, mismatched path', async () => {
  const ok = 'shop_id=' + SHOP + '&reel_id=' + REEL
  assert.equal((await createHandler({ env: env({ RGAI_REELS_KEY: '' }), fetchImpl: fakeFetch().fetchImpl })(req(ok))).status, 503)
  const h = createHandler({ env: env(), fetchImpl: fakeFetch().fetchImpl })
  assert.equal((await h(req('shop_id=x&reel_id=' + REEL))).status, 400)
  assert.equal((await h(req(ok + '&path=../x'))).status, 400)
  assert.equal((await h(req(ok, ''))).status, 401)
  assert.equal((await createHandler({ env: env(), fetchImpl: fakeFetch({ user: null }).fetchImpl })(req(ok))).status, 401)
  assert.equal((await createHandler({ env: env(), fetchImpl: fakeFetch({ rpcStatus: 403 }).fetchImpl })(req(ok))).status, 404)
  const other = '9c000000-0000-4000-8000-000000000002/renders/' + REEL + '.mp4'
  assert.equal((await createHandler({ env: env(), fetchImpl: fakeFetch({ path: other }).fetchImpl })(req(ok))).status, 404)
  assert.equal((await createHandler({ env: env(), fetchImpl: fakeFetch({ path: '../../x' }).fetchImpl })(req(ok))).status, 404)
})

const WAKE = { RGAI_WAKE_QUEUE_URL: 'https://rgaiqueue.queue.core.windows.net/retail-ad-reel', RGAI_WAKE_QUEUE_SAS: 'sp=ra&sig=x' }
function wakeFetch({ rows = [{ status: 'QUEUED' }], rpcStatus = 200, waiting = 0, authStatus = 200 } = {}) {
  const calls = []
  return { calls, fetchImpl: async (url, init) => {
    calls.push({ url, init })
    if (url.endsWith('/auth/v1/user')) return new Response(JSON.stringify({ id: '9c010000-0000-4000-8000-000000000001' }), { status: authStatus })
    if (url.includes('/rpc/')) return new Response(JSON.stringify(rows), { status: rpcStatus })
    if (init.method === 'GET') return new Response('', { headers: { 'x-ms-approximate-messages-count': String(waiting) } })
    return new Response('', { status: 201 })
  } }
}
const wakeReq = (q = 'shop_id=' + SHOP, jwt = 'a.b.c') => new Request('https://x.supabase.co/functions/v1/ad-reel-link?' + q,
  { method: 'POST', headers: jwt ? { Authorization: 'Bearer ' + jwt } : {} })
const wake = async (opts, r = wakeReq(), over = WAKE) => {
  const f = wakeFetch(opts)
  const res = await createHandler({ env: env(over), fetchImpl: f.fetchImpl })(r)
  return { status: res.status, body: await res.json(), added: f.calls.filter(c => c.url.includes('/messages?')), calls: f.calls }
}

test('a waiting script or approved video adds one wake message, checked as the caller', async () => {
  for (const rows of [[{ status: 'QUEUED' }], [{ status: 'APPROVED', reel: { status: 'QUEUED' } }]]) {
    const w = await wake({ rows })
    assert.deepEqual([w.status, w.body, w.added.length], [200, { woken: true }, 1])
    assert.equal(w.calls[1].init.headers.Authorization, 'Bearer a.b.c')
    assert.match(w.added[0].init.body, /YWQtcmVlbA==/)
  }
})

test('no wake message: nothing queued, already waiting, no session, other shop, bad input, no config', async () => {
  const cases = [
    [await wake({ rows: [{ status: 'READY', reel: null }] }), 200],
    [await wake({ waiting: 2 }), 200],
    [await wake({}, wakeReq(undefined, '')), 401],
    [await wake({ authStatus: 401 }), 401],
    [await wake({ rpcStatus: 403 }), 404],
    [await wake({}, wakeReq('shop_id=x')), 400],
    [await wake({}, wakeReq('shop_id=' + SHOP + '&reel_id=' + REEL)), 400],
    [await wake({}, wakeReq(), {}), 503],
  ]
  for (const [w, status] of cases) { assert.equal(w.status, status); assert.equal(w.added.length, 0) }
  assert.ok(!JSON.stringify(cases.map(([w]) => w.body)).includes('sig='))
})
