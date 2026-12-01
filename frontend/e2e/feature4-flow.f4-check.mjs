// Offline two-shop acceptance of the Feature 4 critical flow in a real
// browser: saved retailer input -> Feature 2 plan -> approve -> CPU render ->
// private preview -> edit -> new revision -> render -> download.
// The fake backend mirrors the server rules that matter to the browser:
// per-token shop isolation, idempotent issue, stale revisions refused, one
// job per approved plan. Hosted proof is the protected Task 6 workflow.
import { test, expect } from '@playwright/test'
import { createHash } from 'node:crypto'

const SUPABASE = 'https://e2e-fixture.supabase.co'
const API = 'https://api.e2e.retailgrowth.test'
const id = (prefix, n) => prefix + '-0000-4000-8000-' + String(n).padStart(12, '0')
const sha = text => createHash('sha256').update(text).digest('hex')
const SHOPS = {
  A: { shop: id('a1000000', 1), user: id('a2000000', 1), token: 'fixture-token-shop-a',
       campaign: id('a3000000', 1), day: id('a4000000', 1) },
  B: { shop: id('b1000000', 1), user: id('b2000000', 1), token: 'fixture-token-shop-b',
       campaign: id('b3000000', 1), day: id('b4000000', 1) },
}

function backend() {
  const byToken = Object.fromEntries(Object.values(SHOPS).map(s => [s.token, s]))
  const days = Object.fromEntries(Object.values(SHOPS).map(s => [s.day,
    { id: s.day, shop_id: s.shop, campaign_id: s.campaign, day_index: 1,
      review_status: 'DRAFT', revision: 1 }]))
  const plans = [], jobs = [], log = [], downloads = []
  let seq = 0
  const owner = token => {
    const s = byToken[token]
    if (!s) throw Error('Unauthenticated')
    return s
  }
  const rpc = {
    estimate: (s, shop, operation) => {
      if (shop !== s.shop) throw Error('Foreign estimate')
      return { shop_id: shop, operation, enabled: true, active: true, credits: 25 }
    },
    days: (s, shop) => {
      if (shop !== s.shop) throw Error('Foreign days')
      return Object.values(days).filter(d => d.shop_id === shop)
        .map(({ revision, ...d }) => ({ ...d, instagram: { reel: { revision } } }))
    },
    issue: (s, shop, campaign, dayId) => {
      const day = days[dayId]
      if (shop !== s.shop || !day || day.shop_id !== shop || day.campaign_id !== campaign) {
        throw Error('Unable to confirm creative proposal')
      }
      const hash = sha(shop + ':' + dayId + ':' + day.revision)
      let plan = plans.find(p => p.shop_id === shop && p.proposal_sha256 === hash)
      if (!plan) {
        plan = { id: id('c' + (++seq).toString().padStart(7, '0'), seq), shop_id: shop,
          campaign_id: campaign, day_id: dayId, revision: day.revision,
          proposal_sha256: hash, state: 'DRAFT', review_sha256: null, created: seq,
          proposal: { approved: false, shop_id: shop, cta: 'Visit us (rev ' + day.revision + ')',
            scenes: [{ duration: 30, headline: 'Saved day revision ' + day.revision }] } }
        plans.push(plan)
      }
      return { plan_id: plan.id, shop_id: shop, campaign_id: campaign,
               status: plan.state, proposal_sha256: hash }
    },
    plans: (s, shop) => {
      if (shop !== s.shop) throw Error('Foreign plans')
      return plans.filter(p => p.shop_id === shop).sort((a, b) => b.created - a.created)
        .map(({ day_id, revision, created, ...p }) => p)
    },
    review: (s, shop, planId, hash) => {
      const plan = plans.find(p => p.id === planId)
      if (shop !== s.shop || !plan || plan.shop_id !== shop || plan.proposal_sha256 !== hash
          || days[plan.day_id].revision !== plan.revision) throw Error('Creative status could not be verified.')
      plan.state = 'APPROVED'
      plan.review_sha256 = sha('review:' + hash)
      return { shop_id: shop, approval_id: plan.id, review_hash: plan.review_sha256, status: 'APPROVED' }
    },
  }
  return {
    days, plans, jobs, log, downloads,
    async rpc(token, name, args) {
      const s = owner(token)
      log.push({ shop: s.shop, call: name, args })
      return rpc[name](s, ...args)
    },
    supabase(route) {
      const request = route.request(), u = new URL(request.url())
      if (request.method() === 'OPTIONS') return reply(route, {})
      const s = byToken[(request.headers().authorization || '').replace('Bearer ', '')]
      log.push({ shop: s?.shop, url: u.pathname + u.search })
      if (u.pathname === '/rest/v1/feature4_cpu_render_jobs' && s) {
        // RLS: only the caller's shop rows are ever visible.
        const rows = jobs.filter(j => j.shop_id === s.shop &&
          'eq.' + j.shop_id === u.searchParams.get('shop_id') &&
          'eq.' + j.plan_id === u.searchParams.get('plan_id'))
        return reply(route, rows.map(({ polls, ...j }) => j))
      }
      if (u.pathname.startsWith('/storage/v1/object/sign/')) {
        // Only a signed object for a job of the same shop exists.
        const job = jobs.find(j => u.pathname.includes('/' + j.shop_id + '/renders/' + j.id + '/'))
        if (!job || u.searchParams.get('token') !== 'fixture') return reply(route, {}, 404)
        downloads.push(job.id)
        return route.fulfill({ status: 200, contentType: 'video/mp4', body: 'fixture-mp4',
          headers: { 'Content-Disposition': 'attachment; filename="reel.mp4"' } })
      }
      return reply(route, {}, 404)
    },
    api(route) {
      const request = route.request(), path = new URL(request.url()).pathname
      if (request.method() === 'OPTIONS') return reply(route, {})
      const s = byToken[(request.headers().authorization || '').replace('Bearer ', '')]
      log.push({ shop: s?.shop, url: request.method() + ' ' + path })
      if (!s) return reply(route, {}, 401)
      let m = path.match(/^\/api\/campaigns\/([0-9a-f-]{36})\/feature4-renders$/)
      if (m && request.method() === 'POST') {
        const body = request.postDataJSON()
        const plan = plans.find(p => p.id === body.plan_id)
        if (!plan || plan.shop_id !== s.shop || plan.campaign_id !== m[1]) return reply(route, {}, 404)
        if (plan.state !== 'APPROVED' || plan.review_sha256 !== body.expected_review_hash ||
            days[plan.day_id].revision !== plan.revision) return reply(route, { error: 'CREATIVE_REVISION_NOT_CURRENT' }, 409)
        if (jobs.some(j => j.plan_id === plan.id)) return reply(route, {}, 409)
        const job = { id: id('d' + String(jobs.length + 1).padStart(7, '0'), jobs.length + 1),
          shop_id: s.shop, campaign_id: plan.campaign_id, plan_id: plan.id,
          approved_review_sha256: plan.review_sha256, status: 'QUEUED', polls: 0 }
        jobs.push(job)
        return reply(route, { job_id: job.id, shop_id: s.shop, status: 'QUEUED' }, 202)
      }
      m = path.match(/^\/api\/feature4-render-jobs\/([0-9a-f-]{36})(\/download)?$/)
      const job = m && jobs.find(j => j.id === m[1])
      if (!job || job.shop_id !== s.shop || request.method() !== 'GET') return reply(route, {}, 404)
      if (!m[2]) {
        // The CPU worker finishes on the first status poll.
        job.status = 'SUCCEEDED'
        return reply(route, { job_id: job.id, shop_id: job.shop_id, status: job.status })
      }
      if (job.status !== 'SUCCEEDED') return reply(route, {}, 409)
      return reply(route, { job_id: job.id, shop_id: job.shop_id, status: job.status,
        url: signedUrl(job) })
    },
  }
}
const signedUrl = job => SUPABASE + '/storage/v1/object/sign/retailgrowth-media/' +
  job.shop_id + '/renders/' + job.id + '/' + id('e0000000', 1) + '.mp4?token=fixture'
function reply(route, data, status = 200) {
  return route.fulfill({ status, contentType: 'application/json',
    headers: { 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS' },
    body: JSON.stringify(data) })
}
async function start(page) {
  const fake = backend()
  await page.exposeFunction('__f4rpc', (token, name, args) => fake.rpc(token, name, args))
  await page.route(SUPABASE + '/**', route => fake.supabase(route))
  await page.route(API + '/**', route => fake.api(route))
  await page.goto('/')
  return fake
}
async function signIn(page, key, role = 'OWNER') {
  const s = SHOPS[key]
  await page.evaluate(async args => {
    const h = await import('/e2e/fixtures/feature4-flow-harness.jsx')
    h.mountFlow(args)
  }, { shop: s.shop, user: s.user, token: s.token, role })
  await expect(page.getByRole('heading', { name: 'Saved Creative Director reviews' })).toBeVisible()
}
const ui = page => ({
  prepare: page.getByRole('button', { name: 'Prepare exact saved storyboard for review' }),
  approve: page.getByRole('button', { name: 'Approve this exact creative revision' }),
  render: page.getByRole('button', { name: 'Render approved Reel using owned media' }),
  preview: page.getByLabel('Private CPU render preview'),
  download: page.getByRole('button', { name: 'Download private MP4' }),
  planSelect: page.getByLabel('Saved creative plan'),
})
async function planToPreview(page, fake, key) {
  const s = SHOPS[key], c = ui(page)
  await c.prepare.click()
  await expect(page.getByText('Saved campaign storyboard prepared for retailer review.')).toBeVisible()
  await expect(page.getByText('Review state:').locator('..')).toContainText('DRAFT')
  await c.approve.click()
  await expect(page.getByText('Creative approval recorded by your business.')).toBeVisible()
  const before = fake.jobs.length
  await c.render.click()
  await expect(page.getByText('CPU render request confirmed by the server; status is private.')).toBeVisible()
  expect(fake.jobs.length).toBe(before + 1)
  const job = fake.jobs.at(-1)
  expect(job.shop_id).toBe(s.shop)
  await expect(c.preview).toHaveAttribute('src', signedUrl(job), { timeout: 15_000 })
  await expect(c.download).toBeVisible()
  return job
}

test('two isolated shops: plan, approve, CPU render, preview, edit, re-render, download', async ({ page }) => {
  test.setTimeout(90_000)
  const fake = await start(page)
  const c = ui(page)

  // Shop A: retailer input (saved day) -> Feature 2 plan -> approved CPU render.
  await signIn(page, 'A')
  const first = await planToPreview(page, fake, 'A')

  // Edit: the retailer changes the saved day in the campaign editor. The old
  // approved revision is now stale and must never render again.
  fake.days[SHOPS.A.day].revision = 2
  await c.prepare.click()
  await expect(page.getByText('Review state:').locator('..')).toContainText('DRAFT')
  await expect(page.getByText('Saved day revision 2')).toBeVisible()
  await c.approve.click()
  await expect(page.getByText('Creative approval recorded by your business.')).toBeVisible()
  await c.render.click()
  await expect.poll(() => fake.jobs.length).toBe(2)
  const second = fake.jobs.at(-1)
  expect(second.id).not.toBe(first.id)
  await expect(c.preview).toHaveAttribute('src', signedUrl(second), { timeout: 15_000 })
  const download = page.waitForEvent('download')
  await c.download.click()
  expect((await download).url()).toBe(signedUrl(second))
  expect(fake.downloads).toContain(second.id)
  expect(fake.jobs.filter(j => j.shop_id === SHOPS.A.shop)).toHaveLength(2)

  // The stale first revision cannot be rendered a second time.
  await c.planSelect.selectOption(first.plan_id)
  await expect(page.getByText('Saved day revision 1')).toBeVisible()
  await expect(c.render).toBeDisabled()
  expect(fake.jobs).toHaveLength(2)

  // Shop B, a different owner: sees none of A's plans or jobs and runs its own flow.
  const mark = fake.log.length
  await signIn(page, 'B')
  await expect(page.getByText('No service-issued Creative Director plan exists for this business.')).toBeVisible()
  const third = await planToPreview(page, fake, 'B')
  expect(third.shop_id).toBe(SHOPS.B.shop)
  const leaked = fake.log.slice(mark).filter(entry => JSON.stringify(entry).includes(SHOPS.A.shop) ||
    JSON.stringify(entry).includes(first.id) || JSON.stringify(entry).includes(second.id))
  expect(leaked).toEqual([])
  expect(fake.jobs.map(j => j.shop_id)).toEqual([SHOPS.A.shop, SHOPS.A.shop, SHOPS.B.shop])
})

test('an approved revision goes stale when its saved day is edited before rendering', async ({ page }) => {
  const fake = await start(page)
  const c = ui(page)
  await signIn(page, 'A')
  await c.prepare.click()
  await c.approve.click()
  await expect(c.render).toBeEnabled()
  fake.days[SHOPS.A.day].revision = 2
  await c.render.click()
  await expect(page.getByText(/Render not confirmed/)).toBeVisible()
  expect(fake.jobs).toEqual([])
  await expect(c.render).toBeDisabled()
})

test('viewer of shop B cannot prepare, approve or render', async ({ page }) => {
  const fake = await start(page)
  await signIn(page, 'B', 'VIEWER')
  const c = ui(page)
  await expect(c.prepare).toHaveCount(0)
  await expect(c.approve).toHaveCount(0)
  await expect(c.render).toHaveCount(0)
  expect(fake.jobs).toEqual([])
})
