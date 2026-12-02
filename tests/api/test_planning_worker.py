"""Offline worker retries, duplicate idempotency, revocation and mock generation."""
import sys
from pathlib import Path
from uuid import uuid4

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azure-functions" / "campaign-api"))
from planning_worker import process_campaign, RetryableJob

CID, SID, UID, ASSET = (str(uuid4()) for _ in range(4))


def pending():
    return {
        "id": CID, "shop_id": SID, "created_by": UID,
        "brief": "Seven days of clothing inspiration and tips",
        "duration_days": 7, "start_date": "2026-11-01",
        "timezone": "Asia/Kolkata", "language": "en-IN",
        "platforms": ["linkedin", "instagram"], "offer": None,
        "media_asset_ids": [ASSET], "planning_attempts": 1,
    }


class FakeAdmin:
    def __init__(self):
        self.row = pending()
        self.status = "PLANNING"
        self.authorized = True
        self.finish_calls = []
        self.fail_calls = []
        self.claim_returns_none = False

    def campaign_status(self, cid):
        assert cid == CID
        return self.status

    def claim(self, cid):
        return None if self.claim_returns_none else self.row

    def still_authorized(self, row):
        return self.authorized

    def finish(self, row, campaign):
        self.status = "DRAFT"
        self.finish_calls.append(campaign)

    def fail(self, row, code, permanent=False):
        self.status = "FAILED" if permanent else "PLANNING"
        self.fail_calls.append((code, permanent))


def test_planning_saves_seven_valid_days_and_duplicate_is_idempotent():
    db = FakeAdmin()
    assert process_campaign(CID, db, mock_enabled=True) == "DRAFT"
    assert len(db.finish_calls) == 1
    assert len(db.finish_calls[0]["days"]) == 7
    assert process_campaign(CID, db, mock_enabled=True) == "ALREADY_FINAL"
    assert len(db.finish_calls) == 1


def test_revocation_and_unconfigured_foundry_fail_closed():
    db = FakeAdmin()
    db.authorized = False
    assert process_campaign(CID, db, mock_enabled=True) == "DENIED"
    assert db.fail_calls == [("ACCESS_REVOKED", True)]
    db = FakeAdmin()
    assert process_campaign(CID, db) == "UNCONFIGURED"
    assert db.fail_calls == [("FOUNDRY_NOT_CONFIGURED", True)]


def test_conflicting_lease_is_retryable_not_acknowledged():
    db = FakeAdmin()
    db.claim_returns_none = True
    with pytest.raises(RetryableJob):
        process_campaign(CID, db, mock_enabled=True)


def test_provider_error_keeps_retry_budget_and_marks_failure():
    db = FakeAdmin()
    class Broken:
        def generate(self, brief, *, campaign_id):
            raise RuntimeError("injected model failure")
    with pytest.raises(RuntimeError):
        process_campaign(CID, db, provider=Broken())
    assert db.fail_calls == [("PLANNING_FAILED", False)]


def test_trusted_feature2_span_observes_only_verified_worker_outcome():
    db = FakeAdmin()
    spans=[]
    assert process_campaign(CID, db, mock_enabled=True, span_sink=spans.append) == "DRAFT"
    assert len(db.finish_calls) == 1
    assert len(spans) == 1
    assert spans[0]["feature"] == "F2"
    assert spans[0]["operation"] == "planning.complete"
    assert spans[0]["status"] == "SUCCEEDED"
    assert spans[0]["metadata"] == {"planner_mode": "dev_mock", "generated_days": 7}
    assert spans[0]["persisted"] is False
    assert process_campaign(CID, db, mock_enabled=True, span_sink=spans.append) == "ALREADY_FINAL"
    assert len(spans) == 1


def test_planning_revocation_span_comes_after_failed_db_claim():
    db=FakeAdmin()
    db.authorized=False
    spans=[]
    assert process_campaign(CID, db, mock_enabled=True, span_sink=spans.append) == "DENIED"
    assert db.fail_calls == [("ACCESS_REVOKED", True)]
    assert len(spans)==1
    assert spans[0]["status"] == "DENIED"
    assert spans[0]["operation"] == "planning.denied"


def test_retained_dev_fixture_cannot_construct_foundry_even_when_configured(monkeypatch):
    from uuid import NAMESPACE_URL, uuid5
    from admin_store import DEV_FIXTURE_ORIGIN, DEV_FIXTURE_MARK
    import planning_worker
    db = FakeAdmin()
    db.origin = DEV_FIXTURE_ORIGIN
    db.row["shop_id"] = str(uuid5(NAMESPACE_URL, DEV_FIXTURE_MARK + ":" + UID))
    db.retained_fixture_verified = lambda row: True
    def forbidden():
        raise AssertionError("paid provider construction forbidden for fixture")
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", forbidden)
    # isinstance in mode reporting expects a type; use an unconstructable class.
    class Forbidden:
        def __init__(self):
            forbidden()
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", Forbidden)
    assert process_campaign(CID, db, mock_enabled=False, retained_fixture_enabled=True) == "DRAFT"
    assert len(db.finish_calls) == 1


def test_retained_dev_fixture_denial_never_falls_through_to_paid_provider(monkeypatch):
    from uuid import NAMESPACE_URL, uuid5
    from admin_store import DEV_FIXTURE_ORIGIN, DEV_FIXTURE_MARK
    import planning_worker
    class Forbidden:
        def __init__(self):
            raise AssertionError("paid provider fallback forbidden")
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", Forbidden)
    for origin, mock, verified in ((DEV_FIXTURE_ORIGIN, True, False),
                                   (DEV_FIXTURE_ORIGIN, False, False),
                                   ("https://not-dev.supabase.co", True, True)):
        db = FakeAdmin()
        db.origin = origin
        db.row["shop_id"] = str(uuid5(NAMESPACE_URL, DEV_FIXTURE_MARK + ":" + UID))
        db.retained_fixture_verified = lambda row: verified
        assert process_campaign(CID, db, mock_enabled=mock, retained_fixture_enabled=True) == "DENIED"
        assert db.fail_calls == [("FIXTURE_PLANNER_SCOPE_DENIED", True)]
        assert not db.finish_calls


def _fixture_admin(verified, budget):
    from uuid import NAMESPACE_URL, uuid5
    from admin_store import DEV_FIXTURE_ORIGIN, DEV_FIXTURE_MARK
    db = FakeAdmin()
    db.origin = DEV_FIXTURE_ORIGIN
    db.row["shop_id"] = str(uuid5(NAMESPACE_URL, DEV_FIXTURE_MARK + ":" + UID))
    db.retained_fixture_verified = lambda row: verified
    db.ai_budget_enabled = lambda shop_id: budget
    return db


def test_budgeted_fixture_shop_own_brief_uses_metered_real_planner(monkeypatch):
    import planning_worker
    built = []
    class Unconfigured:
        configured = False
        def __init__(self):
            built.append(True)
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", Unconfigured)
    monkeypatch.setenv("RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER", "true")
    db = _fixture_admin(verified=False, budget=True)
    assert process_campaign(CID, db, mock_enabled=False, retained_fixture_enabled=True) == "UNCONFIGURED"
    assert built == [True]
    assert db.fail_calls == [("FOUNDRY_NOT_CONFIGURED", True)]


def test_exact_canary_brief_stays_free_even_with_budget(monkeypatch):
    import planning_worker
    class Forbidden:
        def __init__(self):
            raise AssertionError("canary must never reach the paid provider")
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", Forbidden)
    monkeypatch.setenv("RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER", "true")
    db = _fixture_admin(verified=True, budget=True)
    assert process_campaign(CID, db, mock_enabled=False, retained_fixture_enabled=True) == "DRAFT"


def test_fixture_own_brief_without_flag_or_budget_is_denied(monkeypatch):
    import planning_worker
    class Forbidden:
        def __init__(self):
            raise AssertionError("paid provider fallback forbidden")
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", Forbidden)
    for flag, budget in (("false", True), ("true", False)):
        monkeypatch.setenv("RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER", flag)
        db = _fixture_admin(verified=False, budget=budget)
        assert process_campaign(CID, db, mock_enabled=True, retained_fixture_enabled=True) == "DENIED"
        assert db.fail_calls == [("FIXTURE_PLANNER_SCOPE_DENIED", True)]


def test_retained_flag_does_not_mock_an_unrelated_shop(monkeypatch):
    from admin_store import DEV_FIXTURE_ORIGIN
    import planning_worker
    class Unconfigured:
        configured = False
    class ForbiddenMock:
        def __init__(self):
            raise AssertionError("unrelated shop must not use fixture mock")
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", Unconfigured)
    monkeypatch.setattr(planning_worker, "MockFoundryProvider", ForbiddenMock)
    db = FakeAdmin()
    db.origin = DEV_FIXTURE_ORIGIN
    assert process_campaign(CID, db, mock_enabled=False, retained_fixture_enabled=True) == "UNCONFIGURED"
    assert db.fail_calls == [("FOUNDRY_NOT_CONFIGURED", True)]
    assert not db.finish_calls

def test_configured_paid_provider_without_metered_flag_is_not_called(monkeypatch):
    import planning_worker
    from feature2_ai_budget_store import FLAG
    monkeypatch.delenv(FLAG, raising=False)
    class Configured:
        configured = True
        def generate(self, *a, **kw):
            raise AssertionError("unmetered paid provider must not be invoked")
    monkeypatch.setattr(planning_worker, "AzureFoundryProvider", Configured)
    db=FakeAdmin()
    assert process_campaign(CID, db) == "UNCONFIGURED"
    assert db.fail_calls == [("FOUNDRY_COST_GUARD_NOT_CONFIGURED", True)]
    assert db.finish_calls == []


def _configure_metered_provider(monkeypatch, endpoint):
    from feature2_ai_budget_store import FLAG, RATE_KEYS
    monkeypatch.setenv("RETAIL_FOUNDRY_ENDPOINT", endpoint)
    monkeypatch.setenv("RETAIL_FOUNDRY_DEPLOYMENT", "test")
    monkeypatch.setenv("RETAIL_FOUNDRY_API_KEY", "synthetic-key")
    monkeypatch.setenv(FLAG, "true")
    for key, value in zip(RATE_KEYS, ("0.44", "1.76", "0.05")):
        monkeypatch.setenv(key, value)


def test_invalid_metered_endpoint_is_fenced_terminal(monkeypatch):
    _configure_metered_provider(monkeypatch, "https://foreign.invalid")
    db = FakeAdmin()
    assert process_campaign(CID, db) == "UNCONFIGURED"
    assert db.fail_calls == [("FOUNDRY_COST_GUARD_NOT_CONFIGURED", True)]
    assert db.finish_calls == []


def test_uncertain_metered_response_never_requeues_paid_call(monkeypatch):
    import feature2_ai_budget_store as budget
    _configure_metered_provider(monkeypatch, "https://test.openai.azure.com")
    db = FakeAdmin()
    reserves = []
    calls = []
    def reserve(path, *, method, data):
        assert path == "rpc/feature2_reserve_ai_budget"
        assert data["p_request_id"] == CID
        reserves.append(data)
        return str(uuid4())
    def ambiguous(*args):
        calls.append(args)
        raise TimeoutError("synthetic uncertain provider response")
    db.request = reserve
    monkeypatch.setattr(budget, "post_once", ambiguous)
    assert process_campaign(CID, db) == "FAILED"
    assert db.fail_calls == [("FOUNDRY_METERED_CALL_DENIED_OR_UNCERTAIN", True)]
    assert db.finish_calls == []
    assert process_campaign(CID, db) == "ALREADY_FINAL"
    assert len(reserves) == len(calls) == 1
