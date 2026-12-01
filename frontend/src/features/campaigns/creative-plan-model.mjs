// Feature #2 creative plan v1: browser-side shape checks and display helpers.
// The server builds and hashes the plan; the browser only checks it belongs to
// the selected shop/campaign/day and stays a review-only DRAFT before showing it.
export const CREATIVE_PLAN_SCHEMA = 'retailgrowth.feature2.creative_plan.v1'

export function creativePlanEnabled(env) {
  return env?.VITE_FEATURE2_CREATIVE_PLAN_ENABLED === 'true'
}

export function readCreativePlan(response, { shopId, campaignId, dayId }) {
  const plan = response?.plan
  if (!plan || typeof plan !== 'object' || plan.schema !== CREATIVE_PLAN_SCHEMA) {
    throw new Error('Unsupported creative plan version')
  }
  const source = plan.source || {}
  if (source.shop_id !== shopId || source.campaign_id !== campaignId || source.day_id !== dayId) {
    throw new Error('Creative plan belongs to another shop, campaign or day')
  }
  if (!/^[0-9a-f]{64}$/.test(plan.plan_sha256 || '')) throw new Error('Creative plan is not fingerprinted')
  const review = plan.review || {}
  if (review.state !== 'DRAFT' || review.can_publish !== false || review.gpu_enabled !== false) {
    throw new Error('Creative plan must stay a review-only draft')
  }
  for (const key of ['strategy', 'voiceover', 'captions', 'storyboard', 'music', 'poster', 'motion']) {
    if (!plan[key] || typeof plan[key] !== 'object') throw new Error('Creative plan is incomplete')
  }
  return plan
}

export function formatMs(ms) {
  const total = Math.max(0, Math.round(Number(ms) / 100)) / 10
  const minutes = Math.floor(total / 60)
  const seconds = (total - minutes * 60).toFixed(1).padStart(4, '0')
  return minutes + ':' + seconds
}

export function creativePlanErrorMessage(error) {
  const code = error?.code
  if (error?.status === 503 || code === 'FEATURE2_CREATIVE_PLAN_DISABLED') {
    return 'Creative plans are not switched on for this workspace yet.'
  }
  if (code === 'BUSINESS_PROFILE_INCOMPLETE') return 'Add your business name in business settings first.'
  if (code === 'SOURCE_DRAFT_NOT_READY') return 'Save a complete 30-second Reel storyboard for this day first.'
  if (error?.status === 401) return 'Please sign in again.'
  if (error?.status === 404 || error?.status === 403) return 'This day is not available to your account.'
  return 'The creative plan could not be loaded. Try again.'
}
