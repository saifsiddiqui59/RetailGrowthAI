import { test, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'

const css = name => readFileSync(new URL('../src/' + name, import.meta.url), 'utf8')
const sheet = [
  css('styles.css'),
  css('features/dashboard/dashboard-v2.css'),
  css('features/trends/TrendRecommendations.css'),
  css('features/campaigns/CampaignDashboard.css'),
  css('features/creative/PosterStudio.css'),
  css('features/video/VideoStudio.css'),
  css('features/video/TimelineStudioSurface.css'),
  readFileSync(new URL('../../video-engine/feature7/reviewer_panel.css', import.meta.url), 'utf8'),
  css('retail-terminal-theme.css'),
].join('\n')

// Deliberately isolated CSS fixture; no account, API, flag or live data.
// Actual application routes are covered separately by the existing mocked E2E.
const markup = `<div class="retail-shell shell">
  <aside class="sidebar"><nav><a href="#overview" class="nav-link active">Overview</a></nav></aside>
  <div class="page"><header class="topbar">RetailGrowthAI</header><main class="content">
    <div class="overview" id="overview"><div class="metrics"><section class="metric rg-overview-metric"><strong>—</strong><span>Records</span></section></div><div class="rg-skeleton"></div></div>
    <section class="feature2-trends"><label class="feature2-brief">Brief<textarea></textarea></label><section class="feature2-prompt-workspace"><div class="feature2-prompt-pair"><label>Original<textarea></textarea></label><label>Improved<textarea></textarea></label></div></section></section>
    <div class="rg-dashboard"><section class="rg-creative rg-panel"><div class="rg-creative-grid"><div class="rg-creative-controls"><label>Format<select><option>Portrait</option></select></label></div><div class="rg-creative-preview"><canvas class="rg-creative-canvas" width="80" height="80"></canvas><p class="rg-subtle">Local preview</p></div></div></section></div>
    <section class="f4-studio"><div class="f4-layout"><form class="f4-controls"><label>Scene<input /></label></form><aside class="f4-view"><div class="f4-timeline"><button class="f4-selected">Scene</button></div></aside></div>
      <div class="f4-studio-track-body"><div class="f4-ts-clip is-selected" style="left:0;width:80px">Clip</div></div>
      <section class="f5-premium-motion"><h3>Motion</h3><button>Refresh status</button></section>
      <section class="rgai-f7-review"><h2>Review</h2><div class="rgai-f7-caption-correction"><textarea aria-label="Caption"></textarea></div></section>
    </section>
    <section data-rg-workspace="publishing"><div class="day-card"><span class="rg-month-count">Draft</span></div><section class="rg-calendar-month"><table class="rg-calendar-month-table"><tbody><tr><td><span class="rg-month-date">1</span></td></tr></tbody></table></section></section>
  </main></div>
</div>`

const rgb = s => s.match(/[\d.]+/g).slice(0, 3).map(Number)
const contrast = (fg, bg) => {
  const luminance = value => rgb(value).map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0)
  const a = luminance(fg), b = luminance(bg)
  return (Math.max(a, b) + .05) / (Math.min(a, b) + .05)
}

for (const mode of ['light', 'dark']) {
  for (const width of [1280, 390]) {
    test(`seven theme scopes: ${mode} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ reducedMotion: 'reduce' })
      await page.setContent(`<!doctype html><html data-rg-theme="${mode}"><head><meta name="viewport" content="width=device-width, initial-scale=1"><style>${sheet}</style></head><body>${markup}</body></html>`)
      const expected = mode === 'dark'
        ? ['#93c5fd', '#c4b5fd', '#f9a8d4', '#67e8f9', '#c4b5fd', '#6ee7b7', '#fdba74']
        : ['#1d4ed8', '#6d28d9', '#be185d', '#67e8f9', '#c4b5fd', '#047857', '#fdba74']
      const scopes = ['.overview', '.feature2-trends', '.rg-creative', '.f4-studio', '.f5-premium-motion', '[data-rg-workspace="publishing"]', '.rgai-f7-review']
      for (let i = 0; i < scopes.length; i++) {
        const accent = await page.locator(scopes[i]).evaluate(el => getComputedStyle(el).getPropertyValue('--rg-feature-accent').trim())
        expect(accent).toBe(expected[i])
      }
      await expect(page.locator('.sidebar')).toHaveCSS('background-color', 'rgb(21, 21, 21)')
      // Composition acceptance: these check geometry/material, not just accent tokens.
      await expect(page.locator('.topbar')).toHaveCSS('background-color', 'rgb(23, 23, 23)')
      await expect(page.locator('.overview .metrics')).toHaveCSS('gap', '1px')
      await expect(page.locator('.feature2-brief textarea')).toHaveCSS('min-height', '130px')
      await expect(page.locator('.rg-creative-preview')).toHaveCSS('background-color', mode === 'dark' ? 'rgb(44, 46, 53)' : 'rgb(228, 230, 235)')
      await expect(page.locator('.f4-view')).toHaveCSS('background-color', 'rgb(11, 13, 16)')
      await expect(page.locator('.f5-premium-motion')).toHaveCSS('background-image', /radial-gradient/)
      await expect(page.locator('.rg-calendar-month-table td')).toHaveCSS('height', width === 390 ? '54px' : '88px')
      await expect(page.locator('.rgai-f7-caption-correction textarea')).toHaveCSS('min-height', '118px')
      for (const selector of ['.rg-creative-grid', '.f4-layout']) {
        const columns = await page.locator(selector).evaluate(el => getComputedStyle(el).gridTemplateColumns.trim().split(/\s+/).length)
        expect(columns).toBe(width === 390 ? 1 : 2)
      }

      await expect(page.locator('.f4-selected')).toHaveCSS('background-color', 'rgb(103, 232, 249)')
      await expect(page.locator('.rg-skeleton')).toHaveCSS('animation-name', 'none')
      const colors = await page.locator('.metric').evaluate(el => ({ fg: getComputedStyle(el.querySelector('strong')).color, bg: getComputedStyle(el).backgroundColor }))
      expect(contrast(colors.fg, colors.bg)).toBeGreaterThanOrEqual(4.5)
      const focus = page.getByRole('textbox', { name: 'Caption' })
      await focus.focus()
      await expect(focus).toHaveCSS('outline-style', 'solid')
      const dimensions = await page.evaluate(() => ({ width: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }))
      expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.width + 1)
    })
  }
}

test('motion is tied to existing UI and is removed when reduced motion is requested', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.setContent(`<html data-rg-theme="dark"><head><style>${sheet}</style></head><body>${markup}</body></html>`)
  await expect(page.locator('.rg-skeleton')).toHaveCSS('animation-name', 'rg-terminal-shimmer')
  await expect(page.locator('.f4-ts-clip')).toHaveCSS('transition-property', 'background-color, border-color')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('.rg-skeleton')).toHaveCSS('animation-name', 'none')
  await expect(page.locator('.f4-ts-clip')).toHaveCSS('transition-property', 'none')
})

test('actual login route uses terminal styling without signing in or contacting a service', async ({ page }) => {
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    return url.hostname === '127.0.0.1' && url.port === '5173' ? route.continue() : route.abort()
  })
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/account')
    await expect(page.getByRole('heading', { name: 'Sign in to continue' })).toBeVisible()
    await expect(page.locator('.login-submit')).toHaveCSS('background-color', 'rgb(154, 75, 0)')
    await expect(page.getByRole('textbox', { name: 'Email' })).toBeVisible()
    const dimensions = await page.evaluate(() => ({ width: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }))
    expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.width + 1)
  }
})
