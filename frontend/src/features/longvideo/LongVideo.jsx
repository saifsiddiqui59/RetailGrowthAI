import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import { useAuthorizedShops } from '../dashboard/useAuthorizedShops.js'
import { useSelectedShop } from '../dashboard/useSelectedShop.js'
import { Button } from '../../components/ui/button.jsx'
import { Card } from '../../components/ui/card.jsx'
import JobProgress from '../../components/JobProgress.jsx'
import { remainingSeconds } from '../../components/job-progress.mjs'
import { createAdReelApi, eligibleAdReelImages } from '../reel/ad-reel-api.mjs'
import {
  AUDIENCES, CAPTION_MAX, DEFAULT_OPTIONS, draftBlockers, STORY_BRIEF_MAX, STORY_TYPE, isStory, storyScenes, LANGUAGES, LINE_MAX, LONG_VIDEO_MAX_MINUTES, LONG_VIDEO_MAX_PHOTOS,
  LONG_VIDEO_MIN_MINUTES, MOODS, PART_WORD_LIMIT, STYLES, VIDEO_TYPES, clean, createLongVideoApi, editsFrom,
  estimate, longVideoError, partWords, statusText, draftFailureMessage, rewriteHint, videoQuote, withEdits,
  CONTROLS, VOICE_TYPES, SHEET_FIELDS, SHEET_MAX, isPlan, planEdits,
  PRODUCT_TYPES, LOOKS, canCancel, saveFormDraft, loadFormDraft, clearFormDraft, autoOptions,
} from './long-video-api.mjs'
import '../reel/quick-reel.css'
import './long-video.css'

const env = import.meta.env || {}
// Same switch as the one-click ad reel: the Long video tab uses its worker.
export const LONG_VIDEO_ENABLED = env.VITE_AD_REEL_ENABLED === 'true'
const POLL_MS = 10000
const mmss = s => Math.floor(s / 60) + ':' + String(Math.round(s % 60)).padStart(2, '0')

// Long video (1 to 15 minutes, CPU only): pick the length on a minutes
// slider, tick what you want, read the Creative Director's script, change it
// or ask for a rewrite, then approve. Nothing is rendered or charged before
// the approval.
export default function LongVideo() {
  const { client, user, configured } = useRetailAuth()
  const shopsQuery = useAuthorizedShops({ client, user, configured })
  const shops = (shopsQuery.data || []).filter(shop => ['OWNER', 'EDITOR'].includes(shop.membership?.role))
  const { shopId, selectShop } = useSelectedShop({ user, shops })
  const [standalone, setStandalone] = useState(false)
  const [draftControls, setDraftControls] = useState(false)
  const [cancelOk, setCancelOk] = useState(false)
  const [confirmCancel, setConfirmCancel] = useState(null)
  const [manual, setManual] = useState(false)
  const [plan, setPlan] = useState({ characters: {}, scenes: {} })
  // Automatic (the director decides everything) is the default; Manual shows every choice.
  const [detail, setDetail] = useState('auto')
  const [draftShop, setDraftShop] = useState('')
  const [restored, setRestored] = useState(false)
  const storage = typeof window !== 'undefined' ? window.localStorage : null
  const [confirmDiscard, setConfirmDiscard] = useState(null)
  const [history, setHistory] = useState(null)
  const [sceneChoice, setSceneChoice] = useState('1')
  const [startFresh, setStartFresh] = useState(false)
  const [assets, setAssets] = useState([])
  const [thumbs, setThumbs] = useState({})
  const [minutes, setMinutes] = useState(3)
  const [picked, setPicked] = useState([])
  const [line, setLine] = useState('')
  const [voice, setVoice] = useState('female')
  const [options, setOptions] = useState({ ...DEFAULT_OPTIONS })
  const [rows, setRows] = useState([])
  const [telemetry, setTelemetry] = useState(null)
  const [eta, setEta] = useState(null)
  const [disconnected, setDisconnected] = useState(false)
  const previousProgress = useRef(null)
  const [quote, setQuote] = useState(null)
  const [looks, setLooks] = useState(['2d'])
  const [look, setLook] = useState('')
  const [edits, setEdits] = useState({})
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)
  const [pending, setPending] = useState(null)
  const actionRef = useRef(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [video, setVideo] = useState('')
  const [tick, setTick] = useState(0)
  const shopRef = useRef(shopId)

  const api = useMemo(() => {
    if (!LONG_VIDEO_ENABLED) return null
    try {
      return createLongVideoApi({ origin: env.VITE_SUPABASE_URL, publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
        tokenProvider: () => client.getAccessToken() })
    } catch { return null }
  }, [client])
  const reelApi = useMemo(() => {
    if (!LONG_VIDEO_ENABLED) return null
    try {
      return createAdReelApi({ origin: env.VITE_SUPABASE_URL, publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
        tokenProvider: () => client.getAccessToken() })
    } catch { return null }
  }, [client])

  useEffect(() => {
    let cancelled = false
    setStandalone(false); setDraftControls(false); setCancelOk(false)
    if (api && user) api.draftControlsAvailable().then(available => { if (!cancelled) setDraftControls(available) })
    if (api && user) api.manualAvailable().then(available => { if (!cancelled) setManual(available) })
    if (api && user) api.cancelAvailable().then(available => { if (!cancelled) setCancelOk(available) })
    if (api && user) api.standaloneAvailable().then(available => { if (!cancelled) setStandalone(available) })
    return () => { cancelled = true }
  }, [api, user?.id, tick])

  const uploads = useMemo(() => eligibleAdReelImages(assets, shopId).slice(0, 40), [assets, shopId])
  const latest = rows.find(r => ['QUEUED','WRITING'].includes(r.status) || (r.status==='APPROVED' && ['QUEUED','RUNNING'].includes(r.reel?.status))) || (startFresh ? null : rows[0] || null)
  const writing = latest && ['QUEUED', 'WRITING'].includes(latest.status)
  const making = latest?.status === 'APPROVED' && latest.reel && ['QUEUED', 'RUNNING'].includes(latest.reel.status)

  // Shop switch: forget the previous business.
  useEffect(() => {
    shopRef.current = shopId
    setAssets([]); setPicked([]); setRows([]); setConfirmDiscard(null); setConfirmCancel(null); setHistory(null); setSceneChoice('1'); setStartFresh(false); setTelemetry(null); setEta(null); setDisconnected(false); previousProgress.current = null; setPending(null); setEdits({}); setFeedback(''); setVideo(''); setError(''); setNotice(''); setQuote(null)
    setMinutes(3); setLine(''); setVoice('female'); setOptions({ ...DEFAULT_OPTIONS }); setDetail('auto'); setRestored(false)
    const saved = loadFormDraft(storage, shopId)
    if (saved) {
      setLine(saved.line); setPicked(saved.picked); setMinutes(saved.minutes); setVoice(saved.voice)
      setOptions(saved.options); setDetail(saved.detail); setRestored(true)
    }
    setDraftShop(shopId || '')
    if (!user || !shopId || !configured) return
    let cancelled = false
    client.listMediaAssets(shopId).then(list => { if (!cancelled) setAssets(list) })
      .catch(cause => { if (!cancelled) setError(cause?.message || 'Your photos could not be loaded.') })
    setLooks(['2d']); setLook('')
    api?.looks(shopId).then(list => { if (!cancelled) setLooks(list) })
    reelApi?.quote(shopId).then(q => { if (!cancelled) setQuote(q) }).catch(() => {})
    return () => { cancelled = true }
  }, [client, api, reelApi, user?.id, shopId, configured])

  // Keep the unfinished form on this device so closing the app never loses it.
  useEffect(() => {
    if (!shopId || draftShop !== shopId) return
    saveFormDraft(storage, shopId, { line, picked, minutes, voice, options, detail })
  }, [storage, shopId, draftShop, line, picked, minutes, voice, options, detail])

  // Small previews through the private-media gateway; revoked on switch/unmount.
  useEffect(() => {
    let cancelled = false
    const made = []
    setThumbs({})
    for (const image of uploads) {
      client.downloadPrivateImage(shopId, image.id).then(({ blob }) => {
        if (cancelled) return
        const url = URL.createObjectURL(blob)
        made.push(url)
        setThumbs(prev => ({ ...prev, [image.id]: url }))
      }).catch(() => {})
    }
    return () => { cancelled = true; made.forEach(url => URL.revokeObjectURL(url)) }
  }, [client, shopId, uploads])

  // The latest scripts; poll while one is being written or its video is being made.
  useEffect(() => {
    if (!api || !shopId) return
    let cancelled = false
    let timer = null
    async function load() {
      try {
        const next = await api.list(shopId, 5)
        if (cancelled || shopRef.current !== shopId) return
        if (pending && !next.some(row => row.id === pending.id)) {
          setRows([pending, ...next].slice(0, 5))
          timer = setTimeout(load, POLL_MS)
          return
        }
        if (pending) setPending(null)
        setRows(next)
        const top = next.find(r => ['QUEUED','WRITING'].includes(r.status) || (r.status==='APPROVED' && ['QUEUED','RUNNING'].includes(r.reel?.status))) || (startFresh ? null : next[0])
        setDisconnected(false)
        if (top) {
          try {
            const p = await api.progress(shopId, top.id)
            if (cancelled || shopRef.current !== shopId) return
            const prev = previousProgress.current
            setEta(old => prev?.video_id !== top.id || !p || !prev || p.stage !== prev.stage ? null : remainingSeconds(prev, p) ?? (p.completed === prev.completed ? old : null))
            if (!prev || prev.video_id !== top.id || p?.stage !== prev.stage || p?.completed !== prev.completed) previousProgress.current = p
            setTelemetry(p)
          } catch {
            if (cancelled || shopRef.current !== shopId) return
            setTelemetry(null); setEta(null); previousProgress.current = null
          }
        } else { setTelemetry(null); setEta(null); previousProgress.current = null }
        if (top && (['QUEUED', 'WRITING'].includes(top.status) ||
            (top.status === 'APPROVED' && (!top.reel || ['QUEUED', 'RUNNING'].includes(top.reel.status))))) {
          timer = setTimeout(load, POLL_MS)
        } else if (top?.reel?.status === 'SUCCEEDED' && reelApi) {
          reelApi.reelLink(shopId, top.reel).then(url => { if (!cancelled) setVideo(url) }).catch(() => {})
        }
      } catch (cause) {
        if (!cancelled && shopRef.current === shopId) { setDisconnected(true); timer = setTimeout(load, POLL_MS) }
      }
    }
    load()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [api, reelApi, shopId, tick, pending, startFresh])

  const refresh = () => setTick(t => t + 1)
  async function act(fn, done) {
    if (actionRef.current) return
    actionRef.current = true
    const actingShop = shopId
    setBusy(true); setError(''); setNotice('')
    try {
      await fn()
      if (shopRef.current === actingShop) { if (done) setNotice(done); refresh() }
    } catch (cause) {
      if (shopRef.current === actingShop) setError(longVideoError(cause))
    } finally { actionRef.current = false; setBusy(false) }
  }

  if (!LONG_VIDEO_ENABLED) {
    return <div className="rg-workspace-page rg-long-video"><Card className="panel"><p role="status">Long videos are not switched on in this build yet.</p></Card></div>
  }
  const est = estimate(minutes)
  const priced = quote ? videoQuote(quote, minutes) : null
  const story = options.video_type === STORY_TYPE
  const blockers = draftBlockers({ api, shopId, picked, line, writing, busy, pending, story, standalone })
  const canWrite = blockers.length === 0
  const set = (key, value) => setOptions(o => ({ ...o, [key]: value }))
  const toggleAudience = id => setOptions(o => ({ ...o, audience: o.audience.includes(id) ? o.audience.filter(x => x !== id) : [...o.audience, id] }))
  const togglePhoto = id => setPicked(now => now.includes(id) ? now.filter(x => x !== id) : now.length >= LONG_VIDEO_MAX_PHOTOS ? now : [...now, id])

  const canDiscard = draftControls && latest && (cancelOk ? ['READY','FAILED'] : ['READY','FAILED','QUEUED']).includes(latest.status) && !latest.reel
  const chosenLook = [look, latest?.options?.look].find(x => looks.includes(x)) || looks[0]
  const showCancel = cancelOk && canCancel(latest)
  const ready = latest?.status === 'READY' && latest.script?.parts ? latest : null
  const shown = ready ? withEdits(ready.script, edits) : null
  const storyReady = isStory(ready?.script)
  const overLimit = shown && !storyReady ? shown.parts.some(p => partWords(p) > PART_WORD_LIMIT) : false
  const castName = key => key === 'narrator' ? 'कथावाचक (Narrator)' : (ready?.script?.cast?.[key]?.name || key)
  const dirty = Object.keys(edits).length > 0
  const planReady = isPlan(ready?.script)
  const planDirty = Object.keys(plan.characters).length > 0 || Object.keys(plan.scenes).length > 0
  const setChar = (slot, patch) => setPlan(x => ({ ...x, characters: { ...x.characters, [slot]: { ...(x.characters[slot] || {}), ...patch } } }))
  const charValue = (slot, key) => plan.characters[slot]?.[key] ?? ready?.script?.cast?.[slot]?.[key] ?? ''
  const sheetValue = (slot, key) => plan.characters[slot]?.sheet?.[key] ?? ready?.script?.cast?.[slot]?.sheet?.[key] ?? ''
  const voiceValue = slot => plan.characters[slot]?.voice_type ?? ready?.script?.cast?.[slot]?.appearance?.voice_type ?? ''
  const edited = ready?.script?.plan_edits || {}
  const readyQuote = ready && quote ? videoQuote(quote, ready.length_seconds / 60) : null

  return <div className="rg-workspace-page rg-long-video">
    <div className="page-heading">
      <div><div className="eyebrow">CREATE</div><h1>Long video</h1>
        <p className="lead">Create a 1 to 15 minute product video or your own animated story. Our Creative Director writes the full script first.
          You read it, change anything you like, and the video is made only after you approve it.</p>
      </div>
    </div>

    {configured && !user && <p role="status"><Link to="/account">Sign in</Link> to make a long video.</p>}
    {configured && user && <label className="rg-creative-shop">Business
      <select aria-label="Long video business" value={shopId} disabled={busy} onChange={event => selectShop(event.target.value)}>
        {!shopId && <option value="">No accessible business</option>}
        {shops.map(shop => <option key={shop.id} value={shop.id}>{shop.name}</option>)}
      </select>
    </label>}
    {configured && user && shopsQuery.isSuccess && !shops.length && <p role="status">No business yet. <Link to="/account">Create a business first.</Link></p>}

    {shopId && !writing && !ready && !making && <>
      {restored && <p role="status" className="rg-subtle">Your unfinished draft is back.{' '}
        <Button type="button" variant="outline" onClick={() => { clearFormDraft(storage, shopId); setLine(''); setPicked([]); setOptions({ ...DEFAULT_OPTIONS }); setDetail('auto'); setMinutes(3); setRestored(false) }}>Start empty</Button></p>}

      <Card className="panel" aria-label="Choose creation mode">
        <h2>1. What do you want to make?</h2>
        <fieldset className="rg-field rg-long-video-choices"><legend className="rg-visually-hidden">Type of video</legend>
          <label><input type="radio" name="rg-lv-kind" checked={story} onChange={() => set('video_type', STORY_TYPE)} /> Cartoon story (Hindi)</label>
          <label><input type="radio" name="rg-lv-kind" checked={!story} onChange={() => set('video_type', 'product_showcase')} /> Product video (your photos)</label>
        </fieldset>
        {!story && <label className="rg-field">Kind of product video
          <select value={options.video_type} onChange={e => set('video_type', e.target.value)}>
            {PRODUCT_TYPES.map(x => <option key={x.id} value={x.id}>{x.label} ({x.hint})</option>)}
          </select></label>}
      </Card>

      <Card className="panel" aria-label="What the video is about">
        <h2>2. {story ? 'Your story idea' : 'Your photos and message'}</h2>
        {story ? <label className="rg-field"><span className="rg-visually-hidden">Your story idea</span>
          <textarea rows={7} maxLength={STORY_BRIEF_MAX} value={line}
            placeholder="A school boy keeps lying to make fun of friends. His teacher tells a story about a liar nobody believed. He confesses and says sorry."
            onChange={event => setLine(event.target.value)} />
          <span className="rg-subtle">{line.length}/{STORY_BRIEF_MAX}. Write the plot and the ending you want. No photo or shop card is needed.</span>
        </label> : <>
          {uploads.length === 0
            ? <p role="status">Upload a photo you own in the <Link to="/media-library">Media library</Link> first.</p>
            : <>
              <p className="rg-subtle">Pick photos in the order they should appear. One is enough. {picked.length > 0 && picked.length + ' picked.'}</p>
              <ul className="rg-quick-reel-images">
                {uploads.map((image, index) => <li key={image.id}>
                  <label>
                    <input type="checkbox" checked={picked.includes(image.id)} onChange={() => togglePhoto(image.id)} />
                    {thumbs[image.id] && <img src={thumbs[image.id]} alt="" />}
                    Photo {index + 1}{picked.includes(image.id) ? ' (#' + (picked.indexOf(image.id) + 1) + ')' : ''}
                  </label>
                </li>)}
              </ul>
            </>}
          <label className="rg-field">One line for the director
            <input type="text" maxLength={300} value={line} placeholder="New Banarasi silk sarees for the wedding season, free fall and pico, MG Road store"
              onChange={event => setLine(event.target.value)} />
          </label>
        </>}
        <label className="rg-field rg-long-video-minutes">
          <span>Length: <strong>{est.minutes} {est.minutes === 1 ? 'minute' : 'minutes'}</strong></span>
          <input type="range" min={LONG_VIDEO_MIN_MINUTES} max={LONG_VIDEO_MAX_MINUTES} step={1} value={minutes}
            aria-label="Video length in minutes" onChange={event => setMinutes(Number(event.target.value))} />
          <span className="rg-subtle rg-long-video-scale"><span>1 min</span><span>5</span><span>10</span><span>15 min</span></span>
        </label>
      </Card>

      <Card className="panel" aria-label="Video choices">
        <h2>3. How should it be made?</h2>
        <fieldset className="rg-field rg-long-video-choices rg-long-video-detail"><legend className="rg-visually-hidden">Automatic or manual</legend>
          <label><input type="radio" name="rg-lv-detail" checked={detail === 'auto'} onChange={() => setDetail('auto')} />
            <span><strong>Automatic (recommended)</strong><br /><span className="rg-subtle">{story
              ? 'Characters, their personalities, looks and voices (child, teen, adult or older) are chosen automatically from your story. The director writes the whole story.'
              : 'The director picks the audience, mood, look, language and voice.'}</span></span></label>
          <label><input type="radio" name="rg-lv-detail" checked={detail === 'manual'} onChange={() => setDetail('manual')} />
            <span><strong>Manual</strong><br /><span className="rg-subtle">{story
              ? 'Choose who it is for and the mood' + (manual ? ', then check and change the characters, voices and plot before any dialogue is written.' : '.')
              : 'Choose who it is for, mood, look, language, voice and extras yourself.'}</span></span></label>
        </fieldset>
        {detail === 'manual' && <div className="rg-long-video-manual">
          <fieldset className="rg-field rg-long-video-choices"><legend>Who is it for? (tick any)</legend>
            {AUDIENCES.map(x => <label key={x.id}>
              <input type="checkbox" checked={options.audience.includes(x.id)} onChange={() => toggleAudience(x.id)} /> {x.label}</label>)}
          </fieldset>
          <fieldset className="rg-field rg-long-video-choices"><legend>Mood</legend>
            {MOODS.map(x => <label key={x.id}>
              <input type="radio" name="rg-lv-mood" checked={options.mood === x.id} onChange={() => set('mood', x.id)} /> {x.label}</label>)}
          </fieldset>
          {!story && <>
            <fieldset className="rg-field rg-long-video-choices"><legend>Look (style library)</legend>
              {STYLES.map(x => <label key={x.id}>
                <input type="radio" name="rg-lv-style" checked={options.style === x.id} onChange={() => set('style', x.id)} /> {x.label}</label>)}
            </fieldset>
            <fieldset className="rg-field rg-long-video-choices"><legend>Language</legend>
              {LANGUAGES.map(x => <label key={x.id}>
                <input type="radio" name="rg-lv-lang" checked={options.language === x.id} onChange={() => set('language', x.id)} /> {x.label}</label>)}
            </fieldset>
            <fieldset className="rg-field rg-long-video-choices"><legend>Voice</legend>
              {[['female', 'Female'], ['male', 'Male']].map(([id, label]) => <label key={id}>
                <input type="radio" name="rg-lv-voice" checked={voice === id} onChange={() => setVoice(id)} /> {label}</label>)}
            </fieldset>
            <fieldset className="rg-field rg-long-video-choices"><legend>Extras</legend>
              <label><input type="checkbox" checked={options.captions} onChange={e => set('captions', e.target.checked)} /> Captions on screen</label>
              <label><input type="checkbox" checked={options.music} onChange={e => set('music', e.target.checked)} /> Background music</label>
            </fieldset>
          </>}
          <label className="rg-field">Anything the director must say or avoid? (optional)
            <textarea rows={2} maxLength={300} value={options.notes} placeholder={story ? "Extra plot details, outfits, or how the story should end." : "Free alteration this week. Don’t mention prices."}
              onChange={e => set('notes', e.target.value)} />
          </label>
        </div>}
      </Card>

      {blockers.length > 0 && <div role="status" aria-label="Script requirements" className="rg-subtle">
        {blockers.map(reason => <p key={reason}>{reason}</p>)}
      </div>}
      <div className="rg-guided-actions">
        <Button type="button" disabled={!canWrite}
          onClick={() => act(async () => {
            const sent = detail === 'manual' ? { ...options, ...(story && manual ? { control: 'manual' } : {}) } : autoOptions(options)
            const id = await api.draft(shopId, { photos: story ? [] : picked, line, voice: detail === 'manual' ? voice : 'female', minutes, options: sent })
            if (shopRef.current !== shopId) return
            clearFormDraft(storage, shopId); setRestored(false)
            const queued = { id, status: 'QUEUED', length_seconds: minutes * 60 }
            setStartFresh(false); setPending(queued); setRows([queued]); setEdits({}); setFeedback('')
          }, 'Your script request was accepted. It keeps going even if you close the app.')}>{busy ? 'Submitting script…' : 'Write my script (free)'}</Button>
        <Button type="button" variant="outline" disabled={busy || (!line.trim() && !picked.length)}
          onClick={() => { const ok = saveFormDraft(storage, shopId, { line, picked, minutes, voice, options, detail }); setError(''); setNotice(ok ? 'Draft saved on this device. It will be here when you come back.' : 'This browser could not save the draft.') }}>Save as draft</Button>
      </div>
      <p className="rg-subtle">Your draft is also saved automatically on this device while you type.</p>
      {priced && <p className="rg-subtle">The video itself will cost {priced.metered ? <strong>{priced.total} credits</strong> : 'nothing extra on your trial'} once
        you approve the script{priced.metered && priced.balance != null ? ' (you have ' + priced.balance + ')' : ''}.</p>}
    </>}

    {latest && <Card className="panel rg-long-video-status" aria-label="Your script">
      <h2>{ready ? 'Your script' : latest.status === 'APPROVED' ? 'Your video' : 'Your script'}</h2>
      <p role="status">{statusText(latest)}</p>
      <JobProgress row={latest} telemetry={telemetry?.video_id === latest.id ? telemetry : null} eta={telemetry?.video_id === latest.id ? eta : null} disconnected={disconnected} />
      {(latest.error_code || latest.reel?.error_code) && <p role="alert" className="rg-quick-reel-error">{latest.reel?.error_code ? "Video failure: " + latest.reel.error_code : draftFailureMessage(latest.error_code)}</p>}
      {canDiscard && <div className="rg-job-progress">
        {confirmDiscard === latest.id ? <><p role="alert">Discard this unapproved draft? It will disappear from the active workspace. Previously completed videos and usage limits are unchanged.</p>
          <div className="rg-guided-actions"><Button type="button" disabled={busy} onClick={() => act(async () => { await api.discard(latest.id); if (shopRef.current !== shopId) return; setStartFresh(true); setRows([]); setPending(null); setConfirmDiscard(null); setHistory(null); setEdits({}); setFeedback(''); setTelemetry(null); setEta(null); setVideo(''); }, 'Draft discarded. You can start again.')}>Confirm discard</Button><Button type="button" variant="outline" disabled={busy} onClick={() => setConfirmDiscard(null)}>Keep draft</Button></div></>
          : <Button type="button" variant="outline" disabled={busy} onClick={() => setConfirmDiscard(latest.id)}>Discard script</Button>}
      </div>}
      {writing && <p className="rg-subtle">{latest.length_seconds / 60} minutes · {latest.feedback ? 'Rewriting with your changes' : 'First draft'}</p>}
      {(writing || making) && <p className="rg-subtle">This keeps running on our server. You can close the app and come back later.</p>}
      {showCancel && <div className="rg-job-progress rg-long-video-cancel">
        {confirmCancel === latest.id ? <><p role="alert">{making
            ? 'Stop making this video? Your approved script comes back so you can make it later. Credits for steps not finished are returned.'
            : latest.script ? 'Stop this rewrite? Your earlier script is kept and no rewrite is used.'
            : 'Stop writing this script? Your idea goes back into the form so you can send it again.'}</p>
          <div className="rg-guided-actions">
            <Button type="button" disabled={busy} onClick={() => act(async () => {
              const row = latest
              const result = await api.cancel(row.id)
              if (shopRef.current !== shopId) return
              setConfirmCancel(null); setTelemetry(null); setEta(null); setPending(null)
              if (!result.kept_script) {
                setLine(row.line || ''); setMinutes(Math.max(1, Math.round((row.length_seconds || 180) / 60)))
                setOptions({ ...DEFAULT_OPTIONS, ...(row.options || {}) }); setVoice(row.voice || 'female'); setPicked(row.photo_asset_ids || [])
                setStartFresh(true); setRows([])
              } else refresh()
            }, making ? 'Video stopped. Your script is back.' : 'Stopped.')}>Yes, cancel</Button>
            <Button type="button" variant="outline" disabled={busy} onClick={() => setConfirmCancel(null)}>Keep going</Button>
          </div></>
          : <Button type="button" variant="outline" disabled={busy} onClick={() => setConfirmCancel(latest.id)}>Cancel</Button>}
      </div>}

      {ready && planReady && <div className="rg-long-video-plan" aria-label="Story plan">
        <h3>{ready.script.title}</h3>
        {ready.script.logline && <p className="rg-subtle">{ready.script.logline}</p>}
        <p>Nothing is written as dialogue yet. Check who the characters are, how they sound and what happens in each scene. Change anything, save, then tap "Write the dialogue". Writing the dialogue does not use a rewrite.</p>
        {(ready.script.plan?.plot_check || []).length > 0 && <div className="rg-job-progress"><strong>Plot check by the senior editor</strong>
          <ul>{ready.script.plan.plot_check.map((n, i) => <li key={i}>{n}</li>)}</ul></div>}
        <h4>Characters</h4>
        <ol className="rg-long-video-cast">
          {Object.entries(ready.script.cast || {}).map(([slot, c]) => <li key={slot}>
            <label className="rg-field">Name<input type="text" maxLength={40} value={charValue(slot, 'name')} onChange={e => setChar(slot, { name: e.target.value })} /></label>
            <label className="rg-field">Role<input type="text" maxLength={200} value={charValue(slot, 'role')} onChange={e => setChar(slot, { role: e.target.value })} /></label>
            {c.appearance?.species === 'human' && <label className="rg-field">Voice
              <select value={voiceValue(slot)} onChange={e => setChar(slot, { voice_type: e.target.value })}>
                {VOICE_TYPES.map(v => <option key={v.id} value={v.id}>{v.label}</option>)}
              </select></label>}
            {SHEET_FIELDS.map(f => <label key={f.id} className="rg-field">{f.label}
              <textarea rows={2} maxLength={SHEET_MAX} value={sheetValue(slot, f.id)}
                onChange={e => setChar(slot, { sheet: { ...(plan.characters[slot]?.sheet || {}), [f.id]: e.target.value } })} /></label>)}
          </li>)}
        </ol>
        <h4>Plot</h4>
        <ol className="rg-long-video-parts">
          {(ready.script.parts || []).map((part, i) => <li key={i} className="rg-long-video-part">
            <h3>Scene {i + 1} · {part.title}{part.target_seconds ? ' · ' + mmss(part.target_seconds) : ''}</h3>
            <p className="rg-subtle">{(part.cast || []).map(castName).join(', ')}</p>
            <textarea rows={3} maxLength={400} aria-label={'Scene ' + (i + 1) + ' plot'}
              value={plan.scenes[i] ?? edited.scenes?.[i]?.summary ?? part.summary ?? ''}
              onChange={e => setPlan(x => ({ ...x, scenes: { ...x.scenes, [i]: e.target.value } }))} />
          </li>)}
        </ol>
        <div className="rg-guided-actions">
          <Button type="button" variant="outline" disabled={busy || !planDirty}
            onClick={() => act(async () => {
              const merged = { characters: { ...(edited.characters || {}) }, scenes: { ...Object.fromEntries((edited.scenes || []).map((x, i) => [i, x.summary])) } }
              for (const [slot, c] of Object.entries(plan.characters)) merged.characters[slot] = { ...(merged.characters[slot] || {}), ...c, sheet: { ...(merged.characters[slot]?.sheet || {}), ...(c.sheet || {}) } }
              Object.assign(merged.scenes, plan.scenes)
              await api.savePlan(ready.id, planEdits(ready.script, merged))
              setPlan({ characters: {}, scenes: {} })
            }, 'Your plan changes are saved.')}>Save plan changes</Button>
          <Button type="button" disabled={busy || planDirty}
            onClick={() => act(async () => { await api.writeDialogue(ready.id) }, 'The Creative Director is writing the dialogue from your plan.')}>Write the dialogue</Button>
        </div>
        {planDirty && <p className="rg-subtle">Save your plan changes first.</p>}
      </div>}

      {ready && shown && storyReady && !planReady && <>
        <h3>{ready.script.title}</h3>
        {ready.script.quality?.writer === 'narrator' && !ready.edited && !dirty ? <div className="rg-job-progress" aria-label="Story checks">
          <strong>{ready.script.quality.passed ? 'Your story is ready' : 'Your story is ready. Please check these notes'}</strong>
          <p className="rg-subtle">Told by a narrator, written in one step. Estimated length: {mmss(ready.script.quality.estimated_seconds)} / {mmss(ready.length_seconds)} requested.</p>
          <details><summary>Story checks</summary><ul>
            <li>Narrator lines: {Math.round((ready.script.quality.checks?.narrator_share || 0) * 100)}%</li>
            <li>Repeated line comes back: {ready.script.quality.checks?.refrain_times ?? 0} times</li>
            <li>Ends with the moral: {ready.script.quality.checks?.moral_last ? 'yes' : 'no'}</li>
          </ul></details>
          {(ready.script.quality.notes || []).length > 0 && <ol>{ready.script.quality.notes.map((n,i) => <li key={i}>{n.scene ? "Scene " + n.scene + ": " : "Whole story: "}{n.fix}</li>)}</ol>}
          <p className="rg-subtle">Read the story yourself before you approve it.</p>
        </div> : ready.script.quality?.passed && !ready.edited && !dirty ? <div className="rg-job-progress" aria-label="Creative Director V2 narrative review">
          <strong>Creative Director V2 · saved draft passed automated review</strong>
          <p className="rg-subtle">Estimated screenplay: {mmss(ready.script.quality.estimated_seconds)} / {mmss(ready.length_seconds)} requested. Actual duration depends on voices and animation.</p>
          <details><summary>Review scores</summary><ul>{Object.entries(ready.script.quality.scores || {}).map(([dimension,score]) => <li key={dimension}>{dimension.replaceAll("_"," ")}: {score}/100</li>)}</ul></details>
          <details><summary>Plot event coverage</summary><ol>{(ready.script.quality.events || []).map(e => <li key={e.id}>{e.event} — Scene {e.scene}</li>)}</ol></details>
          <p className="rg-subtle">AI editorial assessment, not a guarantee of YouTube quality. Read and approve the story yourself.</p>
        </div> : ready.script.quality?.needs_check && !ready.edited && !dirty ? <div className="rg-job-progress" aria-label="Creative Director V2 review notes">
          <strong>{ready.script.quality.review_failed ? 'Your story is ready, but the editor has doubts' : 'Your story is ready. Please check these notes'}</strong>
          <p className="rg-subtle">{ready.script.quality.review_failed
            ? 'Read the story and the notes below. If a part of your idea is missing or unclear, fix those lines, regenerate that scene, or ask for a rewrite. If it reads well to you, you can approve it.'
            : 'Every main part of your idea is in the story, but the editor wanted a few lines better. Fix them below, or regenerate one scene.'}</p>
          <details><summary>Review scores</summary><ul>{Object.entries(ready.script.quality.scores || {}).map(([dimension,score]) => <li key={dimension}>{dimension.replaceAll("_"," ")}: {score}/100</li>)}</ul></details>
          {(ready.script.quality.notes || []).length > 0 && <ol>{ready.script.quality.notes.map((n,i) => <li key={i}>{n.scene ? "Scene " + n.scene + ": " : "Whole story: "}{n.fix}</li>)}</ol>}
        </div> : <div className="rg-job-progress"><strong>{ready.script.quality?.passed ? "Script changed after automated review" : "Earlier script — not reviewed by Narrative V2"}</strong>
          <p>For a full plot, continuity and Hindi dialogue review, ask Creative Director V2 to rewrite it. Your previous script remains if the rewrite fails.</p>
          <Button type="button" variant="outline" disabled={busy || dirty || ready.rewrites_left < 1} onClick={() => act(async () => { await api.revise(ready.id, "Rewrite using the original premise. Preserve every event, natural Hindi dialogue, clear cause and consequence, consistent characters and a non-repetitive ending."); setFeedback(""); }, "Rewrite requested.")}>Rewrite with Creative Director V2</Button>
        </div>}
        {ready.script.logline && <p className="rg-subtle">{ready.script.logline}</p>}
        <p className="rg-subtle">About {ready.length_seconds / 60} minutes · {shown.parts.length} {shown.parts.length === 1 ? 'scene' : 'scenes'} ·
          {' '}{Object.values(ready.script.cast || {}).map(c => c.name).join(', ')}{ready.edited ? ' · includes your edits' : ''}.
          Change any spoken line below (in Hindi).</p>
        <ul className="rg-long-video-cast">
          {Object.entries(ready.script.cast || {}).map(([key, character]) => <li key={key}>
            <strong>{character.name || key}</strong>{character.role && <> — {character.role}</>}
            {character.appearance && <p className="rg-subtle">
              {character.appearance.species === 'human' ? 'Human' : 'Cartoon cat'}
              {' · '}{character.appearance.outfit}{' · '}{character.appearance.color}
              {character.appearance.species === 'human' && <> · {character.appearance.hair} hair</>}
              {character.appearance.voice_type && <> · voice: {VOICE_TYPES.find(v => v.id === character.appearance.voice_type)?.label || character.appearance.voice_type}</>}
            </p>}
            {character.sheet && <p className="rg-subtle">{SHEET_FIELDS.filter(f => character.sheet[f.id]).map(f => f.label + ': ' + character.sheet[f.id]).join(' · ')}</p>}
          </li>)}
        </ul>
        <ol className="rg-long-video-parts">
          {shown.parts.map((part, p) => <li key={p} className="rg-long-video-part">
            <h3>Scene {p + 1} · {part.title || part.hook}</h3>
            {part.summary && <p className="rg-subtle">{part.summary}{part.target_seconds ? " · planned " + mmss(part.target_seconds) : ""}</p>}
            <ol>{part.lines.map((l, i) => <li key={i}>
              {ready.script.parts[p]?.lines?.[i]?.say
                ? <label className="rg-long-video-beat"><strong>{castName(l.speaker)}</strong>
                  <textarea aria-label={'Scene ' + (p + 1) + ' line ' + (i + 1)} rows={2} maxLength={LINE_MAX} value={l.say} lang="hi"
                    onChange={e => setEdits(d => ({ ...d, [p + ':' + i]: { say: e.target.value } }))} /></label>
                : <em className="rg-subtle">{castName(l.speaker)}: {l.action || 'pause'}</em>}
            </li>)}</ol>
          </li>)}
        </ol>
      </>}

      {ready && shown && !storyReady && <>
        <p className="rg-subtle">{ready.length_seconds / 60} minutes · {ready.script.scenes} scenes · {ready.script.parts.length} parts of 30 seconds
          {ready.edited ? ' · includes your edits' : ''}. Change any spoken line or caption below.</p>
        <ol className="rg-long-video-parts">
          {shown.parts.map((part, p) => {
            const words = partWords(part)
            return <li key={p} className="rg-long-video-part">
              <h3>{mmss(p * 30)}–{mmss(p * 30 + 30)} · {part.hook} <span className="rg-subtle">({part.scenes} scenes)</span></h3>
              <ol>{part.lines.map((l, i) => <li key={i}>
                <textarea aria-label={'Part ' + (p + 1) + ' line ' + (i + 1)} rows={2} maxLength={LINE_MAX} value={l.say}
                  onChange={e => setEdits(d => ({ ...d, [p + ':' + i]: { ...d[p + ':' + i], say: e.target.value } }))} />
                <input type="text" aria-label={'Part ' + (p + 1) + ' caption ' + (i + 1)} maxLength={CAPTION_MAX} value={l.caption || ''}
                  placeholder="Caption" onChange={e => setEdits(d => ({ ...d, [p + ':' + i]: { ...d[p + ':' + i], caption: e.target.value } }))} />
              </li>)}</ol>
              <p className="rg-subtle">{p === shown.parts.length - 1 ? 'Ends with: ' : 'Leads on: '}{part.cta}
                {' · '}<span className={words > PART_WORD_LIMIT ? 'rg-quick-reel-error' : ''}>{words}/{PART_WORD_LIMIT} words</span></p>
            </li>
          })}
        </ol>
      </>}

      {ready && shown && <>
        {overLimit && <p role="alert">A part has too many words to fit in 30 seconds. Shorten it before you save or approve.</p>}
        <div className="rg-guided-actions">
          {!planReady && <Button type="button" variant="outline" disabled={!dirty || busy || overLimit}
            onClick={() => act(async () => {
              const lines = editsFrom(ready.script, edits)
              if (lines.length) await api.edit(ready.id, lines)
              setEdits({})
            }, 'Your changes are saved.')}>Save my changes</Button>}
        </div>

        {storyReady && !planReady && draftControls && <details className="rg-job-progress rg-long-video-advanced">
          <summary><strong>More tools: fix only Hindi, redo one scene, older versions</strong></summary>
          <Button type="button" variant="outline" disabled={busy || dirty || ready.rewrites_left < 1} onClick={() => act(async () => { await api.revise(ready.id, "HINDI_ONLY: Improve natural Hindi dialogue; preserve the original story and all scene actions."); setHistory(null); }, "Hindi dialogue revision queued.")}>Improve Hindi dialogue only</Button>
          <label className="rg-field">Regenerate a single scene
            <select value={sceneChoice} onChange={e => setSceneChoice(e.target.value)} disabled={busy}>
              {shown.parts.map((p,i) => <option value={String(i+1)} key={i}>Scene {i+1} — {p.title || p.hook}</option>)}
            </select>
          </label>
          <Button type="button" variant="outline" disabled={busy || dirty || ready.rewrites_left < 1 || Number(sceneChoice)>shown.parts.length} onClick={() => act(async () => { await api.revise(ready.id, "SCENE_ONLY:" + sceneChoice + ": " + (clean(feedback,440) || "Improve this scene's dialogue, meaning and continuity without changing the rest.")); setHistory(null); setFeedback(''); }, "Selected scene revision queued.")}>Regenerate selected scene</Button>
          <p className="rg-subtle">Scoped revisions use one of the remaining rewrites. If the complete story does not pass review, the original stays unchanged.</p>
          <Button type="button" variant="outline" disabled={busy} onClick={() => act(async () => { const versions = await api.versions(ready.id); if(shopRef.current===shopId) setHistory({id:ready.id,versions}); })}>View previous script versions</Button>
          {history?.id === ready.id && (history.versions.length ? <div>{history.versions.map(v => <details key={v.id}><summary>{new Date(v.saved_at).toLocaleString()} · {v.edited ? 'Edited' : 'Generated'} version</summary><strong>{v.script?.title || 'Earlier script'}</strong>{v.script?.parts?.map((p,i) => <div key={i}><h4>Scene {i+1}: {p.title || p.hook}</h4>{p.lines?.filter(l=>l.say).map((l,j)=><p key={j}>{v.script?.cast?.[l.speaker]?.name || l.speaker}: {l.say}</p>)}</div>)}</details>)}</div> : <p>No earlier versions have been captured yet.</p>)}
        </details>}
        <label className="rg-field">Ask the director to change something ({ready.rewrites_left} {ready.rewrites_left === 1 ? 'rewrite' : 'rewrites'} left)
          <textarea rows={2} maxLength={500} value={feedback} disabled={ready.rewrites_left < 1}
            placeholder="Make part 3 funnier, mention the free fall-pico, end with our WhatsApp number"
            onChange={e => setFeedback(e.target.value)} />
        </label>
        {storyReady && !planReady && looks.length > 1 && <label className="rg-field">Cartoon look
          <select value={chosenLook} disabled={busy} onChange={e => setLook(e.target.value)}>
            {LOOKS.filter(l => looks.includes(l.id)).map(l => <option key={l.id} value={l.id}>{l.label}</option>)}
          </select>
        </label>}
        <div className="rg-guided-actions">
          <Button type="button" variant="outline" disabled={busy || ready.rewrites_left < 1 || clean(feedback).length < 3 || dirty}
            onClick={() => act(async () => { await api.revise(ready.id, feedback); setFeedback('') },
              'The Creative Director is rewriting your script.')}>Rewrite script</Button>
          {!planReady && <Button type="button" disabled={busy || dirty || overLimit || (readyQuote && !readyQuote.enough)}
            onClick={() => act(async () => { if (storyReady && looks.length > 1) await api.setLook(ready.id, chosenLook); await api.approve(ready.id) }, 'Approved. Your video is on its way.')}>
            Looks good, make my video</Button>}
        </div>
        {dirty && <p className="rg-subtle">Save your changes first.</p>}
        {!dirty && rewriteHint(ready, feedback) && <p className="rg-subtle" role="note">{rewriteHint(ready, feedback)}</p>}
        {readyQuote && <p className="rg-subtle">{readyQuote.metered
          ? <>Making this video uses <strong>{readyQuote.total} credits</strong>{readyQuote.balance != null && <> (you have {readyQuote.balance})</>}. Credits for steps that do not finish come back automatically.</>
          : 'Included in your trial.'}</p>}
        {readyQuote && !readyQuote.enough && <p role="alert">Not enough credits left for this video this period.</p>}
        {!draftControls && <p><Button type="button" variant="outline" disabled={busy} onClick={() => { setRows([]); setEdits({}); setFeedback('') }}>Start a new script instead</Button></p>}
      </>}

      {latest.status === 'APPROVED' && latest.reel?.status === 'SUCCEEDED' && <>
        {video && <video className="rg-ad-reel-video" src={video} controls playsInline preload="metadata" />}
        <div className="rg-guided-actions">
          <Button type="button" onClick={() => act(async () => { window.location.assign(await reelApi.reelLink(shopId, latest.reel, true)) })}>Download MP4</Button>
          <Button type="button" variant="outline" onClick={() => { setRows([]); setVideo('') }}>Make another long video</Button>
        </div>
      </>}
      {(latest.status === 'FAILED' || (latest.status === 'APPROVED' && latest.reel?.status === 'FAILED')) &&
        <Button type="button" variant="outline" onClick={() => { setLine(latest.line || ""); setMinutes(latest.length_seconds / 60); setOptions({...DEFAULT_OPTIONS,...(latest.options || {})}); setVoice(latest.voice || "female"); setPicked(latest.photo_asset_ids || []); setRows([]); setTelemetry(null); setEta(null) }}>Try again</Button>}
    </Card>}

    {disconnected && !latest && <p role="status">Status connection interrupted. Reconnecting automatically.</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert" className="rg-quick-reel-error">{error}</p>}
    {(error || disconnected || writing || making || pending) && api && shopId && <Button type="button" variant="outline" disabled={busy} onClick={() => { setError(''); refresh() }}>Refresh script status</Button>}
  </div>
}
