"""Offline shared credit contract regressions; no real DB, GPU or approval."""
import copy
from datetime import datetime, timedelta, timezone
import unittest
from uuid import uuid4

from feature5_motion.shared_credit_bridge import native_credit_binding, native_claim_from_shared_coordinator, OPERATION
from feature5_motion.wan22_motion_adapter import compile_motion_direction, WanCompatibilityError
from test_feature5_wan22_motion_adapter import fixture


class SharedNativeCreditBridgeTests(unittest.TestCase):
    def setUp(self):
        dispatch, media, profile, revisions = fixture()
        self.shop, self.campaign, self.approval, self.asset, self.job, self.attempt, self.receipt = [
            str(uuid4()) for _ in range(7)]
        dispatch.update(shop_id=self.shop, campaign_id=self.campaign, approval_id=self.approval)
        dispatch["shot"].update(shop_id=self.shop, campaign_id=self.campaign, reference_media_id=self.asset)
        media.update(shop_id=self.shop, asset_id=self.asset)
        self.pkg = compile_motion_direction(dispatch=dispatch, approved_reference=media,
            profile=profile, installed_revisions=revisions, gpu_vram_gib=80)
        self.scope = dict(job_id=self.job, authoritative_shop_id=self.shop,
            authoritative_campaign_id=self.campaign, authoritative_approval_id=self.approval)
        self.binding = native_credit_binding(self.pkg, **self.scope)
        self.now = datetime(2026, 11, 29, tzinfo=timezone.utc)
        self.row = dict(job_id=self.job, shop_id=self.shop, campaign_id=self.campaign,
            operation=OPERATION, credit_reservation_id=self.receipt,
            binding_sha256=self.binding, attempt_token=self.attempt,
            lease_until=(self.now+timedelta(minutes=25)).isoformat())

    def claim(self, **overrides):
        args = dict(package=self.pkg, **self.scope, expected_attempt_token=self.attempt,
            read_current_shared_claim=lambda *a: self.row,
            verify_current_rights_and_budget=lambda *a: "2.0000", now=self.now)
        args.update(overrides)
        return native_claim_from_shared_coordinator(**args)

    def test_current_shared_credit_uuid_and_fixed_native_profile(self):
        row = self.claim()
        self.assertEqual(row["credit_reservation_id"], self.receipt)
        self.assertEqual(row["attempt_token"], self.attempt)
        self.assertEqual(row["reserved_max_usd"], 2.0)
        self.assertEqual((row["native_width"],row["native_height"],row["fps"],
                          row["frames"],row["duration_seconds"]), (704,1280,24,121,5))
        self.assertEqual(native_credit_binding(self.pkg, **self.scope), self.binding)
        self.assertNotEqual(native_credit_binding(self.pkg, **{**self.scope,"job_id":str(uuid4())}), self.binding)

    def test_foreign_stale_wrong_operation_and_malformed_claims(self):
        for field, value in (
            ("shop_id", str(uuid4())), ("campaign_id", str(uuid4())),
            ("job_id", str(uuid4())), ("attempt_token", str(uuid4())),
            ("credit_reservation_id", None), ("operation", "intelligent_edit"),
            ("binding_sha256", "0"*64), ("lease_until", self.now.isoformat()),
            ("lease_until", "2026-11-30T00:00:00"), ("lease_until", None),
        ):
            with self.subTest(field=field), self.assertRaises(WanCompatibilityError):
                self.claim(read_current_shared_claim=lambda *a: {**self.row,field:value})

    def test_no_missing_or_revoked_rights_or_budget(self):
        for budget in (None, False, "0", "NaN", "1000.0001", "1e2", "2.00001"):
            with self.subTest(budget=budget), self.assertRaises(WanCompatibilityError):
                self.claim(verify_current_rights_and_budget=lambda *a: budget)
        with self.assertRaises(WanCompatibilityError):
            self.claim(read_current_shared_claim=lambda *a: None)

    def test_credit_receipt_drift_during_rights_check_denied(self):
        def changed(*args):
            self.row["credit_reservation_id"] = str(uuid4())
            return "2"
        with self.assertRaises(WanCompatibilityError):
            self.claim(verify_current_rights_and_budget=changed)

    def test_original_prompt_lineage_and_approval_changes_denied(self):
        for mutate in (
            lambda p: p.lineage.update(source_sha256="b"*64),
            lambda p: p.graph["prompt"]["5"]["inputs"].update(text="changed negative"),
        ):
            pkg = copy.deepcopy(self.pkg)
            mutate(pkg)
            with self.assertRaises(WanCompatibilityError):
                native_credit_binding(pkg, **self.scope)
        with self.assertRaises(WanCompatibilityError):
            self.claim(authoritative_approval_id=str(uuid4()))

    def test_claim_and_rights_readers_get_exact_scope(self):
        calls=[]
        def read(*a):
            calls.append(("read", a))
            return self.row
        def rights(*a):
            calls.append(("rights", a))
            return "2"
        self.claim(read_current_shared_claim=read, verify_current_rights_and_budget=rights)
        self.assertEqual(calls, [
            ("read",(self.shop,self.job,self.attempt,self.binding)),
            ("rights",(self.shop,self.job,self.attempt,self.approval,self.binding,self.receipt)),
            ("read",(self.shop,self.job,self.attempt,self.binding)),
        ])
