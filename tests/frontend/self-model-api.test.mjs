import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { cleanLabel, createSelfModelApi, selfModelError, selfModelProblem } from '../../frontend/src/features/model/self-model-api.mjs'

const ORIGIN = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const SHOP = '9e000000-0000-4000-8000-000000000001'
const A1 = '9e200000-0000-4000-8000-000000000001'
const A2 = '9e200000-0000-4000-8000-000000000002'
const MODEL = '9e300000-0000-4000-8000-000000000001'
const CONSENT = { version: 'v1', text: 'I am 18 or older and every photo I add here is of me. I allow this business ...' }

function fake(responses) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, init })
    const r = responses.shift()
    return { ok: r.status < 300, status: r.status, text: async () => JSON.stringify(r.body) }
  }
  return { calls, api: createSelfModelApi({ origin: ORIGIN, publishableKey: 'sb_publishable_x', tokenProvider: async () => 'jwt', fetchImpl }) }
}

test('save needs photos, a face, a name and the consent tick before any request', async () => {
  const face = { asset: A1, role: 'face' }
  assert.match(selfModelProblem({ label: 'Me', photos: [], consent: true }), /at least one photo/)
  assert.match(selfModelProblem({ label: 'Me', photos: [{ asset: A1, role: 'body' }], consent: true }), /face photo/)
  assert.match(selfModelProblem({ label: 'Me', photos: [face, { asset: A1, role: 'body' }], consent: true }), /again/)
  assert.match(selfModelProblem({ label: 'Me', photos: [{ asset: A1, role: 'feet' }], consent: true }), /face, full body or hand/)
  assert.match(selfModelProblem({ label: '  ', photos: [face], consent: true }), /Name/)
  assert.match(selfModelProblem({ label: 'Me', photos: [face], consent: false }), /consent/)
  assert.equal(selfModelProblem({ label: 'Me', photos: [face], consent: true }), '')
  const { calls, api } = fake([])
  await assert.rejects(api.save(SHOP, { label: 'Me', photos: [face], consent: false, consentVersion: 'v1' }), /consent/)
  assert.equal(calls.length, 0)
})

test('save sends the owner JWT, a cleaned name, photo roles and consent', async () => {
  const { calls, api } = fake([{ status: 200, body: MODEL }])
  const id = await api.save(SHOP, { label: ' Saif\n ', photos: [{ asset: A1, role: 'face', url: 'blob:x' }, { asset: A2, role: 'body' }],
    consent: true, consentVersion: 'v1' })
  assert.equal(id, MODEL)
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/self_model_save')
  assert.equal(calls[0].init.headers.Authorization, 'Bearer jwt')
  assert.deepEqual(JSON.parse(calls[0].init.body), { p_shop: SHOP, p_label: 'Saif',
    p_photos: [{ asset: A1, role: 'face' }, { asset: A2, role: 'body' }], p_consent: true, p_consent_version: 'v1' })
  assert.equal(cleanLabel('a\u0000b'), 'a b')
})

test('list fails closed on object paths or unknown roles; default only when active', async () => {
  const row = { id: MODEL, label: 'Me', status: 'ACTIVE', is_default: true, approved_uses: ['try_on'], photos: [{ asset: A1, role: 'face' }] }
  const { api } = fake([
    { status: 200, body: [row, { ...row, id: A2, status: 'REVOKED', is_default: true }] },
    { status: 200, body: [{ ...row, photos: [{ asset: A1, role: 'face', object_path: SHOP + '/uploads/x.png' }] }] },
    { status: 200, body: [{ ...row, photos: [{ asset: A1, role: 'nude' }] }] },
  ])
  const rows = await api.list(SHOP)
  assert.equal(rows[0].is_default, true); assert.equal(rows[1].is_default, false)
  await assert.rejects(api.list(SHOP), /verified/)
  await assert.rejects(api.list(SHOP), /verified/)
})

test('consent, revoke and default use their own RPCs', async () => {
  const { calls, api } = fake([{ status: 200, body: CONSENT }, { status: 200, body: true }, { status: 200, body: true },
    { status: 403, body: { message: 'only the business owner can revoke a model' } }])
  assert.equal((await api.consent()).version, 'v1')
  assert.equal(await api.revoke(SHOP, MODEL), true)
  assert.equal(await api.makeDefault(SHOP, MODEL), true)
  assert.deepEqual(calls.map(c => c.url.split('/rpc/')[1]), ['self_model_consent', 'self_model_revoke', 'self_model_set_default'])
  await assert.rejects(api.revoke(SHOP, MODEL), /owner/)
  assert.match(selfModelError(new Error('only the business owner can save their own model')), /business owner/)
  assert.match(selfModelError(new Error('this business already has 3 own models')), /3 own models/)
})

test('page is behind its own flag, uploads as owned and needs the consent tick', () => {
  const src = readFileSync(new URL('../../frontend/src/features/model/MyModel.jsx', import.meta.url), 'utf8')
  assert.match(src, /VITE_SELF_MODEL_ENABLED === 'true'/)
  assert.match(src, /licenseName: 'owned'/)
  assert.match(src, /type="checkbox" checked=\{consent\}/)
  assert.doesNotMatch(src, /object_path/)
  const app = readFileSync(new URL('../../frontend/src/App.jsx', import.meta.url), 'utf8')
  assert.match(app, /selfModelEnabled && <Route path="\/my-model"/)
})
