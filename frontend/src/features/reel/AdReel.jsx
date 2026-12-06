import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '../../components/ui/button.jsx'
import { Card } from '../../components/ui/card.jsx'
import {
  AD_REEL_LENGTHS, AD_REEL_LINE_MAX, AD_REEL_LIVE_MAX, AD_REEL_MAX_PHOTOS, AD_REEL_STEPS, adReelError,
  adReelStatusText, cleanAdLine, createAdReelApi, lengthQuote, stepIndex, suggestedPhotos,
} from './ad-reel-api.mjs'

const env = import.meta.env || {}
export const AD_REEL_ENABLED = env.VITE_AD_REEL_ENABLED === 'true'
const POLL_MS = 20000

// One click: uploaded cloth photos + one line -> a vertical ad reel (30 s to
// 15 min) with an AI script, voice, captions and music, rendered on CPU; GPU
// only when "Allow AI motion (GPU)" is ticked. The full
// credit price is shown and reserved before anything runs; unfinished steps
// are refunded if the reel fails.
const SHOT_KIND = Object.freeze({ photo: 'Photo with camera move', poster: 'Poster card', ai_motion: 'AI motion', end_card: 'Call-to-action card' })

export default function AdReel({ client, shopId, images = [], thumbs = {}, canCreate = true }) {
  const uploads = useMemo(() => images.filter(image => image.source === 'UPLOAD' &&
    ['image/png', 'image/jpeg', 'image/webp'].includes(image.mime_type)), [images])
  const [picked, setPicked] = useState([])
  const [seconds, setSeconds] = useState(30)
  const [line, setLine] = useState('')
  const [voice, setVoice] = useState('female')
  const [quote, setQuote] = useState(null)
  const [motionQuote, setMotionQuote] = useState(null)
  const [motion, setMotion] = useState(false)
  const [rows, setRows] = useState([])
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [video, setVideo] = useState('')
  const shopRef = useRef(shopId)

  const api = useMemo(() => {
    if (!AD_REEL_ENABLED) return null
    try {
      return createAdReelApi({ origin: env.VITE_SUPABASE_URL, publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
        tokenProvider: () => client.getAccessToken() })
    } catch { return null }
  }, [client])

  const latest = rows[0] || null
  const open = latest && (latest.status === 'QUEUED' || latest.status === 'RUNNING')

  useEffect(() => {
    shopRef.current = shopId
    setRows([]); setPicked([]); setSeconds(30); setVideo(''); setError(''); setQuote(null); setMotionQuote(null); setMotion(false)
    if (!api || !shopId) return
    let cancelled = false
    if (canCreate) api.quote(shopId).then(q => { if (!cancelled) setQuote(q) }).catch(() => { /* price unavailable */ })
    // The AI motion option only shows once its price can be read.
    if (canCreate) api.motionQuote(shopId).then(q => { if (!cancelled) setMotionQuote(q) }).catch(() => {})
    return () => { cancelled = true }
  }, [api, shopId, canCreate])

  useEffect(() => {
    if (!api || !shopId) return
    let cancelled = false
    let timer = null
    async function load() {
      try {
        const next = await api.list(shopId, 5)
        if (cancelled || shopRef.current !== shopId) return
        setRows(next)
        if (next[0] && ['QUEUED', 'RUNNING'].includes(next[0].status)) timer = setTimeout(load, POLL_MS)
        else if (next[0]?.status === 'SUCCEEDED') {
          api.videoLink(shopId, next[0].output_asset_id).then(url => { if (!cancelled) setVideo(url) }).catch(() => {})
        }
      } catch (cause) {
        if (!cancelled) setError(cause?.message || 'Ad reel status could not be loaded.')
      }
    }
    load()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [api, shopId, open])

  async function start() {
    if (!api || sending || open) return
    setSending(true); setError(''); setVideo('')
    try {
      await api.request(shopId, picked, line, voice, motion && Boolean(motionQuote), seconds)
      const next = await api.list(shopId, 5)
      if (shopRef.current === shopId) setRows(next)
      setLine('')
      api.quote(shopId).then(setQuote).catch(() => {})
    } catch (cause) {
      setError(adReelError(cause))
    } finally {
      setSending(false)
    }
  }

  async function download(row) {
    setError('')
    try {
      window.location.assign(await api.videoLink(shopId, row.output_asset_id, true))
    } catch (cause) {
      setError(cause?.message || 'The ad reel download was denied.')
    }
  }

  if (!AD_REEL_ENABLED) return null
  const clean = cleanAdLine(line)
  const extra = motion && motionQuote ? motionQuote.credits : 0
  const priced = quote ? lengthQuote(quote, seconds) : null
  const enough = !priced || !priced.metered || priced.balance == null || priced.balance >= priced.total + extra
  const canStart = Boolean(api && shopId && canCreate && picked.length > 0 && clean.length >= 3 && !open && !sending && enough)
  const suggest = suggestedPhotos(seconds)
  function togglePhoto(id) {
    setPicked(now => now.includes(id) ? now.filter(x => x !== id)
      : seconds === 30 ? [id] : now.length >= AD_REEL_MAX_PHOTOS ? now : [...now, id])
  }
  const at = latest ? stepIndex(latest.step) : -1
  const script = latest?.script && Array.isArray(latest.script.lines) ? latest.script : null

  return <Card className="panel rg-ad-reel" aria-label="Make my ad reel">
    <h2>Make my ad reel</h2>
    <p className="rg-subtle">Pick your clothing photos and write one line. We improve your prompt, write the script,
      record a voice-over, add captions and music, and make a vertical reel on CPU. A 30-second reel takes about 10 to 15 minutes.</p>
    {canCreate && !open && <>
      <fieldset className="rg-field rg-ad-reel-length">
        <legend>Reel length</legend>
        {AD_REEL_LENGTHS.map(x => <label key={x.seconds}>
          <input type="radio" name="rg-ad-reel-length" checked={seconds === x.seconds}
            disabled={sending || x.seconds > AD_REEL_LIVE_MAX}
            onChange={() => { setSeconds(x.seconds); if (x.seconds === 30) setPicked(now => now.slice(0, 1)) }} />
          {' '}{x.label}{x.seconds > AD_REEL_LIVE_MAX ? ' (coming soon)' : ''}
        </label>)}
      </fieldset>
      {uploads.length === 0
        ? <p role="status">Upload a photo you own in the Media library first.</p>
        : <>
          <p className="rg-subtle">{seconds === 30 ? 'Pick one photo.'
            : 'One photo is enough. You can add more (up to ' + AD_REEL_MAX_PHOTOS + ', about ' + suggest + ' works well), in the order they should appear.'}
            {seconds > 30 && picked.length > 0 && ' ' + picked.length + ' picked.'}</p>
          <ul className="rg-quick-reel-images" aria-label="Photos for the ad">
            {uploads.map((image, index) => <li key={image.id}>
              <label>
                <input type={seconds === 30 ? 'radio' : 'checkbox'} name="rg-ad-reel-photo" checked={picked.includes(image.id)}
                  onChange={() => togglePhoto(image.id)} disabled={sending} />
                {thumbs[image.id] && <img src={thumbs[image.id]} alt="" />}
                Photo {index + 1}{picked.includes(image.id) && seconds > 30 ? ' (#' + (picked.indexOf(image.id) + 1) + ')' : ''}
              </label>
            </li>)}
          </ul>
        </>}
      <label className="rg-field">What should the ad say?
        <input type="text" maxLength={AD_REEL_LINE_MAX} value={line} disabled={sending}
          placeholder="New festive silk sarees, perfect for Diwali, visit our MG Road store"
          onChange={event => setLine(event.target.value)} />
      </label>
      <fieldset className="rg-field rg-ad-reel-voice">
        <legend>Voice</legend>
        <label><input type="radio" name="rg-ad-reel-voice" checked={voice === 'female'} onChange={() => setVoice('female')} disabled={sending} /> Female</label>
        <label><input type="radio" name="rg-ad-reel-voice" checked={voice === 'male'} onChange={() => setVoice('male')} disabled={sending} /> Male</label>
      </fieldset>
      {motionQuote && <label className="rg-field rg-ad-reel-motion">
        <input type="checkbox" checked={motion} disabled={sending} onChange={event => setMotion(event.target.checked)} />
        {' '}Allow AI motion (GPU): the script writer may bring your photo to life for one moment that needs real movement.
        {quote?.metered ? ' Up to +' + motionQuote.credits + ' credits, only charged if the shot is used.' : ''}
        <span className="rg-subtle"> Can add about 15 minutes.</span>
      </label>}
      {priced && <div className="rg-ad-reel-quote" aria-label="Ad reel price">
        {priced.metered
          ? <>
            <p><strong>{priced.total + extra} credits</strong> in total{priced.balance != null && <> (you have {priced.balance})</>}. Credits for steps that do not finish come back automatically.</p>
            <ul>{priced.steps.map(s => <li key={s.operation}>{s.label}: {s.credits} credits</li>)}
              {extra > 0 && <li>AI motion shot (GPU): {extra} credits</li>}</ul>
            {!enough && <p role="alert">Not enough credits left for an ad reel this period.</p>}
          </>
          : <p className="rg-subtle">Included in your trial. Up to 5 ad reels per day.</p>}
      </div>}
      <div className="rg-guided-actions">
        <Button type="button" onClick={start} disabled={!canStart}>Make my ad reel</Button>
      </div>
    </>}
    {latest && <div role="status" className="rg-ad-reel-status">
      <p>{adReelStatusText(latest)}</p>
      {latest.status !== 'FAILED' && <ol className="rg-quick-reel-steps">
        {AD_REEL_STEPS.slice(1).map((item, i) => {
          const index = i + 1
          const done = latest.status === 'SUCCEEDED' || index < at
          return <li key={item.id} className={done ? 'is-done' : index === at ? 'is-current' : ''}>
            <span aria-hidden="true">{done ? '✓' : index}</span>{item.label}
          </li>
        })}
      </ol>}
      {script && <details>
        <summary>Script</summary>
        {script.hook && <p><strong>{script.hook}</strong></p>}
        <ol>{script.lines.map((l, i) => <li key={i}>{l.say}</li>)}</ol>
        {script.cta && <p>{script.cta}</p>}
        {Array.isArray(script.shot_plan) && script.shot_plan.length > 0 && <>
          <p><strong>Shot plan</strong> (what each second shows, and where it is made)</p>
          <ul className="rg-ad-reel-plan">{script.shot_plan.map((x, i) => <li key={i}>
            {Number(x.from).toFixed(1)}–{Number(x.to).toFixed(1)} s: {SHOT_KIND[x.kind] || 'Photo'} ({x.runs_on === 'GPU' ? 'GPU' : 'CPU'})
            {x.runs_on === 'GPU' && typeof x.gpu_prompt === 'string' && <div className="rg-subtle">GPU prompt: {x.gpu_prompt}</div>}
          </li>)}</ul>
        </>}
      </details>}
      {latest.status === 'SUCCEEDED' && <>
        {video && <video className="rg-ad-reel-video" src={video} controls playsInline preload="metadata" />}
        <div className="rg-guided-actions">
          <Button type="button" onClick={() => download(latest)}>Download MP4</Button>
        </div>
        {Number.isInteger(latest.credits_charged) && latest.credits_charged > 0 &&
          <p className="rg-subtle">Used {latest.credits_charged} credits.</p>}
      </>}
    </div>}
    {rows.slice(1).some(row => row.status === 'SUCCEEDED') && <details>
      <summary>Earlier ad reels</summary>
      <ul>{rows.slice(1).filter(row => row.status === 'SUCCEEDED').map(row => <li key={row.id}>
        {new Date(row.created_at).toLocaleString()} <Button type="button" variant="outline" onClick={() => download(row)}>Download</Button>
      </li>)}</ul>
    </details>}
    {error && <p role="alert" className="rg-quick-reel-error">{error}</p>}
  </Card>
}
