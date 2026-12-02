"""Synthetic private gateway negative tests; never use real media or JWTs."""
from hashlib import sha256
from unittest import TestCase
from unittest.mock import Mock, patch

from feature5_motion.private_gateway_authorization import read_private_motion_bytes
from feature5_motion.wan22_motion_adapter import WanCompatibilityError

SHOP="11111111-1111-4111-8111-111111111111"
JOB="22222222-2222-4222-8222-222222222222"
ATTEMPT="33333333-3333-4333-8333-333333333333"
ASSET="44444444-4444-4444-8444-444444444444"
ACTOR="55555555-5555-4555-8555-555555555555"
KEY=f"{SHOP}/renders/{JOB}/{ATTEMPT}.mp4"
DATA=b"synthetic offline byte fixture"


class GatewayTests(TestCase):
    def setUp(self):
        self.store=Mock()
        self.store.member.return_value=True
        self.store.feature4_media.return_value=dict(id=ASSET,shop_id=SHOP,
            storage_bucket="retailgrowth-media",object_path=KEY,mime_type="video/mp4",source="GENERATED")
        self.row=dict(shop_id=SHOP,job_id=JOB,attempt_token=ATTEMPT,asset_id=ASSET,
            media_sha256=sha256(DATA).hexdigest(),status="SUCCEEDED",phase="SETTLED",
            credit_state="CHARGED",rights_current=True)
        self.settlement=Mock(return_value=self.row)
        self.fetch=Mock(return_value=iter([DATA[:5],DATA[5:]]))
        self.args=dict(token="synthetic.jwt",shop_id=SHOP,job_id=JOB,asset_id=ASSET,
            tenant_store=self.store,verify_user=lambda token:ACTOR,
            read_authorized_settlement=self.settlement,fetch_private_chunks=self.fetch,enabled=True)

    def test_hash_and_current_rights_checked_before_return(self):
        body,headers=read_private_motion_bytes(**self.args)
        self.assertEqual(body,DATA)
        self.assertEqual(headers["Cache-Control"],"private, no-store")
        self.fetch.assert_called_once_with("retailgrowth-media",KEY)
        self.assertEqual(self.settlement.call_count,2)
        self.store.sign_download.assert_not_called()

    def test_disabled_and_foreign_asset_no_read(self):
        for args in ({**self.args,"enabled":False},{**self.args,"asset_id":ACTOR}):
            with self.assertRaises(WanCompatibilityError):
                read_private_motion_bytes(**args)
        self.fetch.assert_not_called()

    def test_revoked_while_reading_never_returns_bytes(self):
        self.store.member.side_effect=[True,False]
        with self.assertRaises(WanCompatibilityError):
            read_private_motion_bytes(**self.args)

    def test_unsettled_credit_never_reads(self):
        self.row["credit_state"]="RESERVED"
        with self.assertRaises(WanCompatibilityError):
            read_private_motion_bytes(**self.args)
        self.fetch.assert_not_called()

    def test_digest_and_size_mismatch_denied(self):
        self.fetch.return_value=iter([b"other"])
        with self.assertRaises(WanCompatibilityError):
            read_private_motion_bytes(**self.args)
        self.fetch.return_value=iter([DATA])
        with patch("feature5_motion.private_gateway_authorization.MAX_BYTES",1):
            with self.assertRaises(WanCompatibilityError):
                read_private_motion_bytes(**self.args)
