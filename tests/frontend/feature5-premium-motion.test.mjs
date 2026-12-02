import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import {
  createPremiumMotionApi, premiumMotionEnabled, statusLabel, validateJobs, PremiumMotionError,
} from '../../frontend/src/features/motion/premium-motion-api.mjs'

const shop = '5f5a1a3a-c392-4a52-b5a9-ea7891084074'
const other = '6f5a1a3a-c392-4a52-b5a9-ea7891084074'
const campaign = '7f5a1a3a-c392-4a52-b5a9-ea7891084074'
const job = '9f5a1a3a-c392-4a52-b5a9-ea7891084074'
const asset = 'af5a1a3a-c392-4a52-b5a9-ea7891084074'
const origin = 'https://example.supabase.co'
const key = 'sb_publishable_abcdefghijklmnop'
const row = over => ({ job_id: job, campaign_id: campaign, status: 'QUEUED',
  created_at: '2026-12-01T09:30:00.123+00:00', output_ready: false, output_asset_id: null, ...over })
const env = over => ({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: 'true', VITE_SUPABASE_URL: origin,
  VITE_SUPABASE_PUBLISHABLE_KEY: key, ...over })

function fake(responses) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, init })
    const [status, body] = responses.shift()
    return { ok: status >= 200 && status < 300, status,
      json: async () => { if (body === undefined) throw Error('bad json'); return body } }
  }
  return { calls, fetchImpl }
}
const client = fetchImpl => createPremiumMotionApi({ supabaseUrl: origin, publishableKey: key,
  tokenProvider: async () => 'user.jwt', fetchImpl })

test('disabled unless explicit flag, https Supabase origin and publishable key', () => {
  assert.equal(premiumMotionEnabled({}), false)
  assert.equal(premiumMotionEnabled(env({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: '1' })), false)
  assert.equal(premiumMotionEnabled(env({ VITE_SUPABASE_URL: 'http://example.supabase.co' })), false)
  assert.equal(premiumMotionEnabled(env({ VITE_SUPABASE_URL: origin + '/path' })), false)
  assert.equal(premiumMotionEnabled(env({ VITE_SUPABASE_PUBLISHABLE_KEY: 'service role key' })), false)
  assert.equal(premiumMotionEnabled(env()), true)
  assert.throws(() => createPremiumMotionApi({ supabaseUrl: 'http://x', publishableKey: key,
    tokenProvider: () => 't', fetchImpl: () => {} }))
})

test('status read calls the RPC as the signed-in user with no cookies', async () => {
  const { calls, fetchImpl } = fake([[200, [row()]]])
  const jobs = await client(fetchImpl).listJobs(shop, 5)
  assert.equal(jobs[0].status, 'QUEUED')
  assert.equal(calls[0].url, origin + '/rest/v1/rpc/feature5_motion_jobs')
  assert.equal(calls[0].init.method, 'POST')
  assert.equal(calls[0].init.credentials, 'omit')
  assert.equal(calls[0].init.redirect, 'error')
  assert.equal(calls[0].init.headers.Authorization, 'Bearer user.jwt')
  assert.equal(calls[0].init.headers.apikey, key)
  assert.deepEqual(JSON.parse(calls[0].init.body), { p_shop: shop, p_limit: 5 })
})

test('maps denial, missing RPC and outages to safe messages', async () => {
  const { fetchImpl } = fake([[401, {}], [403, { message: 'secret detail' }], [404, {}], [500, {}], [200, undefined]])
  const api = client(fetchImpl)
  await assert.rejects(api.listJobs(shop), e => e.code === 'authentication_required')
  await assert.rejects(api.listJobs(shop), e => e.code === 'forbidden' && !e.message.includes('secret'))
  await assert.rejects(api.listJobs(shop), e => e.code === 'premium_motion_disabled')
  await assert.rejects(api.listJobs(shop), e => e.code === 'premium_motion_unavailable')
  await assert.rejects(api.listJobs(shop), e => e.code === 'premium_motion_unavailable')
  const failing = client(async () => { throw Error('network') })
  await assert.rejects(failing.listJobs(shop), e => e.code === 'premium_motion_unavailable')
})

test('bad input or missing token never calls the API', async () => {
  let called = false
  const api = createPremiumMotionApi({ supabaseUrl: origin, publishableKey: key, tokenProvider: () => '',
    fetchImpl: async () => { called = true } })
  await assert.rejects(api.listJobs(shop), e => e.code === 'authentication_required')
  await assert.rejects(api.listJobs('x'), e => e.code === 'forbidden')
  await assert.rejects(api.listJobs(shop, 51), PremiumMotionError)
  assert.equal(called, false)
})

test('job validation rejects internal fields and inconsistent outputs', () => {
  assert.equal(validateJobs([row(), row({ job_id: asset, status: 'SUCCEEDED', output_ready: true, output_asset_id: other })], 5).length, 2)
  for (const bad of [[row({ binding_sha256: 'a'.repeat(64) })], [row({ status: 'queued' })],
    [row({ output_asset_id: asset })], [row({ output_ready: true, output_asset_id: asset })],
    [row(), row()], [row({ created_at: 'today' })], { jobs: [] }, [[row()]]]) {
    assert.throws(() => validateJobs(bad, 5), PremiumMotionError)
  }
  assert.throws(() => validateJobs([row(), row({ job_id: asset })], 1), PremiumMotionError)
})

test('status labels are retailer friendly', () => {
  assert.equal(statusLabel('UNKNOWN'), 'Being checked by our team')
  assert.equal(statusLabel('SUCCEEDED'), 'Ready')
  assert.equal(statusLabel('__proto__'), 'Unknown')
})

test('panel is default OFF, status only and mounted for signed-in users', async () => {
  const src = (await readFile(new URL('../../frontend/src/features/motion/PremiumMotionPanel.jsx', import.meta.url), 'utf8'))
    .replace(/\/\*[\s\S]*?\*\//g, '')
  assert.match(src, /if \(!api\) return null/)
  assert.match(src, /premiumMotionEnabled\(env\)/)
  assert.doesNotMatch(src, /submit|prompt|price|amount|USD|\$\{/i)
  const mount = await readFile(new URL('../../frontend/src/features/video/VideoStudioConnected.jsx', import.meta.url), 'utf8')
  assert.match(mount, /configured && user && !recoveryMode &&\s*<PremiumMotionPanel/)
  const prod = await readFile(new URL('../../frontend/.env.production', import.meta.url), 'utf8')
  // The DEV website shows the status-only panel; queuing stays off while the GPU is off.
  assert.match(prod, /^VITE_FEATURE5_PREMIUM_MOTION_ENABLED=(true|false)$/m)
  assert.match(src, /coming soon/i)
})
