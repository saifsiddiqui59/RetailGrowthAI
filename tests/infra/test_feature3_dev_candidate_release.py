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

    def test_failure_labels_are_fixed(self):
        self.assertEqual(release.backup_failure_category(b"ErrorCode:ContainerNotFound secret"), "ContainerNotFound")
        self.assertEqual(release.backup_failure_category("This request is not authorized. AuthorizationPermissionMismatch"),
                         "AuthorizationPermissionMismatch")
        self.assertEqual(release.backup_failure_category(b"something else"), "OTHER(something else)")
        self.assertEqual(release.backup_failure_category(b""), "OTHER(empty)")
        self.assertEqual(release.backup_failure_category(
            b"ERROR: Upload of blob failed at https://a.blob/x?sig=ab12 token eyJhbGci0x"), "OTHER(ERROR Upload of blob failed at token)")
        self.assertEqual(release.backup_failure_category(
            b"ERROR: The request failed. ErrorCode:InvalidHeaderValue https://x?sig=secret"), "OTHER[InvalidHeaderValue]")
        self.assertEqual(release.backup_failure_category(
            "Traceback\nazure.core.exceptions.ServiceRequestError: <urllib3 secret-host>"), "OTHER[ServiceRequestError]")
        self.assertNotIn("secret", release.backup_failure_category(b"code: 'Bad secret value'"))
    def test_missing_container_is_created_private_then_rechecked(self):
        sub=self.subscription
        import json as _json
        calls=[]
        answers=iter([sub.encode(), _json.dumps(self.account()).encode(), b'{"exists": false}', b"",
                      _json.dumps(self.container()).encode()])
        def fake(args, env, *, capture=False, timeout=120):
            calls.append(args)
            value=next(answers)
            if args[:3]==["az","storage","container"] and args[3]=="show":
                raise RuntimeError("stop before dump")
            return value
        with patch.object(release,"run_backup_command",side_effect=fake):
            with self.assertRaises(RuntimeError):
                release.create_verified_logical_backup({},{"F3_BACKUP_AZURE_SUBSCRIPTION":sub,
                    "GITHUB_RUN_ID":"123","GITHUB_RUN_ATTEMPT":"1"})
        create=[a for a in calls if a[:4]==["az","storage","container","create"]]
        self.assertEqual(len(create),1)
        self.assertIn("off",create[0][create[0].index("--public-access")+1:create[0].index("--public-access")+2])
        self.assertIn("--fail-on-exist",create[0])
        self.assertEqual(calls[-1][:4],["az","storage","container","show"])

    def test_upload_without_blob_data_role_uses_account_key_kept_off_argv(self):
        import subprocess as _sp
        denied = _sp.CompletedProcess([], 1, b"", b"ERROR: You do not have the required permissions needed")
        with patch.object(release.subprocess, "run", return_value=denied):
            self.assertTrue(release.blob_write_denied(["az","storage","blob","upload"], {}))
        ok = _sp.CompletedProcess([], 0, b"", b"")
        with patch.object(release.subprocess, "run", return_value=ok):
            self.assertFalse(release.blob_write_denied(["az","storage","blob","upload"], {}))
        other = _sp.CompletedProcess([], 1, b"", b"ERROR: ConditionNotMet")
        with patch.object(release.subprocess, "run", return_value=other), self.assertRaises(RuntimeError):
            release.blob_write_denied(["az","storage","blob","upload"], {})
        key = "A" * 86 + "=="
        seen = []
        def fake(args, env, *, capture=False, timeout=120):
            seen.append(args)
            return (key + "\n").encode()
        with patch.object(release, "run_backup_command", side_effect=fake):
            self.assertEqual(release.storage_account_key({}, self.subscription), key)
        self.assertNotIn(key, " ".join(seen[0]))
        with patch.object(release, "run_backup_command", return_value=b"not-a-key"), self.assertRaises(ValueError):
            release.storage_account_key({}, self.subscription)

if __name__ == "__main__":
    unittest.main()
