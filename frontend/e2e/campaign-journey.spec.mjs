import { test, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'

const creativePlan = JSON.parse(readFileSync(new URL('./fixtures/feature2-creative-plan.json', import.meta.url), 'utf8'))
const fixture = JSON.parse(readFileSync(new URL('../src/features/campaigns/fixtures/sample-campaign.json', import.meta.url), 'utf8'))
const SHOP = 'b1000000-0000-4000-8000-000000000001'
const FOREIGN_SHOP = 'b2000000-0000-4000-8000-000000000001'
const MEDIA = 'a1000000-0000-4000-8000-000000000001'
const UPLOADED = 'a9000000-0000-4000-8000-000000000001'
const CAMPAIGN = 'c9000000-0000-4000-8000-000000000001'
const JOB = 'e9000000-0000-4000-8000-000000000001'
const USER = 'f9000000-0000-4000-8000-000000000001'
const SIGNED = 'https://e2e-fixture.supabase.co/storage/v1/object/sign/retailgrowth-media/' + SHOP + '/renders/' + JOB + '.mp4?token=offline-fixture'
const SUPABASE = 'https://e2e-fixture.supabase.co'
const BACKEND = 'https://api.e2e.retailgrowth.test'

function payload(status, body, route) {
  return route.fulfill({
    status,
    contentType: 'application/json',
    headers: {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, PATCH, OPTIONS',
      'Access-Control-Allow-Headers': 'apikey, authorization, content-type, x-upsert, prefer',
    },
    body: JSON.stringify(body),
  })
}

function normalizedCampaign() {
  return {
    ...structuredClone(fixture),
    id: CAMPAIGN,
    shop_id: SHOP,
    status: 'DRAFT',
    days: fixture.days.map(day => structuredClone({
      ...day, shop_id: SHOP, campaign_id: CAMPAIGN,
    })),
  }
}

/** Intercept every external origin: real UI/client, offline-only HTTP mocks. */
async function mockServices(page, options = {}) {
  const state = {
    sessions: 0, refreshes: 0, uploads: [], registrations: [], requests: [], saves: [],
    backendOffline: false, rejectJwt: false, rejectUploads: Boolean(options.uploadDenied),
    renders: [], renderPolls: 0, signedOpens: 0, campaign: normalizedCampaign(),
    assets: options.emptyAssets ? [] : [{
      id: MEDIA, shop_id: SHOP, license_name: 'owned',
      mime_type: 'image/png', source: 'UPLOAD',
    }],
  }
  const allow = { 'Access-Control-Allow-Origin': '*' }
  await page.context().route(SUPABASE + '/storage/v1/object/sign/**', async route => {
    state.signedOpens++
    await route.fulfill({
      status: 200, contentType: 'video/mp4',
      headers: { ...allow, 'Content-Disposition': 'inline' },
      body: Buffer.from('offline-stub-not-a-real-mp4'),
    })
  })
  await page.route(SUPABASE + '/**', async route => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname
    const method = req.method()
    if (method === 'OPTIONS') return payload(200, null, route)
    if (path === '/auth/v1/token' && url.searchParams.get('grant_type') === 'password') {
      state.sessions++
      return options.invalidLogin
        ? payload(400, { error_description: 'Invalid login credentials' }, route)
        : payload(200, { access_token: 'test-alice-token', refresh_token: 'test-refresh',
          expires_in: 3600, user: { id: USER, email: 'owner@example.test' } }, route)
    }
    if (path === '/auth/v1/user') {
      return req.headers().authorization === 'Bearer test-alice-token'
        ? payload(200, { id: USER, email: 'owner@example.test' }, route)
        : payload(401, { error: 'Invalid session' }, route)
    }
    if (path === '/auth/v1/token' && url.searchParams.get('grant_type') === 'refresh_token') {
      state.refreshes++
      return payload(401, { error_description: 'Refresh token expired' }, route)
    }
    if (path === '/auth/v1/logout') return payload(200, null, route)
    if (path === '/rest/v1/rpc/retail_platform_me') return payload(200, false, route)
    if (path === '/rest/v1/rpc/retail_onboarding_status') return payload(200, {status:'APPROVED',approval_required:false},route)
    if (path === '/rest/v1/shop_memberships') return payload(200, [
      { shop_id: SHOP, role: options.viewer ? 'VIEWER' : 'OWNER', active: true },
    ], route)
    if (path === '/rest/v1/shops') return payload(200, [
      { id: SHOP, name: 'Boutique A', slug: 'boutique-a', owner_user_id: USER, timezone: 'Asia/Kolkata' },
    ], route)
    if (path === '/rest/v1/shop_subscriptions') return payload(200, options.viewer ? [] : [{
      shop_id: SHOP, plan_code: 'TRIAL', status: 'TRIAL',
      valid_from: '2026-10-23T00:00:00Z',
      valid_until: '2026-10-30T00:00:00Z',
      period_start: '2026-10-23T00:00:00Z',
      period_end: '2026-10-30T00:00:00Z',
    }], route)
    if (path === '/rest/v1/business_profiles') return payload(200, [], route)
    if (path === '/rest/v1/media_assets') return payload(200, state.assets, route)
    if (path.startsWith('/storage/v1/object/retailgrowth-media/')) {
      state.uploads.push({
        path, headers: req.headers(), bytes: req.postDataBuffer(),
      })
      return payload(state.rejectUploads ? 403 : 200, state.rejectUploads
        ? { error: 'STORAGE_FORBIDDEN' } : { Key: path }, route)
    }
    if (path === '/rest/v1/rpc/register_uploaded_image') {
      const data = req.postDataJSON()
      state.registrations.push(data)
      if (options.registrationDenied) return payload(403, { error: 'FORBIDDEN' }, route)
      state.assets.push({
        id: UPLOADED, shop_id: SHOP, license_name: data.p_license_name,
        mime_type: 'image/png', source: 'UPLOAD',
      })
      return payload(200, UPLOADED, route)
    }
    throw new Error('Unexpected Supabase request: ' + method + ' ' + path)
  })

  await page.route(BACKEND + '/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    const method = req.method()
    if (method === 'OPTIONS') return payload(200, null, route)
    const authorization = req.headers().authorization
    if (state.backendOffline) return payload(503, { error: 'SERVICE_UNAVAILABLE' }, route)
    if (state.rejectJwt) return payload(401, { error: 'UNAUTHORIZED' }, route)
    if (authorization !== 'Bearer test-alice-token') {
      return payload(401, { error: 'UNAUTHORIZED' }, route)
    }
    if (method === 'POST' && path === '/api/campaigns') {
      const body = req.postDataJSON()
      state.requests.push({ body, authorization })
      if (options.campaignDenied || body.shop_id !== SHOP ||
          body.media_asset_ids.some(id => !state.assets.some(asset => asset.id === id))) {
        return payload(403, { error: 'FORBIDDEN' }, route)
      }
      return payload(202, { campaign_id: CAMPAIGN, status: 'PLANNING' }, route)
    }
    if (method === 'GET' && path === '/api/campaigns/' + CAMPAIGN) {
      return payload(200, options.foreignDraft
        ? { ...state.campaign, shop_id: FOREIGN_SHOP } : state.campaign, route)
    }
    if (method === 'PATCH' && path.startsWith('/api/campaigns/' + CAMPAIGN + '/days/')) {
      const body = req.postDataJSON()
      state.saves.push({ body, authorization })
      if (options.conflict) return payload(409, { error: 'EDIT_CONFLICT' }, route)
      const day = state.campaign.days.find(item => path.endsWith('/' + item.id))
      if (!day) return payload(404, { error: 'NOT_FOUND' }, route)
      Object.assign(day, body)
      return payload(200, { day }, route)
    }
    if (method === 'GET' && path.endsWith('/creative-plan')) {
      state.planReads = (state.planReads || 0) + 1
      if (options.planDisabled) return payload(503, { error: 'FEATURE2_CREATIVE_PLAN_DISABLED' }, route)
      if (path !== '/api/campaigns/' + CAMPAIGN + '/days/' + creativePlan.source.day_id + '/creative-plan') {
        return payload(404, { error: 'NOT_FOUND' }, route)
      }
      return payload(200, { plan: options.foreignPlan
        ? { ...creativePlan, source: { ...creativePlan.source, shop_id: FOREIGN_SHOP } }
        : creativePlan }, route)
    }
    if (method === 'POST' && path === '/api/campaigns/' + CAMPAIGN + '/renders') {
      state.renders.push(req.postDataJSON())
      if (options.renderDenied) return payload(403, { error: 'ASSET_RIGHTS_UNVERIFIED' }, route)
      return payload(202, { job_id: JOB, status: 'QUEUED' }, route)
    }
    if (method === 'GET' && path === '/api/render-jobs/' + JOB) {
      state.renderPolls++
      return payload(200, {
        job_id: JOB, status: options.renderFailed ? 'FAILED' : 'SUCCEEDED',
        output_asset_id: options.renderFailed ? null : 'a9000000-0000-4000-8000-000000000002',
        error_code: options.renderFailed ? 'RENDER_FAILED' : null,
      }, route)
    }
    if (method === 'GET' && path === '/api/render-jobs/' + JOB + '/download') {
      return options.unsafeDownload
        ? payload(200, { url: 'https://attacker.example/steal.mp4' }, route)
        : payload(200, { url: SIGNED }, route)
    }
    throw new Error('Unexpected backend request: ' + method + ' ' + path)
  })
  return state
}

async function login(page) {
  await page.goto('/account')
  await page.getByLabel('Email').fill('owner@example.test')
  await page.getByLabel('Password').fill('only-a-test-password')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByText('Signed in as owner@example.test')).toBeVisible()
}

async function business(page) {
  await page.goto('/campaigns')
  await page.locator('#rg-shop').selectOption(SHOP)
}

async function submit(page) {
  await expect(page.getByRole('checkbox', { name: /image\/png.*owned/ })).toBeVisible()
  await page.getByRole('checkbox', { name: /image\/png.*owned/ }).check()
  await page.getByRole('button', { name: /Submit campaign job/ }).click()
}

async function loaded(page) {
  await expect(page.getByText('Authenticated campaign draft loaded. Publishing is still unavailable.')).toBeVisible()
}

test('real UI: login -> authorized seven-day plan -> edit/save -> render status -> signed link', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  expect(state.requests).toHaveLength(1)
  expect(state.requests[0].authorization).toBe('Bearer test-alice-token')
  expect(state.requests[0].body).toMatchObject({
    shop_id: SHOP, duration_days: 7, media_asset_ids: [MEDIA],
  })
  await expect(page.locator('.rg-calendar-day')).toHaveCount(7)

  await page.getByLabel('Post body').fill('Owner-edited description approved in the mock workspace')
  await expect(page.getByRole('button', { name: 'Render saved Reel' })).toBeDisabled()
  await page.getByRole('button', { name: 'Save day' }).click()
  await expect(page.getByText('Draft day saved to your secure workspace.')).toBeVisible()
  expect(state.saves).toHaveLength(1)
  expect(Object.keys(state.saves[0].body).sort()).toEqual(['instagram', 'linkedin', 'topic'])
  expect(state.saves[0].body.linkedin.post_text).toContain('Owner-edited')

  await page.getByRole('button', { name: 'Render saved Reel' }).click()
  expect(state.renders).toEqual([{
    day_id: fixture.days[0].id, preset: 'instagram_reel_30s',
  }])
  await expect.poll(() => state.renderPolls, { timeout: 12_000 }).toBeGreaterThan(0)
  await expect(page.getByRole('button', { name: 'Download signed MP4' })).toBeEnabled()
  await page.getByRole('button', { name: 'Download signed MP4' }).click()
  await expect.poll(() => state.signedOpens).toBeGreaterThan(0)
})

test('browser validates commercial rights and uploads binary before restricted registration', async ({ page }) => {
  const state = await mockServices(page, { emptyAssets: true })
  await login(page)
  await business(page)
  const bytes = Buffer.alloc(128, 9)
  Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]).copy(bytes)
  await page.locator('#rg-private-photo').setInputFiles({
    name: 'owned-photo.png', mimeType: 'image/png', buffer: bytes,
  })
  await page.locator('#rg-media-evidence').fill('Original product photography owned by our boutique')
  await expect(page.getByRole('button', { name: 'Upload image' })).toBeDisabled()
  await page.getByRole('checkbox', { name: /I confirm I have commercial rights/ }).check()
  await page.getByRole('button', { name: 'Upload image' }).click()
  await expect(page.getByText(/Image stored privately and registered/)).toBeVisible()
  expect(state.uploads).toHaveLength(1)
  expect(state.uploads[0].path).toMatch(/^\/storage\/v1\/object\/retailgrowth-media\/b100.*\/uploads\/[0-9a-f-]+\.png$/)
  expect(state.uploads[0].headers.authorization).toBe('Bearer test-alice-token')
  expect(state.uploads[0].bytes.subarray(0, 8)).toEqual(bytes.subarray(0, 8))
  expect(state.registrations[0]).toMatchObject({
    p_shop_id: SHOP, p_license_name: 'owned',
    p_attribution: 'Original product photography owned by our boutique',
  })
  await page.getByRole('button', { name: /Submit campaign job/ }).click()
  await loaded(page)
  expect(state.requests[0].body.media_asset_ids).toContain(UPLOADED)
})

test('invalid login, viewer permissions and cross-tenant creation fail closed', async ({ page }) => {
  const state = await mockServices(page, { invalidLogin: true })
  await page.goto('/account')
  await page.getByLabel('Email').fill('owner@example.test')
  await page.getByLabel('Password').fill('wrong-password')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Invalid login credentials')
  expect(state.requests).toHaveLength(0)
})

test('viewer cannot select a business for a live campaign', async ({ page }) => {
  const state = await mockServices(page, { viewer: true })
  await login(page)
  await page.getByRole('link', { name: 'Campaigns' }).click()
  await expect(page).toHaveURL(/\/campaigns$/)
  await expect(page.locator('.rg-brief')).toHaveCount(1)
  await expect(page.locator('#rg-shop option')).toHaveCount(1)
  // A signed-in VIEWER without a writable shop cannot open Creative Studio.
  await expect(page.getByRole('heading', { name: 'Your brand, ready to share.' })).toHaveCount(0)
  await page.getByRole('button', { name: /Preview campaign request/ }).click()
  expect(state.requests).toHaveLength(0)
  await expect(page.getByText(/No campaign was generated/)).toBeVisible()
})

test('API cross-tenant denial and response tenant mismatch cannot load a draft', async ({ page }) => {
  const state = await mockServices(page, { campaignDenied: true })
  await login(page)
  await business(page)
  await submit(page)
  await expect(page.getByRole('alert')).toContainText('FORBIDDEN')
  expect(state.requests).toHaveLength(1)
  await expect(page.getByRole('button', { name: 'Render Reel · unavailable' })).toBeDisabled()
})

test('foreign-tenant GET response is rejected by the client', async ({ page }) => {
  const state = await mockServices(page, { foreignDraft: true })
  await login(page)
  await business(page)
  await submit(page)
  await expect(page.getByRole('alert')).toContainText('Campaign tenant mismatch')
  expect(state.requests).toHaveLength(1)
  await expect(page.getByRole('button', { name: 'Save day' })).toHaveCount(0)
})

test('failed upload registration, edit conflict and unsafe download surface failures', async ({ page }) => {
  const state = await mockServices(page, { registrationDenied: true, conflict: true })
  await login(page)
  await business(page)
  const bytes = Buffer.alloc(128, 9)
  Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]).copy(bytes)
  await page.locator('#rg-private-photo').setInputFiles({
    name: 'uploaded.png', mimeType: 'image/png', buffer: bytes,
  })
  await page.locator('#rg-media-evidence').fill('Original product photograph owned by our store')
  await page.getByRole('checkbox', { name: /I confirm I have commercial rights/ }).check()
  await page.getByRole('button', { name: 'Upload image' }).click()
  await expect(page.getByRole('alert')).toContainText('FORBIDDEN')
  expect(state.registrations).toHaveLength(1)

  await submit(page)
  await loaded(page)
  await page.getByLabel('Post body').fill('Conflicting local edit')
  await page.getByRole('button', { name: 'Save day' }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Reload before trying again' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Render saved Reel' })).toBeDisabled()
})

test('failed render never provides a signed download', async ({ page }) => {
  const state = await mockServices(page, { renderFailed: true })
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button', { name: 'Render saved Reel' }).click()
  await expect.poll(() => state.renderPolls, { timeout: 12_000 }).toBeGreaterThan(0)
  await expect(page.getByRole('button', { name: 'Download signed MP4' })).toBeDisabled()
  expect(state.signedOpens).toBe(0)
})

test('unsigned external download URL is never opened', async ({ page }) => {
  const state = await mockServices(page, { unsafeDownload: true })
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button', { name: 'Render saved Reel' }).click()
  await expect.poll(() => state.renderPolls, { timeout: 12_000 }).toBeGreaterThan(0)
  await page.getByRole('button', { name: 'Download signed MP4' }).click()
  await expect(page.getByRole('alert')).toContainText('private storage')
  expect(state.signedOpens).toBe(0)
})


test('expired persisted JWT with denied refresh clears session and never sends campaign API calls', async ({ page }) => {
  const state = await mockServices(page)
  await page.addInitScript(() => sessionStorage.setItem('retailgrowthai-auth-v1', JSON.stringify({
    access_token: 'expired-access', refresh_token: 'expired-refresh', expires_at: 1,
  })))
  await page.goto('/account')
  await expect(page.getByRole('alert')).toContainText('Your session expired. Please sign in again.')
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
  expect(state.refreshes).toBe(1)
  expect(state.requests).toHaveLength(0)
  expect(await page.evaluate(() => sessionStorage.getItem('retailgrowthai-auth-v1'))).toBeNull()
})

test('private storage rejection never calls media registration; retry uploads once access recovers', async ({ page }) => {
  const state = await mockServices(page, { emptyAssets: true, uploadDenied: true })
  await login(page)
  await business(page)
  const bytes = Buffer.alloc(128, 7)
  Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]).copy(bytes)
  await page.locator('#rg-private-photo').setInputFiles({
    name: 'owned.png', mimeType: 'image/png', buffer: bytes,
  })
  await page.locator('#rg-media-evidence').fill('Owner-created product photography; all rights retained')
  await page.getByRole('checkbox', { name: /I confirm I have commercial rights/ }).check()
  await page.getByRole('button', { name: 'Upload image' }).click()
  await expect(page.getByRole('alert')).toContainText('Private image upload was rejected')
  expect(state.uploads).toHaveLength(1)
  expect(state.registrations).toHaveLength(0)
  expect(state.requests).toHaveLength(0)

  state.rejectUploads = false
  await page.getByRole('button', { name: 'Upload image' }).click()
  await expect(page.getByText(/Image stored privately and registered/)).toBeVisible()
  expect(state.uploads).toHaveLength(2)
  expect(state.registrations).toHaveLength(1)
  await page.getByRole('button', { name: /Submit campaign job/ }).click()
  await loaded(page)
  expect(state.requests[0].body.media_asset_ids).toEqual([UPLOADED])
})

test('temporary campaign API outage surfaces failure and a later retry can load seven draft days', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await page.getByRole('checkbox', { name: /image\/png.*owned/ }).check()
  state.backendOffline = true
  await page.getByRole('button', { name: /Submit campaign job/ }).click()
  await expect(page.getByRole('alert')).toContainText('SERVICE_UNAVAILABLE')
  expect(state.requests).toHaveLength(0)
  await expect(page.getByRole('button', { name: 'Save day' })).toHaveCount(0)
  state.backendOffline = false
  await page.getByRole('button', { name: /Submit campaign job/ }).click()
  await loaded(page)
  expect(state.requests).toHaveLength(1)
  await expect(page.locator('.rg-calendar-day')).toHaveCount(7)
})

test('draft edit failure keeps render disabled; recovery persists exactly one authorized save', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByLabel('Post body').fill('Keep this approved copy after network recovery')
  state.backendOffline = true
  await page.getByRole('button', { name: 'Save day' }).click()
  await expect(page.getByRole('alert')).toContainText('SERVICE_UNAVAILABLE')
  expect(state.saves).toHaveLength(0)
  await expect(page.getByRole('button', { name: 'Render saved Reel' })).toBeDisabled()
  state.backendOffline = false
  await page.getByRole('button', { name: 'Save day' }).click()
  await expect(page.getByText('Draft day saved to your secure workspace.')).toBeVisible()
  expect(state.saves).toHaveLength(1)
  expect(state.saves[0].body.linkedin.post_text).toContain('network recovery')
})

test('revoked JWT is rejected by backend after draft load without saving or rendering', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  state.rejectJwt = true
  await page.getByLabel('Post body').fill('Unauthorized after session revocation')
  await page.getByRole('button', { name: 'Save day' }).click()
  await expect(page.getByRole('alert')).toContainText('Session expired. Please sign in again from Account.')
  expect(state.saves).toHaveLength(0)
  await expect(page.getByRole('button', { name: 'Render saved Reel' })).toBeDisabled()
  expect(state.renders).toHaveLength(0)
  expect(state.signedOpens).toBe(0)
})


test('local Clothing Studio poster uses merchant photo and exports real portrait PNG without uploading', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await expect(page.getByRole('heading', { name: 'Your brand, ready to share.' })).toBeVisible()
  const exportButton = page.getByRole('button', { name: 'Download generated PNG' })
  await expect(exportButton).toBeDisabled()
  const encoded = await page.evaluate(() => {
    const image = document.createElement('canvas')
    image.width = 320
    image.height = 420
    const ctx = image.getContext('2d')
    ctx.fillStyle = '#355D89'
    ctx.fillRect(0, 0, 320, 420)
    ctx.fillStyle = '#E9B79C'
    ctx.fillRect(40, 70, 230, 250)
    return image.toDataURL('image/png').split(',')[1]
  })
  await page.getByLabel('Poster product photo').setInputFiles({
    name: 'owned-clothing.png', mimeType: 'image/png', buffer: Buffer.from(encoded, 'base64'),
  })
  await expect(exportButton).toBeDisabled()
  await page.getByRole('checkbox', { name: /commercial rights to use this product image/ }).check()
  await page.getByLabel('Poster business name').fill('Clothing Studio')
  await page.getByLabel('Poster template').selectOption('bold')
  await page.getByLabel('Poster size').selectOption('portrait')
  const canvas = page.locator('.rg-creative-canvas')
  await expect(canvas).toBeVisible()
  await expect.poll(() => canvas.evaluate(element => element.width)).toBe(1080)
  await expect.poll(() => canvas.evaluate(element => element.height)).toBe(1350)
  await expect(exportButton).toBeEnabled()
  const downloadPromise = page.waitForEvent('download')
  await exportButton.click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('retailgrowth-day-1-bold-portrait.png')
  expect(state.uploads).toHaveLength(0)
  expect(state.registrations).toHaveLength(0)
})

test('local clothing poster controls fit a narrow mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await mockServices(page)
  await login(page)
  await business(page)
  await expect(page.getByRole('heading', { name: 'Your brand, ready to share.' })).toBeVisible()
  const layout = await page.locator('.rg-creative').evaluate(element => ({
    right: element.getBoundingClientRect().right,
    width: window.innerWidth,
  }))
  expect(layout.right).toBeLessThanOrEqual(layout.width + 1)
  await expect(page.getByLabel('Poster product photo')).toBeVisible()
  await expect(page.getByLabel('Poster template')).toBeVisible()
})


test('F3-09 mocked signed campaign opens CPU Studio, edits and reopens a day-bound JSON without GPU', async ({page}) => {
  const state=await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button',{name:'Open CPU Poster Studio (local editable draft)'}).click()
  await expect(page.getByRole('heading',{name:'Professional Poster Studio'})).toBeVisible()
  await page.getByLabel('Describe the advertisement').fill(
    'Synthetic boutique layout with an editable title, no prices or discounts')
  await page.getByRole('button',{name:'Generate editable poster'}).click()
  const editor=page.getByRole('region',{name:'CPU poster editor'})
  await expect(editor).toBeVisible()
  await expect(editor.getByRole('button',{name:'Save private draft'})).toBeDisabled()
  await editor.getByRole('button',{name:'Add text'}).click()
  await expect(editor.getByRole('button',{name:'Undo'})).toBeEnabled()
  await editor.getByRole('button',{name:'Undo'}).click()
  await expect(editor.getByRole('button',{name:'Redo'})).toBeEnabled()
  await editor.getByRole('button',{name:'Redo'}).click()
  const downloading=page.waitForEvent('download')
  await editor.getByRole('button',{name:'Download day-bound editable JSON'}).click()
  const download=await downloading
  expect(download.suggestedFilename()).toBe('retailgrowth-poster-day-bound-local-v2.json')
  const saved=readFileSync(await download.path(),'utf8')
  const receipt=JSON.parse(saved)
  expect(receipt).toMatchObject({
    version:'retailgrowth.local.poster-draft.v2',approved:false,cloud_saved:false,
    design:{shop_id:SHOP},
  })
  await editor.locator('input[type="file"]').setInputFiles({
    name:'synthetic-owner-day-bound.json',mimeType:'application/json',
    buffer:Buffer.from(saved),
  })
  await expect(editor.getByText('Local editable design restored; cloud save is separate.')).toBeVisible()
  await editor.locator('input[type="file"]').setInputFiles({
    name:'foreign-day-rejected.json',mimeType:'application/json',
    buffer:Buffer.from(JSON.stringify({...receipt,context_key:'foreign-shop|campaign|day'})),
  })
  await expect(editor.getByText('Local draft rejected; check format, shop and current image rights.')).toBeVisible()
  expect(state.requests).toHaveLength(1)
  expect(state.renders).toHaveLength(0)
  expect(state.registrations).toHaveLength(0)
  expect(state.signedOpens).toBe(0)
})


test('F3-22 CPU poster exports a real 1080x1920 local PNG with pixels, no unreviewed offers or paid calls',async({page})=>{
  const state=await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button',{name:'Open CPU Poster Studio (local editable draft)'}).click()
  await page.getByLabel('Describe the advertisement').fill(
    'Synthetic boutique story layout with an UNAPPROVED 90% OFF flash sale')
  await page.getByLabel('Canvas format').selectOption('story')
  await page.getByRole('button',{name:'Generate editable poster'}).click()
  const editor=page.getByRole('region',{name:'CPU poster editor'})
  await expect(editor).toBeVisible()

  const jsonWaiting=page.waitForEvent('download')
  await editor.getByRole('button',{name:'Download day-bound editable JSON'}).click()
  const json=JSON.parse(readFileSync(await (await jsonWaiting).path(),'utf8'))
  expect(json).toMatchObject({approved:false,cloud_saved:false,
    design:{shop_id:SHOP,format:'story'}})
  const textLayers=json.design.layers.filter(item=>item.type==='text')
    .map(item=>item.text).join(' ')
  expect(textLayers).not.toMatch(/90%|flash sale/i)
  expect(textLayers).toContain('Boutique A')

  const pngWaiting=page.waitForEvent('download')
  await editor.getByRole('button',{name:'Download local draft PNG (unreviewed)'}).click()
  const downloaded=await pngWaiting
  expect(downloaded.suggestedFilename()).toBe('retailgrowth-unreviewed-local-draft.png')
  const png=readFileSync(await downloaded.path())
  expect(png.subarray(0,8)).toEqual(Buffer.from('89504e470d0a1a0a','hex'))
  expect(png.toString('ascii',12,16)).toBe('IHDR')
  expect(png.readUInt32BE(16)).toBe(1080)
  expect(png.readUInt32BE(20)).toBe(1920)
  expect(png.length).toBeGreaterThan(1000)
  expect(png.length).toBeLessThan(25*1024*1024)

  // Chromium independently decodes the downloaded image; a valid PNG header
  // alone would not prove usable poster pixels or composited coloured layers.
  const pixels=await page.evaluate(encoded=>new Promise((resolve,reject)=>{
    const picture=new Image()
    picture.onload=()=>{
      try {
        const canvas=document.createElement('canvas')
        canvas.width=picture.width;canvas.height=picture.height
        const ctx=canvas.getContext('2d',{willReadFrequently:true})
        ctx.drawImage(picture,0,0)
        resolve({
          width:picture.width,height:picture.height,
          background:[...ctx.getImageData(0,0,1,1).data],
          decoration:[...ctx.getImageData(540,480,1,1).data],
        })
      }catch(error){reject(error)}
    }
    picture.onerror=()=>reject(Error('CPU poster PNG pixels undecodable'))
    picture.src='data:image/png;base64,'+encoded
  }),png.toString('base64'))
  expect(pixels.width).toBe(1080)
  expect(pixels.height).toBe(1920)
  expect(pixels.background[3]).toBe(255)
  expect(pixels.decoration[3]).toBe(255)
  expect(pixels.decoration).not.toEqual(pixels.background)
  await expect(editor.getByText('Downloaded local draft PNG. This is not an approved cloud poster.')).toBeVisible()
  expect(state.requests).toHaveLength(1)
  expect(state.uploads).toHaveLength(0)
  expect(state.registrations).toHaveLength(0)
  expect(state.renders).toHaveLength(0)
  expect(state.signedOpens).toBe(0)
})


test('F3-13 stale CPU PNG callback cannot download after poster workspace closes', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button', { name: 'Open CPU Poster Studio (local editable draft)' }).click()
  await page.getByLabel('Describe the advertisement').fill('Synthetic clothing shop poster; no unapproved promotional offers')
  await page.getByLabel('Canvas format').selectOption('story')
  await page.getByRole('button', { name: 'Generate editable poster' }).click()
  const editor = page.getByRole('region', { name: 'CPU poster editor' })
  await expect(editor).toBeVisible()

  // Deterministically hold the browser's *real* PNG encoding until after the
  // mounted tenant/day editor disappears. Record any issued PNG Blob URLs.
  await page.evaluate(() => {
    window.__f3HeldPngEncodes = 0
    window.__f3IssuedPngUrls = 0
    window.__f3EncodeFinished = false
    const encode = HTMLCanvasElement.prototype.toBlob
    HTMLCanvasElement.prototype.toBlob = function (callback, type, ...args) {
      if (type !== 'image/png' || this.width !== 1080 || this.height !== 1920) {
        return encode.call(this, callback, type, ...args)
      }
      window.__f3HeldPngEncodes += 1
      window.__f3ReleasePng = () => encode.call(this, blob => {
        try { callback(blob) } finally { window.__f3EncodeFinished = true }
      }, type, ...args)
    }
    const createUrl = URL.createObjectURL.bind(URL)
    URL.createObjectURL = blob => {
      if (blob?.type === 'image/png') window.__f3IssuedPngUrls += 1
      return createUrl(blob)
    }
  })

  const downloads = []
  page.on('download', download => downloads.push(download.suggestedFilename()))
  const pngButton = editor.getByRole('button', { name: 'Download local draft PNG (unreviewed)' })
  await pngButton.click()
  await pngButton.click()
  expect(await page.evaluate(() => window.__f3HeldPngEncodes)).toBe(1)

  await page.getByRole('button', { name: 'Hide CPU Poster Studio (local editable draft)' }).click()
  await expect(editor).toHaveCount(0)
  await page.evaluate(() => window.__f3ReleasePng())
  await page.waitForFunction(() => window.__f3EncodeFinished === true)

  expect(await page.evaluate(() => window.__f3IssuedPngUrls)).toBe(0)
  expect(downloads).toHaveLength(0)
  expect(state.uploads).toHaveLength(0)
  expect(state.registrations).toHaveLength(0)
  expect(state.renders).toHaveLength(0)
  expect(state.signedOpens).toBe(0)
})


test('F3-13 delayed JSON import never replaces a newer local edit', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button', { name: 'Open CPU Poster Studio (local editable draft)' }).click()
  await page.getByLabel('Describe the advertisement').fill(
    'Synthetic local clothing poster without promotions or pricing')
  await page.getByRole('button', { name: 'Generate editable poster' }).click()
  const editor = page.getByRole('region', { name: 'CPU poster editor' })
  await expect(editor).toBeVisible()

  const downloading = page.waitForEvent('download')
  await editor.getByRole('button', { name: 'Download day-bound editable JSON' }).click()
  const backup = readFileSync(await (await downloading).path(), 'utf8')

  // Delay only File.text(), not the React onChange event. A local colour edit
  // after upload selection must invalidate the already-started import read.
  await page.evaluate(() => {
    const nativeRead = Blob.prototype.text
    File.prototype.text = function () {
      const selectedFile = this
      return new Promise((resolve, reject) => {
        window.__f3ReleaseImport = () =>
          nativeRead.call(selectedFile).then(resolve, reject)
      })
    }
  })
  await editor.locator('input[type="file"]').setInputFiles({
    name: 'current-shop-day.json', mimeType: 'application/json',
    buffer: Buffer.from(backup),
  })
  await page.waitForFunction(() => typeof window.__f3ReleaseImport === 'function')
  await editor.getByLabel('Canvas background').fill('#1264ab')
  await expect(editor.getByLabel('Canvas background')).toHaveValue('#1264ab')
  await page.evaluate(() => window.__f3ReleaseImport())
  await expect(editor.getByLabel('Canvas background')).toHaveValue('#1264ab')
  await expect(editor.getByText('Local editable design restored; cloud save is separate.')).toHaveCount(0)
  expect(state.requests).toHaveLength(1)
  expect(state.uploads).toHaveLength(0)
  expect(state.registrations).toHaveLength(0)
  expect(state.renders).toHaveLength(0)
  expect(state.signedOpens).toBe(0)
})

test('credit estimate buttons on campaign and saved Reel are lazy, tenant scoped and read only',async({page})=>{
 const state=await mockServices(page)
 const reads=[]
 await page.route(SUPABASE+'/rest/v1/rpc/retail_credit_estimate',route=>{
  const body=route.request().postDataJSON()
  expect(body.p_shop).toBe(SHOP)
  expect(route.request().headers().authorization).toBe('Bearer test-alice-token')
  reads.push(body.p_operation)
  return payload(200,{shop_id:SHOP,operation:body.p_operation,enabled:true,active:true,credits:10},route)
 })
 await login(page);await business(page)
 expect(reads).toEqual([])
 await page.getByRole('button',{name:'Check campaign credit estimate'}).click()
 await expect(page.getByText(/10 estimated credits per new job/)).toBeVisible()
 expect(state.requests).toHaveLength(0)
 await submit(page);await loaded(page)
 await page.getByRole('button',{name:'Check Reel credit estimate'}).click()
 await expect(page.getByLabel('Reel credit estimate')).toContainText('10 estimated credits')
 const poster=page.getByRole('button',{name:'Check cloud poster credit estimate'})
 await expect(poster).toBeVisible()
 await poster.click()
 await expect(page.getByLabel('cloud poster credit estimate')).toContainText('10 estimated credits')
 expect(reads).toEqual(['campaign','render','poster'])
 expect(state.renders).toHaveLength(0)
})

test('Feature 2 creative plan: saved day shows the server-built plan', async ({ page }) => {
  const state = await mockServices(page)
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  const show = page.getByRole('button', { name: 'Show creative plan' })
  await expect(show).toBeEnabled()
  await page.getByLabel('Post body').fill('Unsaved edit')
  await expect(show).toBeDisabled()
  await page.getByRole('button', { name: 'Save day' }).click()
  await expect(page.getByText('Draft day saved to your secure workspace.')).toBeVisible()
  await show.click()
  await expect(page.getByRole('heading', { name: 'Voiceover script' })).toBeVisible()
  await expect(page.locator('.rg-plan-list').first().locator('li').first()).toContainText(creativePlan.voiceover.segments[0].text)
  await expect(page.locator('.rg-plan-block').first()).toContainText(creativePlan.strategy.audience)
  await expect(page.getByText(/No track is attached/)).toBeVisible()
  await expect(page.locator('[data-plan-sha]')).toHaveAttribute('data-plan-sha', creativePlan.plan_sha256)
  expect(state.planReads).toBe(1)
})

test('Feature 2 creative plan fails closed for a foreign shop', async ({ page }) => {
  await mockServices(page, { foreignPlan: true })
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button', { name: 'Show creative plan' }).click()
  await expect(page.getByRole('alert')).toContainText('another shop')
  await expect(page.getByRole('heading', { name: 'Voiceover script' })).toHaveCount(0)
})

test('Feature 2 creative plan explains when the server has it switched off', async ({ page }) => {
  await mockServices(page, { planDisabled: true })
  await login(page)
  await business(page)
  await submit(page)
  await loaded(page)
  await page.getByRole('button', { name: 'Show creative plan' }).click()
  await expect(page.getByRole('alert')).toContainText('not switched on')
})
