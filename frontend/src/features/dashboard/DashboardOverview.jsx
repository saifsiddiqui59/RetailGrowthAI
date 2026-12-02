import { useAuthorizedShops } from './useAuthorizedShops.js'
import { useSelectedShop } from './useSelectedShop.js'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import sampleCampaign from '../campaigns/fixtures/sample-campaign.json'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import VerifiedMetricsChart from './VerifiedMetricsChart.jsx'
import { Skeleton } from '../../components/ui/skeleton.jsx'
import { Button } from '../../components/ui/button.jsx'
import { Badge } from '../../components/ui/badge.jsx'
import { Card } from '../../components/ui/card.jsx'

const EMPTY = { campaigns: null, drafts: null, reelsReady: null, rendersProcessing: null }

export default function DashboardOverview() {
  const { client, configured, user, loading: authLoading } = useRetailAuth()
  // Keep query keys scoped to an authenticated principal. No stale counts are
  // shared with another user or business; the backend still enforces RLS.
  const shopsQuery = useAuthorizedShops({ client, user, configured })
  const shops = shopsQuery.data || []
  const { shopId, selectShop } = useSelectedShop({ user, shops })
  const live = configured && Boolean(user)
  const metricsQuery = useQuery({
    queryKey: ['dashboard', 'shop-metrics', user?.id, shopId],
    queryFn: () => client.getShopMetrics(shopId),
    enabled: Boolean(live && shopId),
    // Avoid repeated RLS/aggregation calls when users navigate quickly or
    // switch tabs. Live telemetry must be refreshed deliberately, not polled.
    staleTime: 30_000,
    gcTime: 60_000,
    retry: false,
    refetchOnWindowFocus: false,
  })
  const stats = metricsQuery.isError ? EMPTY : metricsQuery.data || EMPTY
  const pending = (shopsQuery.isPending && shopsQuery.isFetching) || metricsQuery.isFetching
  const error = shopsQuery.isError
    ? 'Unable to load your businesses. Refresh and try again.'
    : metricsQuery.isError ? 'Live dashboard metrics could not be loaded. No totals are estimated.' : ''

  const cards = live ? [
    { title: 'Campaigns created', value: stats.campaigns, hint: 'All recorded statuses' },
    { title: 'Draft campaigns', value: stats.drafts, hint: 'Awaiting review' },
    { title: 'Reels completed', value: stats.reelsReady, hint: 'Render jobs succeeded' },
    { title: 'Renders processing', value: stats.rendersProcessing, hint: 'Queued or running' },
  ] : [
    { title: 'Mock campaign days', value: sampleCampaign.days.length, hint: 'Example data, not your business' },
    { title: 'Sample channels', value: 2, hint: 'LinkedIn & Instagram mock' },
    { title: 'Sample reel target', value: '30s', hint: 'Illustrative storyboard only' },
  ]

  const env = import.meta.env || {}
  const on = key => env[key] === 'true'
  const today = new Date().toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'short' })
  const shopName = shops.find(shop => shop.id === shopId)?.name
  // Status reflects build-time switches only; each workspace still enforces
  // its own authorization and backend gates when opened.
  const spaces = [
    { code: 'F1', key: 'f1', name: 'Dashboard & credits', to: '/subscription', desc: 'Plan limits, usage this period and AI credit reservations.', status: 'Available' },
    { code: 'F2', key: 'f2', name: 'Creative Director', to: '/trends', desc: 'Write the brief, improve the prompt and generate reviewed drafts.', status: 'Available' },
    { code: 'F3', key: 'f3', name: 'Poster Studio', to: '/campaigns', desc: 'Design posters for each campaign day with your approved photos.', status: 'Available' },
    { code: 'F4', key: 'f4', name: 'Video Studio', to: '/creative-studio', desc: 'Storyboard, preview monitor and multi-track Reel timeline.', status: on('VITE_FEATURE4_CPU_RENDER_ENABLED') ? 'Available' : 'Preview only' },
    { code: 'F5', key: 'f5', name: 'AI Motion', to: '/creative-studio', desc: 'Short motion clips from approved shots. Not switched on yet.', status: 'Coming soon' },
    { code: 'F6', key: 'f6', name: 'Social Publishing', to: '/calendar', desc: 'Month view and agenda for every reviewed draft day.', status: on('VITE_PART2_SOCIAL_ENABLED') ? 'Available' : 'Planning only' },
    { code: 'F7', key: 'f7', name: 'Intelligent Editing', to: '/creative-studio', desc: 'Captions, pause trims and approved edit history for spoken video.', status: on('VITE_FEATURE7_PRIVATE_REVIEW_ENABLED') ? 'Available' : 'Not enabled' },
  ]

  return (
    <div className="overview rg-home">
      <section className="page-heading rg-terminal-home rg-home-hero" aria-labelledby="rg-home-title">
        <div className="rg-home-hero-copy">
          <div className="eyebrow">{live && shopName ? shopName.toUpperCase() + ' · ' : ''}{today.toUpperCase()}</div>
          <h1 id="rg-home-title">Campaign workspace</h1>
          <p className="lead">{live
            ? 'Your business campaign and render activity, securely counted from your RetailGrowthAI DEV workspace.'
            : 'Create, review and render marketing campaigns. Sign in to see real business metrics.'}</p>
          <div className="rg-home-actions">
            <Button asChild className="primary-action rg-overview-primary"><Link to="/campaigns">Open campaign studio <span aria-hidden="true">→</span></Link></Button>
            <Button asChild variant="outline"><Link to="/guided">Guided campaign</Link></Button>
          </div>
        </div>
        <div className="dashboard-filter-row rg-home-controls">
          <Badge className={'data-mode ' + (live ? 'is-live' : 'is-demo')}>{live ? 'LIVE · Tenant-secured' : 'DEMO · Sample data'}</Badge>
          {live && shops.length > 0 && <label>Business
            <select aria-label="Dashboard business" value={shopId} onChange={(event) => selectShop(event.target.value)}>
              {shops.map((shop) => <option key={shop.id} value={shop.id}>{shop.name}</option>)}
            </select></label>}
          {live && shopId && <Button size="sm" variant="outline" disabled={pending}
            aria-label="Refresh business metrics" onClick={() => metricsQuery.refetch()}>{pending ? 'Refreshing…' : 'Refresh metrics'}</Button>}
        </div>
      </section>
      {error && <p role="alert" className="notice-error">{error} <Button size="sm" variant="outline" onClick={() => {
        if (shopsQuery.isError) shopsQuery.refetch()
        else metricsQuery.refetch()
      }}>Retry</Button></p>}
      {!authLoading && live && !shopsQuery.isPending && !shops.length && !error && <p role="status">No accessible businesses yet. <Link to="/account">Create a business in Account.</Link></p>}
      {pending && <p role="status" className="rg-visually-hidden">Loading verified business metrics…</p>}
      <section className="metrics rg-home-metrics" aria-label={live ? 'Live business metrics' : 'Illustrative metrics'}>
        {cards.map((item) => <Card className="metric rg-overview-metric" key={item.title}>
          <span>{item.title}</span>
          {pending && live ? <Skeleton className="rg-skeleton" aria-hidden="true" /> : <strong>{item.value ?? '—'}</strong>}
          <small>{item.hint}</small>
        </Card>)}
      </section>
      <section className="rg-home-spaces" aria-labelledby="rg-home-spaces-title">
        <div className="rg-home-section-head"><h2 id="rg-home-spaces-title">Creative workspaces</h2>
          <p>Status follows the features switched on for this website. Each workspace still checks your permissions.</p></div>
        <ul>
          {spaces.map(space => <li key={space.code}>
            <Link to={space.to} className={'rg-space-tile rg-space-' + space.key}>
              <span className="rg-space-art" aria-hidden="true"><span className="rg-space-code">{space.code}</span><span className="rg-space-motif" /></span>
              <span className="rg-space-body">
                <span className="rg-space-top"><strong>{space.name}</strong>
                  <span className={'rg-space-status is-' + space.status.toLowerCase().replace(/\s+/g, '-')}>{space.status}</span></span>
                <span className="rg-space-desc">{space.desc}</span>
              </span>
            </Link>
          </li>)}
        </ul>
      </section>
      <div className="rg-analytics-workbench">
      {live && !error && !pending && <Card className="panel rg-chart-panel" aria-label="Verified business analytics">
        <div className="eyebrow">VERIFIED ACTIVITY</div><h2>Campaign and render records</h2>
        <VerifiedMetricsChart title="Your business records" labels={['Campaigns', 'Drafts', 'Completed Reels', 'Processing']}
          values={[stats.campaigns, stats.drafts, stats.reelsReady, stats.rendersProcessing]} />
      </Card>}
      <div className="dashboard-section-grid rg-overview-actions">
        <Card className="panel rg-overview-action-card">
          <div className="eyebrow">YOUR WORKFLOW</div><h2>From idea to campaign</h2>
          <ol className="rg-home-steps">
            <li><span aria-hidden="true">01</span>Add your business and approved images.</li>
            <li><span aria-hidden="true">02</span>Generate and edit your campaign.</li>
            <li><span aria-hidden="true">03</span>Render a private vertical video and download it.</li>
          </ol>
          <Link className="text-link" to="/campaigns">Create or review campaigns →</Link>
          <p><Link className="text-link" to="/creative-studio">Explore Creative Studio →</Link></p>
        </Card>
        <Card className="panel rg-overview-action-card">
          <div className="eyebrow">SUBSCRIPTION</div><h2>Track your usage</h2>
          <p>Review your server-managed trial, reserved campaign and render allowances, and expiry dates. Paid checkout is not available yet.</p>
          <Link className="text-link" to="/subscription">View plan &amp; usage →</Link>
          <p><Link className="text-link" to="/calendar">Campaign calendar →</Link></p>
        </Card>
      </div>
      </div>
      <Card className="panel dashboard-analytics-note">
        <div className="eyebrow">ANALYTICS SCOPE</div><h2>What the metrics show</h2>
        <p>{live
          ? 'Counts come from your own shop-scoped, RLS-protected campaigns and render jobs. No estimated impressions, follower growth, published posts or revenue are shown.'
          : 'The sample figures above are only local fixture data. They are not usage, spend, published post counts, follower counts or customer engagement.'} Social reach and engagement metrics require approved platform connections in Part 2.</p>
      </Card>
    </div>
  )
}
