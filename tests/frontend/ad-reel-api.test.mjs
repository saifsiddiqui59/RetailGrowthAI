import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { AD_REEL_LENGTHS, adReelError, adReelStatusText, cleanAdLine, createAdReelApi, eligibleAdReelImages, lengthQuote, quoteSummary, stepIndex, suggestedPhotos } from '../../frontend/src/features/reel/ad-reel-api.mjs'

const ORIGIN = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const SHOP = '9c000000-0000-4000-8000-000000000001'
const ASSET = '9c200000-0000-4000-8000-000000000001'
const REQ = '9c300000-0000-4000-8000-000000000001'
const QUOTE = { metered: true, total: 39, balance: 100, steps: [
  { step: 'SCRIPT', operation: 'prompt', label: 'Improve your prompt', credits: 2 },
  { step: 'SCRIPT', operation: 'campaign_copy', label: 'Write the script and shot list', credits: 2 },
  { step: 'VOICE', operation: 'voiceover', label: 'Voice the script', credits: 5 },
  { step: 'RENDER', operation: 'feature4_cpu_render', label: 'Captions, music and video render', credits: 30 }] }

function fake(responses) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, init })
    const r = responses.shift()
    return { ok: r.status < 300, status: r.status, text: async () => JSON.stringify(r.body), json: async () => r.body }
  }
  return { calls, api: createAdReelApi({ origin: ORIGIN, publishableKey: 'sb_publishable_x', tokenProvider: async () => 'jwt', fetchImpl }) }
}

test('quote shows every step and whether the balance covers it', async () => {
  const { calls, api } = fake([{ status: 200, body: QUOTE }, { status: 200, body: { ...QUOTE, balance: 10 } }])
  const q = await api.quote(SHOP)
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/ad_reel_quote')
  assert.equal(q.total, 39); assert.equal(q.steps.length, 4); assert.equal(q.enough, true)
  assert.equal((await api.quote(SHOP)).enough, false)
  assert.equal(quoteSummary({ ...QUOTE, steps: [{ label: 'x', credits: 'free' }] }), null)
  assert.equal(quoteSummary({ metered: false, total: 39, steps: QUOTE.steps }).enough, true)
})

test('queues with the user JWT, a cleaned line and a voice choice', async () => {
  const { calls, api } = fake([{ status: 200, body: REQ }])
  assert.equal(await api.request(SHOP, ASSET, '  silk\n saree sale  ', 'male'), REQ)
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/ad_reel_request')
  assert.equal(calls[0].init.headers.Authorization, 'Bearer jwt')
  assert.deepEqual(JSON.parse(calls[0].init.body), { p_shop: SHOP, p_source_asset: ASSET, p_line: 'silk saree sale', p_voice: 'male' })
  await assert.rejects(api.request(SHOP, ASSET, 'x'))
  await assert.rejects(api.request(SHOP, ASSET, 'silk saree', 'robot'))
  await assert.rejects(api.request('nope', ASSET, 'silk saree'))
})

test('AI motion shot: quoted separately, queued through the motion RPC only when ticked', async () => {
  const { calls, api } = fake([{ status: 200, body: { seconds: 2, credits: 30 } }, { status: 200, body: REQ },
    { status: 200, body: { credits: 'free' } }])
  assert.deepEqual(await api.motionQuote(SHOP), { credits: 30, seconds: 2 })
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/ad_reel_motion_quote')
  assert.equal(await api.request(SHOP, ASSET, 'silk saree sale', 'female', true), REQ)
  assert.equal(calls[1].url, ORIGIN + '/rest/v1/rpc/ad_reel_request_motion')
  assert.deepEqual(JSON.parse(calls[1].init.body), { p_shop: SHOP, p_source_asset: ASSET, p_line: 'silk saree sale', p_voice: 'female' })
  await assert.rejects(api.motionQuote(SHOP))
  assert.match(adReelError(new Error('a premium motion reel is already in progress')), /AI motion shot is already being made/)
  const card = readFileSync(new URL('../../frontend/src/features/reel/AdReel.jsx', import.meta.url), 'utf8')
  assert.match(card, /Allow AI motion \(GPU\)/)
  assert.match(card, /Shot plan/)
  assert.match(card, /only charged if the shot is used/)
})

test('list rejects malformed rows (a finished long reel has no media asset)', async () => {
  const ok = { id: REQ, status: 'SUCCEEDED', step: 'DONE', output_asset_id: ASSET }
  const { api } = fake([{ status: 200, body: [ok] }, { status: 200, body: [{ ...ok, output_asset_id: 'nope' }] },
    { status: 200, body: [{ ...ok, step: 'DANCE' }] }])
  assert.equal((await api.list(SHOP))[0].id, REQ)
  await assert.rejects(api.list(SHOP))
  await assert.rejects(api.list(SHOP))
})

test('video link only from the gateway, only an MP4 under the shop renders path', async () => {
  const good = { url: ORIGIN + '/storage/v1/object/sign/retailgrowth-media/' + SHOP + '/renders/' + REQ + '.mp4?token=t', mime_type: 'video/mp4' }
  const { calls, api } = fake([{ status: 200, body: good }, { status: 200, body: good },
    { status: 200, body: { ...good, url: ORIGIN + '/storage/v1/object/sign/retailgrowth-media/other/renders/x.mp4?token=t' } },
    { status: 200, body: { ...good, mime_type: 'image/png' } }, { status: 403, body: { error: 'UNAUTHORIZED' } }])
  assert.equal(new URL(await api.videoLink(SHOP, ASSET)).searchParams.get('download'), null)
  assert.equal(new URL(await api.videoLink(SHOP, ASSET, true)).searchParams.get('download'), 'ad-reel.mp4')
  assert.match(calls[0].url, /\/functions\/v1\/private-media\?shop_id=.+&asset_id=.+&mode=sign$/)
  for (let i = 0; i < 3; i++) await assert.rejects(api.videoLink(SHOP, ASSET))
})

test('messages and steps', () => {
  assert.equal(cleanAdLine('a\u0000b   c'), 'a b c')
  assert.match(adReelError(new Error('CREDITS_EXHAUSTED')), /Not enough credits/)
  assert.match(adReelError(new Error('an ad reel is already being made')), /already being made/)
  assert.match(adReelError(new Error('daily ad reel limit reached')), /5 ad reels today/)
  assert.match(adReelStatusText({ status: 'QUEUED', queue_position: 2 }), /2 in line/)
  assert.match(adReelStatusText({ status: 'FAILED' }), /returned/)
  assert.equal(stepIndex('VOICE'), 2)
})

test('card is behind its build switch, never holds worker secrets, and is mounted on Create a reel', () => {
  const src = readFileSync(new URL('../../frontend/src/features/reel/AdReel.jsx', import.meta.url), 'utf8')
  assert.match(src, /VITE_AD_REEL_ENABLED === 'true'/)
  assert.match(src, /if \(!AD_REEL_ENABLED\) return null/)
  assert.doesNotMatch(src, /service_role|SERVICE_KEY|FOUNDRY/)
  const page = readFileSync(new URL('../../frontend/src/features/reel/QuickReel.jsx', import.meta.url), 'utf8')
  assert.match(page, /<AdReel client=\{client\} shopId=\{shopId\} images=\{adImages\} thumbs=\{thumbs\} \/>/)
})

test('ad reel offers every licensed upload of this shop, not posters or other shops', () => {
  const mk = (id, extra) => ({ id, shop_id: SHOP, source: 'UPLOAD', mime_type: 'image/jpeg', license_name: 'owned', ...extra })
  const a = '9c200000-0000-4000-8000-00000000000a'
  const list = [
    mk(ASSET), mk(a, { license_name: 'cc0' }),
    mk('9c200000-0000-4000-8000-00000000000b', { source: 'GENERATED' }),
    mk('9c200000-0000-4000-8000-00000000000c', { shop_id: '9c000000-0000-4000-8000-000000000002' }),
    mk('9c200000-0000-4000-8000-00000000000d', { mime_type: 'video/mp4' }),
    mk('9c200000-0000-4000-8000-00000000000e', { license_name: 'unknown' }),
  ]
  assert.deepEqual(eligibleAdReelImages(list, SHOP).map(x => x.id), [ASSET, a])
  assert.deepEqual(eligibleAdReelImages(list, 'nope'), [])
  assert.deepEqual(eligibleAdReelImages(null, SHOP), [])
})

test('reel lengths: 30 s to 15 min, priced per 30-second part', async () => {
  assert.deepEqual(AD_REEL_LENGTHS.map(x => x.seconds), [30, 60, 180, 300, 600, 900])
  const one = lengthQuote(quoteSummary(QUOTE), 60)
  assert.equal(one.total, 2 + 2 * (2 + 5 + 30)); assert.equal(one.parts, 2); assert.equal(one.enough, true)
  assert.equal(lengthQuote(quoteSummary(QUOTE), 900).total, 2 + 30 * 37)
  assert.equal(lengthQuote(quoteSummary(QUOTE), 900).enough, false)
  assert.equal(lengthQuote(quoteSummary(QUOTE), 45), null)
  assert.equal(suggestedPhotos(30), 2); assert.equal(suggestedPhotos(60), 3); assert.equal(suggestedPhotos(900), 20)
  const B = '9c200000-0000-4000-8000-000000000002'
  const { calls, api } = fake([{ status: 200, body: REQ }, { status: 200, body: REQ }, { status: 200, body: REQ }])
  assert.equal(await api.request(SHOP, [ASSET, B], 'silk saree sale', 'female', false, 60), REQ)
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/ad_reel_request_length')
  assert.deepEqual(JSON.parse(calls[0].init.body), { p_shop: SHOP, p_photos: [ASSET, B], p_line: 'silk saree sale',
    p_voice: 'female', p_seconds: 60, p_motion: false })
  // A 30 s reel from one photo keeps the original RPCs.
  assert.equal(await api.request(SHOP, [ASSET], 'silk saree sale', 'female', false, 30), REQ)
  assert.equal(calls[1].url, ORIGIN + '/rest/v1/rpc/ad_reel_request')
  await assert.rejects(api.request(SHOP, [ASSET, ASSET], 'silk saree sale', 'female', false, 60))
  await assert.rejects(api.request(SHOP, [], 'silk saree sale', 'female', false, 60))
  await assert.rejects(api.request(SHOP, [ASSET], 'silk saree sale', 'female', false, 45))
  assert.equal(calls.length, 2)
  assert.equal(await api.request(SHOP, [ASSET], 'silk saree sale', 'female', false, 900), REQ)
  assert.match(adReelError(new Error('reels longer than 1 minute are coming soon')), /coming soon/)
  const card = readFileSync(new URL('../../frontend/src/features/reel/AdReel.jsx', import.meta.url), 'utf8')
  assert.match(card, /Reel length/)
})

test('a long reel plays and downloads through ad-reel-link, pinned to its own blob', async () => {
  const LONG = { id: REQ, status: 'SUCCEEDED', step: 'DONE', output_asset_id: null }
  const blob = 'https://rgaireelsabc.blob.core.windows.net/ad-reels/' + SHOP + '/renders/' + REQ + '.mp4?sv=x&sig=y'
  const { calls, api } = fake([{ status: 200, body: { url: blob, mime_type: 'video/mp4' } },
    { status: 200, body: { url: blob.replace(REQ + '.mp4', '9c300000-0000-4000-8000-000000000009.mp4'), mime_type: 'video/mp4' } },
    { status: 200, body: { url: 'https://evil.example/ad-reels/' + SHOP + '/renders/' + REQ + '.mp4', mime_type: 'video/mp4' } }])
  assert.equal(await api.reelLink(SHOP, LONG, true), blob)
  assert.equal(calls[0].url, ORIGIN + '/functions/v1/ad-reel-link?shop_id=' + SHOP + '&reel_id=' + REQ + '&download=1')
  assert.equal(calls[0].init.headers.Authorization, 'Bearer jwt')
  await assert.rejects(api.reelLink(SHOP, LONG))
  await assert.rejects(api.reelLink(SHOP, LONG))
  const card = readFileSync(new URL('../../frontend/src/features/reel/AdReel.jsx', import.meta.url), 'utf8')
  assert.match(card, /api\.reelLink\(shopId, row, true\)/)
})
