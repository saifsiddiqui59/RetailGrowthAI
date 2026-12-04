import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import { useAuthorizedShops } from '../dashboard/useAuthorizedShops.js'
import { useSelectedShop } from '../dashboard/useSelectedShop.js'
import { validateActionCreditEstimate } from '../subscription/action-credit-estimate.mjs'
import { Badge } from '../../components/ui/badge.jsx'
import { Button } from '../../components/ui/button.jsx'
import { Card } from '../../components/ui/card.jsx'
import { GUIDED_STEPS, PREMIUM_MOTION_NOTE, creditCostLine, publishMode, stepIndex } from './guided-flow-model.mjs'
import './guided-flow.css'

const STORE = 'rgai-guided-step:'
function readStep(shopId) {
  try { return stepIndex(window.sessionStorage.getItem(STORE + shopId) || '') } catch { return 0 }
}

// One guided path through the existing tools. Shows the credit cost of the
// current step before the person opens it; never starts a job by itself.
export default function GuidedCampaignFlow() {
  const { client, user, configured } = useRetailAuth()
  const shopsQuery = useAuthorizedShops({ client, user, configured })
  const shops = shopsQuery.data || []
  const { shopId, selectShop } = useSelectedShop({ user, shops })
  const [current, setCurrent] = useState(0)
  const [estimate, setEstimate] = useState({ key: '', value: null, failed: false })
  const seq = useRef(0)
  const step = GUIDED_STEPS[current]
  const mode = publishMode(import.meta.env || {})

  useEffect(() => { setCurrent(shopId ? readStep(shopId) : 0) }, [shopId])
  useEffect(() => {
    if (!shopId) return
    try { window.sessionStorage.setItem(STORE + shopId, GUIDED_STEPS[current].id) } catch { /* storage unavailable */ }
  }, [shopId, current])

  async function loadEstimate() {
    const request = ++seq.current
    const key = shopId + ':' + step.operation
    setEstimate({ key, value: null, failed: false })
    try {
      const value = validateActionCreditEstimate(await client.getCreditEstimate(shopId, step.operation), shopId, step.operation)
      if (request === seq.current) setEstimate({ key, value, failed: false })
    } catch {
      if (request === seq.current) setEstimate({ key, value: null, failed: true })
    }
  }
  useEffect(() => {
    if (!configured || !user || !shopId || !step.operation || typeof client?.getCreditEstimate !== 'function') return
    loadEstimate()
    return () => { seq.current++ }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [configured, user?.id, shopId, step.operation])

  const estimateKey = shopId + ':' + step.operation
  const scoped = estimate.key === estimateKey ? estimate : { value: null, failed: false }

  return <div className="rg-workspace-page rg-guided">
    <div className="page-heading">
      <div><div className="eyebrow">CREATE &amp; MANAGE</div><h1>Guided campaign</h1>
        <p className="lead">Six steps from a short brief to a poster and Reel you can share. You see the credit cost before every step, and nothing starts until you press the button in that tool.</p>
        <p>Only need one video? <Link to="/reel">Create a reel</Link> from your images without a full campaign.</p>
      </div>
    </div>
    {configured && user && <label className="rg-creative-shop">Business
      <select aria-label="Guided campaign business" value={shopId} onChange={event => selectShop(event.target.value)}>
        {!shopId && <option value="">No accessible business</option>}
        {shops.map(shop => <option key={shop.id} value={shop.id}>{shop.name}</option>)}
      </select>
    </label>}
    {shopsQuery.isError && <p role="alert">Your businesses could not be loaded. <Button variant="outline" size="sm" onClick={() => shopsQuery.refetch()}>Try again</Button></p>}
    {configured && user && shopsQuery.isSuccess && !shops.length && <p role="status">No business yet. <Link to="/account">Create a business first.</Link></p>}

    <ol className="rg-guided-steps" aria-label="Campaign steps">
      {GUIDED_STEPS.map((item, index) => <li key={item.id}
        className={index === current ? 'is-current' : index < current ? 'is-done' : ''}>
        <button type="button" onClick={() => setCurrent(index)} aria-current={index === current ? 'step' : undefined}>
          <span aria-hidden="true">{index < current ? '✓' : index + 1}</span>{item.title}
        </button>
      </li>)}
    </ol>

    <Card className="panel rg-guided-card" aria-label={'Step ' + (current + 1) + ': ' + step.title}>
      <div className="eyebrow">STEP {current + 1} OF {GUIDED_STEPS.length}</div>
      <h2>{step.title}</h2>
      <p>{step.description}</p>
      <div className="rg-guided-cost" role="status">
        <strong>Credit cost:</strong>{' '}
        {step.operation && scoped.failed
          ? <>The credit cost could not be checked. The server still checks your credits before any job starts.{' '}
              <Button variant="outline" size="sm" onClick={loadEstimate}>Check again</Button></>
          : step.operation && (!configured || !user || !shopId)
            ? 'Sign in and pick a business to see the cost.'
            : creditCostLine(step, scoped.value)}
      </div>
      {step.id === 'share' && <div className="rg-guided-share">
        {mode === 'publish'
          ? <p>Your social accounts are connected. Publish from <Link to="/social">Social publishing</Link>, or download the files below.</p>
          : <p>Social accounts are not connected yet, so publishing is done by you: in Campaigns open the Instagram tab and press <strong>Copy caption</strong>, then download the poster and the finished Reel and post them from your phone.</p>}
      </div>}
      {step.id === 'reel' && <p className="rg-guided-soon"><Badge>Coming soon</Badge> {PREMIUM_MOTION_NOTE}</p>}
      <div className="rg-guided-actions">
        <Button asChild><Link to={step.to}>{step.action}</Link></Button>
        {current > 0 && <Button variant="outline" onClick={() => setCurrent(current - 1)}>Back</Button>}
        {current < GUIDED_STEPS.length - 1 && <Button variant="outline" onClick={() => setCurrent(current + 1)}>Done, next step</Button>}
        {current === GUIDED_STEPS.length - 1 && <Button variant="outline" onClick={() => setCurrent(0)}>Start a new campaign</Button>}
      </div>
    </Card>
    <Card className="panel rg-creative-notice">
      <strong>If a render fails</strong>
      <p>You will see what went wrong and how to retry in the tool itself. Failed jobs are refunded automatically, so retrying never charges you twice.</p>
    </Card>
  </div>
}
