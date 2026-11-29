"""Retained DEV campaign -> signed draft plan handoff; never approves a plan.

Requires a fresh protected live-readiness check and a dedicated durable permit
for each shop. Caller provides ordinary signed fixture sessions, not admin keys.
A lost issue acknowledgement is reconciled via RLS; never replay the POST.
"""
import hashlib
import json
from urllib.parse import urlencode

from f4_retained_campaign_execution import DEV_APIS, canonical, require
from f4_retained_campaign_adapters import DurableShopPermits, signed_api, signed_plan_api

CONFIRM = 'I_APPROVE_SYNTHETIC_FEATURE4_DEV_DRAFT_ISSUE'


def expected_source(saved, shop_id, campaign_id, day_id):
    require(saved.get('id') == campaign_id and saved.get('shop_id') == shop_id
            and saved.get('status') == 'DRAFT', 'SAVED_CAMPAIGN_REQUIRED')
    days = [d for d in saved.get('days', []) if d.get('id') == day_id]
    require(len(days) == 1 and days[0].get('campaign_id') == campaign_id
            and days[0].get('shop_id') == shop_id and days[0].get('review_status') == 'DRAFT',
            'SAVED_DAY_REQUIRED')
    reel = days[0]['instagram']['reel']
    require(reel.get('duration_seconds') == 30 and reel.get('aspect_ratio') == '9:16'
            and reel.get('music_asset_id') is None, 'INVALID_SOURCE_REEL')
    scenes, texts, start = [], [], 0
    for raw in reel['storyboard']:
        duration, text = raw['duration_seconds'], raw['overlay_text']
        require(type(duration) is int and duration > 0 and raw['start_seconds'] == start
                and isinstance(text, str) and 0 < len(text) <= 110, 'INVALID_SOURCE_SCENE')
        scenes.append({'duration': duration, 'headline': text, 'asset_id': canonical(raw['asset_id']),
                       'transition': 'cut' if not scenes else 'fade', 'animation_preset': 'subtle_zoom'})
        texts.append(text)
        start += duration
    require(1 <= len(scenes) <= 12 and start == 30 and reel.get('cta') == texts[-1], 'INVALID_SOURCE_TIMELINE')
    proposal = {'version': 'creative_direction_v1', 'source_feature': 'feature2', 'shop_id': shop_id,
                'campaign_id': campaign_id, 'day_id': day_id, 'duration_seconds': 30, 'approved': False,
                'template': 'cinematic', 'cta': reel['cta'], 'music_asset_id': None, 'scenes': scenes,
                'script': {'source_feature': 'feature2', 'approved': False,
                           'approved_text': list(dict.fromkeys(texts)), 'cta': reel['cta']},
                'source_status': 'PENDING_RETAILER_REVIEW', 'source_reel': reel}
    digest = hashlib.sha256(json.dumps(proposal, sort_keys=True, separators=(',', ':'),
                                      ensure_ascii=True, allow_nan=False).encode()).hexdigest()
    return proposal, digest


def prepare_draft_pair(subjects, *, api_origin, consent, contract, verify_live_readiness,
                       claim_issue, campaign_api=signed_api, plan_api=signed_plan_api):
    """Issue at most one exact source draft per retained shop, or recover it.

    No automated review/revoke/render. Return only plan/campaign/day IDs and
    DRAFT/APPROVED state; real signed retailer approval remains separate.
    """
    require(api_origin in DEV_APIS and consent == CONFIRM, 'DRAFT_ISSUE_CONSENT_REQUIRED')
    subjects = tuple(subjects)
    require(len(subjects) == 2 and {s.slot for s in subjects} == {'a','b'}, 'TWO_SUBJECTS_REQUIRED')
    require(len({s.shop['id'] for s in subjects}) == 2 and len({s.shop['owner_user_id'] for s in subjects}) == 2
            and subjects[0].bearer != subjects[1].bearer, 'DISTINCT_SUBJECTS_REQUIRED')
    fixtures = contract.fixtures
    identities = {slot: (email, name) for slot, email, name in fixtures.ACCOUNTS}
    for s in subjects:
        email, name = identities[s.slot]
        uid = canonical(s.shop['owner_user_id'])
        require(s.shop == fixtures.expected_shop(s.slot, name, uid)
                and fixtures.verify_account(fixtures.user_call(s.bearer, '/auth/v1/user'), email, uid) == uid,
                'RETAINED_OWNER_REQUIRED')
    pair = contract.read_saved_pair([(s.bearer, s.shop, s.slot, s.start_date) for s in subjects])
    require(len(pair) == 2 and all(len({x[k] for x in pair}) == 2 for k in ('campaign_id','day_id')),
            'DISTINCT_SAVED_IDS_REQUIRED')
    contexts = []
    for s, item in zip(subjects, pair):
        cid, did = canonical(item['campaign_id']), canonical(item['day_id'])
        status, saved = campaign_api(s.bearer, api_origin, 'GET', '/api/campaigns/' + cid, None)
        require(status == 200 and isinstance(saved, dict), 'SAVED_CAMPAIGN_READ_FAILED')
        payload = contract.prepare(s.bearer, s.shop, s.slot, s.start_date)
        current = contract.inspect_campaign(s.bearer, s.shop, payload)
        require(current and current['campaign_id'] == cid and current['status'] == 'DRAFT'
                and contract.verify_saved(saved, cid, current['request']) == did, 'SAVED_CAMPAIGN_CHANGED')
        source, digest = expected_source(saved, s.shop['id'], cid, did)
        contexts.append((s, cid, did, source, digest))

    def history(ctx):
        s, cid, did, source, digest = ctx
        rows = fixtures.user_call(s.bearer, '/rest/v1/feature4_creative_plans?' + urlencode({
            'campaign_id': 'eq.' + cid, 'select': 'id,shop_id,campaign_id,proposal,proposal_sha256,state', 'limit': 2}))
        require(isinstance(rows, list) and len(rows) <= 1, 'AMBIGUOUS_PLAN_HISTORY')
        if not rows:
            return None
        row = rows[0]
        pid = canonical(row.get('id'))
        require(row.get('shop_id') == s.shop['id'] and row.get('campaign_id') == cid
                and row.get('proposal') == source and row.get('proposal_sha256') == digest
                and row.get('state') in ('DRAFT','APPROVED'), 'PLAN_SOURCE_CHANGED')
        return {'plan_id': pid, 'status': row['state']}

    priors = [history(ctx) for ctx in contexts]
    require(verify_live_readiness(api_origin) is True, 'LIVE_PLAN_ISSUE_NOT_PROVEN')
    out = {}
    for ctx, prior in zip(contexts, priors):
        s, cid, did, source, digest = ctx
        require(history(ctx) == prior, 'PLAN_HISTORY_CHANGED')
        if prior is None:
            require(verify_live_readiness(api_origin) is True, 'LIVE_PLAN_ISSUE_NOT_PROVEN')
            require(claim_issue(s.shop['id']) is True, 'PLAN_ISSUE_ALREADY_ATTEMPTED')
            require(history(ctx) is None, 'PLAN_APPEARED_AFTER_CLAIM')
            try:
                code, receipt = plan_api(s.bearer, api_origin, 'POST', '/api/campaigns/' + cid + '/feature4-plans', {'day_id': did})
                require(code in (200,201) and receipt.get('shop_id') == s.shop['id']
                        and receipt.get('campaign_id') == cid and receipt.get('proposal_sha256') == digest,
                        'PLAN_ISSUE_UNCONFIRMED')
                require(receipt.get('status') in ('DRAFT','APPROVED'), 'PLAN_ISSUE_UNCONFIRMED')
                prior = {'plan_id': canonical(receipt['plan_id']), 'status': receipt['status']}
            except Exception:
                # The server may have committed despite the failed HTTP ACK.
                prior = history(ctx)
                require(prior is not None, 'PLAN_ISSUE_UNCERTAIN_RECONCILE_ONLY')
        pid = prior['plan_id']
        code, record = plan_api(s.bearer, api_origin, 'GET', '/api/feature4-creative-plans/' + pid, None)
        require(code == 200 and record.get('plan_id') == pid and record.get('shop_id') == s.shop['id']
                and record.get('campaign_id') == cid and record.get('proposal') == source
                and record.get('proposal_sha256') == digest and record.get('status') == prior['status'], 'PLAN_READBACK_MISMATCH')
        require(history(ctx) == prior, 'PLAN_CHANGED_DURING_READ')
        out[s.slot] = {'campaign_id': cid, 'day_id': did, 'plan_id': pid, 'status': prior['status']}
    require(len({x['plan_id'] for x in out.values()}) == 2, 'DISTINCT_PLANS_REQUIRED')
    for i, s in enumerate(subjects):
        other = out[subjects[1-i].slot]['plan_id']
        code, _ = plan_api(s.bearer, api_origin, 'GET', '/api/feature4-creative-plans/' + other, None)
        require(code in (403,404), 'FOREIGN_PLAN_VISIBLE')
    return out


def run_draft_handoff(subjects, *, api_origin, consent, permit_directory, verify_live_readiness, contract=None):
    """Real operator adapter. Uses the same private persistent permit directory
    as campaign submission but a separate draft-plan one-use namespace.
    No credential provisioning, approval, or deployment authority.
    """
    require(api_origin in DEV_APIS and consent == CONFIRM and callable(verify_live_readiness),
            'DRAFT_ISSUE_CONSENT_REQUIRED')
    if contract is None:
        import f4_reusable_dev_campaign as contract
    subjects = tuple(subjects)
    with DurableShopPermits(permit_directory, [s.shop['id'] for s in subjects], kind='draft-plan') as permits:
        return prepare_draft_pair(subjects, api_origin=api_origin, consent=consent, contract=contract,
                                  verify_live_readiness=verify_live_readiness, claim_issue=permits.claim)
