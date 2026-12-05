import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import { useAuthorizedShops } from '../dashboard/useAuthorizedShops.js'
import { useSelectedShop } from '../dashboard/useSelectedShop.js'
import { Button } from '../../components/ui/button.jsx'
import { Card } from '../../components/ui/card.jsx'
import ActionCreditEstimate from '../subscription/ActionCreditEstimate.jsx'
import { createCampaignApi } from '../campaigns/campaign-api.mjs'
import { createVideoTransport } from '../video/video-transport.mjs'
import { findFeature4CpuRenderJob } from '../video/feature4-cpu-job-recovery.mjs'
import { renderFailureMessage } from '../guided/guided-flow-model.mjs'
import {
  QUICK_REEL_MAX_IMAGES, QUICK_REEL_STEPS, buildQuickReelRequest, eligibleReelImages,
  isId, progressKey, quickReelError, readProgress, stepPosition, todayIn,
} from './quick-reel-model.mjs'
import PremiumMotionReel from './PremiumMotionReel.jsx'
import AdReel from './AdReel.jsx'
import { eligibleAdReelImages } from './ad-reel-api.mjs'
import './quick-reel.css'

const env = import.meta.env || {}
// Same build switches as the campaign Reel path in Creative Studio.
const ENABLED = env.VITE_FEATURE4_PLAN_REVIEW_ENABLED === 'true' &&
  env.VITE_FEATURE4_PLAN_ISSUE_ENABLED === 'true' &&
  env.VITE_FEATURE4_CPU_RENDER_ENABLED === 'true'
const CPU_ROUTES = Object.freeze({
  create: campaign => '/campaigns/' + campaign + '/feature4-renders',
  status: job => '/feature4-render-jobs/' + job,
  download: job => '/feature4-render-jobs/' + job + '/download',
})
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

// The signed link is cross-origin, so the download attribute alone is ignored.
// Supabase Storage's download parameter makes it save as a file instead.
function downloadHref(url) {
  try { const u = new URL(url); u.searchParams.set('download', 'reel.mp4'); return u.toString() } catch { return url }
}

function storage() { try { return globalThis.sessionStorage } catch { return null } }

// One Reel without the 7-day campaign flow. Behind the scenes it makes a
// 1-day campaign draft and reuses the existing F4 CPU Reel path, so the same
// Trial quota, credits, image rights and tenant checks apply. No GPU.
export default function QuickReel() {
  const { client, user, configured } = useRetailAuth()
  const shopsQuery = useAuthorizedShops({ client, user, configured })
  const shops = (shopsQuery.data || []).filter(shop => ['OWNER', 'EDITOR'].includes(shop.membership?.role))
  const { shopId, selectShop } = useSelectedShop({ user, shops })
  const [assets, setAssets] = useState([])
  const [picked, setPicked] = useState([])
  const [brief, setBrief] = useState('')
  const [progress, setProgress] = useState(null)
  const [step, setStep] = useState('')
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [videoUrl, setVideoUrl] = useState('')
  const busy = useRef(false)
  const run = useRef(0)

  const api = useMemo(() => {
    try {
      return createCampaignApi({
        baseUrl: env.VITE_CAMPAIGN_API_BASE_URL || '',
        tokenProvider: () => client.getAccessToken(),
        supabaseOrigin: env.VITE_SUPABASE_URL || '',
        supabasePublishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY || '',
      })
    } catch { return null }
  }, [client])
  const cpuApi = useMemo(() => {
    if (!ENABLED) return null
    try {
      return createVideoTransport({
        enabled: true, baseUrl: env.VITE_CAMPAIGN_API_BASE_URL,
        tokenProvider: () => client.getAccessToken(),
        supabaseOrigin: env.VITE_SUPABASE_URL, routes: CPU_ROUTES,
      })
    } catch { return null }
  }, [client])
  const ready = Boolean(ENABLED && api && cpuApi && configured && user && shopId)
  const images = useMemo(() => eligibleReelImages(assets, shopId).slice(0, 24), [assets, shopId])
  // The ad reel also accepts CC0 / royalty-free / commercially licensed uploads.
  const adImages = useMemo(() => eligibleAdReelImages(assets, shopId).slice(0, 24), [assets, shopId])
  const [thumbs, setThumbs] = useState({})

  // Small previews through the private-media gateway (rechecks session and
  // membership). Object URLs are revoked on shop switch or unmount.
  useEffect(() => {
    let cancelled = false
    const made = []
    setThumbs({})
    const uploads = [...images, ...adImages].filter((item, i, all) => item.source === 'UPLOAD' &&
      all.findIndex(other => other.id === item.id) === i)
    for (const image of uploads) {
      client.downloadPrivateImage(shopId, image.id).then(({ blob }) => {
        if (cancelled) return
        const url = URL.createObjectURL(blob)
        made.push(url)
        setThumbs(prev => ({ ...prev, [image.id]: url }))
      }).catch(() => { /* label-only fallback */ })
    }
    return () => { cancelled = true; made.forEach(url => URL.revokeObjectURL(url)) }
  }, [client, shopId, images, adImages])

  // Shop switch: drop everything from the previous business, load its saved progress.
  useEffect(() => {
    run.current++
    setAssets([]); setPicked([]); setVideoUrl(''); setError(''); setStep('')
    setProgress(user && shopId ? readProgress(storage()?.getItem(progressKey(user.id, shopId))) : null)
    if (!user || !shopId || !configured) return
    let cancelled = false
    client.listMediaAssets(shopId).then(list => { if (!cancelled) setAssets(list) })
      .catch(cause => { if (!cancelled) setError(cause?.message || 'Your images could not be loaded.') })
    return () => { cancelled = true }
  }, [client, user?.id, shopId, configured])

  function save(next) {
    setProgress(next)
    try {
      if (next) storage()?.setItem(progressKey(user.id, shopId), JSON.stringify(next))
      else storage()?.removeItem(progressKey(user.id, shopId))
    } catch { /* storage unavailable: progress lives only in this tab */ }
  }

  function toggle(id) {
    setPicked(list => list.includes(id) ? list.filter(x => x !== id)
      : list.length >= QUICK_REEL_MAX_IMAGES ? list : [...list, id])
  }

  // Each stage first checks what already exists, so Continue after a reload or
  // an error never pays for a second campaign or render of the same reel.
  async function go() {
    if (!ready || busy.current) return
    busy.current = true
    const mine = ++run.current
    const shop = shopId
    const alive = () => mine === run.current
    setWorking(true); setError(''); setVideoUrl('')
    let p = progress
    try {
      if (!p) {
        const request = buildQuickReelRequest({ shopId: shop, brief, imageIds: picked, today: todayIn() })
        setStep('writing')
        const accepted = await api.createCampaign(request)
        if (accepted?.status !== 'PLANNING' || !isId(accepted?.campaign_id)) {
          throw Error('The reel was not confirmed. Check Campaigns before trying again.')
        }
        p = { campaignId: accepted.campaign_id, planId: null, jobId: null }
        save(p)
      }
      if (!p.jobId) {
        setStep('writing')
        let campaign = null
        for (let i = 0; i < 84 && alive(); i++) { // about 7 minutes
          campaign = await api.getCampaign(p.campaignId)
          if (campaign?.shop_id !== shop || campaign?.id !== p.campaignId) throw Error('This reel belongs to another business.')
          if (campaign.status !== 'PLANNING') break
          await sleep(5000)
        }
        if (!alive()) return
        if (campaign?.status === 'FAILED') throw Error('Writing the reel text failed. Press Start over to try again.')
        const day = campaign?.status === 'DRAFT' && Array.isArray(campaign.days) ? campaign.days[0] : null
        if (!day || !isId(day.id)) throw Error('The reel text is still being written. Press Continue in a minute.')

        if (!p.planId) {
          setStep('plan')
          const issued = await client.issueFeature4CreativePlan(shop, p.campaignId, day.id)
          p = { ...p, planId: issued.plan_id }
          save(p)
        }
        setStep('approve')
        const find = async () => (await client.listFeature4CreativePlans(shop)).find(x => x.id === p.planId)
        let plan = await find()
        if (plan?.state === 'DRAFT') {
          await client.reviewFeature4CreativePlan(shop, plan.id, plan.proposal_sha256)
          plan = await find()
        }
        if (!plan || plan.campaign_id !== p.campaignId || plan.state !== 'APPROVED' || typeof plan.review_sha256 !== 'string') {
          throw Error('The video plan could not be approved. Press Start over to make a new reel.')
        }

        setStep('render')
        const existing = await findFeature4CpuRenderJob({
          shopId: shop, planId: plan.id, reviewHash: plan.review_sha256,
          supabaseOrigin: env.VITE_SUPABASE_URL, publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
          tokenProvider: () => client.getAccessToken(),
        })
        if (existing && existing.campaign_id !== p.campaignId) throw Error('Existing render does not match this reel.')
        let jobId = existing?.job_id
        if (!jobId) {
          const job = await cpuApi.createReviewedCpu({
            shopId: shop, campaignId: p.campaignId, planId: plan.id, reviewHash: plan.review_sha256,
          })
          jobId = job.job_id
        }
        p = { ...p, jobId }
        save(p)
      }

      setStep('render')
      let job = null
      for (let i = 0; i < 150 && alive(); i++) { // about 25 minutes
        job = await cpuApi.status({ jobId: p.jobId, shopId: shop })
        if (job.status === 'SUCCEEDED' || job.status === 'FAILED') break
        await sleep(10000)
      }
      if (!alive()) return
      if (job?.status === 'FAILED') {
        const failure = renderFailureMessage(job.error_code, 'cpu')
        throw Error(failure.title + '. ' + failure.detail + ' Press Start over to make a new reel.')
      }
      if (job?.status !== 'SUCCEEDED') throw Error('The video is still rendering. Press Continue to check again.')
      const url = await cpuApi.download({ jobId: p.jobId, shopId: shop })
      if (!alive()) return
      setVideoUrl(url)
      setStep('done')
    } catch (cause) {
      if (alive()) setError(quickReelError(cause))
    } finally {
      busy.current = false
      if (alive()) setWorking(false)
    }
  }

  function startOver() {
    if (working) return
    run.current++
    save(null)
    setStep(''); setError(''); setVideoUrl('')
  }

  const position = stepPosition(step)
  const canStart = ready && !progress && !working && picked.length > 0 && brief.trim().length >= 10

  return <div className="rg-workspace-page rg-quick-reel">
    <div className="page-heading">
      <div><div className="eyebrow">CREATE</div><h1>Create a reel</h1>
        <p className="lead">Make one 30-second vertical Reel from your own images and a short description. No 7-day campaign needed.</p>
      </div>
    </div>

    {!ENABLED && <Card className="panel"><p role="status">Reel rendering is not switched on in this build yet.</p></Card>}
    {configured && !user && <p role="status"><Link to="/account">Sign in</Link> to create a reel.</p>}
    {configured && user && <label className="rg-creative-shop">Business
      <select aria-label="Reel business" value={shopId} disabled={working} onChange={event => selectShop(event.target.value)}>
        {!shopId && <option value="">No accessible business</option>}
        {shops.map(shop => <option key={shop.id} value={shop.id}>{shop.name}</option>)}
      </select>
    </label>}
    {configured && user && shopsQuery.isSuccess && !shops.length && <p role="status">No business yet. <Link to="/account">Create a business first.</Link></p>}

    {configured && user && shopId && <AdReel client={client} shopId={shopId} images={adImages} thumbs={thumbs} />}

    {ENABLED && shopId && !progress && <Card className="panel">
      <h2>1. Pick your images</h2>
      <p className="rg-subtle">Choose 1 to {QUICK_REEL_MAX_IMAGES} of your own images or posters. Upload new ones in the <Link to="/media-library">Media library</Link>.</p>
      {images.length === 0
        ? <p role="status">No usable images yet. Upload a PNG, JPG or WebP you own in the <Link to="/media-library">Media library</Link>.</p>
        : <ul className="rg-quick-reel-images" aria-label="Your images">
          {images.map((image, index) => <li key={image.id}>
            <label>
              <input type="checkbox" checked={picked.includes(image.id)} onChange={() => toggle(image.id)} disabled={working} />
              {thumbs[image.id] && <img src={thumbs[image.id]} alt="" />}
              {image.source === 'GENERATED' ? 'Poster' : 'Image'} {index + 1}
              <small>{image.mime_type.replace('image/', '').toUpperCase()}</small>
            </label>
          </li>)}
        </ul>}
      <h2>2. Describe the reel</h2>
      <label className="rg-field">What is it about?
        <textarea rows={3} maxLength={1500} value={brief} disabled={working}
          placeholder="Weekend sale: 20% off all sunglasses, visit our store on MG Road."
          onChange={event => setBrief(event.target.value)} />
      </label>
      <p className="rg-subtle">This uses 1 campaign and 1 Reel render from your plan, the same as a Reel made in a campaign. Failed jobs are refunded automatically.</p>
      <ActionCreditEstimate client={client} shopId={shopId} operation="feature4_cpu_render" label="Reel render" />
      <div className="rg-guided-actions">
        <Button type="button" onClick={go} disabled={!canStart}>Create my reel</Button>
      </div>
    </Card>}

    {progress && <Card className="panel" aria-label="Reel progress">
      <h2>Your reel</h2>
      <ol className="rg-quick-reel-steps">
        {QUICK_REEL_STEPS.map((item, index) => <li key={item.id}
          className={index < position || step === 'done' ? 'is-done' : index === position ? 'is-current' : ''}>
          <span aria-hidden="true">{index < position || step === 'done' ? '✓' : index + 1}</span>{item.label}
        </li>)}
      </ol>
      {working && <p role="status">Working… writing and rendering usually takes a few minutes. You can leave this page and come back.</p>}
      {videoUrl && <div className="rg-quick-reel-result">
        <video src={videoUrl} controls playsInline preload="metadata" />
        <div className="rg-guided-actions">
          <Button asChild><a href={downloadHref(videoUrl)} download="reel.mp4">Download MP4</a></Button>
          <Button asChild variant="outline"><Link to="/creative-studio">Auto-edit or review in Creative Studio</Link></Button>
        </div>
      </div>}
      <div className="rg-guided-actions">
        {!working && step !== 'done' && <Button type="button" onClick={go} disabled={!ready}>Continue</Button>}
        {!working && step === 'done' && <Button type="button" variant="outline" onClick={go}>Refresh download link</Button>}
        {!working && <Button type="button" variant="outline" onClick={startOver}>Start over</Button>}
      </div>
    </Card>}

    {configured && user && shopId && <PremiumMotionReel client={client} shopId={shopId} images={images} thumbs={thumbs} />}

    {error && <p role="alert" className="rg-quick-reel-error">{error}</p>}
  </div>
}
