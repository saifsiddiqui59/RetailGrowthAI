import test from 'node:test'
import assert from 'node:assert/strict'
import { cleanGarmentText, createSelfTryOnApi, selfTryOnError, selfTryOnStatusText } from '../../frontend/src/features/model/self-tryon-api.mjs'

const ORIGIN = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const SHOP = '9b000000-0000-4000-8000-000000000001'
const ASSET = '9b200000-0000-4000-8000-000000000001'
const REQ = '9b300000-0000-4000-8000-000000000001'
const OUT = '9b400000-0000-4000-8000-000000000001'

function fake(responses) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, init })
    const r = responses.shift()
    return { ok: r.status < 300, status: r.status, text: async () => JSON.stringify(r.body), json: async () => r.body }
  }
  return { calls, api: createSelfTryOnApi({ origin: ORIGIN, publishableKey: 'sb_publishable_x', tokenProvider: async () => 'jwt', fetchImpl }) }
}

test('queues with the user JWT, a cleaned description and the default model', async () => {
  const { calls, api } = fake([{ status: 200, body: REQ }])
  assert.equal(await api.request(SHOP, ASSET, '  navy polo,\n orange buttons '), REQ)
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/self_tryon_request')
  assert.equal(calls[0].init.headers.Authorization, 'Bearer jwt')
  assert.deepEqual(JSON.parse(calls[0].init.body),
    { p_shop: SHOP, p_garment_asset: ASSET, p_garment_text: 'navy polo, orange buttons', p_model: null })
  await assert.rejects(api.request(SHOP, ASSET, 'x'))
  await assert.rejects(api.request('nope', ASSET, 'navy polo'))
  await assert.rejects(api.request(SHOP, ASSET, 'navy polo', 'bad-model'))
})

test('list rejects malformed rows', async () => {
  const ok = { id: REQ, status: 'SUCCEEDED', output_asset_ids: [OUT] }
  const { api } = fake([{ status: 200, body: [ok] }, { status: 200, body: [{ ...ok, output_asset_ids: [] }] },
    { status: 200, body: [{ ...ok, status: 'QUEUED' }] }, { status: 200, body: [{ ...ok, output_asset_ids: ['x'] }] }])
  assert.equal((await api.list(SHOP))[0].id, REQ)
  await assert.rejects(api.list(SHOP))
  await assert.rejects(api.list(SHOP))
  await assert.rejects(api.list(SHOP))
})

test('picture link only from the gateway, only a PNG under the shop posters path', async () => {
  const good = ORIGIN + '/storage/v1/object/sign/retailgrowth-media/' + SHOP + '/posters/' + REQ + '/' + OUT + '.png?token=t'
  const { calls, api } = fake([
    { status: 200, body: { url: good, mime_type: 'image/png' } },
    { status: 200, body: { url: good.replace('/posters/', '/uploads/'), mime_type: 'image/png' } },
    { status: 200, body: { url: good, mime_type: 'video/mp4' } },
    { status: 403, body: {} }])
  assert.equal(await api.pictureLink(SHOP, OUT), good)
  assert.match(calls[0].url, /\/functions\/v1\/private-media\?shop_id=.*&mode=sign$/)
  await assert.rejects(api.pictureLink(SHOP, OUT))
  await assert.rejects(api.pictureLink(SHOP, OUT))
  await assert.rejects(api.pictureLink(SHOP, OUT))
})

test('plain-language messages', () => {
  assert.equal(cleanGarmentText(' a\u0000 b '), 'a b')
  assert.match(selfTryOnError(new Error('a try-on is already in progress')), /already being made/)
  assert.match(selfTryOnError(new Error('save your model on My model first')), /Save your model/)
  assert.match(selfTryOnError(new Error('daily try-on limit reached')), /5 try-ons today/)
  assert.match(selfTryOnStatusText({ status: 'QUEUED', queue_position: 2 }), /2 in line/)
  assert.match(selfTryOnStatusText({ status: 'FAILED', error_code: 'NOT_ALLOWED' }), /removed/)
  assert.equal(selfTryOnStatusText(null), '')
})
