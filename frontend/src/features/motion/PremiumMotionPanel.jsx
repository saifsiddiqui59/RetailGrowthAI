/** Feature 5 Premium AI Motion retailer panel. Default OFF.
 *
 * Renders nothing unless VITE_FEATURE5_PREMIUM_MOTION_ENABLED is 'true' and a
 * configured HTTPS API origin exists, so pilot users never see an inactive
 * feature. Not mounted yet: mounting happens with the reviewed backend route
 * registration at activation time (see feature5_motion/NATIVE_HTTP_HANDOFF_20261201.md).
 * Shows only retailer-safe status; never prompts for prices, prompts or credits.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPremiumMotionApi, premiumMotionEnabled, statusLabel } from './premium-motion-api.mjs'

export default function PremiumMotionPanel({ client, shopId, approvedShot = null, onOpenOutput = null }) {
  const env = import.meta.env
  const api = useMemo(() => premiumMotionEnabled(env) && client?.configured
    ? createPremiumMotionApi({ baseUrl: env.VITE_CAMPAIGN_API_BASE_URL, tokenProvider: () => client.getAccessToken() })
    : null, [client, env])
  const [state, setState] = useState({ shopId, jobs: [], busy: false, message: '' })
  const current = useRef(shopId)
  current.current = shopId

  const refresh = useCallback(async () => {
    if (!api || !shopId) return
    const scope = shopId
    setState(s => ({ ...s, busy: true }))
    try {
      const jobs = await api.listJobs(scope)
      if (current.current === scope) setState({ shopId: scope, jobs, busy: false, message: '' })
    } catch (error) {
      if (current.current === scope) setState({ shopId: scope, jobs: [], busy: false, message: error.message })
    }
  }, [api, shopId])

  useEffect(() => {
    setState({ shopId, jobs: [], busy: false, message: '' })
    refresh()
  }, [shopId, refresh])

  if (!api) return null
  // Never render another shop's rows during a shop switch.
  const jobs = state.shopId === shopId ? state.jobs : []

  async function queue() {
    if (!approvedShot) return
    const scope = shopId
    setState(s => ({ ...s, busy: true, message: '' }))
    try {
      await api.submit({ shopId: scope, campaignId: approvedShot.campaignId,
        approvalId: approvedShot.approvalId, jobId: approvedShot.jobId })
      if (current.current === scope) await refresh()
    } catch (error) {
      if (current.current === scope) setState(s => ({ ...s, busy: false, message: error.message }))
    }
  }

  return (
    <section className="f5-premium-motion" aria-labelledby="f5-premium-motion-title">
      <h3 id="f5-premium-motion-title">Premium AI motion</h3>
      <p>Turn an approved shot into a short AI motion clip. Credits are only charged when the clip is ready.</p>
      {approvedShot && <button type="button" disabled={state.busy} onClick={queue}>Generate motion clip</button>}
      <button type="button" disabled={state.busy} onClick={refresh}>Refresh status</button>
      {state.message && <p role="alert">{state.message}</p>}
      <ul aria-live="polite">
        {jobs.map(job => (
          <li key={job.job_id}>
            <span>{statusLabel(job.status)}</span>{' '}
            <time dateTime={job.created_at}>{new Date(job.created_at).toLocaleString()}</time>
            {job.output_ready && onOpenOutput &&
              <button type="button" onClick={() => onOpenOutput({ shopId, assetId: job.output_asset_id })}>Preview</button>}
          </li>
        ))}
        {!jobs.length && !state.busy && !state.message && <li>No motion clips yet.</li>}
      </ul>
    </section>
  )
}
