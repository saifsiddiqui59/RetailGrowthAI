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
