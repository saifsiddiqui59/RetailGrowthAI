import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  CAST, DEFAULT_OPTIONS, PRODUCT_TYPES, autoOptions, canCancel, clearFormDraft, formDraft, loadFormDraft, saveFormDraft, PART_WORD_LIMIT, autoCast, draftBlockers, cleanOptions, isStory, storyScenes, createLongVideoApi, editsFrom, estimate, longVideoError,
  partWords, statusText, draftFailureMessage, videoQuote, withEdits,
} from '../../frontend/src/features/longvideo/long-video-api.mjs'

const ORIGIN = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const SHOP = '9c000000-0000-4000-8000-000000000001'
const P1 = '9c200000-0000-4000-8000-000000000001'
const P2 = '9c200000-0000-4000-8000-000000000002'
const VID = '9c500000-0000-4000-8000-000000000001'
const REEL = '9c300000-0000-4000-8000-000000000001'
const QUOTE = { metered: true, total: 39, balance: 1000, steps: [
  { operation: 'prompt', credits: 2 }, { operation: 'campaign_copy', credits: 2 },
  { operation: 'voiceover', credits: 5 }, { operation: 'feature4_cpu_render', credits: 30 }] }

function fake(responses) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, body: JSON.parse(init.body), init })
    const r = responses.shift()
    return { ok: r.status < 300, status: r.status, text: async () => JSON.stringify(r.body) }
  }
  return { calls, api: createLongVideoApi({ origin: ORIGIN, publishableKey: 'sb_publishable_x', tokenProvider: async () => 'jwt', fetchImpl }) }
}

test('minutes slider: any whole minute 1-15, scenes and credits per 30-second part', () => {
  assert.deepEqual([estimate(0).minutes, estimate(7.4).minutes, estimate(40).minutes], [1, 7, 15])
  const e = estimate(3)
  assert.equal(e.seconds, 180); assert.equal(e.parts, 6); assert.ok(e.scenesLow >= 40 && e.scenesHigh <= 60)
  // prompt once (2) + (2 + 5 + 30) per part
  assert.equal(videoQuote(QUOTE, 3).total, 2 + 37 * 6)
  assert.equal(videoQuote({ ...QUOTE, balance: 50 }, 2).enough, false)
})

test('only known tick-box options leave the browser', () => {
  const o = cleanOptions({ video_type: 'hack', audience: ['women', 'women', 'robots'], mood: 'fun', style: 'neon',
    language: 'klingon', captions: false, music: true, notes: ' free\u0000 alteration ', allow_gpu: true })
  assert.deepEqual(o, { video_type: DEFAULT_OPTIONS.video_type, audience: ['women'], mood: 'fun', style: 'auto',
    language: 'english', captions: false, music: true, notes: 'free alteration' })
  assert.equal('notes' in cleanOptions({}), false)
})

test('script request: photos, minutes and options go to the draft RPC only', async () => {
  const { calls, api } = fake([{ status: 200, body: VID }])
  const id = await api.draft(SHOP, { photos: [P1, P2], line: ' Silk  sarees ', voice: 'male', minutes: 7,
    options: { language: 'hinglish', audience: ['women'] } })
  assert.equal(id, VID)
  assert.equal(calls[0].url, ORIGIN + '/rest/v1/rpc/long_video_draft')
  assert.equal(calls[0].body.p_seconds, 420)
  assert.equal(calls[0].body.p_line, 'Silk sarees')
  assert.equal(calls[0].body.p_options.language, 'hinglish')
  assert.equal(calls[0].init.redirect, 'error')
  await assert.rejects(api.draft(SHOP, { photos: [P1], line: 'ok video', minutes: 16 }), /1 to 15/)
  await assert.rejects(api.draft(SHOP, { photos: [P1, P1], line: 'ok video', minutes: 2 }), /1 to 20/)
  await assert.rejects(api.draft(SHOP, { photos: [], line: 'ok video', minutes: 2 }), /1 to 20/)
  assert.equal(calls.length, 1)
})

test('edits send only changed lines, checked like the server', () => {
  const script = { parts: [{ cta: 'Keep watching', lines: [{ say: 'Hello friends', caption: 'Hello' }, { say: 'Look here', caption: 'Look' }] }] }
  const draft = { '0:0': { say: 'Hello friends' }, '0:1': { say: '  My   own words ' }, '5:0': { say: 'ghost line' } }
  assert.deepEqual(editsFrom(script, draft), [{ part: 0, line: 1, say: 'My own words', caption: 'Look' }])
  assert.throws(() => editsFrom(script, { '0:0': { say: 'x' } }), /at least 3/)
  assert.equal(withEdits(script, draft).parts[0].lines[1].say, '  My   own words ')
  assert.equal(partWords(script.parts[0]), 6)
  assert.ok(PART_WORD_LIMIT <= 110)
})

test('rewrite, edit and approve call their own RPCs', async () => {
  const { calls, api } = fake([{ status: 200, body: { saved: 1 } }, { status: 200, body: { status: 'QUEUED' } }, { status: 200, body: REEL }])
  await api.edit(VID, [{ part: 0, line: 0, say: 'abc', caption: '' }])
  await api.revise(VID, 'Make it funnier')
  assert.equal(await api.approve(VID), REEL)
  assert.deepEqual(calls.map(c => c.url.split('/').pop()), ['long_video_edit', 'long_video_revise', 'long_video_approve'])
  await assert.rejects(api.revise(VID, 'no'), /3 to 500/)
  await assert.rejects(api.approve('nope'), /Invalid script/)
})

test('list is verified and statuses read plainly', async () => {
  const row = { id: VID, status: 'APPROVED', reel: { id: REEL, status: 'RUNNING' } }
  const { api } = fake([{ status: 200, body: [row] }, { status: 200, body: [{ id: 'x', status: 'READY' }] }])
  assert.equal((await api.list(SHOP))[0].id, VID)
  await assert.rejects(api.list(SHOP), /could not be verified/)
  assert.match(statusText({ status: 'READY' }), /change anything/)
  assert.match(statusText({ status: 'READY', error_code: 'SCRIPT_FAILED' }), /earlier script/)
  assert.match(statusText(row), /Making your video/)
  assert.match(longVideoError(new Error('no rewrites left')), /No rewrites left/)
  assert.match(longVideoError(new Error('a script is already being written')), /already being written/)
})

test('Long video tab is routed, in the nav and never offers GPU', () => {
  const app = readFileSync(new URL('../../frontend/src/App.jsx', import.meta.url), 'utf8')
  assert.match(app, /path="\/long-video" element={<LongVideo \/>}/)
  assert.match(app, /to: '\/long-video', label: 'Long video'/)
  const page = readFileSync(new URL('../../frontend/src/features/longvideo/LongVideo.jsx', import.meta.url), 'utf8')
  assert.doesNotMatch(page, /GPU|motion/i)
  assert.match(page, /type="range"/)
  assert.match(page, /Looks good, make my video/)
})

test('cartoon story: Hindi only, 2-9 known characters, no style library', () => {
  const o = cleanOptions({ video_type: 'cartoon_story', cast: ['sheru', 'sheru', 'dragon', 'mishti'], language: 'english',
    style: 'festive_glow', audience: ['families'] })
  assert.deepEqual(o.cast, ['sheru', 'mishti'])
  assert.equal(o.language, 'hindi')
  assert.equal(o.style, 'auto')
  assert.deepEqual(cleanOptions({ video_type: 'cartoon_story', cast: ['sheru'] }).cast, ['sheru', 'mishti', 'chiku'])
  // Hindi and a cast never go with a product video.
  const p = cleanOptions({ video_type: 'offer_sale', cast: ['sheru', 'mishti'], language: 'hindi' })
  assert.equal('cast' in p, false)
  assert.equal(p.language, 'english')
  assert.equal(CAST.length, 9)
  assert.equal(storyScenes(1), 1)
  assert.equal(storyScenes(10), 9)
  assert.equal(storyScenes(15), 13)
})

test('cartoon story edits send the spoken Hindi line only', () => {
  const script = { kind: 'story', cast: { sheru: { name: 'शेरू' } }, parts: [{ title: 'मुलाकात', lines: [
    { speaker: 'sheru', say: 'अरे मिष्टी, कैसी हो?' }, { speaker: 'mishti', say: '', action: 'blushes' }] }] }
  assert.equal(isStory(script), true)
  assert.deepEqual(editsFrom(script, { '0:0': { say: 'अरे मिष्टी, आज बहुत सुंदर लग रही हो!' } }),
    [{ part: 0, line: 0, say: 'अरे मिष्टी, आज बहुत सुंदर लग रही हो!', caption: '' }])
  assert.deepEqual(editsFrom(script, { '0:0': { say: 'अरे मिष्टी, कैसी हो?' } }), [])
})

test('automatic casting uses supported characters and needs no manual selection', async () => {
  assert.deepEqual(autoCast({ audience: ['wedding_shoppers'] }), ['sheru', 'mishti', 'aunty'])
  assert.deepEqual(autoCast({ mood: 'premium' }), ['tux', 'mishti', 'sheru'])
  assert.deepEqual(autoCast({}, 'New school toys'), ['chiku', 'fluffy', 'mishti'])
  for (const mood of ['fun', 'emotional', 'premium', 'energetic', 'calm']) {
    const cast = autoCast({ mood })
    assert.ok(cast.length >= 2 && cast.length <= 9)
    assert.equal(new Set(cast).size, cast.length)
    assert.ok(cast.every(id => CAST.some(character => character.id === id)))
  }
  const { calls, api } = fake([{ status: 200, body: VID }])
  await api.draft(SHOP, { photos: [P1], line: 'A wedding offer', minutes: 3,
    options: { video_type: 'cartoon_story' } })
  assert.deepEqual(calls[0].body.p_options.cast, ['sheru', 'mishti', 'aunty'])
  assert.equal(calls[0].body.p_options.language, 'hindi')
  assert.equal(calls.length, 1)
})

test('write button explains every unmet prerequisite and never requires manual casting', () => {
  const valid = { api: {}, shopId: SHOP, picked: [P1], line: 'Wedding story' }
  assert.deepEqual(draftBlockers(valid), [])
  assert.match(draftBlockers({ ...valid, api: null })[0], /not configured/)
  assert.match(draftBlockers({ ...valid, picked: [] })[0], /step 2/)
  assert.match(draftBlockers({ ...valid, line: ' ' })[0], /step 2/)
  assert.match(draftBlockers({ ...valid, pending: { id: VID } })[0], /already in progress/)
  assert.match(draftBlockers({ ...valid, busy: true })[0], /Submitting/)
  const page = readFileSync(new URL('../../frontend/src/features/longvideo/LongVideo.jsx', import.meta.url), 'utf8')
  assert.doesNotMatch(page, /toggleCast|Tick at least .*characters/)
  assert.match(page, /Characters, their personalities, looks and voices .* are chosen automatically/)
  assert.match(page, /Script requirements/)
  assert.match(page, /Submitting script/)
  assert.match(page, /Refresh script status/)
})

test('unavailable RPC and expired authentication have explicit feedback', () => {
  assert.match(longVideoError(new Error('Could not find the function public.long_video_draft')), /unavailable/)
  assert.match(longVideoError(new Error('JWT expired')), /session expired/)
  assert.match(longVideoError(new Error('Failed to fetch')), /could not be confirmed/)
})


test('custom story mode is visible before the brief and keeps the supported RPC type', async () => {
  const apiSource = readFileSync(new URL('../../frontend/src/features/longvideo/long-video-api.mjs', import.meta.url), 'utf8')
  assert.match(apiSource, /Custom Story \(AI Creative Director\)/)
  assert.doesNotMatch(apiSource, /Talking cartoon cats/)
  const page = readFileSync(new URL('../../frontend/src/features/longvideo/LongVideo.jsx', import.meta.url), 'utf8')
  assert.ok(page.indexOf('1. What do you want to make?') < page.indexOf("'Your story idea'"))
  assert.match(page, /Your story idea/)
  assert.match(page, /No photo or shop card is needed/)
  const { calls, api } = fake([{ status: 200, body: VID }])
  const line = 'A traveller learns to accept an unexpected farewell.'
  await api.draft(SHOP, { photos: [P1], line, minutes: 3, options: { video_type: 'cartoon_story' } })
  assert.equal(calls[0].body.p_options.video_type, 'cartoon_story')
  assert.equal(calls[0].body.p_line, line)
})


test('standalone stories preserve detailed briefs, use no photo and allow up to nine actor slots', async () => {
  const { calls, api } = fake([{ status: 200, body: true }, { status: 200, body: VID }])
  assert.equal(await api.standaloneAvailable(), true)
  const line = 'A schoolboy often lies and mocks classmates. '.repeat(15) + 'He apologizes and learns honesty.'
  await api.draft(SHOP, { photos: [], line, minutes: 5, options: { video_type: 'cartoon_story' } })
  assert.deepEqual(calls[1].body.p_photos, [])
  assert.equal(calls[1].body.p_line, line)
  assert.equal(calls[1].body.p_options.cast.length, 9)
  const valid = { api: {}, shopId: SHOP, picked: [], line, story: true, standalone: true }
  assert.deepEqual(draftBlockers(valid), [])
  assert.match(draftBlockers({ ...valid, standalone: false })[0], /not yet available/)
  assert.match(draftBlockers({ ...valid, story: false })[0], /uploaded photos/)
  const missing = fake([{ status: 404, body: { message: 'missing RPC' } }])
  assert.equal(await missing.api.standaloneAvailable(), false)
})

test('specific writer failure categories are human-readable, unknown codes are not echoed',()=>{
  assert.match(draftFailureMessage('STORY_QUALITY_REJECTED_DIALOGUE'), /natural Hindi/)
  assert.match(draftFailureMessage('STORY_BUDGET_EXCEEDED'), /cost limit/)
  assert.match(draftFailureMessage('STORY_QUALITY_REJECTED'), /before specific reasons were recorded/)
  assert.match(statusText({status:'READY',error_code:'STORY_QUALITY_REJECTED_DIALOGUE'}), /earlier script/)
  assert.equal(draftFailureMessage('toString'), 'This attempt could not be completed.')
})

test('rewrite hint says why Rewrite script cannot be tapped yet', async () => {
  const { rewriteHint } = await import('../../frontend/src/features/longvideo/long-video-api.mjs')
  assert.match(rewriteHint({ rewrites_left: 1 }, ''), /first type what to change/)
  assert.match(rewriteHint({ rewrites_left: 0 }, 'make it funnier'), /No rewrites left/)
  assert.equal(rewriteHint({ rewrites_left: 2 }, 'make it funnier'), '')
  assert.equal(rewriteHint(null, ''), '')
})

test('manual story mode: control option, plan detection and bounded plan edits', async () => {
  const m = await import('../../frontend/src/features/longvideo/long-video-api.mjs')
  const story = m.cleanOptions({ video_type: 'cartoon_story', cast: ['sheru', 'mishti'], control: 'manual' }, 'A school story')
  assert.equal(story.control, 'manual')
  assert.equal(m.cleanOptions({ video_type: 'cartoon_story', cast: ['sheru', 'mishti'] }, 'x').control, undefined)
  assert.equal(m.cleanOptions({ video_type: 'product_showcase', control: 'manual' }).control, undefined)
  const plan = { kind: 'story', stage: 'plan', cast: { sheru: { name: 'आरव' }, mishti: { name: 'नीता' } },
    parts: [{ summary: 'He lies.' }, { summary: 'She tells a story.' }] }
  assert.ok(m.isPlan(plan))
  assert.ok(!m.isPlan({ kind: 'story', parts: [] }))
  assert.match(m.statusText({ status: 'READY', script: plan }), /story plan is ready/)
  const edits = m.planEdits(plan, {
    characters: { sheru: { name: ' कबीर ', voice_type: 'boy', sheet: { speech: 'fast slang', flaw: '' } },
                  ghost: { name: 'x' }, mishti: { voice_type: 'robot' } },
    scenes: { 1: 'She tells the shepherd story.' } })
  assert.deepEqual(edits.characters, { sheru: { name: 'कबीर', voice_type: 'boy', sheet: { speech: 'fast slang' } } })
  assert.deepEqual(edits.scenes, [{ summary: '' }, { summary: 'She tells the shepherd story.' }])
  assert.deepEqual(m.planEdits(plan, {}), {})
  assert.match(m.longVideoError(new Error('write the dialogue before making the video')), /Write the dialogue/)
})


function memoryStorage() {
  const data = new Map()
  return { data, getItem: k => data.has(k) ? data.get(k) : null, setItem: (k, v) => data.set(k, String(v)), removeItem: k => data.delete(k) }
}

test('unfinished form is saved per business on this device and restored safely', () => {
  const store = memoryStorage()
  const form = { line: 'A boy who lies learns honesty', picked: [P1, 'not-a-uuid'], minutes: 40, voice: 'male', detail: 'manual',
    options: { video_type: 'cartoon_story', audience: ['kids', 'nope'], mood: 'evil', notes: 'x'.repeat(400) } }
  assert.equal(saveFormDraft(store, SHOP, form), true)
  const back = loadFormDraft(store, SHOP)
  assert.equal(back.line, form.line)
  assert.deepEqual(back.picked, [P1])
  assert.equal(back.minutes, 15)
  assert.equal(back.voice, 'male')
  assert.equal(back.detail, 'manual')
  assert.equal(back.options.video_type, 'cartoon_story')
  assert.equal(back.options.mood, DEFAULT_OPTIONS.mood)
  assert.equal(back.options.notes.length, 300)
  assert.ok(!back.options.audience.includes('nope'))
  assert.equal(loadFormDraft(store, P2), null)
  // Clearing the idea removes the stored draft instead of keeping a stale one.
  assert.equal(saveFormDraft(store, SHOP, { ...form, line: '', picked: [] }), false)
  assert.equal(loadFormDraft(store, SHOP), null)
  store.setItem('rg-long-video-draft:' + SHOP, '{broken')
  assert.equal(loadFormDraft(store, SHOP), null)
  saveFormDraft(store, SHOP, form); clearFormDraft(store, SHOP)
  assert.equal(store.data.size, 0)
  assert.equal(formDraft(null), null)
  assert.equal(saveFormDraft(null, SHOP, form), false)
})

test('automatic mode sends only the video type; manual choices live behind the Manual switch', () => {
  const auto = autoOptions({ video_type: 'cartoon_story', mood: 'emotional', audience: ['kids'], notes: 'secret', control: 'manual' })
  assert.deepEqual(auto, { ...DEFAULT_OPTIONS, video_type: 'cartoon_story' })
  assert.equal(autoOptions({ video_type: 'bogus' }).video_type, DEFAULT_OPTIONS.video_type)
  assert.ok(PRODUCT_TYPES.length > 0 && PRODUCT_TYPES.every(x => x.id !== 'cartoon_story'))
  const page = readFileSync(new URL('../../frontend/src/features/longvideo/LongVideo.jsx', import.meta.url), 'utf8')
  assert.match(page, /Automatic \(recommended\)/)
  assert.match(page, /detail === 'manual' && <div className="rg-long-video-manual">/)
  assert.match(page, /Save as draft/)
  assert.match(page, /clearFormDraft\(storage, shopId\); setRestored\(false\)/)
  assert.match(page, /<summary><strong>More tools/)
})

test('the 3D look is offered only where the server allows it, and is saved before approval', async () => {
  const { calls, api } = fake([{ status: 200, body: ['3d', '2d'] }, { status: 200, body: '3d' }, { status: 200, body: '2d' },
    { status: 404, body: {} }, { status: 200, body: ['hologram'] }])
  assert.deepEqual(await api.looks(SHOP), ['3d', '2d'])
  await api.setLook(VID, '3d')
  assert.deepEqual(calls[1].body, { p_video: VID, p_look: '3d' })
  await assert.rejects(api.setLook(VID, '3d'), /not confirmed/)
  assert.deepEqual(await api.looks(SHOP), ['2d'])
  assert.deepEqual(await api.looks(SHOP), ['2d'])
  const page = readFileSync(new URL('../../frontend/src/features/longvideo/LongVideo.jsx', import.meta.url), 'utf8')
  assert.match(page, /await api\.setLook\(ready\.id, chosenLook\); await api\.approve\(ready\.id\)/)
})

test('Cancel stops running steps only, and is confirmed by the server', async () => {
  assert.equal(canCancel({ status: 'QUEUED' }), true)
  assert.equal(canCancel({ status: 'WRITING', script: {} }), true)
  assert.equal(canCancel({ status: 'APPROVED', reel: { status: 'RUNNING' } }), true)
  assert.equal(canCancel({ status: 'APPROVED', reel: { status: 'SUCCEEDED' } }), false)
  assert.equal(canCancel({ status: 'READY' }), false)
  assert.equal(canCancel(null), false)
  const { calls, api } = fake([{ status: 200, body: true }, { status: 200, body: { cancelled: true, kept_script: true } },
    { status: 200, body: { cancelled: false } }])
  assert.equal(await api.cancelAvailable(), true)
  assert.equal((await api.cancel(VID)).kept_script, true)
  assert.equal(calls[1].url.endsWith('/rpc/long_video_cancel'), true)
  assert.deepEqual(calls[1].body, { p_video: VID })
  await assert.rejects(api.cancel(VID), /not confirmed/)
  await assert.rejects(api.cancel('nope'))
  assert.match(draftFailureMessage('CANCELLED_BY_USER'), /cancelled/)
  const page = readFileSync(new URL('../../frontend/src/features/longvideo/LongVideo.jsx', import.meta.url), 'utf8')
  assert.match(page, /keeps running on our server/)
  assert.match(page, /Yes, cancel/)
  assert.match(page, /Keep going/)
})

test('listing wakes the worker once per waiting item, and a failed wake never breaks the list', async () => {
  const row = (status, reel = null) => ({ id: VID, status, length_seconds: 60, script: null, reel })
  let rows = [row('QUEUED')]
  const wakes = []
  const api = createLongVideoApi({ origin: ORIGIN, publishableKey: 'k', tokenProvider: async () => 'jwt', fetchImpl: async (url, init) => {
    if (url.includes('/functions/v1/')) { wakes.push({ url, init }); throw new Error('network') }
    return { ok: true, status: 200, text: async () => JSON.stringify(rows) }
  } })
  const tick = () => new Promise(r => setTimeout(r, 0))
  assert.equal((await api.list(SHOP)).length, 1); await tick()
  await api.list(SHOP); await tick()
  assert.equal(wakes.length, 1)
  assert.equal(wakes[0].url, ORIGIN + '/functions/v1/ad-reel-link?shop_id=' + SHOP)
  assert.equal(wakes[0].init.method, 'POST')
  rows = [row('WRITING')]; await api.list(SHOP); await tick()
  assert.equal(wakes.length, 1)
  rows = [row('APPROVED', { id: REEL, status: 'QUEUED' })]; await api.list(SHOP); await tick()
  assert.equal(wakes.length, 2)
})
