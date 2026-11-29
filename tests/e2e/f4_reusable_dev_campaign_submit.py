"""Source-only Task 5 orchestration for the existing retained DEV pair.

No executable entrypoint, credentials, HTTP transport, release dispatch or
worker activation. A future protected runner must hold the shared fixture
lease, prove exclusive active planner ownership and exact zero-cost flags,
and supply a pinned signed transport. This module is not that proof.
"""
import f4_reusable_dev_campaign as campaign

require = campaign.require


def submit_pair_once(subjects, *, authorize_new, post_campaign):
    """Prepare both subjects before any mutation; recover existing campaigns.

    authorize_new(slot, shop, payload) must independently verify current
    protected readiness and an explicit one-shot submission grant; it must
    raise if unavailable. post_campaign(bearer, payload) must use only the
    approved DEV endpoint, no redirects or retries, and return (status, body).
    An uncertain acknowledgment aborts the entire batch. Never automatically
    rerun a batch with an uncertain POST; reconcile the durable inventory and
    obtain a new explicit grant if absence can be independently established.
    The existing v1 POST has no client idempotency key.
    """
    require(len(subjects) == 2 and {s[2] for s in subjects} == {"a", "b"},
            "TWO_RETAINED_SUBJECTS_REQUIRED")
    require(len({s[1]["id"] for s in subjects}) == 2 and
            len({s[1]["owner_user_id"] for s in subjects}) == 2,
            "DISTINCT_RETAINED_SUBJECTS_REQUIRED")
    require(subjects[0][0] != subjects[1][0], "DISTINCT_SIGNED_SESSIONS_REQUIRED")
    prepared = []
    for bearer, shop, slot, start_date in subjects:
        payload = campaign.prepare(bearer, shop, slot, start_date)
        current = campaign.inspect_campaign(bearer, shop, payload)
        prepared.append((bearer, shop, slot, payload, current))
    # A current reciprocal foreign shop check precedes every possible write.
    for i, (bearer, _, _, _, _) in enumerate(prepared):
        require(campaign.fixtures.read_shop(bearer, prepared[1-i][1]["id"]) == [],
                "FOREIGN_SHOP_VISIBLE")
    result = []
    for bearer, shop, slot, payload, current in prepared:
        if current is not None:
            result.append(current)
            continue
        authorize_new(slot, shop, payload)
        require(campaign.inspect_campaign(bearer, shop, payload) is None,
                "CAMPAIGN_INVENTORY_CHANGED_BEFORE_POST")
        # No automatic retry, no exception translation into an empty result.
        status, body = post_campaign(bearer, payload)
        require(status == 202 and isinstance(body, dict) and
                set(body) == {"campaign_id", "status"} and
                body["status"] == "PLANNING", "CAMPAIGN_ACK_UNVERIFIED")
        cid = campaign.fixtures.canonical(body["campaign_id"])
        confirmed = campaign.inspect_campaign(bearer, shop, payload)
        require(confirmed is not None and confirmed["campaign_id"] == cid and
                confirmed["request"] == payload, "CAMPAIGN_ACK_NOT_PERSISTED")
        result.append(confirmed)
    require(result[0]["campaign_id"] != result[1]["campaign_id"],
            "DISTINCT_CAMPAIGNS_REQUIRED")
    return result
