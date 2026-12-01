// Test-only two-shop harness for the Feature 4 critical flow. No production
// mount, real Auth or cloud access: every client call goes to window.__f4rpc,
// a fake backend run by the Playwright test process.
import React from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import CreativePlanReview from '../../src/features/video/CreativePlanReview.jsx'

let root = null
export function mountFlow({ shop, user, token, role = 'OWNER' }) {
  if (!root) {
    const holder = document.createElement('div')
    document.getElementById('root')?.setAttribute('hidden', '')
    document.body.appendChild(holder)
    root = createRoot(holder)
  }
  const call = (name, ...args) => window.__f4rpc(token, name, args)
  const client = {
    getAccessToken: async () => token,
    getCreditEstimate: (s, operation) => call('estimate', s, operation),
    listFeature4SourceDays: s => call('days', s),
    issueFeature4CreativePlan: (s, campaign, day) => call('issue', s, campaign, day),
    listFeature4CreativePlans: s => call('plans', s),
    reviewFeature4CreativePlan: (s, plan, hash) => call('review', s, plan, hash),
    revokeFeature4CreativePlan: (s, plan) => call('revoke', s, plan),
  }
  // A new business/user is a fresh component and query cache, as in the app.
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  root.render(<QueryClientProvider client={query} key={shop + ':' + user}>
    <CreativePlanReview client={client} user={{ id: user }} shopId={shop} role={role} />
  </QueryClientProvider>)
}
