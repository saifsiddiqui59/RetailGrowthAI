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
