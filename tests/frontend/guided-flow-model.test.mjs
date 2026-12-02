import test from 'node:test'
import assert from 'node:assert/strict'
import { GUIDED_STEPS, creditCostLine, publishMode, renderFailureMessage, shareText, stepIndex } from '../../frontend/src/features/guided/guided-flow-model.mjs'

test('guided path is brief, plan, poster, reel, edit, then download or publish', () => {
  assert.deepEqual(GUIDED_STEPS.map(s => s.id), ['brief', 'plan', 'poster', 'reel', 'edit', 'share'])
  assert.equal(stepIndex('reel'), 3)
  assert.equal(stepIndex('unknown'), 0)
  const allowed = ['campaign', 'render', 'poster', 'feature4_cpu_render']
  for (const s of GUIDED_STEPS) {
    assert.ok(s.operation === null || allowed.includes(s.operation))
    assert.ok(s.operation || s.costNote, 'every step states its credit cost')
  }
})

test('credit cost line is shown for every step and state', () => {
  const brief = GUIDED_STEPS[0]
  assert.match(creditCostLine(brief, null), /Checking/)
  assert.match(creditCostLine(brief, { enabled: true, active: true, credits: 5 }), /Costs 5 credits per new job/)
  assert.match(creditCostLine(brief, { enabled: true, active: true, credits: 1 }), /Costs 1 credit per/)
  assert.match(creditCostLine(brief, { enabled: true, active: false, credits: 5 }), /not active/)
  assert.match(creditCostLine(brief, { enabled: false, active: true, credits: null }), /No credits/)
  assert.match(creditCostLine(GUIDED_STEPS[1], null), /No credits/)
})

test('publish falls back to copy caption and download until social is connected', () => {
  assert.equal(publishMode({}), 'copy-and-download')
  assert.equal(publishMode({ VITE_PART2_SOCIAL_ENABLED: 'true' }), 'copy-and-download')
  assert.equal(publishMode({ VITE_PART2_SOCIAL_ENABLED: 'true', VITE_PART2_SOCIAL_AUTHORING_ENABLED: 'true' }), 'publish')
})

test('render failures explain the reason, refund and how to retry', () => {
  const known = renderFailureMessage('RETRY_EXHAUSTED', 'reel')
  assert.match(known.detail, /several times/)
  assert.match(known.detail, /No credits were used/)
  assert.match(known.retry, /Render again/)
  assert.match(renderFailureMessage(null, 'cpu').retry, /approve it again/)
  assert.match(renderFailureMessage('ACCESS_REVOKED').retry, /images/)
  const hostile = renderFailureMessage('<script>alert(1)</script>')
  assert.doesNotMatch(hostile.detail, /script/)
  assert.equal(renderFailureMessage(null, 'poster').title, 'Poster render failed')
})

test('share text uses the saved caption and call to action only', () => {
  const day = { instagram: { caption: ' Diwali sale ', reel: { cta: 'Visit today' } }, linkedin: { post_text: 'Post', hashtags: ['#a', 3, '#b'] } }
  assert.equal(shareText(day), 'Diwali sale\n\nVisit today')
  assert.equal(shareText(day, 'linkedin'), 'Post\n\n#a #b')
  assert.equal(shareText(null), '')
})
