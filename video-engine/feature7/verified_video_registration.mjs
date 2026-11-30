/** Server-only F7 registration orchestration for the candidate SQL RPCs.
 * Trusted dependencies must use current server identity/rights, bounded private
 * storage reads and service-only RPCs. Never expose this module to the browser.
 * No automatic retry of an uncertain registration acknowledgement.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {verifyPrivateVideo} from './media_preflight.mjs';

const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const SHA=/^[0-9a-f]{64}$/;
const MAX=25*1024*1024;
const check=(ok,code)=>{if(!ok)throw new Error(code);};
export async function registerVerifiedPrivateVideo({shop_id,actor_id,object_path},
  {readGeneration,readCurrentRights,downloadPrivateBytes,registerVideo}){
  check(UUID.test(shop_id)&&UUID.test(actor_id)&&typeof object_path==='string'&&
    object_path.startsWith(shop_id+'/uploads/')&&
    object_path.endsWith('.mp4')&&UUID.test(object_path.slice(shop_id.length+9,-4)),
    'F7_INVALID_SCOPE');
  const scope=Object.freeze({shop_id,actor_id,object_path});
  const generation=async()=>{
    const g=await readGeneration({p_shop:shop_id,p_actor:actor_id,p_path:object_path});
    check(g&&g.shop_id===shop_id&&g.actor_id===actor_id&&g.object_path===object_path&&
      UUID.test(g.object_id)&&typeof g.object_updated_at==='string'&&
      Number.isFinite(Date.parse(g.object_updated_at))&&Number.isSafeInteger(g.source_bytes)&&
      g.source_bytes>=100&&g.source_bytes<=MAX,'F7_GENERATION_DENIED');
    return {object_id:g.object_id,object_updated_at:g.object_updated_at,source_bytes:g.source_bytes};
  };
  const rights=async g=>{
    const a=await readCurrentRights({...scope,...g});
    check(a&&a.shop_id===shop_id&&a.actor_id===actor_id&&a.object_path===object_path&&
      a.object_id===g.object_id&&a.object_updated_at===g.object_updated_at&&
      a.active_membership===true&&['OWNER','EDITOR'].includes(a.role)&&
      a.rights_status==='APPROVED'&&SHA.test(a.source_sha256)&&
      SHA.test(a.rights_evidence_sha256)&&Number.isSafeInteger(a.rights_revision)&&
      a.rights_revision>=1&&typeof a.attribution==='string'&&
      a.attribution.trim().length>=10&&a.attribution.trim().length<=500,
      'F7_RIGHTS_DENIED');
    return {source_sha256:a.source_sha256,rights_evidence_sha256:a.rights_evidence_sha256,
      rights_revision:a.rights_revision,attribution:a.attribution.trim(),role:a.role};
  };
  const initial=await generation(), authorization=await rights(initial);
  // The transport MUST cap streaming bytes before allocating its return Buffer.
  const downloaded=await downloadPrivateBytes({...scope,...initial,max_bytes:initial.source_bytes});
  check(Buffer.isBuffer(downloaded)&&downloaded.length===initial.source_bytes,
    'F7_DOWNLOAD_SIZE_MISMATCH');
  const bytes=Buffer.from(downloaded);
  check(crypto.createHash('sha256').update(bytes).digest('hex')===authorization.source_sha256,
    'F7_DOWNLOAD_HASH_MISMATCH');
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'rgai-f7-reg-'));
  try{
    fs.chmodSync(dir,0o700);
    fs.writeFileSync(path.join(dir,'source.mp4'),bytes,{flag:'wx',mode:0o600});
    const probe=verifyPrivateVideo({shop_id,asset_id:initial.object_id,root:dir,
      relative_path:'source.mp4',expected_sha256:authorization.source_sha256,
      grant:{shop_id,asset_id:initial.object_id,issued_by:'trusted_server',
        source:'retailer_upload',active:true,rights_status:'APPROVED',
        media_type:'video',mime_type:'video/mp4',relative_path:'source.mp4',
        sha256:authorization.source_sha256}});
    check(probe.bytes===initial.source_bytes,'F7_PROBE_SIZE_MISMATCH');
    const fresh=await generation();
    check(JSON.stringify(fresh)===JSON.stringify(initial),'F7_GENERATION_CHANGED');
    check(JSON.stringify(await rights(fresh))===JSON.stringify(authorization),'F7_RIGHTS_CHANGED');
    // Only the candidate SQL transaction can register the asset. If response
    // is lost, reconcile authoritative state; never repeat the mutation here.
    let asset;
    try{
      asset=await registerVideo({p_shop:shop_id,p_actor:actor_id,p_path:object_path,
        p_sha:probe.sha256,p_rights_sha:authorization.rights_evidence_sha256,
        p_bytes:probe.bytes,p_duration:Math.round(probe.duration_seconds*1000),
        p_attribution:authorization.attribution,p_expected_object_id:initial.object_id,
        p_expected_object_updated_at:initial.object_updated_at});
    }catch{throw new Error('F7_REGISTRATION_UNCERTAIN_RECONCILE');}
    check(typeof asset==='string'&&UUID.test(asset),'F7_REGISTRATION_NOT_CONFIRMED_RECONCILE');
    return Object.freeze({asset_id:asset,shop_id,source_sha256:probe.sha256,
      source_bytes:probe.bytes,duration_ms:Math.round(probe.duration_seconds*1000),
      approved:false,renderable:false});
  }finally{bytes.fill(0);fs.rmSync(dir,{recursive:true,force:true});}
}
