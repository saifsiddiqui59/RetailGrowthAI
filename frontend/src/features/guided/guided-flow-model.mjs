// Guided campaign path: brief -> plan -> poster -> reel -> edit -> download or publish.
// Pure helpers only (no network); the page reads credit estimates through the
// existing retail_credit_estimate RPC and every tool keeps its own server checks.

export const GUIDED_STEPS = Object.freeze([
  { id: 'brief', title: 'Write the brief', to: '/campaigns', action: 'Open campaign brief',
    description: 'Pick your business and images, describe the offer, and create a 7-day campaign draft.',
    operation: 'campaign' },
  { id: 'plan', title: 'Review the plan', to: '/creative-studio', action: 'Open plan review',
    description: 'Check the creative plan for each day and approve the exact revision you want to use.',
    operation: null, costNote: 'No credits. Reviewing and approving a plan is free.' },
  { id: 'poster', title: 'Make the poster', to: '/campaigns', action: 'Open poster studio',
    description: 'Save your day, then design and render a promotional poster from your own images.',
    operation: 'poster' },
  { id: 'reel', title: 'Render the Reel', to: '/creative-studio', action: 'Open Reel render',
    description: 'Render the approved plan into a 30-second vertical Reel on the CPU renderer.',
    operation: 'feature4_cpu_render' },
  { id: 'edit', title: 'Edit and review', to: '/creative-studio', action: 'Open video review',
    description: 'Trim, reorder and review the finished video before you share it.',
    operation: null, costNote: 'No credits for reviewing. A new render after edits is charged like a Reel render.' },
  { id: 'share', title: 'Download or publish', to: '/campaigns', action: 'Open caption and downloads',
    description: 'Download your poster and Reel, then publish or post them yourself.',
    operation: null, costNote: 'No credits. Downloads and publishing are free.' },
])

export const PREMIUM_MOTION_NOTE = 'Premium AI motion is coming soon. It needs the GPU, which is off during the pilot.'

export function stepIndex(id) {
  const index = GUIDED_STEPS.findIndex(step => step.id === id)
  return index < 0 ? 0 : index
}

// Turns a validated retail_credit_estimate result into one plain sentence.
export function creditCostLine(step, estimate) {
  if (!step?.operation) return step?.costNote || 'No credits.'
  if (!estimate) return 'Checking the credit cost…'
  if (!estimate.enabled) return 'No credits are charged for this step on your plan.'
  if (!estimate.active) return 'Your subscription is not active, so this step cannot start. See Subscription.'
  return `Costs ${estimate.credits} credit${estimate.credits === 1 ? '' : 's'} per new job. Failed jobs are refunded automatically.`
}

// Social publishing is only offered when the build has it switched on.
// Until the owner connects social accounts the last step falls back to
// copy caption + download.
export function publishMode(env = {}) {
  return env.VITE_PART2_SOCIAL_ENABLED === 'true' && env.VITE_PART2_SOCIAL_AUTHORING_ENABLED === 'true'
    ? 'publish' : 'copy-and-download'
}

const FAILURES = {
  RETRY_EXHAUSTED: 'The renderer tried several times and could not finish.',
  QUEUE_RETRY_EXHAUSTED: 'The render queue was busy and the job timed out.',
  QUEUE_POISON: 'The job data could not be processed.',
  QUEUE_UNAVAILABLE: 'The render queue was unavailable.',
  PROVIDER_RESULT_UNCERTAIN: 'The renderer did not confirm the result.',
  ACCESS_REVOKED: 'Access to one of the images was removed.',
  TOKEN_FROM_OTHER_TENANT: 'The request did not match your business.',
  MEDIA_NOT_FOUND: 'One of the selected images is missing.',
}

// A clear failure message plus what to do next. `kind` is 'reel' (campaign
// Reel), 'cpu' (approved-plan CPU Reel) or 'poster'.
export function renderFailureMessage(code, kind = 'reel') {
  const safe = typeof code === 'string' && /^[A-Z0-9_]{2,70}$/.test(code) ? code : null
  const reason = (safe && FAILURES[safe]) || 'The render did not finish.'
  const retry = kind === 'cpu'
    ? 'To try again, make a small change to the plan and approve it again, then render the new revision.'
    : safe === 'ACCESS_REVOKED' || safe === 'MEDIA_NOT_FOUND'
      ? 'Check your selected images, save the day, then press Render again.'
      : 'Press Render again to retry. If it fails twice, check your images and saved storyboard first.'
  return { title: kind === 'poster' ? 'Poster render failed' : 'Video render failed',
    detail: reason + ' No credits were used for the failed job.' + (safe ? ` (code ${safe})` : ''), retry }
}

// Text to paste into Instagram/LinkedIn while social accounts are not connected.
export function shareText(day, channel = 'instagram') {
  if (!day || typeof day !== 'object') return ''
  if (channel === 'linkedin') {
    const post = typeof day.linkedin?.post_text === 'string' ? day.linkedin.post_text.trim() : ''
    const tags = Array.isArray(day.linkedin?.hashtags) ? day.linkedin.hashtags.filter(t => typeof t === 'string') : []
    return [post, tags.join(' ')].filter(Boolean).join('\n\n')
  }
  const caption = typeof day.instagram?.caption === 'string' ? day.instagram.caption.trim() : ''
  const cta = typeof day.instagram?.reel?.cta === 'string' ? day.instagram.reel.cta.trim() : ''
  return [caption, cta].filter(Boolean).join('\n\n')
}
