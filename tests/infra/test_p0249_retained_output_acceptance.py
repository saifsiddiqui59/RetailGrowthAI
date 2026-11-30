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
