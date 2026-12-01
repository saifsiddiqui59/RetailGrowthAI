/** Feature 5 Premium AI Motion browser client. Default OFF.
 *
 * Reads retailer-safe job status straight from the reviewed Supabase RPC
 * public.feature5_motion_jobs with the signed-in user's own JWT (the same
 * browser-to-PostgREST pattern Feature 7 uses). Postgres enforces active shop
 * membership; no service role, Functions route or GPU is involved. Queuing a
 * new clip stays server-side and OFF until GPU activation. Responses are
 * validated strictly so an unexpected server field is never rendered.
 */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
const STATES = new Set(['QUEUED', 'RUNNING', 'UNKNOWN', 'SUCCEEDED', 'FAILED', 'CANCELED'])
const JOB_KEYS = ['campaign_id', 'created_at', 'job_id', 'output_asset_id', 'output_ready', 'status']
const TIMESTAMP = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}(:?\d{2})?)$/
const ORIGIN = /^https:\/\/[A-Za-z0-9.-]+$/
const KEY = /^(sb_publishable_[A-Za-z0-9_-]{12,}|[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)$/

export const STATUS_LABELS = Object.freeze({
  QUEUED: 'Waiting to start',
  RUNNING: 'Generating motion',
  UNKNOWN: 'Being checked by our team',
  SUCCEEDED: 'Ready',
  FAILED: 'Could not be generated',
  CANCELED: 'Canceled',
})

const ERROR_MESSAGES = Object.freeze({
  premium_motion_disabled: 'Premium AI motion is not available yet.',
  premium_motion_unavailable: 'Premium AI motion status is temporarily unavailable. Please try again later.',
  forbidden: 'You do not have access to this shop.',
  authentication_required: 'Please sign in again.',
})

export class PremiumMotionError extends Error {
  constructor(code) {
    super(ERROR_MESSAGES[code] || ERROR_MESSAGES.premium_motion_unavailable)
    this.code = Object.hasOwn(ERROR_MESSAGES, code) ? code : 'premium_motion_unavailable'
  }
}

export function premiumMotionEnabled(env) {
  return env?.VITE_FEATURE5_PREMIUM_MOTION_ENABLED === 'true' &&
    typeof env?.VITE_SUPABASE_URL === 'string' && ORIGIN.test(env.VITE_SUPABASE_URL) &&
    typeof env?.VITE_SUPABASE_PUBLISHABLE_KEY === 'string' &&
    env.VITE_SUPABASE_PUBLISHABLE_KEY.length <= 8192 && KEY.test(env.VITE_SUPABASE_PUBLISHABLE_KEY)
}

export function statusLabel(status) {
  return STATES.has(status) ? STATUS_LABELS[status] : 'Unknown'
}

function uuid(value) {
  return typeof value === 'string' && UUID.test(value)
}

export function validateJobs(rows, limit) {
  if (!Array.isArray(rows) || rows.length > limit) throw new PremiumMotionError('premium_motion_unavailable')
  const seen = new Set()
  return rows.map(job => {
    if (!job || typeof job !== 'object' || Array.isArray(job) ||
        Object.keys(job).sort().join() !== JOB_KEYS.join() ||
        !uuid(job.job_id) || !uuid(job.campaign_id) || !STATES.has(job.status) ||
        typeof job.output_ready !== 'boolean' || typeof job.created_at !== 'string' ||
        !TIMESTAMP.test(job.created_at) || seen.has(job.job_id) ||
        (job.output_ready ? job.status !== 'SUCCEEDED' || !uuid(job.output_asset_id)
          : job.output_asset_id !== null)) throw new PremiumMotionError('premium_motion_unavailable')
    seen.add(job.job_id)
    return Object.freeze({ ...job })
  })
}

export function createPremiumMotionApi({ supabaseUrl, publishableKey, tokenProvider, fetchImpl = globalThis.fetch }) {
  if (!premiumMotionEnabled({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: 'true', VITE_SUPABASE_URL: supabaseUrl,
        VITE_SUPABASE_PUBLISHABLE_KEY: publishableKey }) ||
      typeof tokenProvider !== 'function' || typeof fetchImpl !== 'function') {
    throw new Error('Premium motion client is not configured')
  }
  const endpoint = supabaseUrl + '/rest/v1/rpc/feature5_motion_jobs'
  return Object.freeze({
    async listJobs(shopId, limit = 20) {
      if (!uuid(shopId)) throw new PremiumMotionError('forbidden')
      if (!Number.isInteger(limit) || limit < 1 || limit > 50) throw new PremiumMotionError('premium_motion_unavailable')
      const token = await tokenProvider()
      if (typeof token !== 'string' || !token) throw new PremiumMotionError('authentication_required')
      let response
      try {
        response = await fetchImpl(endpoint, {
          method: 'POST', credentials: 'omit', cache: 'no-store', redirect: 'error',
          headers: { apikey: publishableKey, Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify({ p_shop: shopId, p_limit: limit }),
        })
      } catch {
        throw new PremiumMotionError('premium_motion_unavailable')
      }
      if (response.status === 401) throw new PremiumMotionError('authentication_required')
      if (response.status === 403) throw new PremiumMotionError('forbidden')
      // 404: the reviewed RPC is not released to this database yet.
      if (response.status === 404) throw new PremiumMotionError('premium_motion_disabled')
      if (!response.ok) throw new PremiumMotionError('premium_motion_unavailable')
      let rows
      try { rows = await response.json() } catch { throw new PremiumMotionError('premium_motion_unavailable') }
      return validateJobs(rows, limit)
    },
  })
}
