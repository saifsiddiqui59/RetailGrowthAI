// Read-only catalogue receipt validator, not a migration planner or SQL runner.
// Do not change the stricter historical seven-migration release gate.
import { DEV_PROJECT_REF, REQUIRED_MIGRATIONS, FOLLOW_ON_MIGRATIONS } from './dev-db-preflight.mjs';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const appliedFiles = [...REQUIRED_MIGRATIONS, ...FOLLOW_ON_MIGRATIONS,
  '20261122183402_feature4_cpu_six_candidate_atomic_dev_20261123.sql'];
export const EXPECTED_HISTORY = Object.freeze(appliedFiles.map(file => Object.freeze({
  version: file.slice(0,14), name: file.slice(15,-4),
})));
export const TABLES = Object.freeze([
  'feature3_gpu_jobs','feature3_gpu_outbox','feature3_gpu_output_evidence',
  'feature3_gpu_recovery_events','feature3_model_evidence','feature3_model_review_events',
  'feature3_models','feature3_poster_designs',
]);
export const SIGNED_RPC = Object.freeze([
  'feature3_import_pending_model','feature3_register_model_original',
  'feature3_review_model','feature3_revoke_model','save_feature3_poster_design',
]);
export const SERVICE_RPC = Object.freeze([
  'feature3_audit_gpu_recovery','feature3_claim_gpu_dispatch','feature3_claim_gpu_job',
  'feature3_commit_gpu_private_output','feature3_commit_verified_evidence',
  'feature3_confirm_gpu_dispatch','feature3_finish_gpu_job','feature3_reserve_gpu_job',
]);
function fail(message) { throw Error('Feature3 catalogue receipt: '+message); }
function exactRows(rows, expected, key) {
  if (!Array.isArray(rows) || rows.length !== expected.length) fail('unexpected '+key+' inventory');
  const map = new Map();
  for (const row of rows) {
    if (!row || !expected.includes(row[key]) || map.has(row[key])) fail('missing, duplicate or unknown '+key);
    map.set(row[key],row);
  }
  return map;
}
export function verifyFeature3DevCatalogue(snapshot,{now=new Date()}={}) {
  if (!snapshot || snapshot.project_ref!==DEV_PROJECT_REF) fail('dedicated DEV project required');
  const age=+new Date(now)-Date.parse(snapshot.captured_at);
  if (!Number.isFinite(age)||age< -120000||age>1800000) fail('fresh read-only snapshot required');
  const {applied,tables,rpcs,counts}=snapshot;
  if (!Array.isArray(applied)||applied.length!==EXPECTED_HISTORY.length||
      applied.some((row,i)=>!row||row.version!==EXPECTED_HISTORY[i].version||row.name!==EXPECTED_HISTORY[i].name)) {
    fail('migration history differs from reviewed 32-version DEV receipt');
  }
  for (const row of exactRows(tables,TABLES,'table_name').values()) {
    if (row.rls!==true) fail('RLS missing for '+row.table_name);
  }
  const acl=exactRows(rpcs,[...SIGNED_RPC,...SERVICE_RPC],'rpc');
  for (const [name,row] of acl) {
    if (row.anon_execute!==false||row.service_execute!==true||
        row.authenticated_execute!==SIGNED_RPC.includes(name)) fail('unexpected execute grants for '+name);
  }
  if (!counts||counts.media_bucket_public!==false) fail('private media bucket required');
  for(const key of ['models','approved_models','poster_designs','gpu_jobs','gpu_enabled_shops']) {
    if(!Number.isSafeInteger(counts[key])||counts[key]<0) fail('invalid aggregate '+key);
  }
  if(counts.approved_models>counts.models) fail('invalid model counts');
  if(counts.gpu_enabled_shops!==0) fail('GPU not OFF');
  return Object.freeze({
    stage:'DEV_CATALOGUE_VERIFIED_HOSTED_E2E_UNVERIFIED',
    migration_count:applied.length,feature3_release_versions_present:7,
    rls_tables:TABLES.length,verified_rpc_acl:acl.size,
    media_bucket_private:true,gpu_enabled_shops:0,
    models:counts.models,approved_models:counts.approved_models,
    poster_designs:counts.poster_designs,gpu_jobs:counts.gpu_jobs,
    current_model_rights_rpc_present:false, // strict expected RPC list excludes the reviewed proposal
    operator_evidence_read_rpc_present:false,
    authorized_to_apply:false,hosted_sql_applied_by_this_tool:false,
    hosted_signed_auth_verified:false,hosted_api_verified:false,
  });
}
if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
  try {
    if(process.argv.length!==3) fail('pass one uncommitted read-only JSON snapshot');
    console.log(JSON.stringify(verifyFeature3DevCatalogue(JSON.parse(readFileSync(process.argv[2],'utf8'))),null,2));
  } catch(e) { console.error(e.message);process.exitCode=1; }
}
