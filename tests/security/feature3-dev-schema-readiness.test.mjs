import test from 'node:test';
import assert from 'node:assert/strict';
import { DEV_PROJECT_REF } from './dev-db-preflight.mjs';
import {EXPECTED_HISTORY,TABLES,SIGNED_RPC,SERVICE_RPC,verifyFeature3DevCatalogue} from './feature3-dev-schema-readiness.mjs';
const now=new Date('2026-11-29T07:42:00Z');
function fixture() {
 return {project_ref:DEV_PROJECT_REF,captured_at:now.toISOString(),
   applied:EXPECTED_HISTORY.map(row=>({...row})),
   tables:TABLES.map(table_name=>({table_name,rls:true})),
   rpcs:[...SIGNED_RPC,...SERVICE_RPC].map(rpc=>({rpc,anon_execute:false,
      authenticated_execute:SIGNED_RPC.includes(rpc),service_execute:true})),
   counts:{models:0,approved_models:0,poster_designs:0,gpu_jobs:0,gpu_enabled_shops:0,media_bucket_public:false}};
}
const verify=x=>verifyFeature3DevCatalogue(x,{now});
test('exact known 32-version DEV history is read-only schema evidence, not signed API acceptance',()=>{
 const result=verify(fixture());
 assert.equal(result.migration_count,32);
 assert.equal(result.feature3_release_versions_present,7);
 assert.equal(result.rls_tables,8);
 assert.equal(result.verified_rpc_acl,13);
 assert.equal(result.authorized_to_apply,false);
 assert.equal(result.hosted_signed_auth_verified,false);
 assert.equal(result.hosted_api_verified,false);
});
test('foreign, stale, partial, reordered or unreviewed histories denied',()=>{
 for(const change of [
  x=>{x.project_ref='other'},x=>{x.captured_at='2026-10-29T00:00:00Z'},
  x=>x.applied.pop(),x=>x.applied.reverse(),
  x=>x.applied.push({version:'20261129000000',name:'unknown'}),
  x=>{x.applied[31].name='unknown'},
 ]) {const x=fixture();change(x);assert.throws(()=>verify(x));}
});
test('missing or duplicate RLS/ACL evidence and privilege broadening denied',()=>{
 for(const change of [
  x=>{x.tables[0].rls=false},x=>x.tables.pop(),x=>{x.tables[1]=x.tables[0]},
  x=>{x.rpcs[0].anon_execute=true},x=>{x.rpcs[5].authenticated_execute=true},
  x=>{x.rpcs[0].authenticated_execute=false},x=>{x.rpcs[0].service_execute=false},
  x=>x.rpcs.pop(),x=>{x.rpcs[1]=x.rpcs[0]},
 ]) {const x=fixture();change(x);assert.throws(()=>verify(x));}
});
test('public media, paid GPU activation or malformed aggregates denied',()=>{
 for(const change of [
  x=>{x.counts.media_bucket_public=true},x=>{x.counts.gpu_enabled_shops=1},
  x=>{x.counts.models='0'},x=>{x.counts.approved_models=1},
 ]) {const x=fixture();change(x);assert.throws(()=>verify(x));}
});
