// Protected Task 6 browser stage. Credentials arrive only through stdin.
// No screenshots, traces, tokens, signed URLs, raw errors or customer data.
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { chromium } from 'playwright'
import { createRetainedRenderServices, executeApprovedRenderPair } from './feature4-retained-render-pair.mjs'
const Y1='https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net'
const SWA='https://purple-dune-06b5da200.2.azurestaticapps.net'
const DB='https://jeearzffnjbvghwjjjrf.supabase.co'
const KEY='sb_publishable_tEqNinZfiLzrAyF4E1pAeQ_vZRvJYjq'
const ACCOUNTS={a:'rgai-owner-test@retailgrowth.test',b:'rgai-editor-test@retailgrowth.test'}
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
function require(ok,code){if(!ok)throw Error(code)}
async function token(page){
  require(new URL(page.url()).origin===SWA,'WRONG_FRONTEND')
  const t=await page.evaluate(()=>{try{return JSON.parse(sessionStorage.getItem('retailgrowthai-auth-v1')).access_token}catch{return null}})
  require(typeof t==='string'&&t.length<8192&&t.split('.').length===3,'SIGNED_SESSION_REQUIRED')
  return t
}
function apiToken(s){
  require(typeof s.apiToken==='string'&&s.apiToken.length<8192&&
    /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(s.apiToken),'SIGNED_SESSION_REQUIRED')
  return s.apiToken
}
async function browserSignIn(s){
  const page=s.page
  await page.goto(SWA+'/account',{waitUntil:'domcontentloaded',timeout:30000})
  require(new URL(page.url()).origin===SWA,'WRONG_FRONTEND')
  await page.getByRole('heading',{name:'Sign in'}).waitFor({timeout:30000})
  await page.getByLabel('Email').fill(s.email)
  await page.getByLabel('Password').fill(s.password)
  await page.getByRole('button',{name:'Sign in',exact:true}).click()
  await page.getByText('Signed in as '+s.email,{exact:true}).waitFor({timeout:30000})
  await token(page)
}
function readiness(){
  const result=spawnSync('python3',['tests/e2e/f4_task6_protected_acceptance.py','--readiness-only'],
    {encoding:'utf8',timeout:600000,maxBuffer:65536,windowsHide:true})
  return !result.error&&result.status===0
}
async function claimRender(s,reviewHash){
  if(process.env.RGAI_TASK6_MODE!=='SUBMIT_ABSENT_ONCE')return false
  require(/^[a-f0-9]{64}$/.test(reviewHash)&&
    s.permitPath.startsWith(s.shopId+'/uploads/')&&
    UUID.test(s.permitPath.split('/').at(-1).slice(0,-4))&&s.permitPath.endsWith('.png'),
    'PERMIT_SCOPE_INVALID')
  const raw=Buffer.from(s.permitPng,'hex')
  require(raw.length>100&&raw.length<100000&&raw.subarray(0,8).equals(Buffer.from('89504e470d0a1a0a','hex')),'PERMIT_MARKER_INVALID')
  const auth={apikey:KEY,Authorization:'Bearer '+apiToken(s)}
  const base=DB+'/storage/v1/object/'
  try{
    const put=await fetch(base+'retailgrowth-media/'+s.permitPath,{method:'POST',
      headers:{...auth,'Content-Type':'image/png','x-upsert':'false'},body:raw,
      redirect:'error',cache:'no-store',signal:AbortSignal.timeout(25000)})
    if(![200,201].includes(put.status))return false
    await put.body?.cancel()
    const get=await fetch(base+'authenticated/retailgrowth-media/'+s.permitPath,{
      headers:auth,redirect:'error',cache:'no-store',signal:AbortSignal.timeout(25000)})
    require(get.status===200,'PERMIT_READBACK_UNCONFIRMED')
    const reader=get.body.getReader(), parts=[];let size=0
    try{for(;;){const {done,value}=await reader.read();if(done)break
      size+=value.length;require(size<=raw.length,'PERMIT_READBACK_UNCONFIRMED');parts.push(value)}}
    finally{await reader.cancel().catch(()=>{})}
    require(Buffer.concat(parts).equals(raw),'PERMIT_READBACK_UNCONFIRMED')
    return true
  }catch{throw Error('RENDER_PERMIT_UNCONFIRMED')}
}
async function main(){
  require(process.env.GITHUB_ACTIONS==='true'&&process.env.GITHUB_REPOSITORY==='saifsiddiqui59/RetailGrowthAI'&&
    process.env.GITHUB_REF==='refs/heads/main'&&process.env.GITHUB_EVENT_NAME==='workflow_dispatch'&&
    process.env.GITHUB_RUN_ATTEMPT==='1'&&process.env.RGAI_TASK6_CONFIRM==='YES-RETAILGROWTHAI-DEV-F2-F4-TASK6',
    'PROTECTED_TASK6_SCOPE_REQUIRED')
  require(readiness(),'LIVE_F4_READINESS_REQUIRED')
  const inputs=JSON.parse(readFileSync(0,'utf8'))
  require(Array.isArray(inputs)&&inputs.length===2&&new Set(inputs.map(x=>x.slot)).size===2&&
    inputs.every(s=>ACCOUNTS[s.slot]===s.email&&typeof s.password==='string'&&s.password.length>=30&&apiToken(s)&&
      ['shopId','ownerId','campaignId','dayId','planId'].every(k=>UUID.test(s[k]))),'TWO_RETAINED_INPUTS_REQUIRED')
  const browser=await chromium.launch({headless:true})
  const subjects=[]
  let primary=false,cleanupFailed=false
  try{
    for(const s of inputs){
      const context=await browser.newContext({serviceWorkers:'block'})
      const page=await context.newPage()
      subjects.push({...s,page,context})
      // Forbid sending credentials to a foreign destination, including Flex.
      await context.route('**/*',route=>{
        try{const u=new URL(route.request().url())
          if([SWA,Y1,DB].includes(u.origin))return route.continue()
        }catch{}
        return route.abort()
      })
    }
    // API acceptance uses the actual signed ordinary sessions from the Python
    // retained-owner preflight. No JWT is injected into browser storage.
    const services=await createRetainedRenderServices({apiOrigin:Y1,publishableKey:KEY,
      signedSessionForSubject:apiToken})
    const preview=services.verifyPreviews
    const foreign=services.denyForeign
    async function denied(method,path,jwt,body,codes){
      const response=await fetch(Y1+'/api'+path,{method,
        headers:{...(jwt?{Authorization:'Bearer '+jwt}:{}),
          ...(body?{'Content-Type':'application/json'}:{})},
        ...(body?{body:JSON.stringify(body)}:{}),redirect:'error',cache:'no-store',
        signal:AbortSignal.timeout(25000)})
      try{require(codes.includes(response.status),'LIVE_SECURITY_DENIAL_FAILED')}
      finally{await response.body?.cancel()}
    }
    services.denyForeign=async(s,other,jobId)=>{
      require(await foreign(s,other,jobId)===true,'FOREIGN_RENDER_NOT_DENIED')
      const jwt=apiToken(s)
      const approved=await services.readPlan(other)
      // Valid, foreign IDs and current exact digests, but NEVER the
      // foreign actor's credential. Both operations must be rejected.
      await denied('POST','/feature4-creative-plans/'+other.planId+'/review',jwt,
        {expected_source_sha256:approved.proposal_sha256},[403,404])
      await denied('POST','/campaigns/'+other.campaignId+'/feature4-renders',jwt,
        {plan_id:other.planId,expected_review_hash:approved.review_hash},[403,404])
      const parts=jwt.split('.')
      parts[2]=(parts[2][0]==='A'?'B':'A')+parts[2].slice(1)
      const bad=parts.join('.')
      for(const candidate of [null,bad]){
        await denied('GET','/feature4-render-jobs/'+jobId+'/download',candidate,null,[401])
      }
      return true
    }
    services.verifyPreviews=async items=>{
      // The pair helper has already verified both actual private MP4s
      // and reciprocal foreign API denial. Report this before UI cutover.
      console.log('F2F4_TASK6_STAGE=TWO_PRIVATE_MP4_AND_FOREIGN_DENIAL')
      // Emit only scoped identifiers to the private parent pipe, not logs.
      // The parent can verify persisted jobs and usage even if the separate
      // browser sign-in or Y1 cutover check fails.
      console.log('TASK6_PRIVATE_RESULT='+JSON.stringify(Object.fromEntries(items.map(s=>
        [s.slot,{campaign_id:s.campaignId,plan_id:s.planId,job_id:s.jobId,status:'SUCCEEDED'}]))))
      const browserServices=await createRetainedRenderServices({apiOrigin:Y1,publishableKey:KEY})
      for(const s of items){
        await browserSignIn(s)
        require(await browserServices.verifyOwner(s)===true,'BROWSER_OWNER_NOT_VERIFIED')
      }
      const observed=new Map(items.map(s=>[s.slot,new Set()]))
      const listeners=items.map(s=>{
        const handler=response=>{
          try{const u=new URL(response.url())
            if(u.origin===Y1&&response.status()===200){
              if(u.pathname==='/api/feature4-render-jobs/'+s.jobId)observed.get(s.slot).add('status')
              if(u.pathname==='/api/feature4-render-jobs/'+s.jobId+'/download')observed.get(s.slot).add('download')
            }
          }catch{}
        }
        s.page.on('response',handler)
        return [s.page,handler]
      })
      let result
      try{result=await preview(items)}
      finally{for(const [page,handler] of listeners)page.off('response',handler)}
      require([...observed.values()].every(seen=>seen.has('status')&&seen.has('download')),
        'SERVED_FRONTEND_Y1_PREVIEW_NOT_PROVEN')
      console.log('F2F4_TASK6_STAGE=TWO_Y1_BROWSER_PREVIEWS')
      return result
    }
    const byShop=new Map(subjects.map(s=>[s.shopId,s]))
    await executeApprovedRenderPair(subjects,{apiOrigin:Y1,
      consent:'I_APPROVE_SYNTHETIC_FEATURE4_DEV_RENDER_TEST',
      verifyLiveReadiness:async origin=>origin===Y1&&readiness(),
      claimRender:async(shop,plan,hash)=>{
        const s=byShop.get(shop);require(s?.planId===plan,'PERMIT_SCOPE_INVALID')
        return claimRender(s,hash)
      },services,timeoutMs:1800000})
  }catch(e){primary=true;throw e}
  finally{
    for(const s of subjects){
      try{
        // Browser login can fail before a session exists; if it did acquire
        // a JWT, logout the exact local session, never other users.
        if(new URL(s.page.url()).origin===SWA){
          const jwt=await s.page.evaluate(()=>{try{return JSON.parse(sessionStorage.getItem('retailgrowthai-auth-v1')).access_token}catch{return null}})
          if(jwt){
            const response=await fetch(DB+'/auth/v1/logout?scope=local',{method:'POST',
              headers:{apikey:KEY,Authorization:'Bearer '+jwt},redirect:'error',signal:AbortSignal.timeout(25000)})
            require([200,204].includes(response.status),'BROWSER_LOGOUT_FAILED')
          }
        }
      }catch{cleanupFailed=true}
      try{await s.context.close()}catch{cleanupFailed=true}
    }
    await browser.close()
    if(cleanupFailed&&!primary)throw Error('BROWSER_LOGOUT_FAILED')
  }
}
main().catch(()=>{console.error('F2F4_TASK6_BROWSER=FAILED_OR_BLOCKED');process.exitCode=2})
