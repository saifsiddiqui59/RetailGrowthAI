"""Protected retained DEV saved-day PATCH and planning ledger acceptance.

No campaign POST, new quota reservation, render submission, membership change
or paid inference. Reuse the other workstream's exact signed saved campaigns.
Only an explicitly authorized no-op PATCH may be sent, once per retained owner.
"""
import json
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_campaign as campaign
import p0249_retained_y1_campaign_parity as parity
import p0249_y1_api_denials as denials

FIELDS = ("topic", "linkedin", "instagram")


def patch_day(cid, did, token, payload):
    cid, did = fixtures.canonical(cid), fixtures.canonical(did)
    fixtures.require(isinstance(payload, dict) and set(payload) == set(FIELDS),
                     "PATCH_PAYLOAD_INVALID")
    fixtures.require(isinstance(token, str) and 0 < len(token) <= 16384
                     and not any(c in token for c in "\r\n"), "SIGNED_TOKEN_REQUIRED")
    data = json.dumps(payload, separators=(",", ":")).encode()
    fixtures.require(len(data) <= parity.MAX_BODY, "PATCH_BODY_TOO_LARGE")
    req = Request(parity.ORIGINS[1] + "/api/campaigns/" + cid + "/days/" + did,
                  method="PATCH", data=data, headers={
                      "Authorization": "Bearer " + token, "Content-Type": "application/json",
                      "Accept": "application/json", "Cache-Control": "no-store"})
    start = time.monotonic()
    try:
        response = fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=parity.TIMEOUT)
    except HTTPError as exc:
        response = exc
    with response:
        fixtures.require(response.geturl() == req.full_url and
                         bool(response.headers.get("X-Request-ID")), "PATCH_RESPONSE_UNVERIFIED")
        status = response.code
        raw = response.read(parity.MAX_BODY + 1)
    fixtures.require(time.monotonic() - start < parity.TIMEOUT and len(raw) <= parity.MAX_BODY,
                     "PATCH_RESPONSE_BOUND_EXCEEDED")
    return status, json.loads(raw)


def read_ledger(key, bearer, shop, cid, foreign_shop, foreign_cid):
    sid = fixtures.canonical(shop["id"])
    cid, foreign_shop, foreign_cid = map(fixtures.canonical, (cid, foreign_shop, foreign_cid))
    def admin(table, query):
        return fixtures.helper.request(fixtures.helper.SUPABASE + "/rest/v1/" + table + "?" +
                   urlencode(query), headers=fixtures.helper.admin_headers(key), timeout=25)[1]
    def signed(table, query):
        return fixtures.user_call(bearer, "/rest/v1/" + table + "?" + urlencode(query))
    sub_query = {"shop_id": "eq." + sid, "select": "shop_id,plan_code,status,period_start", "limit": 2}
    sub = signed("shop_subscriptions", sub_query)
    fixtures.require(isinstance(sub, list) and len(sub) == 1 and sub[0].get("shop_id") == sid
                     and sub[0].get("status") in ("TRIAL", "ACTIVE")
                     and isinstance(sub[0].get("period_start"), str)
                     and admin("shop_subscriptions", sub_query) == sub, "SUBSCRIPTION_UNVERIFIED")
    q = {"shop_id": "eq." + sid, "operation": "eq.campaign", "job_id": "eq." + cid,
         "select": "shop_id,operation,job_id,period_start", "limit": 2}
    reservation = signed("shop_usage_reservations", q)
    fixtures.require(reservation == [{"shop_id": sid, "operation": "campaign", "job_id": cid,
                                      "period_start": sub[0]["period_start"]}]
                     and admin("shop_usage_reservations", q) == reservation,
                     "EXACT_CAMPAIGN_QUOTA_RESERVATION_REQUIRED")
    fixtures.require(signed("shop_usage_reservations", {**q, "shop_id": "eq." + foreign_shop,
                     "job_id": "eq." + foreign_cid}) == [], "FOREIGN_QUOTA_VISIBLE")
    fixtures.require(signed("shop_subscriptions", {**sub_query, "shop_id": "eq." + foreign_shop})
                     == [], "FOREIGN_SUBSCRIPTION_VISIBLE")
    rows = admin("campaigns", {"id": "eq." + cid, "select":
                 "id,shop_id,status,planning_attempts,planning_lease_until,planning_claim_token", "limit": 2})
    fixtures.require(isinstance(rows, list) and len(rows) == 1 and rows[0].get("id") == cid
                     and rows[0].get("shop_id") == sid and rows[0].get("status") == "DRAFT"
                     and type(rows[0].get("planning_attempts")) is int
                     and 1 <= rows[0]["planning_attempts"] <= 3
                     and rows[0].get("planning_lease_until", False) is None
                     and rows[0].get("planning_claim_token", False) is None,
                     "TERMINAL_PLANNER_CLAIM_UNVERIFIED")
    outbox = admin("job_outbox", {"kind": "eq.planning", "job_id": "eq." + cid,
                   "select": "kind,job_id,state,delivery_attempts,lease_until,lease_token,sent_at", "limit": 2})
    fixtures.require(isinstance(outbox, list) and len(outbox) == 1
                     and outbox[0].get("kind") == "planning" and outbox[0].get("job_id") == cid
                     and outbox[0].get("state") == "SENT"
                     and type(outbox[0].get("delivery_attempts")) is int
                     and outbox[0]["delivery_attempts"] >= 1
                     and outbox[0].get("lease_until", False) is None
                     and outbox[0].get("lease_token", False) is None
                     and isinstance(outbox[0].get("sent_at"), str), "EXACT_SENT_OUTBOX_REQUIRED")
    fixtures.require(admin("job_poison_events", {"kind": "eq.planning", "job_id": "eq." + cid,
                     "select": "id", "limit": 1}) == [], "CAMPAIGN_POISON_PRESENT")
    return sub, reservation, rows, outbox


def verify(subjects, key, *, allow_patch=False, patch_request=patch_day, ledger=read_ledger):
    tokens = denials.validate_subjects(subjects)
    pair = campaign.read_saved_pair(subjects)
    snapshots, before = [], []
    for i, (bearer, shop, slot, start_date) in enumerate(subjects):
        expected = campaign.prepare(bearer, shop, slot, start_date)
        saved = campaign.inspect_campaign(bearer, shop, expected)
        cid = pair[i]["campaign_id"]
        fixtures.require(saved is not None and saved["campaign_id"] == cid
                         and saved["status"] == "DRAFT", "SAVED_CAMPAIGN_REQUIRED")
        exact = campaign.generate_campaign(campaign.CampaignBrief.from_dict(saved["request"]),
                                           campaign_id=cid)
        fixtures.require(parity.read_campaign(parity.ORIGINS[1], cid, tokens[i]) == (200, exact),
                         "Y1_OWN_CAMPAIGN_UNVERIFIED")
        snapshots.append(exact)
        before.append(ledger(key, bearer, shop, cid,
                      subjects[1-i][1]["id"], pair[1-i]["campaign_id"]))
    if not allow_patch:
        return {"reservation_outbox": 2, "own_patch": 0, "foreign_patch_denied": 0}
    # Both preflights must pass before a write. Foreign denials precede any
    # own write. On uncertain response never replay during this run.
    days = []
    for i, record in enumerate(snapshots):
        cid, did = pair[i]["campaign_id"], pair[i]["day_id"]
        day = next((d for d in record["days"] if d["id"] == did), None)
        fixtures.require(day is not None, "EXACT_SAVED_DAY_REQUIRED")
        body = {f: day[f] for f in FIELDS}
        fixtures.require(patch_request(cid, did, tokens[1-i], body) ==
                         (404, {"error": "NOT_FOUND"}), "FOREIGN_PATCH_NOT_DENIED")
        days.append((cid, did, day, body))
    for i, (cid, did, day, body) in enumerate(days):
        fixtures.require(patch_request(cid, did, tokens[i], body) ==
                         (200, {"day": day}), "OWN_PATCH_UNVERIFIED")
    for i, (bearer, shop, _, _) in enumerate(subjects):
        cid = pair[i]["campaign_id"]
        fixtures.require(parity.read_campaign(parity.ORIGINS[1], cid, tokens[i]) ==
                         (200, snapshots[i]), "PATCH_CHANGED_SAVED_CAMPAIGN")
        fixtures.require(ledger(key, bearer, shop, cid, subjects[1-i][1]["id"],
                         pair[1-i]["campaign_id"]) == before[i], "PATCH_CHANGED_QUOTA_OR_PLANNING_LEDGER")
    return {"reservation_outbox": 2, "own_patch": 2, "foreign_patch_denied": 2}
