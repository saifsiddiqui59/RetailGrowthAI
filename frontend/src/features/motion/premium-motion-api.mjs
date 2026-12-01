/** Feature 5 Premium AI Motion browser client. Default OFF.
 *
 * Sends identifiers only; the approved shot package, rights and budget are
 * read server-side. Never sends prompts, prices or credit amounts. Responses
 * are validated strictly so an unexpected server field is never rendered.
 */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
const STATES = new Set(['QUEUED', 'RUNNING', 'UNKNOWN', 'SUCCEEDED', 'FAILED', 'CANCELED'])
const JOB_KEYS = ['campaign_id', 'created_at', 'job_id', 'output_asset_id', 'output_ready', 'status']
const TIMESTAMP = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}(:?\d{2})?)$/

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
  premium_motion_not_admitted: 'This shot cannot be queued. Check that it is approved and that you have enough credits.',
  premium_motion_unavailable: 'Premium AI motion is temporarily unavailable. Please try again later.',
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
    typeof env?.VITE_CAMPAIGN_API_BASE_URL === 'string' &&
    /^https:\/\/[^/?#@\s]+(\/[^?#@\s]*)?$/.test(env.VITE_CAMPAIGN_API_BASE_URL)
}

export function statusLabel(status) {
  return STATES.has(status) ? STATUS_LABELS[status] : 'Unknown'
}

function uuid(value) {
  return typeof value === 'string' && UUID.test(value)
}

export function validateJobs(payload, limit) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload) ||
      Object.keys(payload).join() !== 'jobs' || !Array.isArray(payload.jobs) ||
      payload.jobs.length > limit) throw new PremiumMotionError('premium_motion_unavailable')
  const seen = new Set()
  return payload.jobs.map(job => {
    if (!job || typeof job !== 'object' || Object.keys(job).sort().join() !== JOB_KEYS.join() ||
        !uuid(job.job_id) || !uuid(job.campaign_id) || !STATES.has(job.status) ||
        typeof job.output_ready !== 'boolean' || typeof job.created_at !== 'string' ||
        !TIMESTAMP.test(job.created_at) || seen.has(job.job_id) ||
        (job.output_ready ? job.status !== 'SUCCEEDED' || !uuid(job.output_asset_id)
          : job.output_asset_id !== null)) throw new PremiumMotionError('premium_motion_unavailable')
    seen.add(job.job_id)
    return Object.freeze({ ...job })
  })
}

export function createPremiumMotionApi({ baseUrl, tokenProvider, fetchImpl = globalThis.fetch }) {
  if (!premiumMotionEnabled({ VITE_FEATURE5_PREMIUM_MOTION_ENABLED: 'true', VITE_CAMPAIGN_API_BASE_URL: baseUrl }) ||
      typeof tokenProvider !== 'function' || typeof fetchImpl !== 'function') {
    throw new Error('Premium motion client is not configured')
  }
  const root = baseUrl.replace(/\/+$/, '')
  const url = shopId => {
    if (!uuid(shopId)) throw new PremiumMotionError('forbidden')
    return `${root}/shops/${shopId}/premium-motion/jobs`
  }
  async function call(target, init) {
    const token = await tokenProvider()
    if (typeof token !== 'string' || !token) throw new PremiumMotionError('authentication_required')
    let response
    try {
      response = await fetchImpl(target, {
        ...init, credentials: 'omit', cache: 'no-store', redirect: 'error',
        headers: { ...(init.headers || {}), Authorization: `Bearer ${token}` },
      })
    } catch {
      throw new PremiumMotionError('premium_motion_unavailable')
    }
    let body = null
    try { body = await response.json() } catch { body = null }
    if (!response.ok) throw new PremiumMotionError(body?.error)
    return body
  }
  return Object.freeze({
    async listJobs(shopId, limit = 20) {
      if (!Number.isInteger(limit) || limit < 1 || limit > 50) throw new PremiumMotionError('premium_motion_unavailable')
      return validateJobs(await call(`${url(shopId)}?limit=${limit}`, { method: 'GET' }), limit)
    },
    async submit({ shopId, campaignId, approvalId, jobId }) {
      if (![shopId, campaignId, approvalId, jobId].every(uuid)) throw new PremiumMotionError('premium_motion_not_admitted')
      const body = await call(url(shopId), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ shop_id: shopId, campaign_id: campaignId, approval_id: approvalId, job_id: jobId }),
      })
      if (!body || Object.keys(body).sort().join() !== 'job_id,status' || body.job_id !== jobId || body.status !== 'QUEUED') {
        throw new PremiumMotionError('premium_motion_unavailable')
      }
      return Object.freeze({ jobId, status: 'QUEUED' })
    },
  })
}
