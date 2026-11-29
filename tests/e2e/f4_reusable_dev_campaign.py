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

DAY_FIELDS = ("id,campaign_id,shop_id,day_index,scheduled_date,topic,"
              "linkedin,instagram,review_status")


def read_saved_pair(subjects):
    """Read both exact retained campaigns and deny reciprocal foreign reads.

    subjects contains (bearer, shop, slot, start_date) for A and B. No
    credential creation, campaign POST, retries, approval or render. Only
    call after separately authorized signed campaign submission. Return IDs
    for the later protected F4 test; this is not hosted worker/source proof.
    """
    require(len(subjects) == 2 and {s[2] for s in subjects} == {"a", "b"},
            "TWO_RETAINED_SUBJECTS_REQUIRED")
    require(len({s[1]["id"] for s in subjects}) == 2 and
            len({s[1]["owner_user_id"] for s in subjects}) == 2,
            "DISTINCT_RETAINED_SUBJECTS_REQUIRED")
    require(subjects[0][0] != subjects[1][0], "DISTINCT_SIGNED_SESSIONS_REQUIRED")
    verified = []
    for bearer, shop, slot, start_date in subjects:
        payload = prepare(bearer, shop, slot, start_date)
        current = inspect_campaign(bearer, shop, payload)
        require(current is not None and current["status"] == "DRAFT",
                "SAVED_DRAFT_REQUIRED")
        cid = current["campaign_id"]
        # Query by exact campaign ID (not shop ID): RLS must enforce the scope.
        days = fixtures.user_call(bearer, "/rest/v1/campaign_days?" + urlencode({
            "campaign_id": "eq." + cid, "select": DAY_FIELDS,
            "order": "day_index.asc", "limit": 8}))
        saved = {"id": cid, "shop_id": shop["id"], "status": "DRAFT", "days": days}
        did = verify_saved(saved, cid, current["request"])
        require(inspect_campaign(bearer, shop, payload) == current,
                "CAMPAIGN_CHANGED_DURING_READ")
        verified.append({"campaign_id": cid, "day_id": did})
    require(verified[0]["campaign_id"] != verified[1]["campaign_id"] and
            verified[0]["day_id"] != verified[1]["day_id"], "DISTINCT_SAVED_IDS_REQUIRED")
    for i, (bearer, _, _, _) in enumerate(subjects):
        foreign = verified[1-i]
        for table, column, value in (
            ("campaigns", "id", foreign["campaign_id"]),
            ("campaign_days", "campaign_id", foreign["campaign_id"]),
            ("campaign_days", "id", foreign["day_id"]),
        ):
            rows = fixtures.user_call(bearer, "/rest/v1/" + table + "?" + urlencode({
                column: "eq." + value, "select": "id", "limit": 1}))
            require(rows == [], "FOREIGN_CAMPAIGN_OR_DAY_VISIBLE")
    return verified

