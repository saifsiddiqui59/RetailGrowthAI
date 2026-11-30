"""Offline shared admission denial regression; no Azure connection."""
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts/ops"))
import feature35_gpu_admission as admission

class LeaseTests(unittest.TestCase):
    sub="11111111-1111-1111-1111-111111111111"
    def az(self,args):
        if args[:3]==["storage","account","show"]:
            return {"id":f"/subscriptions/{self.sub}/resourceGroups/{admission.GROUP}/providers/Microsoft.Storage/storageAccounts/{admission.ACCOUNT}",
                    "allowBlobPublicAccess":False,"enableHttpsTrafficOnly":True,
                    "primaryEndpoints":{"blob":f"https://{admission.ACCOUNT}.blob.core.windows.net/"}}
        if args[:2]==["account","get-access-token"]:
            return {"accessToken":"synthetic-token-for-unit-test"}
        raise AssertionError(args)
    def test_exact_lease_request(self):
        ident=str(uuid4())
        response=Mock(status=201,headers={"x-ms-lease-id":ident})
        response.geturl.return_value=admission.URL
        response.__enter__=Mock(return_value=response)
        response.__exit__=Mock(return_value=False)
        opener=Mock(return_value=response)
        self.assertTrue(admission.acquire(self.az,self.sub,lease_id=ident,open_request=opener))
        request=opener.call_args.args[0]
        self.assertEqual(request.get_method(),"PUT")
        self.assertEqual(request.full_url,admission.URL)
        self.assertEqual(request.get_header("X-ms-lease-duration"),"-1")
        self.assertEqual(request.get_header("X-ms-proposed-lease-id"),ident)
        self.assertEqual(opener.call_count,1)
    def test_busy_or_uncertain_never_retries(self):
        opener=Mock(side_effect=TimeoutError)
        with self.assertRaises(admission.AdmissionDenied):
            admission.acquire(self.az,self.sub,lease_id=str(uuid4()),open_request=opener)
        self.assertEqual(opener.call_count,1)
    def test_wrong_target_and_bad_id_never_contact_storage(self):
        opener=Mock()
        for az,ident in [(lambda args: {},str(uuid4())),(self.az,"reused-invalid")]:
            with self.assertRaises(admission.AdmissionDenied):
                admission.acquire(az,self.sub,lease_id=ident,open_request=opener)
        opener.assert_not_called()
    def test_redirect_refused(self):
        self.assertIsNone(admission.NoRedirect().redirect_request(None,None,302,"",{},"https://other.invalid"))

if __name__=="__main__":
    unittest.main()
