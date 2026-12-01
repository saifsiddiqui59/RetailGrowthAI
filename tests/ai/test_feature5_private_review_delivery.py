"""Offline delivery authorization regressions; no hosted JWT or signed URLs."""
from unittest import TestCase
from uuid import uuid4
from feature5_motion.private_review_delivery import private_review_link
from feature5_motion.wan22_motion_adapter import WanCompatibilityError

class TenantStore:
    origin="https://fixture.example.invalid"
    def __init__(self, row):
        self.row=row
        self.allowed=True
        self.calls=[]
        self.sign_count=0
        self.key=f"{row['shop_id']}/renders/{row['job_id']}/{row['attempt_token']}.mp4"
        self.media=dict(id=row["asset_id"],shop_id=row["shop_id"],storage_bucket="retailgrowth-media",
                        object_path=self.key,mime_type="video/mp4",source="GENERATED")
        self.link=self.origin+"/storage/v1/object/sign/retailgrowth-media/"+self.key+"?token=test-only"
    def member(self, token,user,shop,*,write):
        self.calls.append(("member",token,user,shop,write))
        return self.allowed
    def feature4_media(self,token,shop,asset):
        self.calls.append(("media",token,shop,asset))
        return self.media
    def sign_download(self,token,shop,key):
        self.sign_count+=1
        self.calls.append(("sign",token,shop,key))
        return self.link

class PrivateReviewDeliveryTests(TestCase):
    def setUp(self):
        self.shop,self.job,self.attempt,self.asset,self.user=[str(uuid4()) for _ in range(5)]
        self.row=dict(shop_id=self.shop,job_id=self.job,attempt_token=self.attempt,
            asset_id=self.asset,media_sha256="a"*64,status="SUCCEEDED",phase="SETTLED",
            credit_state="CHARGED",rights_current=True)
        self.store=TenantStore(self.row)
    def run_link(self,**extra):
        params=dict(token="verified-test-token",shop_id=self.shop,job_id=self.job,tenant_store=self.store,
            verify_user=lambda token:self.user,read_authorized_settlement=lambda *a:self.row,enabled=True)
        params.update(extra)
        return private_review_link(**params)
    def test_current_reviewer_uses_same_user_token_and_exact_private_path(self):
        result=self.run_link()
        self.assertEqual(result["preview_url"],self.store.link)
        self.assertEqual(result["expires_in_seconds"],60)
        self.assertFalse(result["approved_for_feature4"])
        self.assertFalse(result["can_publish"])
        self.assertEqual(self.store.sign_count,1)
        self.assertTrue(all(call[1]=="verified-test-token" for call in self.store.calls))
        self.assertEqual([c for c in self.store.calls if c[0]=="member"],
                         [("member","verified-test-token",self.user,self.shop,True)]*2)
    def test_disabled_or_viewer_cannot_sign(self):
        with self.assertRaises(WanCompatibilityError):
            self.run_link(enabled=False)
        self.assertFalse(self.store.calls)
        self.store.allowed=False
        with self.assertRaises(WanCompatibilityError):
            self.run_link()
        self.assertEqual(self.store.sign_count,0)
    def test_foreign_or_unsettled_or_revoked_denied(self):
        for k,v in (("shop_id",str(uuid4())),("job_id",str(uuid4())),
                    ("credit_state","RESERVED"),("phase","IMPORT_INTENT"),("rights_current",False)):
            with self.subTest(k=k),self.assertRaises(WanCompatibilityError):
                self.run_link(read_authorized_settlement=lambda *a:{**self.row,k:v})
        self.assertEqual(self.store.sign_count,0)
    def test_wrong_asset_path_or_type_denied(self):
        for k,v in (("object_path","foreign/path.mp4"),("mime_type","image/png"),("source","UPLOAD")):
            original=self.store.media[k]
            self.store.media[k]=v
            with self.subTest(k=k),self.assertRaises(WanCompatibilityError):
                self.run_link()
            self.store.media[k]=original
        self.assertEqual(self.store.sign_count,0)
    def test_signer_cannot_redirect_or_add_query_fields(self):
        for link in ("https://evil.example.invalid/storage/v1/object/sign/retailgrowth-media/"+self.store.key+"?token=test",
                     self.store.link+"&token=second",self.store.link+"&download=other",self.store.link+"#fragment"):
            self.store.link=link
            with self.subTest(link=link),self.assertRaises(WanCompatibilityError):
                self.run_link()
    def test_revocation_during_signing_suppresses_delivery(self):
        sign=self.store.sign_download
        def revoked(*args):
            link=sign(*args)
            self.store.allowed=False
            return link
        self.store.sign_download=revoked
        with self.assertRaises(WanCompatibilityError):
            self.run_link()
        self.assertEqual(self.store.sign_count,1)
