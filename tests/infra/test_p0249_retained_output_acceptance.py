"""Offline fences for the protected one-shot legacy acceptance lane."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"tests/e2e"),str(ROOT/"ai-agents/src")]
import p0249_retained_output_acceptance as m

SID="00000000-0000-4000-8000-000000000001"
JID="00000000-0000-4000-8000-000000000002"
AID="00000000-0000-4000-8000-000000000003"

class OutputAcceptanceTests(unittest.TestCase):
    def test_no_consent_no_network(self):
        with patch.object(m.denials,"validate_subjects") as validate:
            with self.assertRaises(RuntimeError):
                m.submit([],"key",consent="NO",prove=lambda:None)
            validate.assert_not_called()

    def test_durable_permits_are_stage_and_tenant_specific(self):
        paths=[m.permit_path(s,stage) for s in (SID,JID) for stage in m.STAGES]
        self.assertEqual(len(set(paths)),6)
        self.assertEqual(paths[0],m.permit_path(SID,"render"))
        with self.assertRaises(RuntimeError):
            m.permit_path(SID,"unknown")

    def test_acknowledgement_is_exact(self):
        self.assertEqual(m.accepted((202,{"job_id":JID,"status":"QUEUED"}),
                                     202,"job_id","QUEUED"),JID)
        for result in ((200,{"job_id":JID,"status":"QUEUED"}),
                       (202,{"job_id":JID,"status":"RUNNING"}),
                       (202,{"job_id":JID,"status":"QUEUED","unexpected":True})):
            with self.assertRaises(RuntimeError):
                m.accepted(result,202,"job_id","QUEUED")

    def test_poll_only_never_replays_writes(self):
        req=Mock(side_effect=[(200,{"job_id":JID,"status":"RUNNING","error_code":None}),
                              (200,{"job_id":JID,"status":"SUCCEEDED","error_code":None,
                                    "output_asset_id":AID})])
        m.wait_terminal([("/api/render-jobs/"+JID,"token",JID,None)],
                        request=req,sleep=lambda _:None)
        self.assertEqual([x.args[0] for x in req.call_args_list],["GET","GET"])
        with self.assertRaises(RuntimeError):
            m.wait_terminal([("/api/render-jobs/"+JID,"token",JID,None)],
                  request=Mock(return_value=(200,{"job_id":JID,"status":"FAILED"})))

    def test_prior_job_stops_before_any_submission(self):
        with patch.object(m,"scoped_rows",return_value=[{"id":JID}]), \
             patch.object(m,"admin_rows") as admin:
            with self.assertRaisesRegex(RuntimeError,"PRIOR_OUTPUT_RECONCILE_ONLY"):
                m.assert_absent(({},{"id":SID},"a",""),{"campaign_id":JID,"day_id":AID},"key")
            admin.assert_not_called()

    def test_private_profile_does_not_grant_browser_access_or_allow_pending(self):
        row={"credit_installed":False,"browser_read":False,"anon_read":False,
             "service_read":True,"pending":0}
        self.assertIs(m.billing_profile(lambda sql:[row]),False)
        self.assertIs(m.billing_profile(lambda sql:[{**row,"credit_installed":True}]),True)
        for bad in ({**row,"browser_read":True},{**row,"anon_read":True},
                    {**row,"pending":1},{**row,"service_read":False}):
            with self.assertRaises(RuntimeError):
                m.billing_profile(lambda sql:[bad])

    def test_missing_management_secret_never_contacts_network(self):
        with patch.object(m.fixtures.helper.NO_REDIRECT_OPENER,"open") as op:
            with self.assertRaises(RuntimeError):
                m.private_query(m.PROFILE_SQL,env={})
            op.assert_not_called()

    def test_private_outbox_sql_uses_readonly_fixed_project_parameter(self):
        self.assertTrue(m.MANAGEMENT_URL.endswith("/jeearzffnjbvghwjjjrf/database/query/read-only"))
        self.assertIn("job_id=$1::uuid",m.OUTBOX_SQL)
        self.assertNotIn("claim_poster_outbox",m.OUTBOX_SQL)


    def test_existing_db_secret_allows_only_exact_dev_session_and_readonly_query(self):
        uri="postgresql://postgres.jeearzffnjbvghwjjjrf:synthetic%21@aws-0-ap-northeast-1.pooler.supabase.com:5432/postgres"
        fake=Mock(return_value=Mock(returncode=0,stdout='[{"job_id":"'+JID+'"}]'))
        with patch.object(m,"fetch_supabase_ca",return_value=b"synthetic public CA"):
            self.assertEqual(m.postgres_readonly(m.OUTBOX_SQL,(JID,),uri,runner=fake),[{"job_id":JID}])
        self.assertIn("BEGIN READ ONLY;",fake.call_args.kwargs["input"])
        self.assertIn("ROLLBACK;",fake.call_args.kwargs["input"])
        self.assertIn("'"+JID+"'::uuid",fake.call_args.kwargs["input"])
        self.assertEqual(fake.call_args.kwargs["env"]["PGSSLMODE"],"verify-full")
        self.assertNotIn("synthetic",str(fake.call_args.args))
        for suffix in ("?sslmode=require","?sslmode=verify-full"):
            self.assertEqual(m.pg_read_env(uri+suffix)["PGSSLMODE"],"verify-full")
        for query,params,secret in (("delete from public.poster_jobs",(),uri),
              (m.OUTBOX_SQL,("x';DROP TABLE x;--",),uri),
              (m.OUTBOX_SQL,(JID,),uri.replace("jeearzffnjbvghwjjjrf","foreign")),
              (m.OUTBOX_SQL,(JID,),uri+"?sslmode=disable")):
            bad=Mock()
            with self.assertRaises(RuntimeError):
                m.postgres_readonly(query,params,secret,runner=bad)
            bad.assert_not_called()

    def test_pooler_index_and_transaction_port_keep_project_tls_and_readonly_fences(self):
        uri="postgresql://postgres.jeearzffnjbvghwjjjrf:synthetic@aws-1-ap-northeast-1.pooler.supabase.com:6543/postgres"
        pg=m.pg_read_env(uri)
        self.assertEqual(pg["PGPORT"],"6543")
        self.assertEqual(pg["PGSSLMODE"],"verify-full")
        self.assertIn("default_transaction_read_only=on",pg["PGOPTIONS"])
        for bad,reason in (
            (uri.replace("ap-northeast-1","us-east-1"),"POSTER_PRIVATE_DB_HOST_INVALID"),
            (uri.replace("jeearzffnjbvghwjjjrf","foreign"),"POSTER_PRIVATE_DB_USER_INVALID"),
            (uri.replace(":6543",":5433"),"POSTER_PRIVATE_DB_PORT_INVALID"),
            (uri+"?sslmode=disable","POSTER_PRIVATE_DB_URI_OPTIONS_INVALID"),
            (uri.replace(":synthetic@",":@"),"POSTER_PRIVATE_DB_PASSWORD_FORMAT_INVALID"),
        ):
            with self.assertRaisesRegex(RuntimeError,reason):
                m.pg_read_env(bad)

    def test_historical_exact_dev_pooler_secret_normalization(self):
        from urllib.parse import quote
        prefix="postgresql://postgres.jeearzffnjbvghwjjjrf:"
        password="synthetic#/?@! space"
        for port in (5432,6543):
            suffix="@aws-0-ap-northeast-1.pooler.supabase.com:"+str(port)+"/postgres"
            for pw in (password,quote(password,safe="")):
                pg=m.pg_read_env("  "+prefix+pw+suffix+"\n")
                self.assertEqual(pg["PGPASSWORD"],password)
                self.assertEqual(pg["PGHOST"],"aws-0-ap-northeast-1.pooler.supabase.com")
                self.assertEqual(pg["PGPORT"],str(port))
                self.assertEqual(pg["PGSSLMODE"],"verify-full")
                self.assertIn("default_transaction_read_only=on",pg["PGOPTIONS"])
            for invalid in (prefix+"synthetic"+suffix.replace("ap-northeast-1","us-east-1"),
                            prefix.replace("jeearzffnjbvghwjjjrf","foreign")+"synthetic"+suffix,
                            prefix+"synthetic"+suffix+"?sslmode=disable",
                            prefix+"synthetic%00"+suffix):
                run=Mock()
                with self.assertRaises(RuntimeError):
                    m.postgres_readonly(m.PROFILE_SQL,(),invalid,runner=run)
                run.assert_not_called()

    def test_pinned_public_ca_download_is_bounded_and_exact(self):
        import base64
        import hashlib
        der=b"synthetic certificate test bytes"
        raw=b"-----BEGIN CERTIFICATE-----\n"+base64.b64encode(der)+b"\n-----END CERTIFICATE-----\n"
        response=Mock(status=200)
        response.geturl.return_value=m.SUPABASE_CA_URL
        response.read.return_value=raw
        handle=Mock()
        handle.__enter__=Mock(return_value=response)
        handle.__exit__=Mock(return_value=False)
        with patch.object(m.fixtures.helper.NO_REDIRECT_OPENER,"open",return_value=handle) as opener:
            with patch.object(m,"SUPABASE_CA_SHA256",hashlib.sha256(der).hexdigest()):
                self.assertEqual(m.fetch_supabase_ca(),raw)
                self.assertEqual(opener.call_args.args[0].full_url,m.SUPABASE_CA_URL)
                self.assertIsNone(opener.call_args.args[0].get_header("Authorization"))
                response.read.assert_called_with(16385)
                response.geturl.return_value="https://example.invalid/root.crt"
                with self.assertRaises(RuntimeError):
                    m.fetch_supabase_ca()
            response.geturl.return_value=m.SUPABASE_CA_URL
            with self.assertRaises(RuntimeError):
                m.fetch_supabase_ca()

    def test_db_failure_categories_and_no_raw_error_logging(self):
        uri="postgresql://postgres.jeearzffnjbvghwjjjrf:synthetic@aws-0-ap-northeast-1.pooler.supabase.com:5432/postgres"
        for message,expected in (
            ("SSL error: certificate verify failed","TLS_CERTIFICATE_OR_HANDSHAKE"),
            ("FATAL: password authentication failed","AUTHENTICATION"),
            ("FATAL: Tenant or user not found","POOLER_USER"),
            ("FATAL: unsupported startup parameter: options","STARTUP_PARAMETER"),
            ("connection refused","NETWORK"),
            ("ERROR: permission denied for table","SQL_PERMISSION"),
        ):
            runner=Mock(return_value=Mock(returncode=1,stdout="",stderr=message+" synthetic-secret"))
            with patch.object(m,"fetch_supabase_ca",return_value=b"synthetic public CA"), patch("builtins.print") as report:
                with self.assertRaisesRegex(RuntimeError,"POSTER_PRIVATE_DB_READONLY_FAILED"):
                    m.postgres_readonly(m.PROFILE_SQL,(),uri,runner=runner)
                report.assert_called_once_with("P0249_PRIVATE_DB_FAILURE_CATEGORY="+expected,flush=True)
                self.assertEqual(runner.call_args.kwargs["env"]["PGSSLMODE"],"verify-full")
                self.assertTrue(runner.call_args.kwargs["env"]["PGSSLROOTCERT"].endswith("/supabase-ca.crt"))
                self.assertIn("BEGIN READ ONLY;",runner.call_args.kwargs["input"])
        with patch.object(m,"fetch_supabase_ca",side_effect=RuntimeError("synthetic-secret")), patch("builtins.print") as report:
            runner=Mock()
            with self.assertRaises(RuntimeError):
                m.postgres_readonly(m.PROFILE_SQL,(),uri,runner=runner)
            runner.assert_not_called()
            report.assert_called_once_with("P0249_PRIVATE_DB_FAILURE_CATEGORY=CA_DOWNLOAD_OR_PIN",flush=True)

    def test_management_credential_preferred_without_password_fallback(self):
        import json
        from urllib.error import HTTPError
        env={"RGAI_DEV_READONLY_MANAGEMENT_TOKEN":"synthetic-test-token-only",
             "RETAIL_SUPABASE_DB_URL":"synthetic-unused-uri"}
        response=Mock(status=201)
        response.geturl.return_value=m.MANAGEMENT_URL
        response.read.return_value=b'[{"job_id":"'+JID.encode()+b'"}]'
        handle=Mock()
        handle.__enter__=Mock(return_value=response)
        handle.__exit__=Mock(return_value=False)
        with patch.object(m,"postgres_readonly") as pg, \
             patch.object(m.fixtures.helper.NO_REDIRECT_OPENER,"open",return_value=handle) as op:
            self.assertEqual(m.private_query(m.OUTBOX_SQL,(JID,),env=env),[{"job_id":JID}])
            request=op.call_args.args[0]
            self.assertEqual(request.full_url,m.MANAGEMENT_URL)
            self.assertEqual(json.loads(request.data),{"query":m.OUTBOX_SQL,"parameters":[JID]})
            pg.assert_not_called()
            for status in (401,403,429,500):
                op.side_effect=HTTPError(m.MANAGEMENT_URL,status,"synthetic-secret",{},None)
                with patch("builtins.print") as report:
                    with self.assertRaisesRegex(RuntimeError,"POSTER_PRIVATE_READONLY_UNAVAILABLE"):
                        m.private_query(m.OUTBOX_SQL,(JID,),env=env)
                    self.assertNotIn("synthetic-secret",str(report.call_args))
                pg.assert_not_called()
            op.reset_mock()
            with self.assertRaises(RuntimeError):
                m.private_query("delete from retail_private.poster_outbox",env=env)
            op.assert_not_called()
            pg.assert_not_called()
        with patch.object(m,"postgres_readonly",return_value=[]) as pg:
            self.assertEqual(m.private_query(m.PROFILE_SQL,env={"RETAIL_SUPABASE_DB_URL":"synthetic-uri"}),[])
            pg.assert_called_once_with(m.PROFILE_SQL,(),"synthetic-uri")


class ReconcileTests(unittest.TestCase):
    PID=["00000000-0000-4000-8000-0000000000a1","00000000-0000-4000-8000-0000000000a2"]

    def _run(self, poster_status="FAILED", render_status="SUCCEEDED", reserved=False, absent=()):
        shops=[{"id":"00000000-0000-4000-8000-00000000000%d"%(i+1),"name":"Shop","owner_user_id":"u%d"%i}
               for i in range(2)]
        subjects=[({"slot":i},shops[i],"ab"[i],"2026-11-29") for i in range(2)]
        pair=[{"campaign_id":"00000000-0000-4000-8000-0000000000c%d"%i,
               "day_id":"00000000-0000-4000-8000-0000000000d%d"%i} for i in range(2)]
        def shop_of(q):
            return 0 if q["shop_id"].endswith("1") else 1
        def admin(key, table, **q):
            if table=="render_jobs":
                return [{"id":"00000000-0000-4000-8000-0000000000e%d"%shop_of(q),"status":render_status}]
            if table=="poster_drafts":
                if shop_of(q) in absent:
                    return []
                return [{"id":self.PID[shop_of(q)],"status":poster_status,"output_asset_id":None}]
            if table=="poster_jobs":
                return [{"id":"00000000-0000-4000-8000-0000000000f1","output_asset_id":None,
                         "status":"SUCCEEDED" if poster_status=="READY" else poster_status}]
            if table=="shop_usage_reservations":
                return [{"job_id":"x"}] if reserved else []
            raise AssertionError(table)
        tokens=["own0","own1"]
        owner={}
        sent=[]; permits=[]; resets=[]
        def send(path, token, body):
            shop=owner.get(path, 0 if "c0/" in path else 1)
            sent.append((path,token))
            if token!=tokens[shop]:
                return m.denials.NOT_FOUND
            n=len(sent)
            if path.endswith("/posters"):
                pid="00000000-0000-4000-8000-0000000001%02d"%n
                owner["/api/poster-drafts/"+pid+"/renders"]=shop
                return 201,{"poster_id":pid,"status":"DRAFT"}
            return 202,{"job_id":"00000000-0000-4000-8000-0000000002%02d"%n,"status":"QUEUED"}
        waited=[]
        with patch.object(m.denials,"validate_subjects",return_value=tokens), \
             patch.object(m.campaign,"read_saved_pair",return_value=pair), \
             patch.object(m.campaign,"prepare",return_value={"media_asset_ids":[AID]}), \
             patch.object(m,"admin_rows",side_effect=admin), \
             patch.object(m,"scoped_rows",return_value=[]), \
             patch.object(m,"render_ledger") as ledger:
            result=m.reconcile(subjects,"key",consent=m.CONFIRM,prove=lambda:None,report=lambda _:None,
                send=send,permit=lambda s,stage,adopt_existing=False: permits.append((stage,adopt_existing)),wait=waited.extend,
                readback=lambda s: {"own_status":4,"own_download":4,"foreign_or_invalid_denials":24},
                reset=lambda key,sid,pid: resets.append(pid))
            ledger.assert_called_once()
        return result, sent, permits, resets, waited

    def test_failed_posters_reset_once_and_resubmitted_with_retry_permits(self):
        result,sent,permits,resets,waited=self._run()
        self.assertEqual(result,{"renders":2,"posters":2})
        self.assertEqual(resets,self.PID)
        self.assertEqual(permits,[("poster-draft-retry",True),("poster-render-retry",True)]*2)
        self.assertFalse(any("/renders" in p and "campaigns" in p for p,_ in sent))
        self.assertEqual(len(waited),2)

    def test_ready_posters_are_kept_without_any_write(self):
        result,sent,permits,resets,waited=self._run(poster_status="READY")
        self.assertEqual((sent,permits,resets,waited),([],[],[],[]))

    def test_render_not_succeeded_blocks_before_any_write(self):
        with self.assertRaisesRegex(RuntimeError,"RECONCILE_RENDER_NOT_SUCCEEDED"):
            self._run(render_status="FAILED")

    def test_in_flight_or_charged_failed_poster_blocks(self):
        with self.assertRaisesRegex(RuntimeError,"IN_FLIGHT_OR_UNKNOWN"):
            self._run(poster_status="RENDERING")
        with self.assertRaisesRegex(RuntimeError,"NOT_CLEAN_FAILURE"):
            self._run(reserved=True)

    def test_absent_draft_after_interrupted_reset_is_resubmitted_without_reset(self):
        # Run 46653629563 reset shop A and stopped; shop B is still FAILED.
        result,sent,permits,resets,waited=self._run(absent=(0,))
        self.assertEqual(result,{"renders":2,"posters":2})
        self.assertEqual(resets,[self.PID[1]])
        self.assertEqual(len(waited),2)

    def test_retry_permits_are_distinct_from_one_shot_permits(self):
        sid="00000000-0000-4000-8000-000000000001"
        one=[m.permit_path(sid,s) for s in m.STAGES]
        retry=[m.permit_path(sid,s) for s in m.RETRY_STAGES]
        self.assertFalse(set(one)&set(retry))


class FailedPosterResetTests(unittest.TestCase):
    PID="00000000-0000-4000-8000-0000000000a1"

    def test_reset_unpacks_real_request_shape_and_verifies_absence(self):
        # helper.request returns (status, body, headers, elapsed); run
        # 46653629563 failed after the DELETE because only two were unpacked.
        req=Mock(return_value=(200,[{"id":self.PID}],{},0.1))
        with patch.object(m.fixtures.helper,"request",req), \
             patch.object(m.fixtures.helper,"admin_headers",return_value={}), \
             patch.object(m,"admin_rows",return_value=[]) as rows:
            m.admin_delete_failed_poster("key",SID,self.PID)
        url=req.call_args.args[0]
        self.assertEqual(req.call_args.kwargs["method"],"DELETE")
        for part in ("status=eq.FAILED","output_asset_id=is.null","id=eq."+self.PID,"shop_id=eq."+SID):
            self.assertIn(part,url)
        self.assertEqual([c.args[1] for c in rows.call_args_list],["poster_drafts","poster_jobs"])

    def test_reset_blocks_when_delete_did_not_return_exact_row(self):
        req=Mock(return_value=(200,[],{},0.1))
        with patch.object(m.fixtures.helper,"request",req), \
             patch.object(m.fixtures.helper,"admin_headers",return_value={}), \
             patch.object(m,"admin_rows",return_value=[]):
            with self.assertRaisesRegex(RuntimeError,"FAILED_POSTER_RESET_UNVERIFIED"):
                m.admin_delete_failed_poster("key",SID,self.PID)


class _Res:
    def __init__(self, status, url, body=b""):
        self.status, self._url, self._body = status, url, body
    def geturl(self):
        return self._url
    def read(self, n=-1):
        return self._body
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


class PermitClaimTests(unittest.TestCase):
    SHOP={"id":SID}

    def _claim(self, post_error, stage="poster-draft-retry", adopt=True, stored=None):
        raw=m.media.png("a")
        reports=[]
        def opener(req, timeout=None):
            if req.get_method()=="POST":
                if post_error is None:
                    return _Res(200,req.full_url,b"{}")
                code,body=post_error
                raise m.HTTPError(req.full_url,code,"x",{},__import__("io").BytesIO(body))
            return _Res(200,req.full_url,raw if stored is None else stored)
        with patch.object(m.fixtures,"validate_memberships",return_value=True), \
             patch.object(m.fixtures,"read_shop",return_value=[self.SHOP]), \
             patch.object(m.fixtures.helper.NO_REDIRECT_OPENER,"open",side_effect=opener):
            m.claim(({},self.SHOP,"a",None),stage,adopt_existing=adopt,report=reports.append)
        return reports

    def test_new_permit_is_created_without_adoption(self):
        self.assertEqual(self._claim(None),[])

    def test_existing_retry_permit_with_exact_bytes_is_adopted(self):
        for err in ((409,b"{}"),(400,b'{"statusCode":"409","error":"Duplicate"}')):
            reports=self._claim(err)
            self.assertEqual(reports,["P0249_OUTPUT_RETRY_PERMIT=ADOPTED_EXACT_BYTES_DRAFT_ABSENCE_REQUIRED"])

    def test_existing_permit_blocks_without_adoption_or_on_other_bytes_or_errors(self):
        for kwargs in ({"post_error":(409,b"{}"),"adopt":False},
                       {"post_error":(409,b"{}"),"stored":b"other"},
                       {"post_error":(403,b"{}")},
                       {"post_error":(400,b'{"statusCode":"403"}')}):
            with self.assertRaisesRegex(RuntimeError,"OUTPUT_PERMIT_UNCERTAIN_NO_REPLAY"):
                self._claim(**kwargs)

    def test_one_shot_stages_can_never_adopt(self):
        with self.assertRaisesRegex(RuntimeError,"OUTPUT_PERMIT_STAGE_INVALID"):
            self._claim((409,b"{}"),stage="poster-draft")
