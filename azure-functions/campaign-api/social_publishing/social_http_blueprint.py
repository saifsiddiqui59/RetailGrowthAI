"""Feature 6 social publishing HTTP routes (formerly "Part 2").

SOURCE-ONLY. function_app.py does not register this blueprint, and the
Functions ZIP does not ship social_publishing/, so no social route is
deployed. Activation is part of the owner-approved social release (see
docs/feature6/README.md): reviewed function_app registration, packaging and
the release guards. Each route also re-checks its own switches at request
time so a partially configured app still fails closed.
"""
import json
import os

import azure.functions as func

from security import cached_supabase_verifier
from tenant_store import TenantStore

social_http_blueprint = func.Blueprint()

_JSON_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_NOT_FOUND = '{"error":"NOT_FOUND"}'


def _enabled(*switches):
    return all(os.environ.get(name) == "true" for name in
               ("RETAIL_PART2_SOCIAL_ENABLED",) + switches)


def _json_body(req):
    try:
        return req.get_json()
    except ValueError:
        return None


@social_http_blueprint.route(route="social/{resource}", methods=["GET"])
def read_social_workspace(req: func.HttpRequest) -> func.HttpResponse:
    """Metadata-only RLS reads for the retailer's own shop."""
    if not _enabled():
        return func.HttpResponse(_NOT_FOUND, status_code=404, mimetype="application/json")
    from social_read_api import SocialReadAPI, SocialReadStore
    try:
        origin = os.environ["RETAIL_SUPABASE_URL"]
        key = os.environ["RETAIL_SUPABASE_PUBLISHABLE_KEY"]
        api = SocialReadAPI(cached_supabase_verifier(origin), TenantStore(origin, key),
                            SocialReadStore(origin, key))
        status, data = api.handle("GET", req.route_params["resource"],
                                  req.headers.get("Authorization", ""),
                                  req.params.get("shop_id"))
    except (KeyError, ValueError):
        status, data = 503, {"error": "SERVICE_NOT_CONFIGURED"}
    return func.HttpResponse(json.dumps(data), status_code=status,
                             mimetype="application/json", headers=_JSON_HEADERS)


@social_http_blueprint.route(route="social/oauth/{operation}", methods=["POST"])
def manage_social_oauth(req: func.HttpRequest) -> func.HttpResponse:
    """Owner-authenticated OAuth start/complete/disconnect.

    No GET callback receives credentials: the SPA strips callback query data
    and submits a same-session POST. OAuth codes/state are never logged.
    """
    if not _enabled("RETAIL_PART2_OAUTH_ENABLED"):
        return func.HttpResponse(_NOT_FOUND, status_code=404, mimetype="application/json")
    from social_oauth_http import build_oauth_api
    try:
        status, data = build_oauth_api().handle(
            req.route_params["operation"], req.headers.get("Authorization", ""),
            _json_body(req))
    except (KeyError, ValueError, TypeError):
        status, data = 503, {"error": "SERVICE_NOT_CONFIGURED"}
    return func.HttpResponse(json.dumps(data), status_code=status,
                             mimetype="application/json",
                             headers={**_JSON_HEADERS, "Referrer-Policy": "no-referrer"})


@social_http_blueprint.route(route="social/jobs/{operation}", methods=["POST"])
def write_social_job(req: func.HttpRequest) -> func.HttpResponse:
    """POST-only draft/create, reviewed approval or cancel."""
    if not _enabled("RETAIL_PART2_AUTHORING_ENABLED"):
        return func.HttpResponse(_NOT_FOUND, status_code=404, mimetype="application/json")
    from social_jobs_http import build_social_jobs_api
    try:
        code, payload = build_social_jobs_api().handle(
            req.route_params["operation"], req.headers.get("Authorization", ""),
            _json_body(req))
    except (KeyError, TypeError, ValueError):
        code, payload = 503, {"error": "SERVICE_NOT_CONFIGURED"}
    return func.HttpResponse(json.dumps(payload), status_code=code,
                             mimetype="application/json", headers=_JSON_HEADERS)
