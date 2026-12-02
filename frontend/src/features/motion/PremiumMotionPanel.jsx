/** Feature 5 Premium AI Motion status panel. Default OFF.
 *
 * Renders nothing unless VITE_FEATURE5_PREMIUM_MOTION_ENABLED is 'true' with
 * a valid Supabase origin and publishable key, so pilot users never see an
 * inactive feature. Shows only retailer-safe status read under the user's own
 * JWT. Queuing new clips is not offered while the GPU is off.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPremiumMotionApi, premiumMotionEnabled, statusLabel } from './premium-motion-api.mjs'

export default function PremiumMotionPanel({ client, shopId, env = import.meta.env }) {
  const api = useMemo(() => premiumMotionEnabled(env) && client?.configured
    ? createPremiumMotionApi({ supabaseUrl: env.VITE_SUPABASE_URL,
        publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
        tokenProvider: () => client.getAccessToken() })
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

  return (
    <section className="f5-premium-motion" aria-labelledby="f5-premium-motion-title">
      <header className="rg-motion-header"><div><span className="rg-motion-kicker">MOTION STUDIO / PRIVATE JOBS</span><h3 id="f5-premium-motion-title">Premium AI motion</h3></div><button type="button" disabled={state.busy} onClick={refresh}>Refresh status</button></header>
      <div className="rg-motion-workbench"><div className="rg-motion-stage"><div className="rg-motion-aperture" aria-hidden="true"><span>9:16</span></div><h4>Motion clip workspace</h4><p>Premium AI motion is coming soon. Short AI motion clips made from your approved shots will appear here once it is switched on for your shop.</p></div>
      <div className="rg-motion-jobs"><h4>Private job history</h4>
      {state.message && <p role="alert">{state.message}</p>}
      <ul aria-live="polite">
        {jobs.map(job => (
          <li key={job.job_id}>
            <span>{statusLabel(job.status)}</span>{' '}
            <time dateTime={job.created_at}>{new Date(job.created_at).toLocaleString()}</time>
          </li>
        ))}
        {!jobs.length && !state.busy && !state.message && <li>No motion clips yet.</li>}
      </ul></div></div>
    </section>
  )
}
