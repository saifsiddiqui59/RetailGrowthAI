// Offline-only Feature 6 mocks shared by the social browser specs.
export const SUPABASE = 'https://e2e-fixture.supabase.co'
export const API = 'https://api.e2e.retailgrowth.test'
export const SHOP = 'a1000000-0000-4000-8000-000000000001'
export const USER = 'a9000000-0000-4000-8000-000000000001'
export const DAY = 'a2000000-0000-4000-8000-000000000001'
export const ACCOUNT = 'a3000000-0000-4000-8000-000000000001'
export const JOB = 'a4000000-0000-4000-8000-000000000001'

function reply(route, body, status = 200) {
  return route.fulfill({ status, contentType: 'application/json',
    headers: {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': 'authorization, content-type, apikey',
      'Access-Control-Allow-Methods': 'OPTIONS, GET, POST',
    }, body: JSON.stringify(body) })
}

export async function mockSocial(page, { role = 'OWNER', quotaDenied = false } = {}) {
  const state = { writes: [], jobs: [], external: [], reads: [], unexpected: [] }
  page.on('request', request => {
    const host = new URL(request.url()).hostname
    if (!['127.0.0.1', 'e2e-fixture.supabase.co', 'api.e2e.retailgrowth.test'].includes(host)) {
      state.external.push(request.url())
    }
  })
  await page.route(SUPABASE + '/**', route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (req.method() === 'OPTIONS') return reply(route, {})
    if (path === '/auth/v1/user') return reply(route, { id: USER, email: 'mock-owner@example.invalid' })
    if (path === '/rest/v1/rpc/retail_platform_me') return reply(route, false)
    if (path === '/rest/v1/shop_memberships') return reply(route, [{
      shop_id: SHOP, active: true, role,
    }])
    if (path === '/rest/v1/shops') return reply(route, [{
      id: SHOP, name: 'Mock Shop', slug: 'mock-shop', timezone: 'Asia/Kolkata',
      owner_user_id: USER,
    }])
    throw new Error('Unexpected mock Supabase request ' + req.method() + ' ' + path)
  })
  await page.route(API + '/**', route => {
    const req = route.request()
    const u = new URL(req.url())
    const path = u.pathname
    const method = req.method()
    state.reads.push({ path, method, query: u.search, bearer: req.headers().authorization })
    if (method === 'OPTIONS') return reply(route, {})
    if (req.headers().authorization !== 'Bearer offline-social-user-jwt') {
      return reply(route, { error: 'UNAUTHORIZED' }, 401)
    }
    if (method === 'GET') {
      if (u.searchParams.get('shop_id') !== SHOP) return reply(route, { error: 'FORBIDDEN' }, 403)
      if (path === '/api/social/accounts') return reply(route, { accounts: [{
        id: ACCOUNT, shop_id: SHOP, provider: 'linkedin',
        display_name: 'Mock Member', connection_status: 'CONNECTED',
      }] })
      if (path === '/api/social/days') return reply(route, { days: [{
        id: DAY, shop_id: SHOP, scheduled_date: '2027-02-01',
        topic: 'Mock special offer', review_status: 'APPROVED',
        linkedin: { post_text: 'Review this offer before publication' },
      }] })
      if (path === '/api/social/jobs') return reply(route, { jobs: [...state.jobs] })
    }
    if (method !== 'POST' || !path.startsWith('/api/social/jobs/')) {
      state.unexpected.push(method + ' ' + path)
      return reply(route, {error:'UNEXPECTED_MOCK_BACKEND_ROUTE'}, 500)
    }
    const body = req.postDataJSON()
    state.writes.push({ path, body, authorization: req.headers().authorization })
    if (role === 'VIEWER' || body.shop_id !== SHOP) return reply(route, { error: 'FORBIDDEN' }, 403)
    if (path === '/api/social/jobs/create') {
      const job = { id: JOB, shop_id: SHOP, social_account_id: ACCOUNT,
        campaign_day_id: DAY, provider: 'linkedin', caption: body.caption,
        scheduled_at: '2027-02-01T04:30:00Z', timezone: 'Asia/Kolkata',
        status: 'DRAFT', revision: 1 }
      state.jobs.push(job)
      return reply(route, { id: JOB, revision: 1, status: 'DRAFT' }, 201)
    }
    const job = state.jobs.find(j => j.id === body.job_id)
    if (!job || body.revision !== job.revision) {
      return reply(route, { error: 'REVIEWED_CONTENT_CHANGED' }, 409)
    }
    if (path === '/api/social/jobs/revise') {
      if (job.status !== 'DRAFT') return reply(route, { error: 'REVIEWED_CONTENT_CHANGED' }, 409)
      job.caption = body.caption
      job.revision++
      job.scheduled_at = '2027-02-02T05:00:00Z'
      return reply(route, { id: JOB, revision: job.revision, status: 'DRAFT' })
    }
    if (path === '/api/social/jobs/approve') {
      if (quotaDenied) return reply(route, { error: 'PUBLISH_QUOTA_EXCEEDED' }, 429)
      if (job.status !== 'DRAFT') return reply(route, { error: 'REVIEWED_CONTENT_CHANGED' }, 409)
      job.status = 'APPROVED'
      return reply(route, { id: JOB, revision: job.revision, status: 'APPROVED' })
    }
    if (path === '/api/social/jobs/cancel') {
      job.status = 'CANCELED'
      return reply(route, { id: JOB, status: 'CANCELED' })
    }
    throw new Error('Unexpected social mutation ' + path)
  })
  await page.addInitScript(() => {
    sessionStorage.setItem('retailgrowthai-auth-v1', JSON.stringify({
      access_token: 'offline-social-user-jwt',
      refresh_token: 'offline-social-refresh',
      expires_at: 2000000000,
    }))
  })
  return state
}

