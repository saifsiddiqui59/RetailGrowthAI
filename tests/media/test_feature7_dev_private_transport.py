"""F7 server transport tests: real streaming Response, synthetic HTTP only."""
import json
import subprocess
from pathlib import Path
import shutil
import unittest

ROOT=Path(__file__).resolve().parents[2]
JS=r"""
import {createFeature7DevTransport} from './video-engine/feature7/dev_private_transport.mjs';
const id='f7000000-0000-4000-8000-000000000001', sha='a'.repeat(64);
const service='fixture_service_token_only_12345', pub='fixture_public_token_only_12345',
 user='fixture_user_token_only_12345';
const mode=process.argv[1];let requests=0,headers,route;
const cfg={supabase_url:mode==='wrong-host'?'https://example.invalid':'https://jeearzffnjbvghwjjjrf.supabase.co',
 service_role_key:service,publishable_key:pub,fetchImpl:async(url,opts)=>{
  requests++;route=url;headers=opts.headers;
  if(opts.redirect!=='error'||opts.cache!=='no-store'||opts.method!=='POST')throw Error('options');
  if(mode==='redirect')return new Response(null,{status:302,headers:{location:'https://example.invalid'}});
  if(mode==='oversize')return new Response(new Uint8Array(131073));
  if(mode==='network')throw Error('secret must not leak');
  const result=mode==='wrong-receipt'?null:{review_id:id,revision:1,state:'APPROVED',
   candidate_sha256:sha,proposal_sha256:sha,renderable:false};
  return new Response(JSON.stringify(result),{status:200});
 }};
try{
 const t=createFeature7DevTransport(cfg);
 const out=await t.decide({userJwt:mode==='service-user'?service:user,review_id:id,revision:0,
 candidate_sha256:sha,proposal_sha256:sha,action:'APPROVE',confirmed:true});
 console.log(JSON.stringify({out,requests,route,publicOnly:headers.apikey===pub&&headers.authorization==='Bearer '+user}));
}catch(e){console.log(JSON.stringify({error:e.message,requests}));}
"""
@unittest.skipUnless(shutil.which('node'),'Node required')
class Feature7DevTransportTests(unittest.TestCase):
    def test_signed_decision_and_transport_denials(self):
        for mode,count,error in [('ok',1,None),('wrong-host',0,'F7_DEV_CONFIG_DENIED'),
              ('service-user',0,'F7_DECISION_SCOPE'),('redirect',1,'F7_PRIVATE_TRANSPORT_DENIED_OR_UNCERTAIN'),
              ('oversize',1,'F7_PRIVATE_TRANSPORT_DENIED_OR_UNCERTAIN'),
              ('network',1,'F7_PRIVATE_TRANSPORT_DENIED_OR_UNCERTAIN'),
              ('wrong-receipt',1,'F7_DECISION_UNCONFIRMED_RECONCILE')]:
            with self.subTest(mode=mode):
                p=subprocess.run(['node','--input-type=module','-e',JS,mode],cwd=ROOT,
                  capture_output=True,text=True,check=True,timeout=30)
                row=json.loads(p.stdout)
                self.assertEqual(row['requests'],count)
                self.assertEqual(row.get('error'),error)
                if mode=='ok':
                    self.assertTrue(row['publicOnly'])
                    self.assertTrue(row['route'].endswith('/rpc/feature7_decide_private_review'))
                    self.assertFalse(row['out']['renderable'])
if __name__=='__main__': unittest.main()
