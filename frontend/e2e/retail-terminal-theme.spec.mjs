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
    <div class="overview" id="overview"><section class="metric rg-overview-metric"><strong>—</strong><span>Records</span></section><div class="rg-skeleton"></div></div>
    <section class="feature2-trends"><section class="feature2-prompt-workspace"><label>Brief<textarea></textarea></label></section></section>
    <div class="rg-dashboard"><section class="rg-creative rg-panel"><div class="rg-creative-preview"><canvas class="rg-creative-canvas" width="80" height="80"></canvas></div></section></div>
    <section class="f4-studio"><div class="f4-timeline"><button class="f4-selected">Scene</button></div>
      <div class="f4-studio-track-body"><div class="f4-ts-clip is-selected" style="left:0;width:80px">Clip</div></div>
      <section class="f5-premium-motion"><h3>Motion</h3><button>Refresh status</button></section>
      <section class="rgai-f7-review"><h2>Review</h2><div class="rgai-f7-caption-correction"><textarea aria-label="Caption"></textarea></div></section>
    </section>
    <section data-rg-workspace="publishing"><div class="day-card"><span class="rg-month-count">Draft</span></div></section>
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

/* Exercise geometry of the new structural layout, not just accent tokens.
   Representative markup only; the application E2E suite remains separate. */
const layoutMarkup = `<div class="retail-shell"><main class="content" style="width:100%;max-width:none;box-sizing:border-box;padding:12px">
  <div class="overview"><div class="rg-analytics-workbench"><div class="rg-chart-panel">Chart</div><div class="rg-overview-actions">Actions</div></div></div>
  <section class="feature2-trends" aria-label="Trend intelligence workspace"><div class="rg-director-workbench"><div class="rg-director-composer">Writing desk</div><aside class="rg-director-evidence">Evidence</aside></div></section>
  <section class="rg-creative"><div class="rg-creative-grid"><div class="rg-creative-controls">Properties</div><div class="rg-creative-preview"><div class="rg-poster-stage-title">Canvas</div><div class="rg-poster-stage-surface"><canvas class="rg-creative-canvas" width="120" height="120"></canvas></div></div></div></section>
  <section class="f4-studio"><div class="f4-layout"><form class="f4-controls">Inspector</form><aside class="f4-view">Monitor</aside></div><div class="rg-video-timeline-dock"><div class="f4-ts-editor">Timeline</div></div></section>
  <section class="f5-premium-motion"><div class="rg-motion-workbench"><div class="rg-motion-stage">Workspace</div><div class="rg-motion-jobs">History</div></div></section>
  <section data-rg-workspace="publishing" class="rg-campaign-calendar-page"><div class="rg-publishing-calendar-agenda"><div class="rg-calendar-month">Calendar</div><div class="rg-publishing-agenda">Agenda</div></div></section>
  <section class="rg-editing-library"><div class="rg-editing-library-grid"><div class="rg-editing-prepare">Prepare</div><div class="rg-editing-queue">Review</div></div></section>
</main></div>`
for (const mode of ['light', 'dark']) {
  for (const width of [1440, 390]) {
    test(`distinct workspace geometry: ${mode} at ${width}px`, async ({ page }) => {
      await page.setViewportSize({width,height:900})
      await page.emulateMedia({reducedMotion:'reduce'})
      await page.setContent(`<!doctype html><html data-rg-theme="${mode}"><head><meta name="viewport" content="width=device-width, initial-scale=1"><style>${sheet}</style></head><body>${layoutMarkup}</body></html>`)
      const layouts = ['.rg-analytics-workbench','.rg-director-workbench','.rg-creative-grid','.f4-layout','.rg-motion-workbench','.rg-publishing-calendar-agenda','.rg-editing-library-grid']
      for (const selector of layouts) {
        const geometry = await page.locator(selector).evaluate(el => {
          const [a,b] = Array.from(el.children).map(child=>child.getBoundingClientRect())
          return {sideBySide:Math.abs(a.top-b.top)<2 && Math.abs(a.left-b.left)>10, stacked:Math.abs(a.left-b.left)<3 && Math.abs(a.top-b.top)>2}
        })
        expect(width > 1000 ? geometry.sideBySide : geometry.stacked, selector).toBe(true)
      }
      const timeline = await page.locator('.rg-video-timeline-dock').boundingBox()
      const editor = await page.locator('.f4-layout').boundingBox()
      expect(timeline.y).toBeGreaterThanOrEqual(editor.y + editor.height - 1)
      const dimensions = await page.evaluate(()=>({width:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth}))
      expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.width+1)
    })
  }
}
