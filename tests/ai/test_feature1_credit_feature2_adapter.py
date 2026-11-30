"""Credit-aware F2 settlement retains legacy mode and exact outcome; no provider calls."""
import sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT / "azure-functions/campaign-api"))
from feature2_ai_budget_store import Feature2BudgetStore
from feature2_ai_activation import Feature2AiActivation

RECEIPT="a1000000-0000-4000-8000-000000000003"
class Backend:
    def __init__(self):
        self.calls=[]
    def request(self,path,**kw):
        self.calls.append((path,kw))
        return True

@pytest.mark.parametrize("outcome", [True,False])
def test_credit_settlement_explicit_outcome(outcome):
    b=Backend()
    Feature2BudgetStore(b).settle(reservation_id=RECEIPT,actual_cost_usd=0.001,credit_outcome=outcome)
    assert b.calls==[("rpc/retail_credit_feature2_settle",{"method":"POST","data":{
        "p_reservation_id":RECEIPT,"p_actual_usd":"0.001000","p_accepted":outcome}})]

def test_legacy_unchanged_and_unknown_credit_outcome_not_assumed(monkeypatch):
    from types import SimpleNamespace
    b=Backend()
    activation=object.__new__(Feature2AiActivation)
    activation.budget=Feature2BudgetStore(b)
    monkeypatch.delenv("RETAIL_CREDIT_LEDGER_ENABLED",raising=False)
    activation._settle_if_billed(SimpleNamespace(last_usage={"actual_cost_usd":0.001}),[RECEIPT],accepted=False)
    assert b.calls[-1][0]=="rpc/feature2_settle_ai_budget"
    monkeypatch.setenv("RETAIL_CREDIT_LEDGER_ENABLED","true")
    activation._settle_if_billed(SimpleNamespace(last_usage=None),[RECEIPT],accepted=False)
    assert len(b.calls)==1
    activation._settle_if_billed(SimpleNamespace(last_usage={"actual_cost_usd":0.001}),[RECEIPT],accepted=False)
    assert b.calls[-1][1]["data"]["p_accepted"] is False
