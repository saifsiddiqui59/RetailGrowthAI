"""Bind the retained campaign helpers to real signed DEV sessions.

No executable entrypoint or release authority. The separately reviewed
protected runner supplies authenticated fixture sessions, live readiness
verification and the private durable permit directory. No credential rotation,
user creation, approval, SQL writes or workflow dispatch occurs here.
"""
from f4_retained_campaign_execution import Subject, execute_pair, canonical, require
from f4_retained_campaign_adapters import DurableShopPermits, signed_api


def run_retained_campaigns(subjects, *, api_origin, permit_directory,
                           verify_live_readiness, contract=None):
    if contract is None:
        import f4_reusable_dev_campaign as contract
    subjects = tuple(subjects)
    require(len(subjects) == 2 and {s.slot for s in subjects} == {'a','b'},
            'TWO_RETAINED_SUBJECTS_REQUIRED')
    require(callable(verify_live_readiness), 'LIVE_RELEASE_PROOF_REQUIRED')
    fixtures = contract.fixtures
    identities = {slot: (email, name) for slot, email, name in fixtures.ACCOUNTS}
    for s in subjects:
        require(isinstance(s, Subject), 'RETAINED_SUBJECT_REQUIRED')
        owner = canonical(s.shop['owner_user_id'])
        email, name = identities[s.slot]
        require(s.shop == fixtures.expected_shop(s.slot, name, owner), 'RETAINED_SHOP_MISMATCH')
        require(set(s.bearer) == {'apikey', 'Authorization'} and
                s.bearer['apikey'] == fixtures.helper.PUBLIC, 'SIGNED_RETAILER_REQUIRED')
        # Actual Auth server, not decoded local claims, verifies the session.
        user = fixtures.user_call(s.bearer, '/auth/v1/user')
        require(fixtures.verify_account(user, email, owner) == owner, 'RETAINED_OWNER_MISMATCH')
    require(len({s.shop['owner_user_id'] for s in subjects}) == 2 and
            len({s.shop['id'] for s in subjects}) == 2, 'DISTINCT_SUBJECTS_REQUIRED')
    for i, s in enumerate(subjects):
        require(fixtures.read_shop(s.bearer, subjects[1-i].shop['id']) == [],
                'FOREIGN_SHOP_VISIBLE')
    # Explicit dependency: a truthy environment flag or prior CI result must
    # never replace the independently checked active source and queue guard.
    with DurableShopPermits(permit_directory, [s.shop['id'] for s in subjects]) as permits:
        return execute_pair(subjects, api_origin=api_origin, contract=contract,
                            verify_live_readiness=verify_live_readiness,
                            claim_submission=permits.claim, signed_api=signed_api)
