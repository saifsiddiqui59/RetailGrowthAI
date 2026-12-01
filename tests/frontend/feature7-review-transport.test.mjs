import test from 'node:test'
import assert from 'node:assert/strict'
import { createFeature7ReviewAdapter } from '../../frontend/src/features/video/feature7-review-transport.mjs'
import { sha256Hex } from '../../video-engine/feature7/sha256_sync.mjs'
const uid=n=>'f7000000-0000-4000-8000-'+String(n).padStart(12,'0')
const [shop,campaign,actor,id,asset,object]=[1,2,3,4,5,6].map(uid)
const sha='a'.repeat(64),candidate='b'.repeat(64),proposalHash='c'.repeat(64)
const review={draft:{shop_id:shop,campaign_id:campaign},proposal:{shop_id:shop,campaign_id:campaign,approved:false,renderable:false},
  reviewer_view:{shop_id:shop,campaign_id:campaign,reviewer_id:actor,role:'OWNER',active_membership:true,revision:0},
  media_evidence:[{asset_id:asset,source_sha256:sha}]}
const binding={review_id:id,canonical_draft_sha256:sha,candidate_sha256:candidate,proposal_sha256:proposalHash}
const scope={shop_id:shop,campaign_id:campaign,reviewer_id:actor,role:'OWNER',revision:0,review_sha256_hint:sha256Hex(JSON.stringify(review))}
const jwt=(sub=actor,role='authenticated')=>'a.'+Buffer.from(JSON.stringify({sub,role})).toString('base64url')+'.b'
function fixture({foreign=false,wrongActor=false,changedRole=false,uncertain=false}={}){
  const calls=[]
  const adapter=createFeature7ReviewAdapter({enabled:true,supabaseUrl:'https://jeearzffnjbvghwjjjrf.supabase.co',
    publishableKey:'sb_publishable_fixture_123456789',tokenProvider:async()=>jwt(wrongActor?uid(9):actor),review,binding,
    fetchImpl:async(url,opts)=>{
      assert.equal(opts.redirect,'error');assert.equal(opts.cache,'no-store')
      assert.equal(opts.headers.authorization,'Bearer '+jwt())
      calls.push(url)
      const u=new URL(url)
      let result
      if(u.pathname.endsWith('/feature7_private_reviews'))result=[{id,shop_id:shop,campaign_id:campaign,
        reviewer_id:actor,canonical_draft_sha256:sha,candidate_sha256:candidate,proposal_sha256:proposalHash,
        proposal:review.proposal,source_ids:[asset],revision:0,state:'PENDING'}]
      else if(u.pathname.endsWith('/shop_memberships'))result=[{active:true,role:changedRole?'EDITOR':'OWNER'}]
      else if(u.pathname.endsWith('/feature7_review_source'))result={review_id:id,shop_id:foreign?uid(9):shop,
        campaign_id:campaign,actor_id:actor,asset_id:asset,revision:0,canonical_draft_sha256:sha,candidate_sha256:candidate,
        source_sha256:sha,object_path:shop+'/uploads/'+object+'.mp4',source_bytes:100,
        rights_revision:1,object_id:object,object_updated_at:'2026-11-30T00:00:00Z'}
      else if(u.pathname.endsWith('/feature7_decide_private_review'))result=uncertain?null:{review_id:id,
        shop_id:shop,campaign_id:campaign,revision:1,state:'APPROVED',candidate_sha256:candidate,
        proposal_sha256:proposalHash,renderable:false}
      else throw Error('Unexpected route')
      return new Response(JSON.stringify(result))
    }})
  return {adapter,calls}
}
const packet={shop_id:shop,campaign_id:campaign,expected_revision:0,approved:false,renderable:false,
  requires_authoritative_server_transaction:true,edited_proposal:review.proposal,action:'REQUEST_APPROVAL',reviewer_confirmation:true}
test('default disabled; exact actor and existing persisted review are required',async()=>{
  assert.equal(createFeature7ReviewAdapter(),null)
  const {adapter,calls}=fixture()
  assert.equal((await adapter.read_current_review(scope)).rights_current,true)
  assert.equal(calls.length,3)
  assert.equal((await adapter.submit_review_request(packet,scope)).accepted,true)
  await assert.rejects(()=>adapter.submit_review_request(packet,scope))
  assert.equal(calls.filter(x=>x.includes('feature7_decide_private_review')).length,1)
})
test('foreign source, changed role and wrong actor deny without decision',async()=>{
  for(const opts of [{foreign:true},{wrongActor:true},{changedRole:true}]){
    const {adapter,calls}=fixture(opts)
    await assert.rejects(()=>adapter.submit_review_request(packet,scope))
    assert.equal(calls.filter(x=>x.includes('feature7_decide_private_review')).length,0)
  }
})
test('edited candidate is never approved; uncertain write cannot retry',async()=>{
  const first=fixture()
  await assert.rejects(()=>first.adapter.submit_review_request({...packet,edited_proposal:{...review.proposal,changed:true}},scope))
  assert.equal(first.calls.length,0)
  const {adapter,calls}=fixture({uncertain:true})
  await assert.rejects(()=>adapter.submit_review_request(packet,scope))
  await assert.rejects(()=>adapter.submit_review_request(packet,scope))
  assert.equal(calls.filter(x=>x.includes('feature7_decide_private_review')).length,1)
})
test('private source bytes come from the private-media gateway, never Storage directly',async()=>{
  const calls=[]
  const adapter=createFeature7ReviewAdapter({enabled:true,supabaseUrl:'https://jeearzffnjbvghwjjjrf.supabase.co',
    publishableKey:'sb_publishable_fixture_123456789',tokenProvider:async()=>jwt(),review,binding,
    fetchImpl:async(url,opts)=>{
      calls.push(url)
      const u=new URL(url)
      if(u.pathname==='/functions/v1/private-media'){
        assert.equal(opts.headers.authorization,'Bearer '+jwt())
        return new Response(new Uint8Array(100),{headers:{'content-type':'video/mp4','content-length':'100'}})
      }
      let result
      if(u.pathname.endsWith('/feature7_private_reviews'))result=[{id,shop_id:shop,campaign_id:campaign,
        reviewer_id:actor,canonical_draft_sha256:sha,candidate_sha256:candidate,proposal_sha256:proposalHash,
        proposal:review.proposal,source_ids:[asset],revision:0,state:'PENDING'}]
      else if(u.pathname.endsWith('/shop_memberships'))result=[{active:true,role:'OWNER'}]
      else if(u.pathname.endsWith('/feature7_review_source'))result={review_id:id,shop_id:shop,
        campaign_id:campaign,actor_id:actor,asset_id:asset,revision:0,canonical_draft_sha256:sha,candidate_sha256:candidate,
        source_sha256:sha,object_path:shop+'/uploads/'+object+'.mp4',source_bytes:100,
        rights_revision:1,object_id:object,object_updated_at:'2026-11-30T00:00:00Z'}
      else throw Error('Unexpected route '+u.pathname)
      return new Response(JSON.stringify(result))
    }})
  // Zero bytes do not hash to the fixture digest, so the load fails closed after the read.
  await assert.rejects(()=>adapter.load_private_video({...scope,asset_id:asset,source_sha256:sha}),/F7 private bytes changed/)
  const media=calls.filter(x=>x.includes('/functions/v1/private-media'))
  assert.deepEqual(media,['https://jeearzffnjbvghwjjjrf.supabase.co/functions/v1/private-media?shop_id='+shop+'&asset_id='+asset])
  assert.ok(!calls.some(x=>x.includes('/storage/v1/')))
})
