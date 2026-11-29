import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const requireFrontend = createRequire(new URL('../../frontend/package.json', import.meta.url))
const path = fileURLToPath(new URL('../../frontend/src/features/creative/Feature3KonvaEditor.jsx', import.meta.url))

test('unmounted Feature3 React Konva editor is valid JSX (without enabling dependencies)', async () => {
  // Vite is an already pinned frontend dev dependency. This is syntax-only
  // validation: it does not assert the optional Konva dependency is installed,
  // the UI is mounted, or pixel parity with the Pillow render pipeline.
  const { transformWithEsbuild } = await import(requireFrontend.resolve('vite'))
  const source = await readFile(path, 'utf8')
  const transformed = await transformWithEsbuild(source, path, { loader: 'jsx' })
  assert.ok(transformed.code.includes('Stage'))
  assert.ok(transformed.code.includes('Save private draft'))
  assert.ok(transformed.code.includes('Replace selected photo'))
})

test('isolated creation studio has responsive and approval-gated JSX', async () => {
  const { transformWithEsbuild } = await import(requireFrontend.resolve('vite'))
  const panelPath = fileURLToPath(new URL(
    '../../frontend/src/features/creative/Feature3StudioPanel.jsx', import.meta.url))
  const source = await readFile(panelPath, 'utf8')
  const compiled = await transformWithEsbuild(source, panelPath, { loader: 'jsx' })
  assert.ok(compiled.code.includes('Text-to-Poster'))
  assert.ok(compiled.code.includes('Image-to-Poster'))
  assert.ok(compiled.code.includes('Generate editable poster'))
  assert.ok(compiled.code.includes('Feature3CpuEditor'))
  assert.ok(source.includes('repeat(auto-fit,minmax(min(100%,180px),1fr))'))
  assert.ok(source.includes('approvedFeature3Inputs(approvedContent, context, brandKit)'))
  assert.ok(source.includes('approvedOffer: approved ? approved.offer_text : null'))
  assert.ok(source.includes('designContext === currentContext'))
})

test('zero-extra-dependency React CPU editor transforms without Konva import', async () => {
  const { transformWithEsbuild } = await import(requireFrontend.resolve('vite'))
  const editorPath = fileURLToPath(new URL(
    '../../frontend/src/features/creative/Feature3CpuEditor.jsx', import.meta.url))
  const code = await readFile(editorPath, 'utf8')
  const transformed = await transformWithEsbuild(code, editorPath, {loader:'jsx'})
  assert.ok(transformed.code.includes('Download day-bound editable JSON'))
  assert.ok(transformed.code.includes('Download local draft PNG (unreviewed)'))
  assert.ok(code.includes('decodeFeature3LocalBackup'))
  assert.ok(transformed.code.includes('Save private draft'))
  assert.ok(transformed.code.includes('Replace photo'))
  assert.ok(!code.includes("from 'react-konva'"))
  assert.ok(!code.includes('fetch('))
  assert.ok(code.includes('registered') || code.includes('authorized'))
})


test('advanced editor scope rejects stale imports after shop/day, rights, draft or disabled transitions', async () => {
  const { advanceEditorScope, isEditorScopeCurrent } = await import(
    '../../frontend/src/features/creative/feature3-editor-scope.mjs')
  const design = {}, imageMap = {}
  const initial = { contextKey: 'shop/campaign/day', design, imageMap, disabled: false }
  const snapshot = advanceEditorScope(null, initial)
  assert.equal(advanceEditorScope(snapshot, { ...initial }), snapshot)
  assert.equal(isEditorScopeCurrent(snapshot, snapshot, design), true)
  for (const patch of [{ contextKey: 'other/day' }, { imageMap: {} },
    { design: {} }, { disabled: true }]) {
    const changed = advanceEditorScope(snapshot, { ...initial, ...patch })
    assert.equal(isEditorScopeCurrent(snapshot, changed, design), false)
    const returned = advanceEditorScope(changed, initial)
    assert.equal(isEditorScopeCurrent(snapshot, returned, design), false)
  }
  assert.equal(isEditorScopeCurrent(snapshot, snapshot, {}), false)
  const disabled = advanceEditorScope(null, { ...initial, disabled: true })
  assert.equal(isEditorScopeCurrent(disabled, disabled, design), false)
  const unknown = advanceEditorScope(null, { ...initial, contextKey: '' })
  assert.equal(isEditorScopeCurrent(unknown, unknown, design), false)
})

test('advanced editor forwards disabled state and fences delayed file reads', async () => {
  const source = await readFile(path, 'utf8')
  const panel = await readFile(new URL(
    '../../frontend/src/features/creative/Feature3StudioPanel.jsx', import.meta.url), 'utf8')
  assert.match(panel, /<Feature3KonvaEditor[^>]*disabled=\{disabled\}/s)
  assert.match(source, /<fieldset disabled=\{disabled\}/)
  assert.match(source, /draggable: !disabled/)
  assert.match(source, /if \(scope\.current\.disabled\) return/)
  assert.match(source, /await file\.text\(\)\s*\n\s*if \(!stillCurrent\(snapshot\)\) return/)
  assert.match(source, /savingRef\.current \|\| !stillCurrent\(snapshot\)/)
})
