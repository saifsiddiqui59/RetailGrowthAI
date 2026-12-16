import test from 'node:test'
import assert from 'node:assert/strict'
import { CHARACTER_CATALOG } from '../../frontend/src/features/longvideo/character-catalog.mjs'
import { artworkLabel, findCharacter, inspectCast, normalizeCharacterName, searchCharacters } from '../../frontend/src/features/longvideo/character-availability.mjs'

test('exactly 100 unique original profiles; original art IDs retained', () => {
  assert.equal(CHARACTER_CATALOG.length, 100)
  assert.equal(new Set(CHARACTER_CATALOG.map(c => c.id)).size, 100)
  for (const id of ['raju','meera','maa','baba','dadi','teacher_sunita','sarpanch','lalu','wolf','sheep','cow','dog']) assert.ok(findCharacter(id))
  for (const c of CHARACTER_CATALOG) {
    assert.ok(c.name && c.name_hi && c.role && c.description && c.personality)
    assert.equal(findCharacter(c.id)?.id, c.id)
    assert.equal(findCharacter(c.name)?.id, c.id)
    assert.equal(findCharacter(c.name_hi)?.id, c.id)
    assert.ok(c.artwork.missing_parts.length)
    assert.ok(['planned','partial_candidate'].includes(c.artwork.status))
  }
})
test('English, Hindi, stable IDs and aliases match exact names, not fragments', () => {
  assert.equal(findCharacter(' RAJU ').id, 'raju')
  assert.equal(findCharacter('राजू').id, 'raju')
  assert.equal(findCharacter('teacher-sunita').id, 'teacher_sunita')
  assert.equal(findCharacter('कुत्ता').id, 'dog')
  assert.equal(findCharacter('raj'), null)
  assert.equal(findCharacter(null), null)
  assert.equal(normalizeCharacterName({}), '')
  assert.ok(searchCharacters('teacher').some(c => c.id === 'teacher_sunita'))
  assert.equal(searchCharacters('').length, 100)
  assert.deepEqual(searchCharacters('not_a_real_character_234'), [])
})
test('Raju storage receipt is partial, never custom render-ready', () => {
  const profile = findCharacter('Raju')
  assert.deepEqual(profile.artwork.verified_parts, ['sheet','face'])
  assert.deepEqual(profile.artwork.missing_parts, ['poses'])
  assert.equal(profile.artwork.receipt, '49641972988')
  assert.match(artworkLabel(profile), /not rig-approved/)
  const [row] = inspectCast({ sheru: { name:'राजू', appearance:{species:'human'}, customReady:true } })
  assert.equal(row.profile.id, 'raju')
  assert.equal(row.renderer, 'generic_supported')
  assert.equal(row.speciesMatch, true)
  assert.equal(row.customReady, false)
})
test('actor slot is not identity; unsupported species and missing profiles stay honest', () => {
  const rows = inspectCast({
    sheru:{name:'New character',appearance:{species:'human'}},
    mishti:{name:'Meera',appearance:{species:'cat'}},
    chiku:{name:'Wolf',appearance:{species:'wolf'}},
    grey:{name:'Maa'}, narrator:{name:'Narrator'}
  })
  assert.equal(rows.length,4)
  assert.equal(rows[0].profile,null)
  assert.equal(rows[0].renderer,'generic_supported')
  assert.equal(rows[1].speciesMatch,false)
  assert.equal(rows[2].renderer,'unverified')
  assert.equal(rows[3].renderer,'unverified')
  assert.ok(rows.every(r => !r.customReady))
  assert.deepEqual(inspectCast(null),[])
  assert.deepEqual(inspectCast([]),[])
})
