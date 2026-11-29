// Execute each already-approved retained DEV plan with its own signed browser
// session. No workflow entrypoint, privileged key, approval bypass or retry of
// uncertain mutations. A separately reviewed protected runner must supply live
// readiness, two real fixture sessions and a durable one-use render permit.
import { verifyTwoRecoveredPreviews } from './feature4-hosted-preview-check.mjs'
import { verifyPrivateMp4 } from './feature4-private-mp4-acceptance.mjs'
import { openRenderPermits } from './feature4-retained-render-permits.mjs'
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/
const SHA = /^[a-f0-9]{64}$/
const ORIGINS = new Set(['https://rgai-dev-functions-d4e5ddbd.azurewebsites.net', 'https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net'])
const SUPABASE = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const FRONTEND = 'https://purple-dune-06b5da200.2.azurestaticapps.net'
const CONFIRM = 'I_APPROVE_SYNTHETIC_FEATURE4_DEV_RENDER_TEST'
const ACCOUNTS = {a:'rgai-owner-test@retailgrowth.test', b:'rgai-editor-test@retailgrowth.test'}
function require(ok, code) { if (!ok) throw Error(code) }
function exactJob(job,s) {
  require(job && UUID.test(job.job_id) && job.shop_id===s.shopId &&
    ['QUEUED','RUNNING','SUCCEEDED','FAILED'].includes(job.status),'INVALID_RENDER_RECEIPT')
  return job
}
function exactPlan(plan,s) {
  const p=plan?.proposal
  require(plan && plan.plan_id===s.planId && plan.shop_id===s.shopId && plan.campaign_id===s.campaignId &&
    plan.status==='APPROVED' && SHA.test(plan.proposal_sha256) && SHA.test(plan.review_hash) &&
    p?.source_feature==='feature2' && p.shop_id===s.shopId && p.campaign_id===s.campaignId &&
    p.day_id===s.dayId && p.duration_seconds===30,'APPROVED_EXACT_SOURCE_REQUIRED')
  return plan
}
function exactHistory(row,s) {
  if (row===null) return null
  require(row.plan_id===s.planId && row.campaign_id===s.campaignId,'FOREIGN_RENDER_HISTORY')
  return exactJob(row,s)
}
export async function executeApprovedRenderPair(subjects,{apiOrigin,consent,verifyLiveReadiness,claimRender,services,
  timeoutMs=1200000,intervalMs=5000,now=Date.now,wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))}) {
  require(ORIGINS.has(apiOrigin)&&consent===CONFIRM,'DEV_RENDER_CONSENT_REQUIRED')
  require(Number.isInteger(timeoutMs)&&timeoutMs>=1000&&timeoutMs<=1800000&&Number.isInteger(intervalMs)&&intervalMs>=100&&intervalMs<=30000,'INVALID_RENDER_BOUND')
  require(Array.isArray(subjects)&&subjects.length===2&&new Set(subjects.map(s=>s.slot)).size===2&&subjects.every(s=>ACCOUNTS[s.slot]&&s.page&&
    ['shopId','ownerId','campaignId','dayId','planId'].every(k=>UUID.test(s[k]))),'TWO_RETAINED_RENDER_SUBJECTS_REQUIRED')
  for (const key of ['page','shopId','ownerId','campaignId','dayId','planId']) require(new Set(subjects.map(s=>s[key])).size===2,'DISTINCT_RENDER_SUBJECTS_REQUIRED')
  require(subjects[0].page.context()!==subjects[1].page.context(),'DISTINCT_BROWSER_CONTEXTS_REQUIRED')
  // Both signed owner and exact saved day/approved plan checks precede ANY POST.
  const plans=[]
  for (const s of subjects) {
    require(await services.verifyOwner(s)===true,'RETAINED_OWNER_NOT_VERIFIED')
    plans.push(exactPlan(await services.readPlan(s),s))
  }
  require(await verifyLiveReadiness(apiOrigin)===true,'LIVE_RENDER_RELEASE_NOT_PROVEN')
  const jobs=[]
  for (let i=0;i<2;i++) {
    const s=subjects[i],plan=plans[i]
    let job=exactHistory(await services.findJob(s,plan.review_hash),s)
    if (!job) {
      require(await verifyLiveReadiness(apiOrigin)===true,'LIVE_RENDER_RELEASE_NOT_PROVEN')
      require(await claimRender(s.shopId,s.planId,plan.review_hash)===true,'RENDER_ALREADY_ATTEMPTED')
      // Re-read after claim: neither uncertain ACK nor stale approval permits a retry.
      const fresh=exactPlan(await services.readPlan(s),s)
      require(fresh.review_hash===plan.review_hash&&fresh.proposal_sha256===plan.proposal_sha256,'APPROVAL_CHANGED')
      require(await services.findJob(s,plan.review_hash)===null,'RENDER_APPEARED_AFTER_CLAIM')
      try { job=exactJob(await services.submit(s,plan.review_hash),s) }
      catch { throw Error('RENDER_SUBMISSION_UNCERTAIN_RECONCILE_ONLY') }
    }
    jobs.push(job)
  }
  require(jobs[0].job_id!==jobs[1].job_id,'DISTINCT_RENDER_JOBS_REQUIRED')
  const end=now()+timeoutMs
  const pending=new Set([0,1])
  while(pending.size) {
    require(now()<end,'RENDER_POLL_TIMEOUT')
    for (const i of [...pending]) {
      const job=exactJob(await services.status(subjects[i],jobs[i].job_id),subjects[i])
      require(job.job_id===jobs[i].job_id,'RENDER_JOB_CHANGED')
      require(job.status!=='FAILED','HOSTED_RENDER_FAILED')
      if(job.status==='SUCCEEDED') pending.delete(i)
    }
    if(pending.size) await wait(Math.min(intervalMs,Math.max(0,end-now())))
  }
  for (let i=0;i<2;i++) {
    require(await services.checkDownload(subjects[i],jobs[i].job_id,30)===true,'PRIVATE_MP4_NOT_VERIFIED')
    require(await services.denyForeign(subjects[i],subjects[1-i],jobs[1-i].job_id)===true,'FOREIGN_RENDER_NOT_DENIED')
  }
  const previews=await services.verifyPreviews(subjects.map((s,i)=>({...s,jobId:jobs[i].job_id,duration:30})))
  require(previews&&['a','b'].every(k=>previews[k]?.width===1080&&previews[k]?.height===1920&&Math.abs(previews[k].duration-30)<1.5),'TWO_PRIVATE_PREVIEWS_NOT_VERIFIED')
  return Object.fromEntries(subjects.map((s,i)=>[s.slot,{campaign_id:s.campaignId,plan_id:s.planId,job_id:jobs[i].job_id,status:'SUCCEEDED'}]))
}

// Repository adapter: real owner login, signed RLS job recovery and backend
// transport, exact private URLs, actual downloaded bytes and FFprobe. No
// live calls are made by importing this module or constructing the adapter.
export async function createRetainedRenderServices({apiOrigin,publishableKey,verifyMp4=verifyPrivateMp4,signedSessionForSubject=null}) {
  require(ORIGINS.has(apiOrigin)&&publishableKey==='sb_publishable_tEqNinZfiLzrAyF4E1pAeQ_vZRvJYjq'&&typeof verifyMp4==='function'&&(signedSessionForSubject===null||typeof signedSessionForSubject==='function'),'EXACT_DEV_RENDER_CONFIGURATION_REQUIRED')
  const { createVideoTransport }=await import('../src/features/video/video-transport.mjs')
  const { findFeature4CpuRenderJob }=await import('../src/features/video/feature4-cpu-job-recovery.mjs')
  const tokens=new Map()
  function token(s){ const t=tokens.get(s.slot);require(t,'SIGNED_OWNER_REQUIRED');return t }
  async function read(url,t,withKey=false){
    try {
      const response=await fetch(url,{headers:{Authorization:'Bearer '+t,...(withKey?{apikey:publishableKey}:{})},redirect:'error',cache:'no-store',signal:AbortSignal.timeout(25000)})
      if(response.status!==200) return {status:response.status,body:null}
      const raw=await response.text();require(raw.length<=262144,'OVERSIZED_SIGNED_RESPONSE')
      return {status:200,body:JSON.parse(raw)}
    }catch{throw Error('SIGNED_READ_UNCONFIRMED')}
  }
  function transport(s){return createVideoTransport({enabled:true,baseUrl:apiOrigin,supabaseOrigin:SUPABASE,tokenProvider:()=>token(s),routes:{create:c=>'/campaigns/'+c+'/feature4-renders',status:j=>'/feature4-render-jobs/'+j,download:j=>'/feature4-render-jobs/'+j+'/download'}})}
  return {
    async verifyOwner(s){
      // Protected operator runner may supply an actual ordinary signed DEV
      // session before the frontend has switched hosts. Auth /user and exact
      // OWNER membership are still verified against the real service. Default
      // behavior continues to require the genuine signed browser session.
      let t
      if(signedSessionForSubject!==null){
        t=await signedSessionForSubject(s)
      }else{
        require(new URL(s.page.url()).origin===FRONTEND,'UNTRUSTED_FRONTEND')
        t=await s.page.evaluate(()=>{try{return JSON.parse(sessionStorage.getItem('retailgrowthai-auth-v1')).access_token}catch{return null}})
      }
      require(typeof t==='string'&&t.length<8192&&t.split('.').length===3,'SIGNED_OWNER_REQUIRED')
      const u=await read(SUPABASE+'/auth/v1/user',t,true),a=u.body?.app_metadata
      require(u.status===200&&u.body.id===s.ownerId&&u.body.email===ACCOUNTS[s.slot]&&u.body.role==='authenticated'&&a?.rgai_test_account===true&&a.rgai_env==='DEV'&&a.rgai_fixture==='retailgrowthai-f4-two-shop-v1','UNMARKED_OWNER_REFUSED')
      const m=await read(SUPABASE+'/rest/v1/shop_memberships?select=shop_id,role,active&limit=2',t,true)
      require(m.status===200&&Array.isArray(m.body)&&m.body.length===1&&m.body[0].shop_id===s.shopId&&m.body[0].role==='OWNER'&&m.body[0].active===true,'OWNER_SCOPE_MISMATCH')
      tokens.set(s.slot,t);return true
    },
    async readPlan(s){const r=await read(apiOrigin+'/api/feature4-creative-plans/'+s.planId,token(s));require(r.status===200,'SIGNED_PLAN_READ_FAILED');return r.body},
    findJob(s,reviewHash){return findFeature4CpuRenderJob({shopId:s.shopId,planId:s.planId,reviewHash,supabaseOrigin:SUPABASE,publishableKey,tokenProvider:()=>token(s)})},
    submit(s,reviewHash){return transport(s).createReviewedCpu({shopId:s.shopId,campaignId:s.campaignId,planId:s.planId,reviewHash})},
    status(s,jobId){return transport(s).status({shopId:s.shopId,jobId})},
    async checkDownload(s,jobId,duration){const url=await transport(s).download({shopId:s.shopId,jobId});return verifyMp4(url,duration,{shopId:s.shopId,jobId})},
    async denyForeign(s,other,jobId){for(const p of ['/campaigns/'+other.campaignId,'/feature4-creative-plans/'+other.planId,'/feature4-render-jobs/'+jobId,'/feature4-render-jobs/'+jobId+'/download']){const r=await read(apiOrigin+'/api'+p,token(s));require([403,404].includes(r.status),'FOREIGN_RENDER_NOT_DENIED')}return true},
    verifyPreviews:verifyTwoRecoveredPreviews,
  }
}

// Concrete operator handoff: existing authenticated pages and explicitly
// reviewed plans, verified current protected readiness, exact private MP4
// downloader/probe, and durable one-use render permits. No CLI entrypoint,
// no implicit approval, no deployment and no default CI execution.
export async function runRetainedRenderPair(subjects,{apiOrigin,consent,publishableKey,permitDirectory,verifyLiveReadiness}) {
  require(ORIGINS.has(apiOrigin)&&consent===CONFIRM&&typeof verifyLiveReadiness==='function','DEV_RENDER_CONSENT_REQUIRED')
  const permits=openRenderPermits(permitDirectory,subjects)
  try {
    const services=await createRetainedRenderServices({apiOrigin,publishableKey})
    return await executeApprovedRenderPair(subjects,{apiOrigin,consent,verifyLiveReadiness,
      claimRender:permits.claim,services})
  } finally { permits.close() }
}
