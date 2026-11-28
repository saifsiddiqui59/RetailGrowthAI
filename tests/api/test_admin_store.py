"""Worker cannot claim or complete records without narrow backend authorization."""
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azure-functions" / "campaign-api"))
from admin_store import AdminStore

SID, UID, AID = (str(uuid4()) for _ in range(3))


def test_revoked_membership_and_unlicensed_assets_rejected():
    admin = AdminStore("https://safe.supabase.co", "server-secret", transport=lambda *_args, **_kwargs: None)
    row = {"shop_id": SID, "created_by": UID, "media_asset_ids": [AID]}
    admin.request = lambda path, **kwargs: [] if path == "shop_memberships" else []
    assert not admin.still_authorized(row)
    admin.request = lambda path, **kwargs: (
        [{"role": "EDITOR"}] if path == "shop_memberships" else
        [{"id": AID, "shop_id": SID, "license_name": None}]
    )
    assert not admin.still_authorized(row)
    admin.request = lambda path, **kwargs: (
        [{"role": "EDITOR"}] if path == "shop_memberships" else
        [{"id": AID, "shop_id": str(uuid4()), "license_name": "owned"}]
    )
    assert not admin.still_authorized(row)


def test_admin_requires_https_and_secret():
    for origin, secret in (("http://unsafe.test", "secret"), ("https://safe.supabase.co", "")):
        try:
            AdminStore(origin, secret)
            assert False, "must reject"
        except ValueError:
            pass


def test_retained_fixture_requires_exact_marker_shop_and_media():
    import io
    import json
    from uuid import NAMESPACE_URL, uuid5
    from admin_store import DEV_FIXTURE_ORIGIN, DEV_FIXTURE_MARK, DEV_FIXTURE_BRIEF
    sid = str(uuid5(NAMESPACE_URL, DEV_FIXTURE_MARK + ":" + UID))
    object_id = str(uuid5(NAMESPACE_URL, DEV_FIXTURE_MARK + ":media:v1:" + sid))
    identity = {"id": UID, "email": "rgai-owner-test@retailgrowth.test", "role": "authenticated",
                "app_metadata": {"rgai_test_account": True, "rgai_env": "DEV",
                                 "rgai_fixture": DEV_FIXTURE_MARK}}
    def transport(req, timeout):
        assert req.full_url == DEV_FIXTURE_ORIGIN + "/auth/v1/admin/users/" + UID
        assert req.get_method() == "GET"
        return io.BytesIO(json.dumps(identity).encode())
    admin = AdminStore(DEV_FIXTURE_ORIGIN, "sb_secret_offline_test", transport=transport)
    row = {"shop_id": sid, "created_by": UID, "brief": DEV_FIXTURE_BRIEF,
           "duration_days": 7, "language": "en-IN", "timezone": "Asia/Kolkata",
           "platforms": ["linkedin", "instagram"], "offer": None, "media_asset_ids": [AID]}
    records = {"shops": [{"id": sid, "owner_user_id": UID, "slug": "rgai-f4-fixture-a",
                          "name": "Synthetic Boutique A"}],
               "shop_memberships": [{"shop_id": sid, "role": "OWNER", "active": True}],
               "media_assets": [{"id": AID, "shop_id": sid, "created_by": UID,
                                 "storage_bucket": "retailgrowth-media",
                                 "object_path": sid + "/uploads/" + object_id + ".png",
                                 "mime_type": "image/png", "source": "UPLOAD", "license_name": "owned"}]}
    admin.request = lambda path, **kwargs: records[path]
    assert admin.retained_fixture_verified(row)
    assert not admin.retained_fixture_verified({**row, "brief": "Other brief"})
    assert not admin.retained_fixture_verified({**row, "shop_id": SID})
    identity["app_metadata"]["rgai_test_account"] = False
    assert not admin.retained_fixture_verified(row)
    identity["app_metadata"]["rgai_test_account"] = True
    records["media_assets"][0]["object_path"] = sid + "/uploads/" + AID + ".png"
    assert not admin.retained_fixture_verified(row)
