import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createCampaignApi } from '../../frontend/src/features/campaigns/campaign-api.mjs'
import {
  CREATIVE_PLAN_SCHEMA, creativePlanEnabled, creativePlanErrorMessage, formatMs, readCreativePlan,
} from '../../frontend/src/features/campaigns/creative-plan-model.mjs'

const plan = JSON.parse(readFileSync(new URL('../../frontend/e2e/fixtures/feature2-creative-plan.json', import.meta.url), 'utf8'))
const ids = { shopId: plan.source.shop_id, campaignId: plan.source.campaign_id, dayId: plan.source.day_id }

test('flag is off unless explicitly enabled', () => {
  assert.equal(creativePlanEnabled({}), false)
  assert.equal(creativePlanEnabled({ VITE_FEATURE2_CREATIVE_PLAN_ENABLED: '1' }), false)
  assert.equal(creativePlanEnabled({ VITE_FEATURE2_CREATIVE_PLAN_ENABLED: 'true' }), true)
})

test('API calls the read-only day route with the signed bearer', async () => {
  const calls = []
  const api = createCampaignApi({
    baseUrl: 'https://retail-api.example.com', tokenProvider: async () => 'jwt',
    fetchImpl: async (url, options) => { calls.push({ url, options }); return { ok: true, status: 200, json: async () => ({ plan }) } },
  })
  const response = await api.getCreativePlan(ids.campaignId, ids.dayId)
  assert.equal(response.plan.schema, CREATIVE_PLAN_SCHEMA)
  assert.equal(calls[0].url, `https://retail-api.example.com/api/campaigns/${ids.campaignId}/days/${ids.dayId}/creative-plan`)
  assert.equal(calls[0].options.method, 'GET')
  assert.equal(calls[0].options.headers.Authorization, 'Bearer jwt')
  assert.throws(() => api.getCreativePlan(ids.campaignId, '../x'), /resource ID/)
})

test('server error codes reach the UI message', async () => {
  const api = createCampaignApi({
    baseUrl: 'https://retail-api.example.com', tokenProvider: async () => 'jwt',
    fetchImpl: async () => ({ ok: false, status: 409, json: async () => ({ error: 'BUSINESS_PROFILE_INCOMPLETE' }) }),
  })
  await assert.rejects(() => api.getCreativePlan(ids.campaignId, ids.dayId), error => {
    assert.equal(error.code, 'BUSINESS_PROFILE_INCOMPLETE')
    assert.match(creativePlanErrorMessage(error), /business name/)
    return true
  })
  assert.match(creativePlanErrorMessage({ status: 503 }), /not switched on/)
})

test('plan for another shop, day or with publish rights is refused', () => {
  assert.equal(readCreativePlan({ plan }, ids), plan)
  assert.throws(() => readCreativePlan({ plan }, { ...ids, shopId: 'other' }), /another shop/)
  assert.throws(() => readCreativePlan({ plan }, { ...ids, dayId: 'other' }), /another shop/)
  const publish = structuredClone(plan); publish.review.can_publish = true
  assert.throws(() => readCreativePlan({ plan: publish }, ids), /review-only/)
  const old = structuredClone(plan); old.schema = 'v0'
  assert.throws(() => readCreativePlan({ plan: old }, ids), /version/)
  assert.throws(() => readCreativePlan(null, ids), /version/)
})

test('timeline labels', () => {
  assert.equal(formatMs(0), '0:00.0')
  assert.equal(formatMs(12_500), '0:12.5')
  assert.equal(formatMs(30_000), '0:30.0')
})
