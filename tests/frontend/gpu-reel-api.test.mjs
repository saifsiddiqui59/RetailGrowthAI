import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { cleanMotionLine, createGpuReelApi, gpuReelError, gpuReelStatusText } from '../../frontend/src/features/reel/gpu-reel-api.mjs'

const ORIGIN = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const SHOP = '9b000000-0000-4000-8000-000000000001'
const ASSET = '9b200000-0000-4000-8000-000000000001'
const REQ = '9b300000-0000-4000-8000-000000000001'

function fake(responses) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, init })
    const r = responses.shift()
    return { ok: r.status < 300, status: r.status, text: async () => JSON.stringify(r.body), json: async () => r.body }
  }
  return { calls, api: createGpuReelApi({ origin: ORIGIN, publishableKey: 'sb_publishable_x', tokenProvider: async () => 'jwt', fetchImpl }) }
}

test('queues with the user JWT and a cleaned line', async () => {
  const { calls, api } = fake([{ status: 200, body: REQ }])
  assert.equal(await api.request(SHOP, ASSET, '  silk\n shimmer  '), REQ)
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/feature5_gpu_reel_request')
  assert.equal(calls[0].init.headers.Authorization, 'Bearer jwt')
  assert.deepEqual(JSON.parse(calls[0].init.body), { p_shop: SHOP, p_source_asset: ASSET, p_prompt: 'silk shimmer' })
  await assert.rejects(api.request(SHOP, ASSET, 'x'))
  await assert.rejects(api.request('nope', ASSET, 'gentle motion'))
})

test('list rejects malformed rows', async () => {
  const ok = { id: REQ, status: 'SUCCEEDED', output_asset_id: ASSET }
  const { api } = fake([{ status: 200, body: [ok] }, { status: 200, body: [{ ...ok, output_asset_id: null }] },
    { status: 200, body: [{ ...ok, status: 'DONE' }] }])
  assert.equal((await api.list(SHOP))[0].id, REQ)
  await assert.rejects(api.list(SHOP))
  await assert.rejects(api.list(SHOP))
})

test('download link only from the gateway, only an MP4 under the shop renders path', async () => {
  const good = { url: ORIGIN + '/storage/v1/object/sign/retailgrowth-media/' + SHOP + '/renders/' + REQ + '.mp4?token=t', mime_type: 'video/mp4' }
  const { calls, api } = fake([{ status: 200, body: good },
    { status: 200, body: { ...good, url: ORIGIN + '/storage/v1/object/sign/retailgrowth-media/other/renders/x.mp4?token=t' } },
    { status: 200, body: { ...good, mime_type: 'image/png' } }, { status: 403, body: { error: 'UNAUTHORIZED' } }])
  const link = await api.downloadLink(SHOP, ASSET)
  assert.match(calls[0].url, /\/functions\/v1\/private-media\?shop_id=.+&asset_id=.+&mode=sign$/)
  assert.equal(new URL(link).searchParams.get('download'), 'premium-motion-reel.mp4')
  for (let i = 0; i < 3; i++) await assert.rejects(api.downloadLink(SHOP, ASSET))
})

test('messages', () => {
  assert.equal(cleanMotionLine('a\u0000b   c'), 'a b c')
  assert.match(gpuReelError(new Error('a premium motion reel is already in progress')), /already being made/)
  assert.match(gpuReelError(new Error('daily premium motion limit reached')), /3 premium motion reels today/)
  assert.match(gpuReelStatusText({ status: 'QUEUED', queue_position: 2 }), /2 in line/)
  assert.match(gpuReelStatusText({ status: 'SUCCEEDED' }), /ready/)
})

test('panel stays hidden unless the GPU reel build switch is on', () => {
  const src = readFileSync(new URL('../../frontend/src/features/reel/PremiumMotionReel.jsx', import.meta.url), 'utf8')
  assert.match(src, /VITE_FEATURE5_GPU_REEL_ENABLED === 'true'/)
  assert.match(src, /if \(!PREMIUM_MOTION_ENABLED\) return null/)
  assert.doesNotMatch(src, /service_role|SERVICE_KEY/)
})

test('Create a reel mounts the premium motion panel for the selected business', () => {
  const src = readFileSync(new URL('../../frontend/src/features/reel/QuickReel.jsx', import.meta.url), 'utf8')
  assert.match(src, /import PremiumMotionReel from '\.\/PremiumMotionReel\.jsx'/)
  assert.match(src, /<PremiumMotionReel client=\{client\} shopId=\{shopId\} images=\{images\} thumbs=\{thumbs\} \/>/)
})
