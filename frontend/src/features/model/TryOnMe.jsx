import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '../../components/ui/button.jsx'
import { Card } from '../../components/ui/card.jsx'
import {
  SELF_TRYON_TEXT_MAX, SELF_TRYON_UPLOAD_NOTE, cleanGarmentText, createSelfTryOnApi, selfTryOnError,
  selfTryOnStatusText,
} from './self-tryon-api.mjs'

const env = import.meta.env || {}
export const SELF_TRYON_ENABLED = env.VITE_SELF_TRYON_ENABLED === 'true'
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp']
const POLL_MS = 20000

// "Try a garment on me": the owner uploads one garment photo, describes it in
// one line and taps Make. A GPU makes up to 5 pictures of their saved model
// wearing it; the GPU stops by itself after each run.
export default function TryOnMe({ client, shopId, hasModel }) {
  const [garment, setGarment] = useState(null) // {asset, url}
  const [text, setText] = useState('')
  const [rows, setRows] = useState([])
  const [pictures, setPictures] = useState({}) // asset id -> signed url
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const shopRef = useRef(shopId)
  const urls = useRef([])

  const api = useMemo(() => {
    if (!SELF_TRYON_ENABLED) return null
    try {
      return createSelfTryOnApi({ origin: env.VITE_SUPABASE_URL, publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
        tokenProvider: () => client.getAccessToken() })
    } catch { return null }
  }, [client])

  useEffect(() => () => urls.current.forEach(url => URL.revokeObjectURL(url)), [])

  const latest = rows[0] || null
  const open = latest && (latest.status === 'QUEUED' || latest.status === 'RUNNING')

  useEffect(() => {
    shopRef.current = shopId
    setRows([]); setPictures({}); setError('')
    if (!api || !shopId) return
    let cancelled = false
    let timer = null
    async function load() {
      try {
        const next = await api.list(shopId, 5)
        if (cancelled || shopRef.current !== shopId) return
        setRows(next)
        if (next[0] && ['QUEUED', 'RUNNING'].includes(next[0].status)) timer = setTimeout(load, POLL_MS)
      } catch (cause) {
        if (!cancelled) setError(cause?.message || 'Try-on status could not be loaded.')
      }
    }
    load()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [api, shopId, open])

  // Signed picture links last 60 seconds; fetch them when a finished try-on shows.
  useEffect(() => {
    if (!api || !latest || latest.status !== 'SUCCEEDED') return
    let cancelled = false
    Promise.all(latest.output_asset_ids.map(id => api.pictureLink(shopId, id).then(url => [id, url]).catch(() => [id, ''])))
      .then(pairs => { if (!cancelled) setPictures(Object.fromEntries(pairs)) })
    return () => { cancelled = true }
  }, [api, shopId, latest])

  async function addGarment(file) {
    if (!file || !IMAGE_TYPES.includes(file.type)) { setError('Choose a PNG, JPEG or WebP photo.'); return }
    setBusy('upload'); setError('')
    try {
      const asset = await client.uploadImageAsset(shopId, {
        file, licenseName: 'owned', attribution: SELF_TRYON_UPLOAD_NOTE, confirmedRights: true,
      })
      const url = URL.createObjectURL(file)
      urls.current.push(url)
      setGarment({ asset: asset.id, url })
    } catch (cause) {
      setError(cause?.message || 'The garment photo could not be uploaded.')
    } finally {
      setBusy('')
    }
  }

  async function make() {
    if (!api || busy || open || !garment) return
    setBusy('make'); setError('')
    try {
      await api.request(shopId, garment.asset, text)
      const next = await api.list(shopId, 5)
      if (shopRef.current === shopId) setRows(next)
      setGarment(null); setText('')
    } catch (cause) {
      setError(selfTryOnError(cause))
    } finally {
      setBusy('')
    }
  }

  if (!SELF_TRYON_ENABLED) return null
  const clean = cleanGarmentText(text)
  const canMake = Boolean(api && shopId && hasModel && garment && clean.length >= 3 && !open && !busy)

  return <Card className="panel rg-try-on-me" aria-label="Try a garment on me">
    <h2>Try a garment on me</h2>
    <p className="rg-subtle">Upload a photo of one garment from your shop and say what it is. We make up to 5 pictures of
      your model wearing it on a GPU, in about 6 to 10 minutes. Best results: one garment per photo, laid flat or on a
      hanger, in good light. Up to 5 try-ons a day.</p>
    {!hasModel && <p role="status">Save your model above first.</p>}
    {hasModel && !open && <>
      <label className="rg-upload">Garment photo{' '}
        <input type="file" accept={IMAGE_TYPES.join(',')} disabled={Boolean(busy) || !shopId}
          onChange={event => { addGarment(event.target.files?.[0]); event.target.value = '' }} />
      </label>
      {busy === 'upload' && <p role="status">Uploading privately…</p>}
      {garment && <img src={garment.url} alt="Garment to try on" width="120" height="120" style={{ objectFit: 'cover' }} />}
      <label className="rg-field">What is it?
        <input type="text" maxLength={SELF_TRYON_TEXT_MAX} value={text} disabled={Boolean(busy)}
          placeholder="Navy blue polo, flat collar, two orange buttons, white logo patch on the chest"
          onChange={event => setText(event.target.value)} />
      </label>
      <div className="rg-guided-actions">
        <Button type="button" onClick={make} disabled={!canMake}>{busy === 'make' ? 'Starting…' : 'Make try-on pictures'}</Button>
      </div>
    </>}
    {latest && <div role="status" className="rg-try-on-status">
      <p>{selfTryOnStatusText(latest)}</p>
      {latest.status === 'SUCCEEDED' && <ul className="rg-try-on-pictures" aria-label="Try-on pictures">
        {latest.output_asset_ids.map((id, index) => <li key={id}>
          {pictures[id]
            ? <a href={pictures[id]} target="_blank" rel="noreferrer"><img src={pictures[id]} alt={'Try-on picture ' + (index + 1)}
              width="192" height="256" style={{ objectFit: 'cover' }} /></a>
            : <span className="rg-subtle">Picture {index + 1} loading…</span>}
        </li>)}
      </ul>}
    </div>}
    {error && <p role="alert">{error}</p>}
  </Card>
}
