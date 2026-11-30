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

if __name__ == "__main__":
    unittest.main()
