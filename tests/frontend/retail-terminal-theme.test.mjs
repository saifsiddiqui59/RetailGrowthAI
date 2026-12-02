import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = name => readFileSync(new URL('../../frontend/src/' + name, import.meta.url), 'utf8')
const theme = source('retail-terminal-theme.css')

test('terminal theme loads after the existing styles and retains the saved theme selector', () => {
  const entry = source('main.jsx')
  assert.ok(entry.indexOf("import './styles.css'") >= 0)
  assert.ok(entry.indexOf("import './retail-terminal-theme.css'") > entry.indexOf("import './styles.css'"))
  assert.match(theme, /:root\[data-rg-theme="dark"\]/)
  assert.match(theme, /--rg-terminal-bg:#101010/)
  assert.match(theme, /--rg-terminal-amber:#ff9700/)
})

test('all seven workspace scopes target existing feature surfaces', () => {
  for (const selector of ['.overview', '.platform-page', '.feature2-trends', '.rg-creative', '.f4-studio', '.f5-premium-motion', '[data-rg-workspace="publishing"]', '.rgai-f7-review']) {
    assert.ok(theme.includes(selector), selector)
  }
  assert.match(source('App.jsx'), /data-rg-workspace=\{/)
})

test('new styling respects reduced motion and contains no remote asset imports', () => {
  assert.match(theme, /@media\s*\(prefers-reduced-motion:reduce\)/)
  assert.match(theme, /transition:none!important/)
  assert.doesNotMatch(theme, /@import|url\(/i)
})
