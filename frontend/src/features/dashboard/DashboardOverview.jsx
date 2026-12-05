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
    : metricsQuery.isError ? 'We could not load your numbers just now. Nothing is guessed in their place.' : ''

  // Plain shop-owner words; the numbers are the same verified counts.
  const cards = live ? [
    { title: 'Campaigns', value: stats.campaigns, hint: 'All campaigns you have made' },
    { title: 'Drafts to review', value: stats.drafts, hint: 'Waiting for your OK' },
    { title: 'Reels ready', value: stats.reelsReady, hint: 'Finished videos' },
    { title: 'Reels being made', value: stats.rendersProcessing, hint: 'In the queue or rendering' },
  ] : [
    { title: 'Sample campaign days', value: sampleCampaign.days.length, hint: 'Example only, not your shop' },
    { title: 'Sample channels', value: 2, hint: 'Instagram & LinkedIn example' },
    { title: 'Sample reel length', value: '30s', hint: 'Example only' },
  ]

  const env = import.meta.env || {}
  const on = key => env[key] === 'true'
  const today = new Date().toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'short' })
  const shopName = shops.find(shop => shop.id === shopId)?.name
  // Status reflects build-time switches only; each workspace still enforces
  // its own authorization and backend gates when opened.
  const spaces = [
    { key: 'f2', name: 'Post ideas & captions', to: '/trends', desc: 'Get trending ideas and ready-to-post captions for your shop.', status: 'ready' },
    { key: 'f3', name: 'Posters', to: '/campaigns', desc: 'Turn your product photos into posters for each day of a campaign.', status: 'ready' },
    { key: 'f4', name: 'Video studio', to: '/creative-studio', desc: 'Edit your reel scene by scene before you download it.', status: on('VITE_FEATURE4_CPU_RENDER_ENABLED') ? 'ready' : 'preview' },
    { key: 'f7', name: 'Auto-edit my video', to: '/creative-studio', desc: 'Add captions and cut the pauses out of a video you recorded.', status: on('VITE_FEATURE7_PRIVATE_REVIEW_ENABLED') ? 'ready' : 'off' },
    { key: 'f6', name: 'Posting calendar', to: '/calendar', desc: 'See which post goes out on which day.', status: on('VITE_PART2_SOCIAL_ENABLED') ? 'ready' : 'plan' },
    { key: 'f1', name: 'Plan & credits', to: '/subscription', desc: 'See your plan, credits left and what each step costs.', status: 'ready' },
    { key: 'f5', name: 'AI motion', to: '/creative-studio', desc: 'Moving clips made from your photos. Not switched on yet.', status: 'soon' },
  ]
  const STATUS = {
    ready: ['Ready', 'available'], preview: ['Preview', 'preview-only'], off: ['Off', 'not-enabled'],
    plan: ['Plan only', 'planning-only'], soon: ['Coming soon', 'coming-soon'],
  }
  // Three jobs a shop owner comes for, each going to an existing page.
  const starts = [
    { key: 'f4', to: '/reel', title: 'Make an ad reel', desc: 'One product photo and one line about your offer. We make a 30-second reel.', cta: 'Start a reel', glyph: '▶' },
    { key: 'f2', to: '/guided', title: 'Plan a week of posts', desc: 'Answer a few questions and get posts, posters and a reel step by step.', cta: 'Start planning', glyph: '➜' },
    { key: 'f3', to: '/campaigns', title: 'Design posters', desc: 'Make offer posters for your shop with your own photos.', cta: 'Open posters', glyph: '✧' },
  ]

  return (
    <div className="overview rg-home rg-home-simple">
      <section className="page-heading rg-terminal-home rg-home-hero" aria-labelledby="rg-home-title">
        <div className="rg-home-hero-copy">
          <div className="eyebrow">{live && shopName ? shopName.toUpperCase() + ' · ' : ''}{today.toUpperCase()}</div>
          <h1 id="rg-home-title">What would you like to make today?</h1>
          <p className="lead">{live
            ? 'Pick one below. Each one walks you through it and shows the credit cost before anything starts.'
            : 'Make reels, posters and posts for your shop. Sign in to start with your own photos.'}</p>
        </div>
        <div className="dashboard-filter-row rg-home-controls">
          <Badge className={'data-mode ' + (live ? 'is-live' : 'is-demo')}>{live ? 'Your shop' : 'Demo · sample data'}</Badge>
          {live && shops.length > 0 && <label>Business
            <select aria-label="Dashboard business" value={shopId} onChange={(event) => selectShop(event.target.value)}>
              {shops.map((shop) => <option key={shop.id} value={shop.id}>{shop.name}</option>)}
            </select></label>}
          {live && shopId && <Button size="sm" variant="outline" disabled={pending}
            aria-label="Refresh business metrics" onClick={() => metricsQuery.refetch()}>{pending ? 'Refreshing…' : 'Refresh numbers'}</Button>}
        </div>
      </section>
      <section className="rg-home-start" aria-label="Start something new">
        <ul>
          {starts.map(item => <li key={item.to}>
            <Link to={item.to} className={'rg-start-card rg-space-' + item.key}>
              <span className="rg-start-glyph" aria-hidden="true">{item.glyph}</span>
              <strong>{item.title}</strong>
              <span className="rg-start-desc">{item.desc}</span>
              <span className="rg-start-cta" aria-hidden="true">{item.cta} →</span>
            </Link>
          </li>)}
        </ul>
      </section>
      {error && <p role="alert" className="notice-error">{error} <Button size="sm" variant="outline" onClick={() => {
        if (shopsQuery.isError) shopsQuery.refetch()
        else metricsQuery.refetch()
      }}>Retry</Button></p>}
      {!authLoading && live && !shopsQuery.isPending && !shops.length && !error && <p role="status">No accessible businesses yet. <Link to="/account">Create a business in Account.</Link></p>}
      {pending && <p role="status" className="rg-visually-hidden">Loading verified business metrics…</p>}
      <div className="rg-home-section-head"><h2>Your shop at a glance</h2></div>
      <section className="metrics rg-home-metrics" aria-label={live ? 'Live business metrics' : 'Illustrative metrics'}>
        {cards.map((item) => <Card className="metric rg-overview-metric" key={item.title}>
          <span>{item.title}</span>
          {pending && live ? <Skeleton className="rg-skeleton" aria-hidden="true" /> : <strong>{item.value ?? '—'}</strong>}
          <small>{item.hint}</small>
        </Card>)}
      </section>
      <div className="dashboard-section-grid rg-overview-actions">
        <Card className="panel rg-overview-action-card">
          <div className="eyebrow">NEW HERE?</div><h2>Get started in 3 steps</h2>
          <ol className="rg-home-steps">
            <li><span aria-hidden="true">01</span><span>Add your shop details. <Link className="text-link" to="/account">Shop profile →</Link></span></li>
            <li><span aria-hidden="true">02</span><span>Upload a few product photos. <Link className="text-link" to="/media-library">Photos →</Link></span></li>
            <li><span aria-hidden="true">03</span><span>Make your first ad reel. <Link className="text-link" to="/reel">Start a reel →</Link></span></li>
          </ol>
        </Card>
        <Card className="panel rg-overview-action-card">
          <div className="eyebrow">CREDITS</div><h2>Plan &amp; credits</h2>
          <p>Every step shows its credit cost before it starts. If something fails on our side, the credit comes back.</p>
          <Link className="text-link" to="/subscription">See plan &amp; credits →</Link>
        </Card>
      </div>
      {live && !error && !pending && <Card className="panel rg-chart-panel" aria-label="Verified business analytics">
        <div className="eyebrow">YOUR ACTIVITY</div><h2>Campaigns and reels</h2>
        <VerifiedMetricsChart title="Your business records" labels={['Campaigns', 'Drafts', 'Completed Reels', 'Processing']}
          values={[stats.campaigns, stats.drafts, stats.reelsReady, stats.rendersProcessing]} />
      </Card>}
      <section className="rg-home-spaces" aria-labelledby="rg-home-spaces-title">
        <div className="rg-home-section-head"><h2 id="rg-home-spaces-title">All tools</h2></div>
        <ul>
          {spaces.map(space => <li key={space.key}>
            <Link to={space.to} className={'rg-space-tile rg-space-' + space.key}>
              <span className="rg-space-body">
                <span className="rg-space-top"><strong>{space.name}</strong>
                  <span className={'rg-space-status is-' + STATUS[space.status][1]}>{STATUS[space.status][0]}</span></span>
                <span className="rg-space-desc">{space.desc}</span>
              </span>
            </Link>
          </li>)}
        </ul>
      </section>
      <p className="rg-home-footnote">{live
        ? 'Numbers come only from your own shop. We never show made-up reach, followers or sales.'
        : 'The numbers above are sample data, not a real shop.'}</p>
    </div>
  )
}
