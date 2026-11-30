"""Offline tests for Feature3 protected release; never connect to hosted DEV."""
import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "release", Path(__file__).resolve().parents[2] / "scripts/ops/feature3_dev_candidate_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

class BackupGate(unittest.TestCase):
    now = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
    row = {"id": 123, "status": "COMPLETED", "is_physical_backup": False,
           "inserted_at": "2026-11-30T03:00:00Z"}

    def test_exact_fresh_completed_backup(self):
        receipt = release.validate_managed_backup({"backups":[self.row]}, "managed:123", self.now)
        self.assertEqual(receipt["id"], 123)

    def test_bad_evidence_denied(self):
        for rows, ref in [
            ([], "managed:123"), ([self.row, self.row], "managed:123"),
            ([dict(self.row, status="PENDING")], "managed:123"),
            ([dict(self.row, inserted_at="2026-11-28T03:00:00Z")], "managed:123"),
            ([dict(self.row, inserted_at="2026-12-01T03:00:00Z")], "managed:123"),
            ([dict(self.row, inserted_at="2026-11-30T03:00:00")], "managed:123"),
            ([dict(self.row, id=123.0)], "managed:123"),
            ([dict(self.row, is_physical_backup="false")], "managed:123"),
            ([self.row], "arbitrary-approval"),
            ([self.row], "managed:124"),
        ]:
            with self.subTest(ref=ref, rows=rows):
                with self.assertRaises(ValueError):
                    release.validate_managed_backup({"backups":rows}, ref, self.now)

    def test_missing_token_no_network(self):
        with patch.object(release, "build_opener") as opener:
            with self.assertRaises(ValueError):
                release.verify_managed_backup("managed:123", "")
            opener.assert_not_called()

    def test_redirect_refused(self):
        self.assertIsNone(release.NoBackupRedirect().redirect_request(
            None, None, 302, "", {}, "https://example.org"))

class LogicalBackupGate(unittest.TestCase):
    subscription = "11111111-1111-1111-1111-111111111111"
    def account(self):
        return {"id":f"/subscriptions/{self.subscription}/resourceGroups/{release.BACKUP_GROUP}/providers/Microsoft.Storage/storageAccounts/{release.BACKUP_ACCOUNT}",
                "allowBlobPublicAccess":False, "enableHttpsTrafficOnly":True,
                "minimumTlsVersion":"TLS1_2","primaryEndpoints":{"blob":f"https://{release.BACKUP_ACCOUNT}.blob.core.windows.net/"}}
    def container(self):
        return {"name":release.BACKUP_CONTAINER,"properties":{"publicAccess":None}}
    def test_target_fences(self):
        release.private_backup_target(self.account(),self.container(),self.subscription)
        for a,c in [(dict(self.account(),allowBlobPublicAccess=True),self.container()),
                    (dict(self.account(),id="/foreign"),self.container()),
                    (self.account(),dict(self.container(),properties={"publicAccess":"Blob"})),
                    (self.account(),dict(self.container(),properties={})),
                    (self.account(),dict(self.container(),name="retailgrowth-functions-packages"))]:
            with self.assertRaises(ValueError):
                release.private_backup_target(a,c,self.subscription)
    def test_approved_reference(self):
        self.assertTrue(release.backup_reference_valid(release.LOGICAL_REF))
        self.assertFalse(release.backup_reference_valid("logical:other"))
    def test_wrong_subscription_stops_before_dump(self):
        with patch.object(release,"run_backup_command",return_value=b"wrong") as runner:
            with self.assertRaises(ValueError):
                release.create_verified_logical_backup({},{"F3_BACKUP_AZURE_SUBSCRIPTION":self.subscription,
                    "GITHUB_RUN_ID":"123","GITHUB_RUN_ATTEMPT":"1"})
            self.assertEqual(runner.call_count,1)

if __name__ == "__main__":
    unittest.main()
