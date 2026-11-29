// Read-only UI recovery of an already completed Feature4 job. No new render,
// review, upload, permission, or automatic workflow. Call before plan revoke.
const SWA = 'https://purple-dune-06b5da200.2.azurestaticapps.net'
const SUPABASE = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
function require(ok, reason) { if (!ok) throw new Error(reason) }
export function validatePreviewSnapshot(snapshot, shopId, jobId, duration) {
  require(UUID.test(shopId) && UUID.test(jobId) && [15,30,60].includes(duration), 'INVALID_PREVIEW_CONTEXT')
  let url
  try { url = new URL(snapshot.src) } catch { throw new Error('INVALID_PRIVATE_PREVIEW') }
  const prefix = '/storage/v1/object/sign/retailgrowth-media/' + shopId + '/renders/' + jobId + '/'
  const lease = url.pathname.startsWith(prefix) ? url.pathname.slice(prefix.length) : ''
  require(url.origin === SUPABASE && !url.username && !url.password && !url.hash &&
    lease.endsWith('.mp4') && UUID.test(lease.slice(0,-4)) &&
    url.searchParams.getAll('token').length === 1 && Boolean(url.searchParams.get('token')),
    'FOREIGN_OR_PUBLIC_PREVIEW')
  require(snapshot.readyState >= 1 && snapshot.width === 1080 && snapshot.height === 1920 &&
    Number.isFinite(snapshot.duration) && Math.abs(snapshot.duration-duration) < 1.5,
    'INVALID_PREVIEW_MEDIA')
  // Return no signed URL or token.
  return { width: snapshot.width, height: snapshot.height, duration: snapshot.duration }
}
export async function verifyRecoveredPreview(page, {shopId, planId, jobId, duration}) {
  require([shopId, planId, jobId].every(x => UUID.test(x)) && [15,30,60].includes(duration),
    'INVALID_PREVIEW_CONTEXT')
  require(new URL(page.url()).origin === SWA, 'UNTRUSTED_FRONTEND')
  // Existing browser session must belong to the retained owner. Do not log in
  // with service role or substitute auth, plans, jobs, or video responses.
  await page.goto(SWA + '/creative-studio')
  require(new URL(page.url()).origin === SWA && new URL(page.url()).pathname === '/creative-studio', 'FRONTEND_REDIRECT')
  const business = page.getByLabel('Creative Studio business', {exact:true})
  await business.waitFor({state:'visible', timeout:30000})
  await business.selectOption(shopId)
  require(await business.inputValue() === shopId, 'WRONG_PREVIEW_SHOP')
  const panel = page.getByLabel('Saved creative approvals', {exact:true})
  const plan = panel.getByLabel('Saved creative plan', {exact:true})
  await plan.waitFor({state:'visible', timeout:30000})
  await plan.selectOption(planId)
  require(await plan.inputValue() === planId, 'WRONG_PREVIEW_PLAN')
  await panel.getByRole('button', {name:'Check existing render (read only)',exact:true}).click()
  await panel.getByText('Render succeeded · ' + jobId, {exact:true}).waitFor({state:'visible',timeout:30000})
  const video = panel.getByLabel('Private CPU render preview', {exact:true})
  await video.waitFor({state:'visible',timeout:30000})
  await page.waitForFunction(() => {
    const el = document.querySelector('video[aria-label="Private CPU render preview"]')
    return el && el.readyState >= 1 && !el.error
  }, null, {timeout:30000})
  const snapshot = await video.evaluate(el => ({src:el.currentSrc, readyState:el.readyState,
    width:el.videoWidth,height:el.videoHeight,duration:el.duration}))
  const result = validatePreviewSnapshot(snapshot, shopId, jobId, duration)
  // Assert the actual application exposes its download control for this job.
  // The existing hosted test separately fetches and FFprobes the real MP4.
  await panel.getByRole('button', {name:'Download private MP4',exact:true}).waitFor({state:'visible',timeout:10000})
  return result
}

// Reuse the two independent, already-signed browser pages. This is only a
// read-only recovery of jobs produced by the separately approved render tests.
// No login, creation, approval, revocation, or assertion of a live pass here.
export async function verifyTwoRecoveredPreviews(subjects, verify = verifyRecoveredPreview) {
  require(Array.isArray(subjects) && subjects.length === 2 &&
    new Set(subjects.map(s=>s.slot)).size === 2 && subjects.every(s=>['a','b'].includes(s.slot)),
    'TWO_PREVIEW_SUBJECTS_REQUIRED')
  require(subjects.every(s=>s.page && [s.shopId,s.planId,s.jobId].every(id=>UUID.test(id)) &&
    [15,30,60].includes(s.duration)), 'INVALID_PREVIEW_CONTEXT')
  for (const key of ['page','shopId','planId','jobId']) {
    require(new Set(subjects.map(s=>s[key])).size === 2, 'DISTINCT_PREVIEW_SUBJECTS_REQUIRED')
  }
  require(subjects.every(s=>typeof s.page.context === 'function') &&
    subjects[0].page.context() !== subjects[1].page.context(), 'DISTINCT_BROWSER_CONTEXTS_REQUIRED')
  const results = {}
  for (const {slot,page,shopId,planId,jobId,duration} of subjects) {
    const result = await verify(page,{shopId,planId,jobId,duration})
    require(result && result.width === 1080 && result.height === 1920 &&
      Number.isFinite(result.duration) && Math.abs(result.duration-duration)<1.5,
      'INVALID_PREVIEW_MEDIA')
    // Never retain signed URLs, tokens or any extra callback fields.
    results[slot] = {width:result.width,height:result.height,duration:result.duration}
  }
  return results
}
