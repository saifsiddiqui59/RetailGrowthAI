import test from 'node:test'
import assert from 'node:assert/strict'
import { createFlowContext, withOtelPropagation } from '../../frontend/src/lib/otel-propagation.mjs'

const API = 'https://api.example.test'
const CID = 'a1111111-1111-4111-8111-111111111111'
function memory() { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)) } }
function capture() {
  const calls = []
  const fetchImpl = (input, init) => { calls.push({ input, init }); return Promise.resolve({ ok: true }) }
  return { calls, fetchImpl }
}
const baggage = call => new Headers(call.init?.headers).get('baggage') || ''
const parent = call => new Headers(call.init?.headers).get('traceparent') || ''

test('API calls carry W3C traceparent and session/thread baggage, other origins do not', async () => {
  const { calls, fetchImpl } = capture()
  const f = withOtelPropagation(fetchImpl, { apiOrigin: API, context: createFlowContext({ storage: memory() }) })
  await f(`${API}/api/campaigns`, { method: 'POST', headers: { Authorization: 'Bearer x' } })
  await f('https://jeearzffnjbvghwjjjrf.supabase.co/rest/v1/shops', { headers: { apikey: 'k' } })
  assert.match(parent(calls[0]), /^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/)
  assert.match(baggage(calls[0]), /^rgai\.session_id=[0-9a-f]{32},rgai\.thread_id=[0-9a-f]{32}$/)
  assert.equal(new Headers(calls[0].init.headers).get('authorization'), 'Bearer x')
  assert.equal(calls[1].init.headers.apikey, 'k')
  assert.equal(new Headers(calls[1].init.headers).has('baggage'), false)
})

test('one campaign keeps one thread id; a new brief starts a new thread', async () => {
  const { calls, fetchImpl } = capture()
  const f = withOtelPropagation(fetchImpl, { apiOrigin: API, context: createFlowContext({ storage: memory() }) })
  await f(`${API}/api/campaigns`, { method: 'POST' })
  await f(`${API}/api/campaigns/${CID}`)
  await f(`${API}/api/render-jobs/${CID}/download`)
  await f(`${API}/api/campaigns`, { method: 'POST' })
  await f(`${API}/api/campaigns/${CID}/days/${CID}`, { method: 'PATCH' })
  const thread = c => baggage(c).split('rgai.thread_id=')[1]
  const session = c => baggage(c).split(',')[0]
  assert.equal(thread(calls[0]), thread(calls[1]))
  assert.equal(thread(calls[1]), thread(calls[2]))
  assert.notEqual(thread(calls[3]), thread(calls[0]))
  assert.equal(thread(calls[4]), thread(calls[0]))
  assert.equal(new Set(calls.map(session)).size, 1)
  assert.equal(parent(calls[0]).split('-')[1], thread(calls[0]))
})

test('no personal data or tokens are put into the propagated headers', async () => {
  const { calls, fetchImpl } = capture()
  const f = withOtelPropagation(fetchImpl, { apiOrigin: API, context: createFlowContext({ storage: memory() }) })
  await f(`${API}/api/campaigns?email=person@example.test`, { method: 'POST', headers: { Authorization: 'Bearer secret' } })
  const extra = parent(calls[0]) + baggage(calls[0])
  assert.doesNotMatch(extra, /person|secret|example/)
})

test('broken storage or missing origin never breaks requests', async () => {
  const { calls, fetchImpl } = capture()
  const broken = { getItem() { throw new Error('denied') }, setItem() { throw new Error('denied') } }
  const f = withOtelPropagation(fetchImpl, { apiOrigin: API, context: createFlowContext({ storage: broken }) })
  await f(`${API}/api/campaigns`, { method: 'POST' })
  assert.match(baggage(calls[0]), /rgai\.thread_id=[0-9a-f]{32}/)
  assert.equal(withOtelPropagation(fetchImpl, { apiOrigin: '', context: null }), fetchImpl)
})
