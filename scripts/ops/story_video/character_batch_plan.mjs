import { CHARACTER_CATALOG } from '../../../frontend/src/features/longvideo/character-catalog.mjs'
import { appendFileSync } from 'node:fs'
import assert from 'node:assert/strict'

export function plan(selection, source) {
  if (!/^[0-9a-f]{40}$/.test(source)) throw Error('Source must be an immutable commit SHA')
  const ids = CHARACTER_CATALOG.map(c => c.id)
  if (ids.length !== 100 || new Set(ids).size !== 100 || ids.some(id => !/^[a-z][a-z0-9_]{0,47}$/.test(id))) throw Error('Invalid catalog')
  const requested = selection === 'all' ? ids : selection.split(',').map(s => s.trim())
  if (!requested.length || new Set(requested).size !== requested.length || requested.some(id => !ids.includes(id))) throw Error('Invalid selection')
  const selected = CHARACTER_CATALOG.filter(c => requested.includes(c.id))
  if (!selected.length || selected.some(c => !['human','cat','animal'].includes(c.kind))) throw Error('Invalid character selection')
  return {include: selected.map(({id,kind}) => ({id,kind}))}
}

if (process.argv.includes('--self-test')) {
  const sha = 'a'.repeat(40)
  assert.equal(plan('all',sha).include.length,100)
  assert.deepEqual(plan('raju',sha).include,[{id:'raju',kind:'human'}])
  assert.equal(plan('raju,maa',sha).include.length,2)
  assert.throws(()=>plan('raju,raju',sha))
  assert.throws(()=>plan('../raju',sha))
  assert.throws(()=>plan('all','main'))
  console.log('BATCH_PLAN_TESTS_OK')
} else {
  const source = process.env.ART_SOURCE_SHA || '54e43d4aa97fe6eb61b86d98b80b478e6cadc854'
  const matrix = plan(process.env.CHARACTER_SELECTION || 'raju',source)
  if (process.env.UPLOAD_CANDIDATES === 'true' && matrix.include.length > 5) throw Error('Candidate uploads limited to five selected characters per dispatch')
  appendFileSync(process.env.GITHUB_OUTPUT, 'matrix='+JSON.stringify(matrix)+'\nsource='+source+'\n')
}
