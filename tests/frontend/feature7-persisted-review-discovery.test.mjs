import test from 'node:test'
import assert from 'node:assert/strict'
import {assemblePersistedReview} from '../../video-engine/feature7/persisted_review_producer.mjs'
import {reconstructPersistedReview,discoverPersistedReviews} from '../../frontend/src/features/video/feature7-persisted-review-discovery.mjs'
import {draftHashHint} from '../../video-engine/feature7/autobroll_semantics.mjs'
const uid=n=>'f7000000-0000-4000-8000-'+String(n).padStart(12,'0')
const [shop,campaign,actor,asset,rid]=[1,2,3,4,5].map(uid)
const draft={shop_id:shop,campaign_id:campaign,duration_seconds:15,
 scenes:[{asset_id:asset,asset_type:'video',source_feature:'retailer',start:0,duration:15}]}
const f4View={draft,canonical_draft_sha256:'a'.repeat(64),approved:false,renderable:false,requires_authoritative_db_persistence:true}
const verifiedProposal={shop_id:shop,campaign_id:campaign,source_feature:'feature7',timeline_version:'creative_reel_v1',
 draft_sha256_hint:draftHashHint(draft),review_status:'NEEDS_REVIEW',approved:false,renderable:false,
 scenes:[{source_scene_index:0,duration:15,trim_start:0,mute_source:false}],
 media_evidence:[{asset_id:asset,source_sha256:'b'.repeat(64),source_duration_seconds:20,local_media_verified:'LOCAL_BYTES_VERIFIED'}],
 media_rights_evidence_verified:true,rights_rechecked_against_authoritative_registry:true,
 frozen_media_snapshot_verified:true,transcript_evidence_verified:true}
const opts={shopId:shop,actorId:actor,role:'OWNER'}
function fixture(){const p=assemblePersistedReview({f4View,verifiedProposal,actor_id:actor,role:'OWNER'})
 return {id:rid,shop_id:shop,campaign_id:campaign,reviewer_id:actor,revision:0,state:'PENDING',
 expires_at:new Date(Date.now()+600000).toISOString(),canonical_draft_sha256:p.request.canonical_draft_sha256,
 candidate_sha256:p.request.candidate_sha256,proposal_sha256:'c'.repeat(64),proposal:p.request.proposal,source_ids:[asset]}}
test('trusted persisted proposal round trips into existing real review state',()=>{
 const out=reconstructPersistedReview(fixture(),opts)
 assert.equal(out.review.draft.shop_id,shop);assert.equal(out.binding.review_id,rid)
 assert.equal(out.review.proposal.renderable,false)
})
test('foreign scope, changed draft, stale revision, missing evidence deny',()=>{
 const row=fixture()
 for(const change of [{shop_id:uid(9)},{reviewer_id:uid(9)},{revision:1},{expires_at:'2000-01-01T00:00:00Z'},
  {source_ids:[uid(9)]},{proposal:{...row.proposal,review_draft:{...draft,duration_seconds:30}}}]){
  assert.throws(()=>reconstructPersistedReview({...row,...change},opts))
 }
 assert.throws(()=>assemblePersistedReview({f4View,verifiedProposal:{...verifiedProposal,transcript_evidence_verified:false},actor_id:actor,role:'OWNER'}))
})
test('signed GET uses exact actor and tenant, excludes legacy rows without envelope',async()=>{
 const row=fixture(),jwt='a.'+Buffer.from(JSON.stringify({sub:actor,role:'authenticated'})).toString('base64url')+'.b'
 const result=await discoverPersistedReviews({...opts,supabaseUrl:'https://jeearzffnjbvghwjjjrf.supabase.co',
 publishableKey:'sb_publishable_fixture_123456789',tokenProvider:async()=>jwt,fetchImpl:async(url,request)=>{
  const u=new URL(url);assert.equal(u.searchParams.get('shop_id'),'eq.'+shop)
  assert.equal(u.searchParams.get('reviewer_id'),'eq.'+actor);assert.equal(request.method,'GET')
  assert.equal(request.redirect,'error');assert.equal(request.credentials,'omit')
  return new Response(JSON.stringify([row,{...row,proposal:{}}]))
 }})
 assert.equal(result.length,1)
})
