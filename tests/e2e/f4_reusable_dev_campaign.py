"""Read-only preparation and acceptance contract for the future protected DEV
campaign canary. No executable entrypoint, no network POST, no model calls.

The protected runner must independently prove the exclusive hosted planning
worker source and zero-cost fixture configuration before sending a signed
campaign POST. This module cannot grant that proof or enqueue anything.
"""
from urllib.parse import urlencode

from ai_agents.planner import generate_campaign
from ai_agents.schemas import CampaignBrief
import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_media as media

BRIEF = "Seven days of clothing styling ideas using our owned synthetic test image; no offers or sales claims."
FIELDS = ("id,shop_id,created_by,status,brief,duration_days,start_date,"
          "timezone,language,platforms,media_asset_ids,offer")


def require(condition, reason):
    fixtures.require(condition, reason)


def prepare(bearer, shop, slot, start_date):
    """Recheck ordinary signed shop isolation and exact already-owned PNG.

    Unlike own_media(), this preparation never creates or repairs a blob.
    """
    uid = fixtures.canonical(shop["owner_user_id"])
    require(shop == fixtures.expected_shop(slot, dict(
        (s, name) for s, _, name in fixtures.ACCOUNTS)[slot], uid),
        "RETAINED_SHOP_MISMATCH")
    require(fixtures.validate_memberships(bearer, shop["id"]) and
            fixtures.read_shop(bearer, shop["id"]) == [shop],
            "RETAINED_OWNER_SCOPE_REQUIRED")
    expected = media.expected_metadata(shop)
    rows = media.metadata(bearer, expected)
    require(isinstance(rows, list) and len(rows) == 1 and
            isinstance(rows[0], dict), "EXISTING_MEDIA_REQUIRED")
    aid = fixtures.canonical(rows[0].get("id"))
    require(rows[0] == {"id": aid, **expected}, "OWNED_MEDIA_MISMATCH")
    require(media.storage(bearer, expected["object_path"]) ==
            (200, media.png(slot)), "EXISTING_MEDIA_BYTES_MISMATCH")
    payload = {
        "shop_id": shop["id"], "brief": BRIEF, "duration_days": 7,
        "start_date": start_date, "timezone": "Asia/Kolkata",
        "language": "en-IN", "platforms": ["linkedin", "instagram"],
        "media_asset_ids": [aid], "offer": None,
    }
    CampaignBrief.from_dict(payload)
    return payload


def inspect_campaign(bearer, shop, payload):
    """Read exact current campaign inventory via signed JWT/RLS only.

    Return absent or one exact existing request. Never treat an ambiguous
    inventory or unexpected previous request as permission to POST.
    """
    require(payload["shop_id"] == shop["id"], "CAMPAIGN_SCOPE_MISMATCH")
    rows = fixtures.user_call(bearer, "/rest/v1/campaigns?" + urlencode({
        "shop_id": "eq." + shop["id"], "select": FIELDS, "limit": 2}))
    require(isinstance(rows, list) and len(rows) <= 1,
            "AMBIGUOUS_RETAINED_CAMPAIGN")
    if not rows:
        return None
    row = rows[0]
    require(isinstance(row, dict), "INVALID_RETAINED_CAMPAIGN")
    cid = fixtures.canonical(row.get("id"))
    state = row.get("status")
    require(state in ("PLANNING", "DRAFT"), "CAMPAIGN_NOT_RECOVERABLE")
    # Reuse the persisted start date on a later-day retry. All other
    # request fields must match exactly; never create a replacement.
    request = {**payload, "start_date": row.get("start_date")}
    CampaignBrief.from_dict(request)
    require(row == {"id": cid, "created_by": shop["owner_user_id"],
                    "status": state, **request}, "CAMPAIGN_REQUEST_MISMATCH")
    return {"campaign_id": cid, "status": state, "request": request}


def verify_saved(saved, campaign_id, payload):
    """Require the exact deterministic seven-day draft, not simply HTTP 200.

    Source proof/worker mode must be verified separately; equal text alone
    is not proof that zero paid inference calls occurred.
    """
    cid = fixtures.canonical(campaign_id)
    expected = generate_campaign(CampaignBrief.from_dict(payload),
                                 campaign_id=cid)
    require(saved == expected, "DETERMINISTIC_SAVED_CAMPAIGN_MISMATCH")
    return saved["days"][0]["id"]
