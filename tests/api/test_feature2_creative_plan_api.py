"""Read-only JWT route: saved F2 day -> creative plan v1, tenant-scoped.

Fakes stand in for Supabase RLS reads. They do not prove hosted RLS; the
shared TenantStore.campaign/member methods used here are covered elsewhere.
"""
import ast
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
for extra in ("azure-functions/campaign-api", "ai-agents/src"):
    if str(ROOT / extra) not in sys.path:
        sys.path.insert(0, str(ROOT / extra))

from ai_agents.feature2_creative_plan import validate_creative_plan  # noqa: E402
from ai_agents.planner import generate_campaign  # noqa: E402
from ai_agents.schemas import CampaignBrief  # noqa: E402
from feature2_adapter import Feature2CreativePlanAPI  # noqa: E402
from http_api import HTTPAPI  # noqa: E402
from security import AuthenticationError  # noqa: E402

USER, STRANGER = str(uuid4()), str(uuid4())


def saved_campaign():
    shop = str(uuid4())
    req = CampaignBrief.from_dict({
        "shop_id": shop, "brief": "Festive kurti boutique", "duration_days": 7,
        "start_date": date(2026, 12, 5).isoformat(), "timezone": "Asia/Kolkata",
        "language": "en-IN", "platforms": ["linkedin", "instagram"],
        "media_asset_ids": [str(uuid4())]})
    return generate_campaign(req, campaign_id=str(uuid4()))


class FakeUsers:
    def __init__(self, campaign):
        self.campaign_row = campaign

    def campaign(self, token, user_id, cid):
        if user_id != USER or cid != self.campaign_row["id"]:
            return None
        return self.campaign_row

    def member(self, token, user_id, shop_id, *, write=False):
        return user_id == USER and shop_id == self.campaign_row["shop_id"] and not write


def profile_for(campaign, **extra):
    def read(token, user_id, shop_id):
        if shop_id != campaign["shop_id"]:
            return None
        return {"shop_id": shop_id, "name": "Festive Boutique", "category": "clothing",
                "city": "Nagpur", **extra}
    return read


def api_for(campaign, profile=None):
    plan_api = Feature2CreativePlanAPI(FakeUsers(campaign), profile or profile_for(campaign))

    def verify(token):
        if token == "user":
            return USER
        if token == "stranger":
            return STRANGER
        raise AuthenticationError("bad")
    return HTTPAPI(verify, store=None, feature2_plan_api=plan_api)


def path(c, day):
    return f"/campaigns/{c['id']}/days/{day}/creative-plan"


def test_member_gets_valid_plan_for_saved_day():
    c = saved_campaign()
    code, body = api_for(c).handle("GET", path(c, c["days"][1]["id"]), "Bearer user")
    assert code == 200
    plan = validate_creative_plan(body["plan"])
    assert plan["source"]["day_id"] == c["days"][1]["id"]
    assert plan["retailer"]["business_name"] == "Festive Boutique"
    assert plan["poster"]["offer_text"] is None


def test_denials_never_leak_or_write():
    c = saved_campaign()
    api = api_for(c)
    day = c["days"][0]["id"]
    assert api.handle("GET", path(c, day), "Bearer stranger")[0] == 404
    assert api.handle("GET", path(c, str(uuid4())), "Bearer user")[0] == 404
    assert api.handle("GET", path(c, "not-a-uuid"), "Bearer user")[0] == 404
    assert api.handle("POST", path(c, day), "Bearer user", {"plan": {}})[0] == 404
    assert api.handle("GET", path(c, day), "Bearer forged")[0] == 401
    assert api.handle("GET", path(c, day), "")[0] == 401


def test_incomplete_profile_or_unready_source_is_409():
    c = saved_campaign()
    day = c["days"][0]["id"]
    empty = api_for(c, profile=profile_for(c, name=" "))
    assert empty.handle("GET", path(c, day), "Bearer user") == (
        409, {"error": "BUSINESS_PROFILE_INCOMPLETE"})
    c["status"] = "PLANNING"
    assert api_for(c).handle("GET", path(c, day), "Bearer user") == (
        409, {"error": "SOURCE_DRAFT_NOT_READY"})


def test_route_disabled_by_default():
    c = saved_campaign()
    api = HTTPAPI(lambda token: USER, store=None)
    assert api.handle("GET", path(c, c["days"][0]["id"]), "Bearer user") == (
        503, {"error": "FEATURE2_CREATIVE_PLAN_DISABLED"})


def test_function_app_registers_get_only_route_behind_flag():
    source = (ROOT / "azure-functions/campaign-api/function_app.py").read_text("utf-8")
    tree = ast.parse(source)
    routes = [d for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
              for d in n.decorator_list if isinstance(d, ast.Call)
              and any(k.arg == "route" and getattr(k.value, "value", "") ==
                      "campaigns/{campaign_id}/days/{day_id}/creative-plan" for k in d.keywords)]
    assert len(routes) == 1
    methods = [k.value for k in routes[0].keywords if k.arg == "methods"][0]
    assert [e.value for e in methods.elts] == ["GET"]
    assert 'RETAIL_FEATURE2_CREATIVE_PLAN_ENABLED") == "true"' in source
