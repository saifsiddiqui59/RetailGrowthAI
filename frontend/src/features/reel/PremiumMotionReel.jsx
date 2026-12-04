import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '../../components/ui/button.jsx'
import { Card } from '../../components/ui/card.jsx'
import {
  GPU_REEL_PROMPT_MAX, cleanMotionLine, createGpuReelApi, gpuReelError, gpuReelStatusText,
} from './gpu-reel-api.mjs'

const env = import.meta.env || {}
export const PREMIUM_MOTION_ENABLED = env.VITE_FEATURE5_GPU_REEL_ENABLED === 'true'
const POLL_MS = 30000

// "Premium motion (GPU)" choice for Create a reel: one uploaded photo plus one
// line becomes a ~4 s AI-animated vertical clip on a serverless T4 GPU. The
// GPU only runs inside the always-deallocate wrapper, one request at a time.
export default function PremiumMotionReel({ client, shopId, images = [], thumbs = {}, canCreate = true }) {
  const uploads = useMemo(() => images.filter(image => image.source === 'UPLOAD' &&
    ['image/png', 'image/jpeg', 'image/webp'].includes(image.mime_type)), [images])
  const [picked, setPicked] = useState('')
  const [line, setLine] = useState('')
  const [rows, setRows] = useState([])
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [link, setLink] = useState('')
  const shopRef = useRef(shopId)

  const api = useMemo(() => {
    if (!PREMIUM_MOTION_ENABLED) return null
    try {
      return createGpuReelApi({ origin: env.VITE_SUPABASE_URL, publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
        tokenProvider: () => client.getAccessToken() })
    } catch { return null }
  }, [client])

  const latest = rows[0] || null
  const open = latest && (latest.status === 'QUEUED' || latest.status === 'RUNNING')

  useEffect(() => {
    shopRef.current = shopId
    setRows([]); setPicked(''); setLink(''); setError('')
    if (!api || !shopId) return
    let cancelled = false
    let timer = null
    async function load() {
      try {
        const next = await api.list(shopId, 5)
        if (!cancelled && shopRef.current === shopId) setRows(next)
        if (!cancelled && next[0] && ['QUEUED', 'RUNNING'].includes(next[0].status)) timer = setTimeout(load, POLL_MS)
      } catch (cause) {
        if (!cancelled) setError(cause?.message || 'Premium motion status could not be loaded.')
      }
    }
    load()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [api, shopId, open])

  async function start() {
    if (!api || sending || open) return
    setSending(true); setError(''); setLink('')
    try {
      await api.request(shopId, picked, line)
      const next = await api.list(shopId, 5)
      if (shopRef.current === shopId) setRows(next)
      setLine('')
    } catch (cause) {
      setError(gpuReelError(cause))
    } finally {
      setSending(false)
    }
  }

  async function download(row) {
    setError('')
    try {
      const url = await api.downloadLink(shopId, row.output_asset_id)
      setLink(url)
      window.location.assign(url)
    } catch (cause) {
      setError(cause?.message || 'The reel download was denied.')
    }
  }

  if (!PREMIUM_MOTION_ENABLED) return null
  const clean = cleanMotionLine(line)
  const canStart = Boolean(api && shopId && canCreate && picked && clean.length >= 3 && !open && !sending)

  return <Card className="panel rg-premium-motion" aria-label="Premium motion (GPU)">
    <h2>Premium motion (GPU)</h2>
    <p className="rg-subtle">Animate one of your photos into a short AI motion clip (about 4 seconds, vertical 720×1248 MP4) on a GPU.
      It waits for the next GPU slot (usually within 10 minutes) and takes about 10 to 15 minutes. Up to 3 per business per day.</p>
    {canCreate && !open && <>
      {uploads.length === 0
        ? <p role="status">Upload a photo you own in the Media library first.</p>
        : <ul className="rg-quick-reel-images" aria-label="Photo to animate">
          {uploads.map((image, index) => <li key={image.id}>
            <label>
              <input type="radio" name="rg-premium-motion-photo" checked={picked === image.id}
                onChange={() => setPicked(image.id)} disabled={sending} />
              {thumbs[image.id] && <img src={thumbs[image.id]} alt="" />}
              Photo {index + 1}
            </label>
          </li>)}
        </ul>}
      <label className="rg-field">Describe the motion
        <input type="text" maxLength={GPU_REEL_PROMPT_MAX} value={line} disabled={sending}
          placeholder="Slow push-in on the silk saree, soft light shimmering on the gold border"
          onChange={event => setLine(event.target.value)} />
      </label>
      <div className="rg-guided-actions">
        <Button type="button" onClick={start} disabled={!canStart}>Make premium motion reel</Button>
      </div>
    </>}
    {latest && <div role="status" className="rg-premium-motion-status">
      <p>{gpuReelStatusText(latest)}</p>
      {latest.status === 'SUCCEEDED' && <div className="rg-guided-actions">
        <Button type="button" onClick={() => download(latest)}>Download MP4</Button>
      </div>}
    </div>}
    {rows.slice(1).some(row => row.status === 'SUCCEEDED') && <details>
      <summary>Earlier premium motion reels</summary>
      <ul>{rows.slice(1).filter(row => row.status === 'SUCCEEDED').map(row => <li key={row.id}>
        {new Date(row.created_at).toLocaleString()} <Button type="button" variant="outline" onClick={() => download(row)}>Download</Button>
      </li>)}</ul>
    </details>}
    {link && <p className="rg-subtle"><a href={link}>Download again</a> (link works for 60 seconds)</p>}
    {error && <p role="alert" className="rg-quick-reel-error">{error}</p>}
  </Card>
}
