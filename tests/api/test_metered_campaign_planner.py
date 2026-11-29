"""Synthetic metered transport tests; no network or hosted budget mutation."""
import json
from pathlib import Path
import sys
from uuid import uuid4
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azure-functions/campaign-api"))
from ai_agents.providers import FoundryUnavailable
from feature2_ai_budget_store import MeteredCampaignTransport, FLAG, RATE_KEYS


URL = "https://test.openai.azure.com/openai/v1/chat/completions"
PROVIDER = SimpleNamespace(configured=True, api_key="synthetic-key", deployment="test", _url=lambda:URL)
ENV = {FLAG:"true", **dict(zip(RATE_KEYS,("0.44","1.76","0.05")))}
ROW = dict(zip(("id","shop_id","created_by"),(str(uuid4()) for _ in range(3))))
BODY = json.dumps({"model":"test","max_tokens":3800,"messages":[]}).encode()
RECEIPT = str(uuid4())


class Admin:
    def __init__(self):
        self.calls=[]
        self.deny=False
        self.seen=set()
    def request(self,path,*,method,data):
        assert method=="POST"
        self.calls.append((path,data))
        if path.endswith("reserve_ai_budget"):
            assert data["p_shop_id"]==ROW["shop_id"]
            assert data["p_actor_id"]==ROW["created_by"]
            assert data["p_request_id"]==ROW["id"]
            if self.deny or data["p_request_id"] in self.seen:
                raise RuntimeError("budget denied/replay")
            self.seen.add(data["p_request_id"])
            return RECEIPT
        assert path.endswith("settle_ai_budget")
        assert data["p_reservation_id"]==RECEIPT
        return True


def test_missing_flag_or_rates_do_not_construct_transport():
    for env in ({}, {**ENV,FLAG:"false"}, {**ENV,RATE_KEYS[2]:"0.06"},
                {**ENV,RATE_KEYS[0]:"NaN"}):
        with pytest.raises(ValueError):
            MeteredCampaignTransport(PROVIDER,Admin(),ROW,env)


def test_reservation_precedes_exactly_one_call_and_settlement():
    admin=Admin()
    calls=[]
    def model(*args):
        assert len(admin.calls)==1
        calls.append(args)
        return {"usage":{"prompt_tokens":100,"completion_tokens":200,"total_tokens":300}}
    transport=MeteredCampaignTransport(PROVIDER,admin,ROW,ENV,model)
    transport(URL,{},BODY)
    assert len(calls)==1 and len(admin.calls)==2
    assert admin.calls[1][1]["p_actual_usd"]=="0.000396"
    with pytest.raises(FoundryUnavailable):
        transport(URL,{},BODY)
    with pytest.raises(FoundryUnavailable):
        MeteredCampaignTransport(PROVIDER,admin,ROW,ENV,model)(URL,{},BODY)
    assert len(calls)==1


def test_budget_denial_or_invalid_request_never_calls_model():
    admin=Admin()
    admin.deny=True
    def no_network(*args):
        pytest.fail("unexpected provider call")
    with pytest.raises(FoundryUnavailable):
        MeteredCampaignTransport(PROVIDER,admin,ROW,ENV,no_network)(URL,{},BODY)
    assert len(admin.calls)==1
    for url, body, env in ((URL,BODY,{**ENV,RATE_KEYS[2]:"0.000001"}),
                            ("https://foreign.invalid",BODY,ENV),
                            (URL,b'{"model":"other","max_tokens":3800}',ENV)):
        fresh=Admin()
        with pytest.raises(FoundryUnavailable):
            MeteredCampaignTransport(PROVIDER,fresh,ROW,env,no_network)(url,{},body)
        assert fresh.calls==[]


@pytest.mark.parametrize("response", [None, {}, {"usage":{"prompt_tokens":100,"completion_tokens":4001}},
                                      {"usage":{"prompt_tokens":100,"completion_tokens":200,"total_tokens":301}}])
def test_uncertain_usage_holds_reservation_and_disallows_retry(response):
    admin=Admin()
    calls=[]
    def model(*args):
        calls.append(args)
        if response is None:
            raise TimeoutError("ambiguous response")
        return response
    transport=MeteredCampaignTransport(PROVIDER,admin,ROW,ENV,model)
    for _ in range(2):
        with pytest.raises(FoundryUnavailable):
            transport(URL,{},BODY)
    assert len(calls)==1 and len(admin.calls)==1


def test_credit_enabled_planner_uses_typed_usd_only_admission():
    admin=Admin()
    def model(*args):
        assert admin.calls[0][0]=="rpc/retail_credit_planner_reserve_ai_budget"
        assert "p_operation" not in admin.calls[0][1]
        return {"usage":{"prompt_tokens":100,"completion_tokens":200,"total_tokens":300}}
    MeteredCampaignTransport(PROVIDER,admin,ROW,{**ENV,"RETAIL_CREDIT_LEDGER_ENABLED":"true"},model)(URL,{},BODY)
    assert admin.calls[1][0]=="rpc/feature2_settle_ai_budget"
