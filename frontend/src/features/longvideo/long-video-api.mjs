import { validateProgress } from '../../components/job-progress.mjs'
// Long video tab (owner 2026-12-08): the same one-click ad reel pipeline on
// CPU, 1 to 15 minutes. The Creative Director writes the whole script first
// (free); the retailer reads it, edits lines or asks for a rewrite, and only
// an approval queues the video and reserves its credits. Every call is a
// database RPC that re-checks the caller's shop role; the worker re-validates
// every edited line before it is voiced.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

export const LONG_VIDEO_MIN_MINUTES = 1
export const LONG_VIDEO_MAX_MINUTES = 15
export const LONG_VIDEO_MAX_PHOTOS = 20
export const STORY_BRIEF_MAX = 2000
export const LONG_VIDEO_REWRITES = 3
export const LINE_MAX = 180
export const CAPTION_MAX = 34
// Words a 30-second part can hold when it is voiced (the worker refuses more).
export const PART_WORD_LIMIT = 100
const WAKE_AGAIN_MS = 3 * 60000
const WAKE_RETRY_MS = 30000

// The tick-box options. Values must match retail_private.long_video_options_ok.
export const VIDEO_TYPES = Object.freeze([
  { id: 'product_showcase', label: 'Product showcase', hint: 'Every detail of your piece' },
  { id: 'offer_sale', label: 'Offer / sale', hint: 'Leads with the offer you write' },
  { id: 'festival_special', label: 'Festival special', hint: 'Festive mood and gifting' },
  { id: 'style_guide', label: 'Style guide / lookbook', hint: 'Ways and occasions to wear it' },
  { id: 'how_to_wear', label: 'How-to-wear tips', hint: 'Draping, pairing and fit tips' },
  { id: 'shop_story', label: 'My shop story', hint: 'Why customers love your shop' },
  { id: 'cartoon_story', label: 'Custom Story (AI Creative Director)', hint: 'Your own plot, human or cat characters, Hindi animation' },
])
export const STORY_TYPE = 'cartoon_story'
// Cartoon story characters (story renderer library). Values must match the database.
export const CAST = Object.freeze([
  { id: 'sheru', label: 'Sheru (शेरू)', hint: 'Hero tomcat in glasses' },
  { id: 'mishti', label: 'Mishti (मिष्टी)', hint: 'Heroine with a pink bow' },
  { id: 'chiku', label: 'Chiku (चीकू)', hint: 'Cheeky little friend' },
  { id: 'grey', label: 'Tiger (टाइगर)', hint: 'Street gang leader' },
  { id: 'black', label: 'Kalu (कालू)', hint: 'Gang member, gold chain' },
  { id: 'tux', label: 'Don (डॉन)', hint: 'Cool cat in sunglasses' },
  { id: 'fluffy', label: 'Bhalu (भालू)', hint: 'Big soft gang member' },
  { id: 'aunty', label: 'Aunty (आंटी)', hint: 'Nosy neighbour' },
  { id: 'host', label: 'Host (होस्ट)', hint: 'Stage show host' },
])
export const DEFAULT_CAST = Object.freeze(['sheru', 'mishti', 'chiku'])
export const CAST_MIN = 2
export const CAST_MAX = 9
export const AUDIENCES = Object.freeze([
  { id: 'women', label: 'Women' }, { id: 'men', label: 'Men' }, { id: 'young_adults', label: 'Young adults (18-25)' },
  { id: 'families', label: 'Families' }, { id: 'wedding_shoppers', label: 'Wedding & festive shoppers' },
  { id: 'office_wear', label: 'Office-goers' }, { id: 'kids_parents', label: 'Parents buying for kids' },
])
export const MOODS = Object.freeze([
  { id: 'fun', label: 'Fun' }, { id: 'emotional', label: 'Warm & emotional' }, { id: 'premium', label: 'Premium' },
  { id: 'energetic', label: 'Energetic' }, { id: 'calm', label: 'Calm & friendly' },
])
// Creative Director style library (ai_agents.feature2_creative_plan_v2.STYLES).
export const STYLES = Object.freeze([
  { id: 'auto', label: 'Let the director choose' },
  { id: 'festive_glow', label: 'Festive glow' }, { id: 'luxury_editorial', label: 'Luxury editorial' },
  { id: 'bridal_cinematic', label: 'Bridal cinematic' }, { id: 'everyday_clean', label: 'Clean everyday' },
  { id: 'bold_sale', label: 'Bold showcase' }, { id: 'street_trend', label: 'Street / trendy' },
  { id: 'kids_playful', label: 'Kids playful' },
])
export const LANGUAGES = Object.freeze([
  { id: 'english', label: 'English' },
  { id: 'hinglish', label: 'Hinglish (Hindi in English letters)' },
])
export const LOOKS = Object.freeze([{ id: '3d', label: '3D cartoon (new)' }, { id: '2d', label: '2D cartoon' }])

export const DEFAULT_OPTIONS = Object.freeze({
  video_type: 'product_showcase', audience: [], mood: 'fun', style: 'auto', language: 'english',
  captions: true, music: true, notes: '',
})

const ids = list => new Set(list.map(x => x.id))
const TYPE_IDS = ids(VIDEO_TYPES)
const AUD_IDS = ids(AUDIENCES)
const MOOD_IDS = ids(MOODS)
const STYLE_IDS = ids(STYLES)
const LANG_IDS = ids(LANGUAGES)
const CAST_IDS = ids(CAST)

export const isStory = script => script?.kind === 'story'
// Manual story mode: the plan (characters, voices, plot) comes before any dialogue.
export const isPlan = script => isStory(script) && script?.stage === 'plan'
export const CONTROLS = Object.freeze([
  { id: 'auto', label: 'Automatic: the director picks the characters, voices and plot and writes the whole story' },
  { id: 'manual', label: 'Manual: show me the characters, voices and plot first so I can change them' },
])
// Same values as creative_director_story.APPEARANCE_VALUES["voice_type"].
export const VOICE_TYPES = Object.freeze([
  { id: 'boy', label: 'Boy (child)' }, { id: 'girl', label: 'Girl (child)' },
  { id: 'teen_boy', label: 'Teen boy' }, { id: 'teen_girl', label: 'Teen girl' },
  { id: 'man', label: 'Man' }, { id: 'man_deep', label: 'Man, deep voice' },
  { id: 'woman', label: 'Woman' }, { id: 'woman_warm', label: 'Woman, warm voice' },
  { id: 'old_man', label: 'Older man' }, { id: 'old_woman', label: 'Older woman' },
])
export const SHEET_FIELDS = Object.freeze([
  { id: 'personality', label: 'Personality' }, { id: 'want', label: 'Wants' },
  { id: 'flaw', label: 'Flaw' }, { id: 'speech', label: 'How they talk' }, { id: 'arc', label: 'How they change' },
])
const VOICE_IDS = new Set(VOICE_TYPES.map(x => x.id))
export const SHEET_MAX = 160

/** Manual plan edits -> the bounded object long_video_plan_save accepts. */
export function planEdits(script, edits = {}) {
  const out = {}
  const characters = {}
  for (const [slot, e] of Object.entries(edits.characters || {})) {
    if (!script?.cast?.[slot] || !e) continue
    const c = {}
    const name = clean(e.name, 40)
    if (name) c.name = name
    const role = clean(e.role, 200)
    if (role) c.role = role
    if (VOICE_IDS.has(e.voice_type)) c.voice_type = e.voice_type
    const sheet = {}
    for (const f of SHEET_FIELDS) { const v = clean(e.sheet?.[f.id], SHEET_MAX); if (v) sheet[f.id] = v }
    if (Object.keys(sheet).length) c.sheet = sheet
    if (Object.keys(c).length) characters[slot] = c
  }
  if (Object.keys(characters).length) out.characters = characters
  const parts = Array.isArray(script?.parts) ? script.parts : []
  if (Object.keys(edits.scenes || {}).length) {
    out.scenes = parts.slice(0, 16).map((p, i) => ({ summary: clean(edits.scenes[i] ?? '', 400) }))
  }
  return out
}

export function clean(text, max = 300) {
  return String(text ?? '').replace(/[\u0000-\u001f\u007f]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, max)
}

// Only known options leave the browser (the database refuses anything else).
// Select a supported cast from the brief and the director's options. This is a
// deterministic, zero-cost casting policy; the story writer writes their dialogue.
export function autoCast(o = {}, brief = '') {
  const text = (clean(brief) + ' ' + clean(o.notes)).toLowerCase()
  const audience = Array.isArray(o.audience) ? o.audience : []
  if (/\b(stage|host|show|competition|contest)\b/.test(text)) return ['host', 'sheru', 'mishti']
  if (audience.includes('kids_parents') || /\b(kids|children|school|toys)\b/.test(text)) return ['chiku', 'fluffy', 'mishti']
  if (audience.includes('wedding_shoppers') || /\b(wedding|bridal|marriage|shaadi)\b/.test(text)) return ['sheru', 'mishti', 'aunty']
  if (o.mood === 'emotional' || audience.includes('families')) return ['sheru', 'mishti', 'fluffy']
  if (o.mood === 'premium') return ['tux', 'mishti', 'sheru']
  if (o.mood === 'energetic' || audience.includes('young_adults')) return ['chiku', 'tux', 'grey']
  if (audience.includes('men') || audience.includes('office_wear')) return ['sheru', 'tux', 'chiku']
  return [...DEFAULT_CAST]
}

export function draftBlockers({ api, shopId, picked, line, writing, busy, pending, story = false, standalone = false }) {
  const reasons = []
  if (!api) reasons.push('Script service is not configured in this build.')
  if (!shopId) reasons.push('Choose an accessible business.')
  if (story && !standalone) reasons.push('Photo-free story generation is not yet available in this environment.')
  if (!story && !picked?.length) reasons.push('Choose at least one of your uploaded photos in step 2.')
  if (clean(line).length < 3) reasons.push(story ? 'Describe your story in step 2 (at least 3 characters).' : 'Write one line for the director in step 2 (at least 3 characters).')
  if (writing || pending) reasons.push('A script request is already in progress. Check its status.')
  if (busy) reasons.push('Submitting your request.')
  return reasons
}

export function cleanOptions(o = {}, brief = '') {
  const out = {
    video_type: TYPE_IDS.has(o.video_type) ? o.video_type : DEFAULT_OPTIONS.video_type,
    audience: [...new Set((Array.isArray(o.audience) ? o.audience : []).filter(x => AUD_IDS.has(x)))].slice(0, 6),
    mood: MOOD_IDS.has(o.mood) ? o.mood : DEFAULT_OPTIONS.mood,
    style: STYLE_IDS.has(o.style) ? o.style : 'auto',
    language: LANG_IDS.has(o.language) ? o.language : 'english',
    captions: o.captions !== false,
    music: o.music !== false,
  }
  const notes = clean(o.notes, 300)
  if (notes) out.notes = notes
  if (out.video_type === STORY_TYPE) {
    // A cartoon story is always Hindi (Devanagari) with 2 to 9 characters; no style library.
    const cast = [...new Set((Array.isArray(o.cast) ? o.cast : []).filter(x => CAST_IDS.has(x)))].slice(0, CAST_MAX)
    out.cast = cast.length >= CAST_MIN ? cast : autoCast(o, brief)
    out.language = 'hindi'
    out.style = 'auto'
    if (o.control === 'manual') out.control = 'manual'
  }
  return out
}

// Rough numbers shown under the minutes slider (from real runs: about 8 to
// 10 picture cuts per 30-second part; scripts take about 20 s per part).
export function estimate(minutes) {
  const m = Math.min(LONG_VIDEO_MAX_MINUTES, Math.max(LONG_VIDEO_MIN_MINUTES, Math.round(Number(minutes) || 1)))
  const parts = m * 2
  return {
    minutes: m, seconds: m * 60, parts,
    scenesLow: parts * 7, scenesHigh: parts * 10,
    scriptMinutes: Math.max(2, Math.ceil(parts * 20 / 60) + 1),
    renderMinutes: Math.max(10, Math.ceil(m * 9)),
    photos: Math.min(LONG_VIDEO_MAX_PHOTOS, Math.max(1, Math.ceil(m * 60 / 30))),
  }
}

// Credits once approved: "Improve your prompt" once, script, voice and render
// once per 30-second part (same rates as the ad reel; the server reserves this).
const PER_PART = new Set(['campaign_copy', 'voiceover', 'feature4_cpu_render'])
export function videoQuote(quote, minutes) {
  if (!quote || !Array.isArray(quote.steps)) return null
  const parts = estimate(minutes).parts
  const steps = quote.steps.map(s => ({ ...s, credits: PER_PART.has(s.operation) ? s.credits * parts : s.credits }))
  const total = steps.reduce((sum, s) => sum + s.credits, 0)
  return { ...quote, steps, total, parts, enough: quote.metered !== true || quote.balance == null || quote.balance >= total }
}

// A cartoon story: about 70 seconds a scene (Creative Director story mode).
export function storyScenes(minutes) {
  return Math.max(1, Math.min(16, Math.round(Number(minutes || 1) * 60 / 70)))
}

export function partWords(part) {
  return (part?.lines || []).reduce((n, l) => n + clean(l.say, LINE_MAX).split(' ').filter(Boolean).length, 0) +
    clean(part?.cta, 44).split(' ').filter(Boolean).length
}

// Edits as the database expects them: only lines that changed, checked here
// the same way the server and the worker check them.
export function editsFrom(script, draft) {
  const out = []
  const parts = script?.parts || []
  for (const [key, value] of Object.entries(draft || {})) {
    const m = /^(\d+):(\d+)$/.exec(key)
    if (!m) continue
    const p = Number(m[1]); const l = Number(m[2])
    const line = parts[p]?.lines?.[l]
    if (!line) continue
    const say = clean(value?.say ?? line.say, LINE_MAX)
    const caption = isStory(script) ? '' : clean(value?.caption ?? line.caption, CAPTION_MAX)
    if (say === line.say && caption === (isStory(script) ? caption : (line.caption || ''))) continue
    if (say.length < 3) throw new Error('Each spoken line needs at least 3 characters.')
    out.push({ part: p, line: l, say, caption })
  }
  return out
}

// What the script would look like with the unsaved edits (for word counts).
export function withEdits(script, draft) {
  if (!script?.parts) return script
  return {
    ...script,
    parts: script.parts.map((part, p) => ({
      ...part,
      lines: part.lines.map((line, l) => {
        const d = draft?.[p + ':' + l]
        return d ? { ...line, say: d.say ?? line.say, caption: d.caption ?? line.caption } : line
      }),
    })),
  }
}

export function longVideoError(cause) {
  const m = String(cause?.message || cause || '')
  if (/sign in again|JWT expired|invalid jwt/i.test(m)) return 'Your session expired. Sign in again and check your scripts before retrying.'
  if (/could not find the function|PGRST202|function .* does not exist/i.test(m)) return 'The script service is unavailable in this environment. Please contact support.'
  if (/fetch|network|script request was not confirmed|request failed/i.test(m)) return 'The script request could not be confirmed. Refresh script status before trying again.'
  if (/already being written/i.test(m)) return 'A script is already being written for this business. Wait for it to finish.'
  if (/daily long video script limit/i.test(m)) return 'You have asked for 10 scripts today. Try again tomorrow.'
  if (/busy today/i.test(m)) return 'Long videos are busy today. Try again tomorrow.'
  if (/no rewrites left/i.test(m)) return 'No rewrites left for this script. Edit the lines yourself or start a new script.'
  if (/CREDITS_EXHAUSTED/i.test(m)) return 'Not enough credits left for this video this period.'
  if (/SUBSCRIPTION_REQUIRED/i.test(m)) return 'This business’s trial or subscription is not active.'
  if (/ad reel is already being made/i.test(m)) return 'A video is already being made for this business. Wait for it to finish.'
  if (/daily ad reel limit/i.test(m)) return 'You have made 5 videos today. Try again tomorrow.'
  if (/1 to 15 minutes/i.test(m)) return 'Choose 1 to 15 minutes.'
  if (/1 to 20|uploaded photos/i.test(m)) return 'Choose 1 to 20 of your own uploaded photos.'
  if (/3 to 300 characters/i.test(m)) return 'Describe your video in 3 to 300 characters.'
  if (/3 to 500 characters/i.test(m)) return 'Say what to change in 3 to 500 characters.'
  if (/3 to 180 characters|at least 3 characters/i.test(m)) return 'Each spoken line needs 3 to 180 characters (caption up to 34).'
  if (/write the dialogue before/i.test(m)) return 'Write the dialogue from your plan first, then make the video.'
  if (/plan changes are too long|unknown plan change/i.test(m)) return 'Those plan changes could not be saved. Keep each field short and try again.'
  if (/plan is not ready/i.test(m)) return 'The plan is not ready to change.'
  if (/not ready/i.test(m)) return 'The script is not ready yet.'
  if (/not allowed|permission|42501/i.test(m)) return 'Only an owner or editor of this business can make long videos.'
  return 'That did not work. Try again in a moment.'
}

const STORY_FAILURE_MESSAGES = Object.freeze({
  STORY_PLAN_INVALID: 'The story plan could not fit the requested events, characters or timing.',
  STORY_REVIEW_INVALID: 'The automated reviewer returned an invalid assessment. The script could not be verified.',
  STORY_QUALITY_REJECTED_PLOT: 'The writer could not make every main part of your story happen clearly on screen. Nothing was charged. Tap Try again. It helps to write each main moment as its own sentence, in order.',
  STORY_QUALITY_REJECTED_DIALOGUE: 'Dialogue did not meet the natural Hindi, meaning or repetition checks.',
  STORY_QUALITY_REJECTED_CONTINUITY: 'The story had unresolved continuity or sequence problems.',
  STORY_QUALITY_REJECTED_CHARACTERS: 'Character consistency did not pass review.',
  STORY_QUALITY_REJECTED_PACING: 'The screenplay length or scene pacing did not meet the requested duration.',
  STORY_QUALITY_REJECTED_RENDERABILITY: 'Some actions or effects could not be represented reliably by the animation engine.',
  STORY_BUDGET_EXCEEDED: 'The writer reached its processing or cost limit before it could complete the review.',
  STORY_PROVIDER_UNAVAILABLE: 'The AI writing service was unavailable. The script could not be completed.',
  STORY_REVISION_INVALID: 'The requested scoped edit could not be applied safely to the earlier script.',
  STORY_SCENE_INVALID: 'A scene was incomplete or the writer returned an invalid response.',
  STORY_QUALITY_REJECTED: 'The story did not pass review. This attempt ran before specific reasons were recorded; a new rewrite will show the exact reason.',
  SCRIPT_FAILED: 'The script could not be saved or completed.',
  WORKER_LOST: 'The worker stopped before the script was completed.',
  CANCELLED_BY_USER: 'You cancelled the last step. Your earlier script is kept and no rewrite was used.'
})

/** Steps still running on the server that the Cancel button can stop. */
export function canCancel(row) {
  if (!row || row.discarded_at) return false
  return ['QUEUED', 'WRITING'].includes(row.status)
    || (row.status === 'APPROVED' && ['QUEUED', 'RUNNING'].includes(row.reel?.status))
}

// ---------------------------------------------------------------- form drafts
// The unfinished form is kept on this device per business, so closing the app
// never loses a story idea. Nothing leaves the browser until "Write my script".
export const PRODUCT_TYPES = Object.freeze(VIDEO_TYPES.filter(x => x.id !== STORY_TYPE))
const DRAFT_PREFIX = 'rg-long-video-draft:'
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function formDraft(raw) {
  if (!raw || typeof raw !== 'object') return null
  const line = String(raw.line ?? '').slice(0, STORY_BRIEF_MAX)
  const picked = (Array.isArray(raw.picked) ? raw.picked : []).filter(x => UUID_RE.test(String(x))).slice(0, LONG_VIDEO_MAX_PHOTOS)
  if (!line.trim() && !picked.length) return null
  const minutes = Math.min(LONG_VIDEO_MAX_MINUTES, Math.max(LONG_VIDEO_MIN_MINUTES, Math.round(Number(raw.minutes) || 3)))
  const o = raw.options && typeof raw.options === 'object' ? raw.options : {}
  const options = { ...DEFAULT_OPTIONS,
    video_type: TYPE_IDS.has(o.video_type) ? o.video_type : DEFAULT_OPTIONS.video_type,
    audience: (Array.isArray(o.audience) ? o.audience : []).filter(x => AUD_IDS.has(x)).slice(0, 6),
    mood: MOOD_IDS.has(o.mood) ? o.mood : DEFAULT_OPTIONS.mood,
    style: STYLE_IDS.has(o.style) ? o.style : 'auto',
    language: LANG_IDS.has(o.language) ? o.language : 'english',
    captions: o.captions !== false, music: o.music !== false, notes: String(o.notes ?? '').slice(0, 300) }
  return { line, picked, minutes, options, voice: raw.voice === 'male' ? 'male' : 'female',
    detail: raw.detail === 'manual' ? 'manual' : 'auto', saved_at: Number(raw.saved_at) || 0 }
}

export function saveFormDraft(storage, shopId, form) {
  const clean = formDraft({ ...form, saved_at: Date.now() })
  if (!storage || !shopId) return false
  if (!clean) { clearFormDraft(storage, shopId); return false }
  try { storage.setItem(DRAFT_PREFIX + shopId, JSON.stringify(clean)); return true } catch { return false }
}

export function loadFormDraft(storage, shopId) {
  if (!storage || !shopId) return null
  try { return formDraft(JSON.parse(storage.getItem(DRAFT_PREFIX + shopId) || 'null')) } catch { return null }
}

export function clearFormDraft(storage, shopId) {
  try { storage?.removeItem(DRAFT_PREFIX + shopId) } catch { /* private mode */ }
}

/** Automatic mode: the director decides; only the type survives from the ticks. */
export function autoOptions(o = {}) {
  return { ...DEFAULT_OPTIONS, video_type: TYPE_IDS.has(o.video_type) ? o.video_type : DEFAULT_OPTIONS.video_type }
}

/** Why "Rewrite script" cannot be tapped yet, in plain words ('' when it can). */
export function rewriteHint(row, feedback) {
  if (!row) return ''
  if (!(row.rewrites_left >= 1)) return 'No rewrites left for this script. Edit the lines yourself or start a new script.'
  if (String(feedback || '').trim().length < 3) return 'To use "Rewrite script", first type what to change in the box above.'
  return ''
}

export function draftFailureMessage(code) {
  return Object.hasOwn(STORY_FAILURE_MESSAGES,code) ? STORY_FAILURE_MESSAGES[code] : 'This attempt could not be completed.'
}

export function statusText(row) {
  if (!row) return ''
  if (row.status === 'QUEUED') {
    return 'Your request is queued; writing starts when a worker is available' +
      (Number.isInteger(row.queue_position) && row.queue_position > 1 ? ' (' + row.queue_position + ' in line)' : '') + '.'
  }
  if (row.status === 'WRITING') return 'The Creative Director is writing your script. This takes a few minutes. You can leave this page.'
  if (row.status === 'READY' && !row.error_code && isPlan(row.script)) return 'Your story plan is ready. Check the characters, voices and plot, change anything you like, then write the dialogue.'
  if (row.status === "READY" && row.error_code) return "The latest rewrite was unsuccessful. Your earlier script is preserved."
  if (row.status === 'READY') {
    return row.error_code ? 'The rewrite did not work, so your earlier script is shown. You can try again or edit it yourself.'
      : 'Your script is ready. Read it, change anything you like, then make the video.'
  }
  if (row.status === 'FAILED') return 'The script could not be written. Nothing was charged. Please try again.'
  if (row.status === 'APPROVED') {
    const r = row.reel
    if (!r || r.status === 'QUEUED') return 'Approved. Your video is queued; rendering starts when a worker is available.'
    if (r.status === 'RUNNING') return 'Making your video. A long video takes a while; you can leave this page.'
    if (r.status === 'SUCCEEDED') return 'Your video is ready.'
    return 'The video could not be finished. Credits for the unfinished steps were returned.'
  }
  return ''
}

function checkRows(rows) {
  if (!Array.isArray(rows) || rows.length > 20) throw new Error('Long video list could not be verified')
  return rows.map(r => {
    if (!r || !UUID.test(r.id || '') || !['QUEUED', 'WRITING', 'READY', 'FAILED', 'APPROVED'].includes(r.status) ||
        (r.reel != null && !UUID.test(r.reel.id || ''))) {
      throw new Error('Long video list could not be verified')
    }
    return Object.freeze(r)
  })
}

export function createLongVideoApi({ origin, publishableKey, tokenProvider, fetchImpl = globalThis.fetch }) {
  const base = String(origin || '').replace(/\/+$/, '')
  if (!/^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(base) || !publishableKey || typeof tokenProvider !== 'function') {
    throw new Error('Long videos are not configured')
  }
  async function rpc(name, body) {
    const token = await tokenProvider()
    if (!token) throw new Error('Sign in again to continue')
    const res = await fetchImpl(base + '/rest/v1/rpc/' + name, {
      method: 'POST', redirect: 'error', cache: 'no-store',
      headers: { apikey: publishableKey, Authorization: 'Bearer ' + token, 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
    })
    const text = await res.text()
    let data = null
    try { data = text ? JSON.parse(text) : null } catch { data = null }
    if (!res.ok) throw new Error(data?.message || 'Request failed')
    return data
  }
  function need(id, what = 'business') { if (!UUID.test(id || '')) throw new Error('Invalid ' + what) }

  async function standaloneAvailable() {
    try { return await rpc('long_video_standalone_available', {}) === true } catch { return false }
  }
  async function draft(shopId, { photos, line, voice = 'female', minutes, options }) {
    need(shopId)
    const ids = Array.isArray(photos) ? photos : []
    const story = options?.video_type === STORY_TYPE
    if ((!story && ids.length < 1) || ids.length > LONG_VIDEO_MAX_PHOTOS || !ids.every(x => UUID.test(x || '')) || new Set(ids).size !== ids.length) {
      throw new Error('choose 1 to 20 of your uploaded photos')
    }
    const text = clean(line, story && ids.length === 0 ? STORY_BRIEF_MAX : 300)
    if (text.length < 3) throw new Error('describe your video in 3 to 300 characters')
    if (!['female', 'male'].includes(voice)) throw new Error('choose a female or male voice')
    const m = Number(minutes)
    if (!Number.isInteger(m) || m < LONG_VIDEO_MIN_MINUTES || m > LONG_VIDEO_MAX_MINUTES) throw new Error('choose 1 to 15 minutes')
    const normalized = cleanOptions(options, text)
    if (story && ids.length === 0) normalized.cast = CAST.map(x => x.id)
    const id = await rpc('long_video_draft', { p_shop: shopId, p_photos: ids, p_line: text, p_voice: voice,
      p_seconds: m * 60, p_options: normalized })
    if (!UUID.test(id || '')) throw new Error('Script request was not confirmed')
    return id
  }
  async function list(shopId, limit = 5) {
    need(shopId)
    const rows = checkRows(await rpc('long_videos', { p_shop: shopId, p_limit: limit }))
    void wake(shopId, rows)
    return rows
  }
  // No timer runs on the server: whatever this shop has waiting starts the
  // worker from here, and again every few minutes in case a start was lost.
  const woken = new Map()
  async function wake(shopId, rows) {
    const waiting = rows.filter(r => r.status === 'QUEUED' || r.reel?.status === 'QUEUED').map(r => r.id + r.status)
    const now = Date.now()
    if (!waiting.some(k => now - (woken.get(k) ?? -Infinity) > WAKE_AGAIN_MS)) return
    for (const k of waiting) woken.set(k, now)
    try {
      const token = await tokenProvider()
      const res = await fetchImpl(base + '/functions/v1/ad-reel-link?' + new URLSearchParams({ shop_id: shopId }), {
        method: 'POST', redirect: 'error', cache: 'no-store',
        headers: { apikey: publishableKey, Authorization: 'Bearer ' + token } })
      if (!res.ok) throw new Error('not woken')
    } catch { for (const k of waiting) woken.set(k, now - WAKE_AGAIN_MS + WAKE_RETRY_MS) }
  }
  async function recentEvents(shopId) {
    need(shopId)
    const data = await rpc('long_video_recent_events', { p_shop: shopId })
    if (!Array.isArray(data) || data.length > 5) return []
    return data.filter(e => UUID.test(e?.video_id || '') && ['SCRIPT_READY','SCRIPT_FAILED','VIDEO_READY','VIDEO_FAILED'].includes(e.event) && Number.isFinite(Date.parse(e.updated_at)))
  }
  async function progress(shopId, videoId) {
    need(shopId); need(videoId, 'script')
    return validateProgress(await rpc('long_video_progress', { p_shop: shopId, p_video: videoId }), videoId)
  }
  async function edit(videoId, lines) {
    need(videoId, 'script')
    if (!Array.isArray(lines) || lines.length < 1 || lines.length > 400) throw new Error('nothing to save')
    return rpc('long_video_edit', { p_video: videoId, p_lines: lines })
  }
  async function revise(videoId, feedback) {
    need(videoId, 'script')
    const text = clean(feedback, 500)
    if (text.length < 3) throw new Error('say what to change in 3 to 500 characters')
    return rpc('long_video_revise', { p_video: videoId, p_feedback: text })
  }
  async function manualAvailable() {
    try { return await rpc('long_video_manual_available', {}) === true } catch { return false }
  }
  async function savePlan(videoId, edits) {
    need(videoId, 'script')
    if (!edits || typeof edits !== 'object' || !Object.keys(edits).length) throw new Error('nothing to save')
    return rpc('long_video_plan_save', { p_video: videoId, p_edits: edits })
  }
  async function writeDialogue(videoId) {
    need(videoId, 'script')
    return rpc('long_video_write_dialogue', { p_video: videoId })
  }
  async function draftControlsAvailable() {
    try { return await rpc('long_video_draft_controls_available', {}) === true } catch { return false }
  }
  async function discard(videoId) {
    need(videoId, 'script')
    const result = await rpc('long_video_discard', {p_video:videoId})
    if (result?.discarded !== true) throw new Error('Discard not confirmed. Refresh script status.')
    return result
  }
  async function cancelAvailable() {
    try { return await rpc('long_video_cancel_available', {}) === true } catch { return false }
  }
  async function cancel(videoId) {
    need(videoId, 'script')
    const result = await rpc('long_video_cancel', { p_video: videoId })
    if (result?.cancelled !== true) throw new Error('Cancel not confirmed. Refresh script status.')
    return result
  }
  /** Cartoon looks this shop may choose, best first; ['2d'] when only the 2D cartoon is on. */
  async function looks(shopId) {
    try {
      const list = await rpc('long_video_looks', { p_shop: shopId })
      return Array.isArray(list) && list.length && list.every(x => LOOKS.some(l => l.id === x)) ? list : ['2d']
    } catch { return ['2d'] }
  }
  async function setLook(videoId, look) {
    need(videoId, 'script')
    if (await rpc('long_video_set_look', { p_video: videoId, p_look: look }) !== look) throw new Error('Look not confirmed. Refresh script status.')
  }
  async function versions(videoId) {
    need(videoId, 'script')
    const result = await rpc('long_video_versions', {p_video:videoId})
    if (!Array.isArray(result) || result.length > 10) throw new Error('Script history could not be verified')
    return result
  }
  async function approve(videoId) {
    need(videoId, 'script')
    const id = await rpc('long_video_approve', { p_video: videoId })
    if (!UUID.test(id || '')) throw new Error('Video request was not confirmed')
    return id
  }
  return Object.freeze({ draft, list, edit, revise, approve, standaloneAvailable, progress, recentEvents, draftControlsAvailable, discard, cancelAvailable, cancel, looks, setLook, versions, manualAvailable, savePlan, writeDialogue })
}
