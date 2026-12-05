import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = name => readFileSync(new URL('../../frontend/src/' + name, import.meta.url), 'utf8')
const css = source('rg-design-system.css')

test('design system loads last, after the terminal theme', () => {
  const entry = source('main.jsx')
  assert.ok(entry.indexOf("import './rg-design-system.css'") > entry.indexOf("import './retail-terminal-theme.css'"))
})

test('design system is scoped to the signed-in shell and defines light and dark tokens', () => {
  assert.match(source('App.jsx'), /'shell retail-shell rg-ds'/)
  assert.match(css, /:root:root \.rg-ds\.retail-shell \{/)
  assert.match(css, /:root:root\[data-rg-theme="dark"\] \.rg-ds\.retail-shell \{/)
  for (const line of css.split('\n').filter(l => /^[:.a-z].*\{/.test(l) && !l.startsWith('@'))) {
    assert.ok(line.includes('.rg-ds'), 'unscoped rule: ' + line)
  }
  assert.doesNotMatch(css, /@import|url\(\s*['"]?https?:/)
})

test('buttons, cards and badges use theme tokens, not fixed white surfaces', () => {
  for (const file of ['components/ui/button.jsx', 'components/ui/card.jsx', 'components/ui/badge.jsx']) {
    assert.doesNotMatch(source(file), /bg-white|bg-emerald|text-emerald|border-slate/)
  }
  assert.match(source('components/ui/button.jsx'), /rg-btn--primary/)
  assert.match(css, /\.rg-btn--outline/)
  assert.match(css, /\.rg-btn--ghost/)
})

test('motion is disabled for reduced-motion users and touch targets grow on small screens', () => {
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)[\s\S]*animation-duration: \.01ms !important/)
  assert.match(css, /@media \(max-width: 900px\), \(pointer: coarse\)[\s\S]*min-height: 44px/)
})

test('home workspace tiles only link to existing routes', () => {
  const home = source('features/dashboard/DashboardOverview.jsx')
  const app = source('App.jsx')
  const targets = [...home.matchAll(/to: '([^']+)'/g)].map(m => m[1])
  // 3 "start here" cards + 7 tool tiles.
  assert.equal(targets.length, 10)
  for (const to of targets) assert.ok(app.includes(`path="${to}"`), to)
})

test('home speaks plain shop-owner language, not internal feature codes', () => {
  const home = source('features/dashboard/DashboardOverview.jsx')
  assert.doesNotMatch(home, /code: 'F\d'|Tenant-secured|RLS-protected|server-managed/)
  for (const to of ['/reel', '/guided', '/campaigns']) assert.match(home, new RegExp(`key: 'f\\d', to: '${to}'`))
})
