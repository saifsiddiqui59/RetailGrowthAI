import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  buildQuickReelRequest, eligibleReelImages, progressKey, quickReelError, readProgress,
  stepPosition, todayIn, QUICK_REEL_MAX_IMAGES,
} from '../../frontend/src/features/reel/quick-reel-model.mjs'

const SHOP = '11111111-1111-4111-8111-111111111111'
const OTHER = '22222222-2222-4222-8222-222222222222'
const id = n => `aaaaaaaa-aaaa-4aaa-8aaa-${String(n).padStart(12, '0')}`

test('quick reel is a 1-day campaign brief the existing API accepts', () => {
  const req = buildQuickReelRequest({ shopId: SHOP, brief: '  Weekend sale on sunglasses  ', imageIds: [id(1), id(1), id(2)], today: '2026-12-03' })
  assert.deepEqual(req, {
    shop_id: SHOP, brief: 'Weekend sale on sunglasses', duration_days: 1, start_date: '2026-12-03',
    timezone: 'Asia/Kolkata', language: 'en-IN', platforms: ['linkedin', 'instagram'],
    media_asset_ids: [id(1), id(2)], offer: null,
  })
})

test('quick reel rejects bad input before any request', () => {
  const ok = { shopId: SHOP, brief: 'Weekend sale on sunglasses', imageIds: [id(1)], today: '2026-12-03' }
  assert.throws(() => buildQuickReelRequest({ ...ok, shopId: 'x' }))
  assert.throws(() => buildQuickReelRequest({ ...ok, brief: 'short' }))
  assert.throws(() => buildQuickReelRequest({ ...ok, imageIds: [] }))
  assert.throws(() => buildQuickReelRequest({ ...ok, imageIds: Array.from({ length: QUICK_REEL_MAX_IMAGES + 1 }, (_, i) => id(i + 1)) }))
  assert.throws(() => buildQuickReelRequest({ ...ok, today: '03/12/2026' }))
})

test('only same-shop owned PNG/JPEG/WebP uploads and posters are offered', () => {
  const rows = [
    { id: id(1), shop_id: SHOP, license_name: 'owned', mime_type: 'image/png', source: 'UPLOAD' },
    { id: id(2), shop_id: SHOP, license_name: 'owned', mime_type: 'image/png', source: 'GENERATED' },
    { id: id(3), shop_id: OTHER, license_name: 'owned', mime_type: 'image/png', source: 'UPLOAD' },
    { id: id(4), shop_id: SHOP, license_name: 'CC-BY', mime_type: 'image/png', source: 'UPLOAD' },
    { id: id(5), shop_id: SHOP, license_name: 'owned', mime_type: 'video/mp4', source: 'UPLOAD' },
    { id: id(6), shop_id: SHOP, license_name: 'owned', mime_type: 'image/jpeg', source: 'UPLOAD' },
  ]
  assert.deepEqual(eligibleReelImages(rows, SHOP).map(r => r.id), [id(1), id(2), id(6)])
  assert.deepEqual(eligibleReelImages(rows, 'bad'), [])
})

test('saved progress is per user and shop and keeps IDs only', () => {
  assert.equal(progressKey('u', SHOP), 'rgai-quick-reel:u:' + SHOP)
  assert.deepEqual(readProgress(JSON.stringify({ campaignId: id(1), planId: id(2), jobId: 'x', extra: 1 })),
    { campaignId: id(1), planId: id(2), jobId: null })
  assert.equal(readProgress('{"campaignId":"nope"}'), null)
  assert.equal(readProgress('not json'), null)
})

test('helpers: date, steps, friendly errors', () => {
  assert.equal(todayIn('Asia/Kolkata', new Date('2026-12-02T20:00:00Z')), '2026-12-03')
  assert.equal(stepPosition('render'), 3)
  assert.match(quickReelError({ code: 'QUOTA_EXCEEDED' }), /Subscription page/)
  assert.equal(quickReelError({ message: 'x' }), 'x')
})

test('page reuses the existing F4 CPU path and never starts a GPU job', () => {
  const page = readFileSync(new URL('../../frontend/src/features/reel/QuickReel.jsx', import.meta.url), 'utf8')
  assert.match(page, /createReviewedCpu/)
  assert.match(page, /findFeature4CpuRenderJob/)
  assert.match(page, /feature4-renders/)
  assert.doesNotMatch(page, /gpu[-_]|gpuJob|service_role/i)
  const app = readFileSync(new URL('../../frontend/src/App.jsx', import.meta.url), 'utf8')
  assert.match(app, /path="\/reel" element=\{<QuickReel \/>\}/)
})

test('Download MP4 forces a file save on the signed Storage link', () => {
  const page = readFileSync(new URL('../../frontend/src/features/reel/QuickReel.jsx', import.meta.url), 'utf8')
  assert.match(page, /searchParams\.set\('download', 'reel\.mp4'\)/)
  assert.match(page, /href=\{downloadHref\(videoUrl\)\}/)
})
