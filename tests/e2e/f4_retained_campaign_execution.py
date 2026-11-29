"""Protected-runner orchestration for retained DEV campaign submission.

No executable entry point, credentials, service-role write, or automatic cloud
trigger. A future reviewed protected runner must supply the real source/config/
exclusive-consumer guard, ordinary signed subject sessions and a durable,
atomic, one-use submission permit per retained shop. Never infer authorization
from an offline test or the read-only inventory workflow.
"""
from dataclasses import dataclass
from time import monotonic, sleep
from uuid import UUID

DEV_APIS = frozenset({
    'https://rgai-dev-functions-d4e5ddbd.azurewebsites.net',
    'https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net',
})


@dataclass(frozen=True)
class Subject:
    bearer: dict
    shop: dict
    slot: str
    start_date: str


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def canonical(value):
    require(isinstance(value, str), 'INVALID_CAMPAIGN_ID')
    try:
        require(str(UUID(value)) == value, 'INVALID_CAMPAIGN_ID')
    except ValueError:
        raise RuntimeError('INVALID_CAMPAIGN_ID') from None
    return value


def execute_pair(subjects, *, api_origin, contract, verify_live_readiness,
                 claim_submission, signed_api, timeout=900, interval=5,
                 clock=monotonic, wait=sleep):
    """Execute only under a separately authorized, exclusive protected runner.

    contract is f4_reusable_dev_campaign. signed_api takes (bearer, origin,
    method, path, data) and returns (status, parsed JSON); it must use no
    redirects or automatic POST retries. verify_live_readiness must check real
    active source, zero-cost config and exclusive planner ownership at use time.
    claim_submission must durably consume the one-use permit for the exact shop
    and return literal True only for a new claim; a lost POST ACK never releases
    it. No caller is implemented here that could grant either prerequisite.
    """
    require(api_origin in DEV_APIS, 'UNTRUSTED_DEV_API')
    require(type(timeout) is int and 1 <= timeout <= 1200 and
            type(interval) is int and 1 <= interval <= 30, 'INVALID_POLL_BOUND')
    subjects = tuple(subjects)
    require(len(subjects) == 2 and {s.slot for s in subjects} == {'a', 'b'},
            'TWO_SUBJECTS_REQUIRED')
    require(len({s.shop['id'] for s in subjects}) == 2 and
            len({s.shop['owner_user_id'] for s in subjects}) == 2 and
            subjects[0].bearer != subjects[1].bearer, 'DISTINCT_SUBJECTS_REQUIRED')
    # Preflight both fixtures and both exact inventories before any submission.
    requests = [contract.prepare(s.bearer, s.shop, s.slot, s.start_date)
                for s in subjects]
    initial = [contract.inspect_campaign(s.bearer, s.shop, p)
               for s, p in zip(subjects, requests)]
    require(verify_live_readiness(api_origin) is True, 'LIVE_RELEASE_NOT_PROVEN')
    ids = []
    for s, p, prior in zip(subjects, requests, initial):
        # A changed inventory is a stop, not permission to post.
        current = contract.inspect_campaign(s.bearer, s.shop, p)
        require(current == prior, 'CAMPAIGN_INVENTORY_CHANGED')
        if current is not None:
            ids.append(canonical(current['campaign_id']))
            continue
        require(verify_live_readiness(api_origin) is True, 'LIVE_RELEASE_NOT_PROVEN')
        require(claim_submission(s.shop['id']) is True, 'SUBMISSION_ALREADY_ATTEMPTED')
        # Permit is consumed before the write. Any uncertain ACK aborts this run;
        # future runs reconcile existing rows and must not blindly re-POST.
        require(contract.inspect_campaign(s.bearer, s.shop, p) is None,
                'CAMPAIGN_APPEARED_AFTER_CLAIM')
        try:
            status, data = signed_api(s.bearer, api_origin, 'POST', '/api/campaigns', p)
            require(status == 202 and isinstance(data, dict) and
                    data.get('status') == 'PLANNING', 'SUBMISSION_NOT_ACKNOWLEDGED')
            ids.append(canonical(data.get('campaign_id')))
        except Exception:
            raise RuntimeError('SUBMISSION_UNCERTAIN_RECONCILE_ONLY') from None
    require(len(set(ids)) == 2, 'DISTINCT_CAMPAIGN_IDS_REQUIRED')
    deadline = clock() + timeout
    pending = set(range(2))
    while pending:
        require(clock() < deadline, 'CAMPAIGN_POLL_TIMEOUT')
        for i in tuple(sorted(pending)):
            s, p = subjects[i], requests[i]
            current = contract.inspect_campaign(s.bearer, s.shop, p)
            if current is None:
                continue
            require(current['campaign_id'] == ids[i], 'CAMPAIGN_ID_CHANGED')
            require(current['status'] in ('PLANNING', 'DRAFT'), 'CAMPAIGN_FAILED')
            if current['status'] != 'DRAFT':
                continue
            status, data = signed_api(s.bearer, api_origin, 'GET', '/api/campaigns/' + ids[i], None)
            require(status == 200, 'HOSTED_DRAFT_READ_FAILED')
            contract.verify_saved(data, ids[i], current['request'])
            pending.remove(i)
        if pending:
            wait(min(interval, max(0, deadline-clock())))
    # Existing signed RLS verifier checks deterministic days and foreign denial.
    pair = contract.read_saved_pair([(s.bearer, s.shop, s.slot, s.start_date) for s in subjects])
    require([x['campaign_id'] for x in pair] == ids, 'FINAL_CAMPAIGN_ID_CHANGED')
    # Ready-to-use IDs for existing Playwright F4 suite; no credentials included.
    return {s.slot: {'campaign_id': canonical(x['campaign_id']),
                     'day_id': canonical(x['day_id'])}
            for s, x in zip(subjects, pair)}
