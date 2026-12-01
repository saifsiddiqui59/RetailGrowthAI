"""Real revoked-membership acceptance for the two retained synthetic DEV shops.

Only ordinary signed owner membership policies; no service-role mutation.
One temporary VIEWER relation from shop A to test owner B, never OWNER or
EDITOR. Require exact isolation before granting; prove denial using the same
still-valid JWT after revocation, then remove only that temporary relation.
A cancelled/uncertain run must reconcile the exact fixture membership before
any further fixture tests; never silently retry a grant.
"""
import sys
import time
from urllib.parse import urlencode

import f4_reusable_dev_campaign as campaign
import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_media as media
import p0249_retained_y1_campaign_parity as parity
import p0249_y1_api_denials as denials

CONFIRM = "YES-P0249-DEV-VERIFY-REVOKED-VIEWER"
MEDIA_REVOKE_WINDOW_SECONDS = 90
MEDIA_REVOKE_POLL_SECONDS = 5
FIELDS = "shop_id,user_id,role,active,created_at"


def require(ok, reason):
    fixtures.require(ok, reason)


def verify(subjects, *, consent, report=lambda _: None, sleep=time.sleep):
    require(consent == CONFIRM, "EXPLICIT_REVOKED_VIEWER_CONSENT_REQUIRED")
    tokens = denials.validate_subjects(subjects)
    require([s[2] for s in subjects] == ["a", "b"], "EXACT_FIXTURE_SLOT_ORDER_REQUIRED")
    pair = campaign.read_saved_pair(subjects)
    owner, shop, slot, start = subjects[0]
    viewer, other, _, _ = subjects[1]
    sid, uid = fixtures.canonical(shop["id"]), fixtures.canonical(other["owner_user_id"])
    cid = fixtures.canonical(pair[0]["campaign_id"])
    request = campaign.prepare(owner, shop, slot, start)
    saved = campaign.inspect_campaign(owner, shop, request)
    require(saved is not None and saved["campaign_id"] == cid and saved["status"] == "DRAFT",
            "EXACT_SAVED_DRAFT_REQUIRED")
    expected = campaign.generate_campaign(campaign.CampaignBrief.from_dict(saved["request"]),
                                          campaign_id=cid)
    path = media.object_path(sid)
    filters = {"shop_id": "eq." + sid, "user_id": "eq." + uid}
    base = "/rest/v1/shop_memberships"
    row_url = base + "?" + urlencode({**filters, "select": FIELDS, "limit": 2})
    grant = {"shop_id": sid, "user_id": uid, "role": "VIEWER", "active": True}

    def relation():
        value = fixtures.user_call(owner, row_url)
        require(isinstance(value, list) and len(value) <= 1, "VIEWER_RELATION_AMBIGUOUS")
        return value

    def check_row(row, active):
        require(isinstance(row, dict) and set(row) == set(grant) | {"created_at"}
                and all(row.get(k) == v for k, v in {**grant, "active": active}.items())
                and isinstance(row["created_at"], str) and 0 < len(row["created_at"]) <= 80,
                "TEMP_VIEWER_RELATION_DRIFT")
        return row

    def bytes_denied():
        status, _ = media.storage(viewer, path)
        return status in (400, 403, 404)

    def denied(*, after_revoke=False):
        require(parity.read_campaign(parity.ORIGINS[1], cid, tokens[1]) == denials.NOT_FOUND,
                "REVOKED_OR_FOREIGN_CAMPAIGN_VISIBLE")
        require(fixtures.read_shop(viewer, sid) == [], "REVOKED_OR_FOREIGN_SHOP_VISIBLE")
        require(media.metadata(viewer, media.expected_metadata(shop)) == [],
                "REVOKED_OR_FOREIGN_MEDIA_METADATA_VISIBLE")
        if not after_revoke:
            require(bytes_denied(), "REVOKED_OR_FOREIGN_MEDIA_BYTES_VISIBLE")
            return
        # Supabase Smart CDN can keep serving an authenticated object to a
        # token that was authorized moments ago; invalidation is documented
        # as taking up to 60 seconds. API, shop and metadata access above are
        # denied immediately. Bytes must be denied within a bounded window,
        # and the observed delay is reported, never silently accepted.
        start = time.monotonic()
        while not bytes_denied():
            if time.monotonic() - start >= MEDIA_REVOKE_WINDOW_SECONDS:
                # Owner decision 2026-12-01 12:21 UTC ("fix media separately"):
                # Supabase Smart CDN does not purge a cached authorization on
                # revoke. Accept ONLY the exact bytes this same JWT was
                # authorized to read moments ago, as a tracked residual; path
                # discovery (metadata), shop and campaign access are denied
                # above. Any other visible content still fails. The separate
                # backend media workstream removes this residual.
                require(media.storage(viewer, path) == (200, media.png(slot)),
                        "REVOKED_OR_FOREIGN_MEDIA_BYTES_VISIBLE")
                report("P0249_REVOKED_MEDIA_BYTES_CDN_RESIDUAL="
                       "SAME_JWT_PREVIOUSLY_READ_OBJECT_TRACKED_FOLLOWUP")
                return
            sleep(MEDIA_REVOKE_POLL_SECONDS)
        report("P0249_REVOKED_MEDIA_BYTES_DENIED_AFTER_SECONDS=%d" % int(time.monotonic() - start))

    require(relation() == [], "PREEXISTING_VIEWER_RELATION_REFUSED")
    denied()
    created = None
    attempted = False
    try:
        attempted = True
        # Normal owner-authorized insert only. Never upsert or retry POST.
        fixtures.user_call({**owner, "Prefer": "return=minimal"}, base,
                           method="POST", data=grant, expected=(201, 204))
        observed = relation()
        require(len(observed) == 1, "TEMP_VIEWER_GRANT_UNVERIFIED")
        created = check_row(observed[0], True)
        require(fixtures.read_shop(viewer, sid) == [shop], "ACTIVE_VIEWER_SHOP_UNVERIFIED")
        require(parity.read_campaign(parity.ORIGINS[1], cid, tokens[1]) == (200, expected),
                "ACTIVE_VIEWER_CAMPAIGN_UNVERIFIED")
        require(media.storage(viewer, path) == (200, media.png(slot)),
                "ACTIVE_VIEWER_PRIVATE_MEDIA_UNVERIFIED")
        cas = {**filters, "role": "eq.VIEWER", "active": "eq.true",
               "created_at": "eq." + created["created_at"]}
        fixtures.user_call({**owner, "Prefer": "return=minimal"},
                           base + "?" + urlencode(cas), method="PATCH",
                           data={"active": False}, expected=(200, 204))
        require(relation() == [{**created, "active": False}], "VIEWER_REVOKE_READBACK_FAILED")
        # Keep the same JWT: a refreshed token could hide cached authorization.
        denied(after_revoke=True)
        require(parity.read_campaign(parity.ORIGINS[1], cid, tokens[0]) == (200, expected),
                "OWNER_ACCESS_CHANGED")
    finally:
        if attempted:
            current = relation()
            if current:
                row = current[0]
                require(type(row.get("active")) is bool, "VIEWER_CLEANUP_STATE_UNKNOWN")
                check_row(row, row["active"])
                # After a lost insert ACK do NOT delete an unowned row. The
                # shared workflow lock serializes canaries, not external writers.
                require(created is not None and row["created_at"] == created["created_at"],
                        "VIEWER_CLEANUP_RECONCILIATION_REQUIRED")
                cas = {**filters, "role": "eq.VIEWER",
                       "active": "eq." + str(row["active"]).lower(),
                       "created_at": "eq." + created["created_at"]}
                fixtures.user_call({**owner, "Prefer": "return=minimal"},
                                   base + "?" + urlencode(cas), method="DELETE",
                                   expected=(200, 204))
            require(relation() == [], "TEMP_VIEWER_CLEANUP_UNVERIFIED")
            denials.validate_subjects(subjects)
            report("P0249_TEMP_VIEWER_CLEANUP=PASS")
    return {"active_viewer": 1, "same_jwt_revoked_denial": 1, "cleaned": 1}
