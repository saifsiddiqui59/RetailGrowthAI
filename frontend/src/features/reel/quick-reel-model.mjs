// "Create a reel": one Reel without the full campaign flow.
// Pure helpers only (no network). The page reuses the existing, already
// verified chain: a 1-day campaign draft -> F4 creative plan -> retailer
// approval -> F4 CPU render. Every server check (JWT, shop membership, RLS,
// owned-image rights, Trial quota and credits) still applies unchanged.

export const QUICK_REEL_MAX_IMAGES = 12
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])
const SOURCES = new Set(['UPLOAD', 'GENERATED'])

export const QUICK_REEL_STEPS = Object.freeze([
  { id: 'writing', label: 'Writing the reel text' },
  { id: 'plan', label: 'Building the video plan' },
  { id: 'approve', label: 'Approving the plan' },
  { id: 'render', label: 'Rendering the video' },
  { id: 'done', label: 'Ready to download' },
])

export function isId(value) {
  return typeof value === 'string' && UUID.test(value)
}

// Only images the CPU reel renderer accepts: this shop's own uploads or
// generated posters, marked "owned", in PNG/JPEG/WebP. The server re-checks.
export function eligibleReelImages(assets, shopId) {
  if (!Array.isArray(assets) || !isId(shopId)) return []
  return assets.filter(item => item && item.shop_id === shopId && isId(item.id) &&
    item.license_name === 'owned' && IMAGE_TYPES.has(item.mime_type) && SOURCES.has(item.source))
}

// Today's date in the shop's time zone (pilot shops are in India).
export function todayIn(timeZone = 'Asia/Kolkata', now = new Date()) {
  return new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' })
    .format(now)
}

// The exact brief shape POST /api/campaigns already accepts, with 1 day.
export function buildQuickReelRequest({ shopId, brief, imageIds, today }) {
  if (!isId(shopId)) throw new Error('Pick your business first.')
  const text = String(brief || '').trim()
  if (text.length < 10 || text.length > 1500) {
    throw new Error('Describe your reel in 10 to 1,500 characters.')
  }
  const ids = Array.isArray(imageIds) ? [...new Set(imageIds)] : []
  if (ids.length < 1 || ids.length > QUICK_REEL_MAX_IMAGES || !ids.every(isId)) {
    throw new Error(`Pick 1 to ${QUICK_REEL_MAX_IMAGES} of your own images.`)
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(today || '')) throw new Error('Invalid start date.')
  return {
    shop_id: shopId,
    brief: text,
    duration_days: 1,
    start_date: today,
    timezone: 'Asia/Kolkata',
    language: 'en-IN',
    platforms: ['linkedin', 'instagram'],
    media_asset_ids: ids,
    offer: null,
  }
}

// Progress saved per signed-in user and shop, so a reload resumes the same
// reel instead of starting (and paying for) a new one. IDs only.
export function progressKey(userId, shopId) {
  return 'rgai-quick-reel:' + userId + ':' + shopId
}

export function readProgress(raw) {
  try {
    const value = JSON.parse(raw || 'null')
    if (!value || typeof value !== 'object' || !isId(value.campaignId)) return null
    return {
      campaignId: value.campaignId,
      planId: isId(value.planId) ? value.planId : null,
      jobId: isId(value.jobId) ? value.jobId : null,
    }
  } catch { return null }
}

export function stepPosition(id) {
  const index = QUICK_REEL_STEPS.findIndex(step => step.id === id)
  return index < 0 ? -1 : index
}

const MESSAGES = {
  QUOTA_EXCEEDED: 'Your plan has no campaign or Reel render left this period. The owner can check usage on the Subscription page.',
  SUBSCRIPTION_REQUIRED: 'This business’s trial or subscription is not active.',
  SOURCE_DRAFT_NOT_READY: 'The reel text could not be turned into a video plan. Try different images.',
  ASSET_ACCESS_DENIED: 'One of the images is not usable for video. Use your own uploaded images.',
}

export function quickReelError(error, fallback = 'Something went wrong. Press Continue to retry safely.') {
  const code = typeof error?.code === 'string' ? error.code : ''
  return MESSAGES[code] || (typeof error?.message === 'string' && error.message) || fallback
}
