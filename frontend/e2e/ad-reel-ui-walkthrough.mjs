// DEV only, explicit opt-in (retail-dev-ad-reel-ui-walkthrough-once.yml).
// A real browser does what a shop owner does on the live DEV website:
// sign in -> upload a clothing photo -> Create a reel -> pick the photo, type
// one line, choose the voice, press "Make my ad reel" -> wait for the reel ->
// watch it load -> Download MP4. Every step is a click or a keystroke in the
// page; nothing calls the API directly. Prints step names only: never the
// password, tokens, signed URLs or page content.
import { chromium, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'

const HOST = 'https://purple-dune-06b5da200.2.azurestaticapps.net'
const SUPABASE = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const env = process.env
const SHOP = env.RGAI_UI_SHOP_ID || ''
const EMAIL = env.RGAI_UI_EMAIL || ''
const PASSWORD = env.RGAI_UI_PASSWORD || ''
const PHOTO = env.RGAI_UI_PHOTO_PATH || ''
const LICENSE_URL = env.RGAI_UI_LICENSE_URL || ''
const LINE = env.RGAI_UI_LINE || ''
const OUT = env.RGAI_UI_DOWNLOAD_PATH || ''
const WAIT_MIN = Number(env.RGAI_UI_WAIT_MINUTES || 50)
let stage = 'config'
let browser

const step = (name, how = 'clicked') => console.log(`AD_REEL_UI_STEP ${name}=${how}`)

async function main() {
  if (env.RGAI_AD_REEL_UI_CONFIRM !== 'YES-RGAI-DEV-AD-REEL-UI' || !UUID.test(SHOP) ||
      !/@(retailgrowth\.test|example\.invalid)$/.test(EMAIL) || PASSWORD.length < 24 || !LICENSE_URL.startsWith('https://') ||
      LINE.length < 10 || !OUT.endsWith('.mp4')) throw new Error('guard')
  const photo = readFileSync(PHOTO)
  if (photo[0] !== 0xff || photo[1] !== 0xd8) throw new Error('photo')

  stage = 'launch'
  browser = await chromium.launch({ headless: true })
  const context = await browser.newContext({ acceptDownloads: true, serviceWorkers: 'block',
    viewport: { width: 1280, height: 900 } })
  const page = await context.newPage()
  let requestedAsset = ''
  page.on('request', req => {
    if (req.method() === 'POST' && req.url() === SUPABASE + '/rest/v1/rpc/ad_reel_request') {
      try { requestedAsset = JSON.parse(req.postData() || '{}').p_source_asset || '' } catch { /* ignore */ }
    }
  })

  // Status codes only, so an upload problem can be traced without content.
  page.on('response', res => {
    const u = res.url()
    if (res.request().method() === 'POST' && (u.startsWith(SUPABASE + '/storage/v1/object/retailgrowth-media/') ||
        u === SUPABASE + '/rest/v1/rpc/register_uploaded_image')) {
      console.log('AD_REEL_UI_HTTP ' + (u.includes('/storage/') ? 'storage_upload' : 'register_image') + '=' + res.status())
    }
  })

  page.on('requestfailed', req => {
    if (req.url().startsWith(SUPABASE + '/storage/') || req.url().startsWith(SUPABASE + '/rest/v1/rpc/register')) {
      console.log('AD_REEL_UI_HTTP_FAILED ' + req.method() + ' ' + String(req.failure()?.errorText || '').slice(0, 60))
    }
  })

  stage = 'sign-in'
  await page.goto(HOST + '/', { waitUntil: 'domcontentloaded' })
  await page.getByLabel('Email', { exact: true }).fill(EMAIL)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByLabel('Password', { exact: true })).toHaveCount(0, { timeout: 30000 })
  step('sign_in', 'typed email + password, clicked Sign in')

  stage = 'upload'
  await page.goto(HOST + '/media-library', { waitUntil: 'domcontentloaded' })
  await page.getByRole('link', { name: 'Upload an image' }).click()
  await expect(page.locator('#rg-shop')).toBeVisible({ timeout: 30000 })
  await page.locator('#rg-shop').selectOption(SHOP)
  await page.locator('#rg-private-photo').setInputFiles({ name: 'festive-outfit.jpg', mimeType: 'image/jpeg', buffer: photo })
  await page.locator('#rg-license-type').selectOption('cc0')
  await page.locator('#rg-license-url').fill(LICENSE_URL)
  await page.locator('#rg-media-evidence').fill('CC0 test photo from the WordPress Photo Directory (DEV ad reel browser test).')
  await page.getByRole('checkbox', { name: /I confirm I have commercial rights/ }).check()
  const form = page.getByRole('form', { name: 'Upload private campaign image' })
  const registered = page.waitForResponse(r => r.url() === SUPABASE + '/rest/v1/rpc/register_uploaded_image' &&
    r.request().method() === 'POST', { timeout: 90000 }).catch(() => null)
  await form.getByRole('button', { name: 'Upload image' }).click()
  // Whichever comes first: the registration answer or an error on the form.
  const alert = form.getByRole('alert')
  const shown = await Promise.race([registered, alert.waitFor({ timeout: 90000 }).then(() => 'alert').catch(() => null)])
  if (shown === 'alert' || !shown) {
    const text = ((await alert.textContent().catch(() => '')) || 'no answer and no message').trim()
    console.log('AD_REEL_UI_UPLOAD_PROBLEM=' + JSON.stringify(text.slice(0, 160)))
    throw new Error('upload')
  }
  const reg = shown
  if (reg.status() !== 200) throw new Error('register-' + reg.status())
  const body = await reg.json()
  const asset = typeof body === 'string' ? body : body?.id
  if (!UUID.test(asset || '')) throw new Error('asset')
  await expect(form.getByText(/Image stored privately and registered/)).toBeVisible({ timeout: 30000 })
  step('upload_photo', 'Media library > Upload an image, chose file, CC0 + link, ticked rights, clicked Upload image')
  console.log('AD_REEL_UI_ASSET=' + asset.slice(0, 8))

  stage = 'open-create-a-reel'
  await page.goto(HOST + '/reel', { waitUntil: 'domcontentloaded' })
  await page.getByLabel('Reel business').selectOption(SHOP)
  const card = page.getByLabel('Make my ad reel')
  await expect(card).toBeVisible({ timeout: 30000 })
  step('open_create_a_reel', 'opened Create a reel, chose the business')

  stage = 'fill'
  // Newest upload is listed first.
  await card.getByLabel('Photo 1', { exact: true }).check({ timeout: 30000 })
  await card.getByLabel('What should the ad say?').fill(LINE)
  await card.getByLabel('Female', { exact: true }).check()
  await expect(card.getByLabel('Ad reel price')).toBeVisible({ timeout: 30000 })
  const price = (await card.getByLabel('Ad reel price').locator('strong').first().textContent() || '').trim()
  console.log('AD_REEL_UI_PRICE_SHOWN=' + JSON.stringify(price.slice(0, 40)))
  step('fill_form', 'picked Photo 1, typed the line, chose Female, read the price')

  stage = 'press-button'
  await card.getByRole('button', { name: 'Make my ad reel' }).click()
  await expect(card.getByRole('status').filter({ hasText: /Waiting to start|Making your ad reel/ }).first())
    .toBeVisible({ timeout: 60000 })
  if (requestedAsset !== asset) throw new Error('picked-photo-mismatch')
  step('press_make_my_ad_reel', 'clicked Make my ad reel')
  // The previous reel's Download button must be gone before waiting for the new one.
  await expect(card.getByRole('button', { name: 'Download MP4' })).toHaveCount(0, { timeout: 60000 })

  stage = 'wait'
  const started = Date.now()
  const download = card.getByRole('button', { name: 'Download MP4' })
  let lastText = ''
  while (Date.now() - started < WAIT_MIN * 60000) {
    if (await download.isVisible()) break
    if (await card.getByText(/could not be finished/).count()) throw new Error('reel-failed')
    const text = ((await card.locator('.rg-ad-reel-status p').first().textContent().catch(() => '')) || '').slice(0, 80)
    if (text && text !== lastText) {
      console.log(`AD_REEL_UI_STATUS t+${Math.round((Date.now() - started) / 1000)}s ${JSON.stringify(text)}`)
      lastText = text
    }
    await page.waitForTimeout(20000)
  }
  if (!(await download.isVisible())) throw new Error('timeout')
  console.log('AD_REEL_UI_MINUTES_TO_READY=' + ((Date.now() - started) / 60000).toFixed(1))
  step('wait_for_reel', 'kept the page open; it updated itself')

  stage = 'watch'
  const video = card.locator('video.rg-ad-reel-video')
  await expect(video).toBeVisible({ timeout: 60000 })
  const seconds = await video.evaluate(v => new Promise(resolve => {
    if (v.readyState >= 1) return resolve(v.duration)
    v.addEventListener('loadedmetadata', () => resolve(v.duration), { once: true })
    setTimeout(() => resolve(-1), 30000)
  }))
  console.log('AD_REEL_UI_PLAYER_SECONDS=' + Number(seconds).toFixed(1))
  if (!(seconds > 25)) throw new Error('player')
  step('watch_in_page', 'video player loaded the reel')

  stage = 'download'
  const [file] = await Promise.all([page.waitForEvent('download', { timeout: 120000 }), download.click()])
  await file.saveAs(OUT)
  step('download_mp4', 'clicked Download MP4')
  const used = await card.getByText(/Used \d+ credits/).textContent().catch(() => '')
  console.log('AD_REEL_UI_CREDITS_LINE=' + JSON.stringify((used || '').trim().slice(0, 40)))
  await context.close()
  console.log('AD_REEL_UI=PASS')
}

try {
  await main()
} catch (err) {
  console.log('AD_REEL_UI=FAIL stage=' + stage + ' reason=' + String(err?.message || err).split('\n')[0].slice(0, 80)
    .replace(/https?:\/\/\S+/g, '<url>').replace(/eyJ[\w.-]+/g, '<jwt>'))
  process.exitCode = 1
} finally {
  if (browser) await browser.close()
}
