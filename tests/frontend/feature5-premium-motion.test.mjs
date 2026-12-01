import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import {
  createPremiumMotionApi, premiumMotionEnabled, statusLabel, validateJobs, PremiumMotionError,
} from '../../frontend/src/features/motion/premium-motion-api.mjs'

const shop = '5f5a1a3a-c392-4a52-b5a9-ea7891084074'
const other = '6f5a1a3a-c392-4a52-b5a9-ea7891084074'
const campaign = '7f5a1a3a-c392-4a52-b5a9-ea7891084074'
const approval = '8f5a1a3a-c392-4a52-b5a9-ea7891084074'
const job = '9f5a1a3a-c392-4a52-b5a9-ea7891084074'
const asset = 'af5a1a3a-c392-4a52-b5a9-ea7891084074'
const row = over => ({ job_id: job, campaign_id: campaign, status: 'QUEUED',
  created_at: '2026-12-01T09:30:00.123+00:00', output_ready: false, output_asset_id: null, ...over })
const base = 'https://api.example.test/api'

function fake(responses) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, init })
    const [status, body] = responses.shift()
    return { ok: status >= 200 && status < 300, status, json: async () => body }
  }
  return { calls, fetchImpl }
}

test('disabled unless explicit flag and https origin', () => {
  assert.equal(premiumMotionEnabled({}), false)
  assert.equal(premiumMotionEnabled({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: 'true' }), false)
  assert.equal(premiumMotionEnabled({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: '1', VITE_CAMPAIGN_API_BASE_URL: base }), false)
  assert.equal(premiumMotionEnabled({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: 'true', VITE_CAMPAIGN_API_BASE_URL: 'http://x.test' }), false)
  assert.equal(premiumMotionEnabled({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: 'true', VITE_CAMPAIGN_API_BASE_URL: 'https://u@x.test' }), false)
  assert.equal(premiumMotionEnabled({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: 'true', VITE_CAMPAIGN_API_BASE_URL: base }), true)
  assert.throws(() => createPremiumMotionApi({ baseUrl: 'http://x.test', tokenProvider: () => 't', fetchImpl: () => {} }))
})

test('submit sends identifiers only with bearer and no cookies', async () => {
  const { calls, fetchImpl } = fake([[202, { job_id: job, status: 'QUEUED' }]])
  const api = createPremiumMotionApi({ baseUrl: base + '/', tokenProvider: async () => 'jwt', fetchImpl })
  assert.deepEqual(await api.submit({ shopId: shop, campaignId: campaign, approvalId: approval, jobId: job }),
    { jobId: job, status: 'QUEUED' })
  assert.equal(calls[0].url, `${base}/shops/${shop}/premium-motion/jobs`)
  assert.equal(calls[0].init.method, 'POST')
  assert.equal(calls[0].init.credentials, 'omit')
  assert.equal(calls[0].init.headers.Authorization, 'Bearer jwt')
  assert.deepEqual(Object.keys(JSON.parse(calls[0].init.body)).sort(), ['approval_id', 'campaign_id', 'job_id', 'shop_id'])
})

test('submit rejects bad ids, foreign job echo and maps server errors safely', async () => {
  const api0 = createPremiumMotionApi({ baseUrl: base, tokenProvider: () => 'jwt', fetchImpl: async () => { throw Error('no call') } })
  await assert.rejects(api0.submit({ shopId: 'x', campaignId: campaign, approvalId: approval, jobId: job }), PremiumMotionError)
  const { fetchImpl } = fake([[202, { job_id: other, status: 'QUEUED' }], [409, { error: 'premium_motion_not_admitted' }],
    [500, { error: 'secret stack trace' }]])
  const api = createPremiumMotionApi({ baseUrl: base, tokenProvider: () => 'jwt', fetchImpl })
  const ids = { shopId: shop, campaignId: campaign, approvalId: approval, jobId: job }
  await assert.rejects(api.submit(ids), e => e.code === 'premium_motion_unavailable')
  await assert.rejects(api.submit(ids), e => e.code === 'premium_motion_not_admitted')
  await assert.rejects(api.submit(ids), e => e.code === 'premium_motion_unavailable' && !e.message.includes('secret'))
})

test('missing token never calls the API', async () => {
  let called = false
  const api = createPremiumMotionApi({ baseUrl: base, tokenProvider: () => '', fetchImpl: async () => { called = true } })
  await assert.rejects(api.listJobs(shop), e => e.code === 'authentication_required')
  assert.equal(called, false)
})

test('job list validation rejects internal fields and inconsistent outputs', async () => {
  assert.equal(validateJobs({ jobs: [row(), row({ job_id: asset, status: 'SUCCEEDED', output_ready: true, output_asset_id: other })] }, 5).length, 2)
  for (const bad of [{ jobs: [row({ binding_sha256: 'a'.repeat(64) })] }, { jobs: [row({ status: 'queued' })] },
    { jobs: [row({ output_asset_id: asset })] }, { jobs: [row({ output_ready: true, output_asset_id: asset })] },
    { jobs: [row(), row()] }, { jobs: [row({ created_at: 'today' })] }, { jobs: [], extra: 1 }, [row()]]) {
    assert.throws(() => validateJobs(bad, 5), PremiumMotionError)
  }
  assert.throws(() => validateJobs({ jobs: [row(), row({ job_id: asset })] }, 1), PremiumMotionError)
  const { calls, fetchImpl } = fake([[200, { jobs: [row()] }], [403, { error: 'forbidden' }]])
  const api = createPremiumMotionApi({ baseUrl: base, tokenProvider: () => 'jwt', fetchImpl })
  assert.equal((await api.listJobs(shop, 5))[0].status, 'QUEUED')
  assert.equal(calls[0].url, `${base}/shops/${shop}/premium-motion/jobs?limit=5`)
  await assert.rejects(api.listJobs(other), e => e.code === 'forbidden')
  await assert.rejects(api.listJobs(shop, 51), PremiumMotionError)
})

test('status labels are retailer friendly', () => {
  assert.equal(statusLabel('UNKNOWN'), 'Being checked by our team')
  assert.equal(statusLabel('SUCCEEDED'), 'Ready')
  assert.equal(statusLabel('__proto__'), 'Unknown')
})

test('panel is default OFF, not mounted yet and never shows prices or prompts', async () => {
  const src = (await readFile(new URL('../../frontend/src/features/motion/PremiumMotionPanel.jsx', import.meta.url), 'utf8')).replace(/\/\*[\s\S]*?\*\//g, '')
  assert.match(src, /if \(!api\) return null/)
  assert.match(src, /premiumMotionEnabled\(env\)/)
  assert.doesNotMatch(src, /prompt|price|amount|USD|\$\{/i)
  const app = await readFile(new URL('../../frontend/src/App.jsx', import.meta.url), 'utf8')
  assert.doesNotMatch(app, /PremiumMotionPanel/)
})
