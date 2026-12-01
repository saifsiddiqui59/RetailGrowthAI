"""Feature 3 CPU poster outputs as Feature 4 reel stills (Python pre-checks).

The SQL gates (tests/security/feature4_poster_sources_negative.sql) are
authoritative and also bind the asset to a SUCCEEDED poster job.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "azure-functions" / "campaign-api"))
from tenant_store import FEATURE4_RIGHTS_SOURCE as RIGHTS_SOURCE, feature4_source_kind  # noqa: E402
from feature2_saved_campaign_proposal import (  # noqa: E402
    CreativeContractError, saved_campaign_creative_proposal)
import pytest  # noqa: E402

SHOP = "11111111-1111-4111-8111-111111111111"
OTHER = "99999999-9999-4999-8999-999999999999"
POSTER = "77777777-7777-4777-8777-777777777777"
TOKEN = "88888888-8888-4888-8888-888888888888"
ASSET = "55555555-5555-4555-8555-555555555555"
CID = "33333333-3333-4333-8333-333333333333"
DAY = "44444444-4444-4444-8444-444444444444"


def poster(**over):
    row = {"id": ASSET, "shop_id": SHOP, "storage_bucket": "retailgrowth-media",
           "source": "GENERATED", "license_name": "owned", "mime_type": "image/png",
           "object_path": SHOP + "/posters/" + POSTER + "/" + TOKEN + ".png"}
    row.update(over)
    return row


def test_poster_output_and_upload_are_eligible():
    assert feature4_source_kind(poster(), SHOP) == "POSTER"
    upload = poster(source="UPLOAD", object_path=SHOP + "/uploads/" + ASSET + ".png")
    assert feature4_source_kind(upload, SHOP) == "UPLOAD"
    assert RIGHTS_SOURCE["POSTER"] != RIGHTS_SOURCE["UPLOAD"]


@pytest.mark.parametrize("over", [
    {"shop_id": OTHER},
    {"object_path": OTHER + "/posters/" + POSTER + "/" + TOKEN + ".png"},
    {"object_path": SHOP + "/feature3/gpu/" + POSTER + "/" + "a" * 64 + ".png"},
    {"object_path": SHOP + "/posters/" + POSTER + "/../" + TOKEN + ".png"},
    {"object_path": SHOP + "/posters/" + POSTER + "/" + TOKEN + ".jpg"},
    {"mime_type": "image/jpeg"},
    {"license_name": None},
    {"license_name": "cc0"},
    {"source": "STOCK"},
    {"storage_bucket": "public"},
    {"source": "UPLOAD"},  # an upload must live under /uploads/
])
def test_ineligible_variants(over):
    assert feature4_source_kind(poster(**over), SHOP) is None


def test_non_dict_and_bad_shop_never_raise():
    assert feature4_source_kind(None, SHOP) is None
    assert feature4_source_kind(poster(), None) is None


def _campaign():
    return {"id": CID, "shop_id": SHOP, "status": "DRAFT", "days": [{
        "id": DAY, "campaign_id": CID, "shop_id": SHOP, "review_status": "DRAFT",
        "instagram": {"reel": {"duration_seconds": 30, "aspect_ratio": "9:16",
            "cta": "Visit us", "music_asset_id": None, "storyboard": [
                {"start_seconds": 0, "duration_seconds": 15, "asset_id": ASSET,
                 "overlay_text": "Our new poster"},
                {"start_seconds": 15, "duration_seconds": 15, "asset_id": ASSET,
                 "overlay_text": "Visit us"}]}}}]}


def test_saved_campaign_proposal_accepts_poster_output():
    result = saved_campaign_creative_proposal(_campaign(), DAY, [poster()])
    assert result["media_asset_ids"] == [ASSET]
    assert result["proposal"]["scenes"][0]["asset_id"] == ASSET


def test_saved_campaign_proposal_rejects_gpu_output():
    gpu = poster(object_path=SHOP + "/feature3/gpu/" + POSTER + "/" + "a" * 64 + ".png")
    with pytest.raises(CreativeContractError):
        saved_campaign_creative_proposal(_campaign(), DAY, [gpu])
