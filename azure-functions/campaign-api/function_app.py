"""Azure Functions v2 HTTP entrypoint; cloud deployment is NOT performed by CI."""
import json
import os
from request_diagnostics import RequestDiagnostics

import azure.functions as func

from http_api import HTTPAPI
from security import cached_supabase_verifier
from tenant_store import TenantStore
from queue_adapter import AzurePlanningQueue, AzureRenderQueue
from admin_store import AdminStore
from worker_span_store import configured_worker_span_sink
from planning_worker import process_campaign
from render_api import RenderAPI
from poster_draft_api import PosterDraftAPI
from recovery_runtime import (dispatch_outbox, feature4_cpu_dispatch_enabled,
                              feature7_edit_dispatch_enabled,
                              record_poison, reconcile_and_dispatch)
from notification_store import NotificationStore
from notification_worker import dispatch_notifications, SmtpSender
from poster_render_api import PosterRenderAPI
from feature3_v2_api import Feature3V2API
from feature3_v2_store import Feature3V2Store
from poster_admin import PosterAdmin
from poster_queue import AzurePosterQueue
from feature4_plan_review_api import Feature4PlanReviewAPI, Feature4CpuRenderAPI
from feature4_plan_issue_api import Feature4PlanIssueAPI

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


def build_api():
    # Fail closed when environment settings are absent or malformed.
    url = os.environ["RETAIL_SUPABASE_URL"]
    key = os.environ["RETAIL_SUPABASE_PUBLISHABLE_KEY"]
    # Queue is only usable if an existing Azure Storage Queue has been configured.
    connection = os.environ.get("RETAIL_STORAGE")
    queue = AzurePlanningQueue(connection) if connection else None
    admin_key = os.environ.get("RETAIL_SUPABASE_SERVICE_ROLE_KEY")
    # Server-key signing after a fresh JWT/RLS row check (see TenantStore).
    store = TenantStore(url, key, signing_key=admin_key or None)
    admin = AdminStore(url, admin_key) if admin_key else None
    render_api = (
        RenderAPI(store, admin, AzureRenderQueue(connection), durable_outbox=True)
        if connection and admin else None
    )
    poster_api = (PosterDraftAPI(store)
                  if os.environ.get("RETAIL_ENABLE_POSTER_DRAFTS") == "true" else None)
    poster_render_api = (PosterRenderAPI(store)
                         if os.environ.get("RETAIL_ENABLE_POSTER_RENDERING") == "true" else None)
    feature3_api = (Feature3V2API(
                        store, Feature3V2Store(url, key),
                        model_review_enabled=(
                            os.environ.get("RETAIL_FEATURE3_MODEL_REVIEW_ENABLED") == "true"))
                    if os.environ.get("RETAIL_FEATURE3_V2_ENABLED") == "true" else None)
    feature2_plan_api = None
    if os.environ.get("RETAIL_FEATURE2_CREATIVE_PLAN_ENABLED") == "true":
        # Read-only, deterministic and zero-cost; OFF by default.
        from feature2_adapter import Feature2CreativePlanAPI
        from feature2_store import authorized_profile_reader
        feature2_plan_api = Feature2CreativePlanAPI(store, authorized_profile_reader(store))
    return HTTPAPI(cached_supabase_verifier(url), store, queue, render_api,
                   failure_store=admin, durable_outbox=bool(connection and admin),
                   poster_api=poster_api, poster_render_api=poster_render_api,
                   feature3_api=feature3_api,
                   # Do not reserve a single quota unit without an actual
                   # reviewed CPU worker, queue, current plan RPC and source
                   # metadata gates. All flags default OFF in hosted DEV/PROD.
                   feature4_api=(Feature4CpuRenderAPI(store)
                     if (os.environ.get("RETAIL_FEATURE4_CPU_RENDER_ENABLED") == "true"
                         and os.environ.get("RETAIL_FEATURE4_CPU_WORKER_ENABLED") == "true"
                         and os.environ.get("RETAIL_FEATURE4_PLAN_REVIEW_ENABLED") == "true"
                         and os.environ.get("RETAIL_FEATURE4_PLAN_ISSUE_ENABLED") == "true"
                         and bool(connection and admin))
                     else None),
                   feature4_review_api=(Feature4PlanReviewAPI(store)
                     if os.environ.get("RETAIL_FEATURE4_PLAN_REVIEW_ENABLED") == "true"
                     else None),
                   feature4_issue_api=(Feature4PlanIssueAPI(store,admin)
                     if admin is not None and
                     os.environ.get("RETAIL_FEATURE4_PLAN_ISSUE_ENABLED") == "true"
                     else None),
                   feature2_plan_api=feature2_plan_api)


def dispatch(request, path):
    """One sanitized response path, including malformed JSON and server failures.

    Diagnostics never log customer copy, shop IDs, JWTs, signed links or
    exception details. No automatic POST/PATCH replay is performed.
    """
    diagnostics = RequestDiagnostics(request.method, path, headers=request.headers)
    try:
        api = build_api()
        try:
            body = request.get_json() if request.method in ("POST", "PATCH") else None
        except ValueError:
            code, payload = 400, {"error": "INVALID_REQUEST"}
        else:
            code, payload = api.handle(
                request.method, path, request.headers.get("Authorization", ""), body
            )
    except (KeyError, ValueError):
        code, payload = 503, {"error": "SERVICE_NOT_CONFIGURED"}
    except Exception:
        # Return a fixed error code; never expose or log secrets from an exception.
        code, payload = 500, {"error": "INTERNAL_ERROR"}
    return func.HttpResponse(
        json.dumps(payload), status_code=code, mimetype="application/json",
        headers=diagnostics.complete(code, payload),
    )

# Source-only endpoint, disabled unless the reviewed Feature3 v2 flag is enabled.
@app.route(route="shops/{shop_id}/feature3-source-assets/{asset_id}",
           methods=["GET"])
def feature3_registered_source(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] +
                    "/feature3-source-assets/" + req.route_params["asset_id"])


# F3-08: register the binary GET path, but leave delivery fail-closed until
# a separately reviewed, server-owned JWT/RLS/current-rights reader is wired.
# Never accept a reader, shop authority, or storage URL from the request.
@app.route(route="shops/{shop_id}/feature3-private-png/{job_id}", methods=["GET"])
def feature3_private_png_download(req: func.HttpRequest) -> func.HttpResponse:
    from feature3_private_png_route import handle_private_png_request
    return handle_private_png_request(
        req, reader_factory=None, response_type=func.HttpResponse)


# F3-08: mounted no-URL binary route. It remains disabled until a separately
# reviewed, backend-owned current-rights authority is wired. In particular,
# the browser, service-role presence, or a job's SUCCEEDED state is never an
# acceptable substitute for the current output-rights callback.
@app.route(route="shops/{shop_id}/feature3-gpu-jobs/{job_id}/private-png",
           methods=["GET"])
def feature3_private_png(req: func.HttpRequest) -> func.HttpResponse:
    from feature3_private_binary_route import private_png_response
    # Do not enable from an environment flag alone: no trusted live rights
    # provider is installed yet. This explicit fail-closed route makes the
    # deployment surface testable without silently exposing private bytes.
    status, body, headers = private_png_response(
        req, shop_id=req.route_params.get("shop_id"),
        job_id=req.route_params.get("job_id"),
        reader_factory=None, enabled=False)
    return func.HttpResponse(body, status_code=status, headers=headers)


# Feature3 private generated-image history is GET-only; paid GPU submit is
# not publicly registered. Inner HTTPAPI verifies signed JWT + current tenant.
@app.route(route="shops/{shop_id}/feature3-gpu-jobs", methods=["GET"])
def feature3_private_job_history(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] +
                    "/feature3-gpu-jobs")


# No public generated GPU image path; existing Feature3 flag defaults OFF.
@app.route(route="shops/{shop_id}/feature3-gpu-jobs/{job_id}/download",
           methods=["GET"])
def feature3_gpu_private_download(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] +
                    "/feature3-gpu-jobs/" + req.route_params["job_id"] + "/download")


# Source-only future endpoints, explicitly disabled in existing DEV/PROD.
@app.route(route="shops/{shop_id}/feature3-models", methods=["GET"])
def list_feature3_models(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] + "/feature3-models")


# Signed retailer-only registration for an ALREADY UPLOADED private PNG.
# No public upload, image approval, service role or GPU generation.
@app.route(route="shops/{shop_id}/feature3-model-originals/register",
           methods=["POST"])
def register_feature3_model_original(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] +
                    "/feature3-model-originals/register")


# Source importer route was handled in HTTPAPI but not previously mounted
# in the Azure Functions route table. Keep review flags OFF by default.
@app.route(route="shops/{shop_id}/feature3-models/import", methods=["POST"])
def import_feature3_pending_model(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] +
                    "/feature3-models/import")


# Source-only human review routes. Both the general Feature3 and the
# *separate* model-review activation flags default OFF. Signed user JWT and
# current role are rechecked in HTTPAPI, Feature3V2API and database RPC.
@app.route(route="shops/{shop_id}/feature3-models/{model_id}/review",
           methods=["POST"])
def review_feature3_model(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] +
                    "/feature3-models/" + req.route_params["model_id"] + "/review")


@app.route(route="shops/{shop_id}/feature3-models/{model_id}/revoke",
           methods=["POST"])
def revoke_feature3_model(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/shops/" + req.route_params["shop_id"] +
                    "/feature3-models/" + req.route_params["model_id"] + "/revoke")


@app.route(route="campaigns/{campaign_id}/days/{day_id}/feature3-designs",
           methods=["GET", "POST"])
def feature3_designs(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"]
                    + "/days/" + req.route_params["day_id"] + "/feature3-designs")


@app.route(route="campaigns", methods=["POST"])
def create_campaign(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns")


@app.route(route="campaigns/{campaign_id}", methods=["GET"])
def read_campaign(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"])


@app.route(route="campaigns/{campaign_id}/posters", methods=["POST"])
def create_poster_draft(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"] + "/posters")


@app.route(route="campaigns/{campaign_id}/days/{day_id}/posters", methods=["GET"])
def list_saved_posters(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"]
                    + "/days/" + req.route_params["day_id"] + "/posters")


@app.route(route="poster-drafts/{draft_id}", methods=["GET"])
def get_poster_draft(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/poster-drafts/" + req.route_params["draft_id"])


@app.route(route="poster-drafts/{draft_id}/select", methods=["POST"])
def select_poster_banner(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/poster-drafts/" + req.route_params["draft_id"] + "/select")


@app.route(route="poster-drafts/{draft_id}/renders", methods=["POST"])
def request_poster_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/poster-drafts/" + req.route_params["draft_id"] + "/renders")


@app.route(route="poster-jobs/{job_id}", methods=["GET"])
def read_poster_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/poster-jobs/" + req.route_params["job_id"])


@app.route(route="poster-jobs/{job_id}/download", methods=["GET"])
def download_poster_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/poster-jobs/" + req.route_params["job_id"] + "/download")


def _trusted_worker_span_sink(admin):
    # Only a separately reviewed, released SQL schema and explicit DEV flag
    # may activate service-only worker span persistence. OFF by default.
    return configured_worker_span_sink(
        admin, os.environ.get("RETAIL_FEATURE_WORKER_SPANS_ENABLED"))


@app.queue_trigger(arg_name="message", queue_name="retail-campaign-planning",
                   connection="RETAIL_STORAGE")
def plan_campaign(message: func.QueueMessage):
    # The message contains ONLY a canonical UUID; no user tokens or media URLs.
    admin = AdminStore(
        os.environ["RETAIL_SUPABASE_URL"],
        os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"],
    )
    cid = message.get_body().decode("ascii")
    process_campaign(
        cid, admin,
        mock_enabled=os.environ.get("RETAIL_ENABLE_MOCK_CAMPAIGNS") == "true",
        retained_fixture_enabled=os.environ.get("RETAIL_ENABLE_DEV_RETAINED_FIXTURE_PLANNER") == "true",
        span_sink=_trusted_worker_span_sink(admin),
    )


@app.route(route="campaigns/{campaign_id}/days/{day_id}", methods=["PATCH"])
def save_campaign_day(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"]
                    + "/days/" + req.route_params["day_id"])


@app.route(route="campaigns/{campaign_id}/renders", methods=["POST"])
def create_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"] + "/renders")


# Additive v2 F2→F4 entry points. Registration alone never enables a render:
# HTTPAPI.feature4_api is None by default, and only a reviewed atomic store
# may later be injected. All calls flow through the same JWT verifier.
# Do not reroute legacy /campaigns/{id}/renders or start a GPU/provider.
@app.route(route="campaigns/{campaign_id}/feature4-renders", methods=["POST"])
def create_feature4_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"]
                    + "/feature4-renders")


@app.route(route="feature4-render-jobs/{job_id}", methods=["GET"])
def get_feature4_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/feature4-render-jobs/" + req.route_params["job_id"])


@app.route(route="feature4-render-jobs/{job_id}/download", methods=["GET"])
def download_feature4_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/feature4-render-jobs/" + req.route_params["job_id"]
                    + "/download")


# The review UI must be signed-in and deliberately confirm an exact
# service-issued F2 proposal SHA. Disabled until the reviewed SQL migration
# is deployed to a suitably isolated DEV environment.
@app.route(route="campaigns/{campaign_id}/feature4-plans", methods=["POST"])
def issue_feature4_creative_plan(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"]
                    + "/feature4-plans")


# Feature2 structured creative plan for one saved day: read-only, JWT/RLS,
# OFF unless RETAIL_FEATURE2_CREATIVE_PLAN_ENABLED=true.
@app.route(route="campaigns/{campaign_id}/days/{day_id}/creative-plan", methods=["GET"])
def read_feature2_creative_plan(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/campaigns/" + req.route_params["campaign_id"] + "/days/"
                    + req.route_params["day_id"] + "/creative-plan")


@app.route(route="feature4-creative-plans/{plan_id}", methods=["GET"])
def read_feature4_creative_plan(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/feature4-creative-plans/" + req.route_params["plan_id"])


@app.route(route="feature4-creative-plans/{plan_id}/review", methods=["POST"])
def review_feature4_creative_plan(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/feature4-creative-plans/" + req.route_params["plan_id"] + "/review")


@app.route(route="feature4-creative-plans/{plan_id}/revoke", methods=["POST"])
def revoke_feature4_creative_plan(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/feature4-creative-plans/" + req.route_params["plan_id"] + "/revoke")


@app.route(route="render-jobs/{job_id}", methods=["GET"])
def get_render(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/render-jobs/" + req.route_params["job_id"])


@app.route(route="render-jobs/{job_id}/download", methods=["GET"])
def get_render_download(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch(req, "/render-jobs/" + req.route_params["job_id"] + "/download")


@app.queue_trigger(arg_name="message", queue_name="retail-reel-render",
                   connection="RETAIL_STORAGE")
def render_campaign_reel(message: func.QueueMessage):
    # Import the heavy FFmpeg engine ONLY on real queue invocation. An HTTP cold
    # start should not import media codecs or the offline renderer.
    from render_worker import process_render
    from private_media import PrivateMedia
    # Queue message contains only a validated job UUID. No paths, tokens or URLs.
    origin = os.environ["RETAIL_SUPABASE_URL"]
    key = os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"]
    admin = AdminStore(origin, key)
    process_render(
        message.get_body().decode("ascii"),
        admin, PrivateMedia(origin, key),
        span_sink=_trusted_worker_span_sink(admin),
    )


def _recovery_dependencies():
    origin = os.environ["RETAIL_SUPABASE_URL"]
    key = os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"]
    connection = os.environ["RETAIL_STORAGE"]
    return (AdminStore(origin, key), AzurePlanningQueue(connection),
            AzureRenderQueue(connection))


@app.timer_trigger(schedule="0 */2 * * * *", arg_name="timer",
                   run_on_startup=False, use_monitor=True)
def recover_stale_jobs(timer: func.TimerRequest):
    # Never silently swallow a database failure; retry on the next scheduled tick.
    admin, planning, rendering = _recovery_dependencies()
    try:
        reconcile_and_dispatch(admin, planning, rendering)
    finally:
        # F4 CPU outbox/lease recovery runs here, on the always-ready app, so
        # the scale-to-zero F4 container needs no timer of its own. OFF by
        # default; exactly one owner: enable only when the F4 worker image
        # runs with RETAIL_FEATURE4_CPU_WORKER_DISPATCH_TIMER=false.
        try:
            if feature4_cpu_dispatch_enabled(os.environ):
                from queue_adapter import AzureFeature4CpuQueue
                from recovery_runtime import reconcile_feature4_cpu
                reconcile_feature4_cpu(
                    admin, AzureFeature4CpuQueue(os.environ["RETAIL_STORAGE"]))
        finally:
            # Approved F7 edits run on the same F4 CPU image; enqueue here for
            # the same scale-to-zero reason. OFF by default.
            try:
                if feature7_edit_dispatch_enabled(os.environ):
                    from queue_adapter import AzureFeature7EditQueue
                    from recovery_runtime import dispatch_feature7_edits
                    dispatch_feature7_edits(
                        admin, AzureFeature7EditQueue(os.environ["RETAIL_STORAGE"]))
            finally:
                # F7 "Auto-edit this video" requests: same CPU image, same reason.
                from recovery_runtime import feature7_auto_edit_dispatch_enabled
                if feature7_auto_edit_dispatch_enabled(os.environ):
                    from queue_adapter import AzureFeature7ReviewQueue
                    from recovery_runtime import dispatch_feature7_auto_edits
                    dispatch_feature7_auto_edits(
                        admin, AzureFeature7ReviewQueue(os.environ["RETAIL_STORAGE"]))


@app.queue_trigger(arg_name="message", queue_name="retail-campaign-planning-poison",
                   connection="RETAIL_STORAGE")
def planning_poison(message: func.QueueMessage):
    # A DB receipt is mandatory before the trigger acknowledges/removes poison.
    admin, _, _ = _recovery_dependencies()
    record_poison(admin, "planning", message.get_body())


@app.queue_trigger(arg_name="message", queue_name="retail-reel-render-poison",
                   connection="RETAIL_STORAGE")
def render_poison(message: func.QueueMessage):
    admin, _, _ = _recovery_dependencies()
    record_poison(admin, "render", message.get_body())


@app.timer_trigger(schedule="0 */10 * * * *", arg_name="timer",
                   run_on_startup=False, use_monitor=True)
def dispatch_onboarding_emails(timer: func.TimerRequest):
    # Explicitly OFF by default. No SMTP connection unless the dedicated
    # RetailGrowthAI sender, URL and feature flag have been configured.
    if os.environ.get("RETAIL_NOTIFICATIONS_ENABLED") != "true":
        return
    store = NotificationStore(
        os.environ["RETAIL_SUPABASE_URL"],
        os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"],
    )
    sender = SmtpSender.from_environment()
    dispatch_notifications(store, sender, enabled=True, limit=8)


@app.timer_trigger(schedule="0 */2 * * * *", arg_name="timer",
                   run_on_startup=False, use_monitor=True)
def dispatch_pending_posters(timer: func.TimerRequest):
    # The queue and database migration must be provisioned under separate
    # RetailGrowthAI DEV authorization before enabling this source-only path.
    if os.environ.get("RETAIL_ENABLE_POSTER_RENDERING") != "true":
        return
    admin = PosterAdmin(os.environ["RETAIL_SUPABASE_URL"],
                        os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"])
    queue = AzurePosterQueue(os.environ["RETAIL_STORAGE"])
    # The poster engine imports Pillow and image fonts; a timer never needs it
    # on an HTTP instance and must not load it during function indexing.
    from poster_worker import dispatch_posters
    admin.reconcile_posters()
    dispatch_posters(admin, queue)


@app.queue_trigger(arg_name="message", queue_name="retail-poster-render",
                   connection="RETAIL_STORAGE")
def render_campaign_poster(message: func.QueueMessage):
    if os.environ.get("RETAIL_ENABLE_POSTER_RENDERING") != "true":
        # Never acknowledge/delete a legitimate queued event if disabled.
        raise RuntimeError("poster worker is not enabled")
    # Heavy Pillow/PNG decoding is worker-only; no eager import in HTTP host.
    from poster_worker import process_poster
    from private_poster_media import PrivatePosterMedia
    origin = os.environ["RETAIL_SUPABASE_URL"]
    key = os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"]
    process_poster(message.get_body().decode("ascii"),
                   PosterAdmin(origin,key), PrivatePosterMedia(origin,key))



# Feature #2 routes are additive to v1 and OFF by default. Keep handler
# authorization independent of the other campaign API endpoints.
def build_feature2_api():
    if os.environ.get("RETAIL_ENABLE_FEATURE2") != "true":
        return None
    from feature2_adapter import TrendFeatureAdapter
    from feature2_store import TrendSnapshotStore, TenantDraftStore, authorized_profile_reader
    origin = os.environ["RETAIL_SUPABASE_URL"]
    key = os.environ["RETAIL_SUPABASE_PUBLISHABLE_KEY"]
    service_key = os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"]
    tenant = TenantStore(origin, key)
    admin = AdminStore(origin, service_key)
    shared = TrendSnapshotStore(admin)
    # Real paid AI is an independent, strictly OFF-by-default server feature.
    # A valid configuration is not cost approval: the database RPC still
    # checks operator-enabled per-shop budgets/roles/subscriptions atomically.
    ai_service = None
    if os.environ.get("RETAIL_FEATURE2_REAL_AI_ENABLED") == "true":
        required = ("RETAIL_FOUNDRY_ENDPOINT", "RETAIL_FOUNDRY_DEPLOYMENT",
                    "RETAIL_FOUNDRY_API_KEY", "RETAIL_FEATURE2_INPUT_USD_PER_MILLION",
                    "RETAIL_FEATURE2_OUTPUT_USD_PER_MILLION",
                    "RETAIL_FEATURE2_MAX_CALL_USD")
        if all(os.environ.get(name) for name in required):
            from feature2_ai_activation import Feature2AiActivation
            try:
                ai_service = Feature2AiActivation(
                    admin,
                    endpoint=os.environ["RETAIL_FOUNDRY_ENDPOINT"],
                    deployment=os.environ["RETAIL_FOUNDRY_DEPLOYMENT"],
                    api_key=os.environ["RETAIL_FOUNDRY_API_KEY"],
                    input_usd_per_million=float(os.environ["RETAIL_FEATURE2_INPUT_USD_PER_MILLION"]),
                    output_usd_per_million=float(os.environ["RETAIL_FEATURE2_OUTPUT_USD_PER_MILLION"]),
                    approved_max_cost_usd=float(os.environ["RETAIL_FEATURE2_MAX_CALL_USD"]),
                )
            except ValueError:
                # A bad optional model configuration cannot disable ordinary
                # deterministic Feature2 endpoints. Paid AI continues OFF.
                ai_service = None
    return TrendFeatureAdapter(
        cached_supabase_verifier(origin), tenant,
        profile_reader=authorized_profile_reader(tenant),
        snapshot_store=shared, draft_store=TenantDraftStore(admin, tenant),
        ai_service=ai_service,
    )


def dispatch_feature2(request, shop_id, *, method, resource="trends"):
    path = "/shops/{shop_id}/" + ({
        "trends": "trend-recommendations", "drafts": "content-drafts",
        "prompt": "improve-prompt", "prompt_ai": "improve-prompt-ai",
        "draft_ai": "content-drafts-ai",
    }[resource])
    ai_mode = resource in ("prompt_ai", "draft_ai")
    diagnostics = RequestDiagnostics(method, path)
    try:
        handler = build_feature2_api()
        if handler is None:
            code, body = 503, {"error": "FEATURE2_DISABLED"}
        else:
            try:
                payload = request.get_json() if method == "POST" else None
            except ValueError:
                code, body = 400, {"error": "INVALID_REQUEST"}
            else:
                if resource in ("prompt", "prompt_ai") and method == "POST":
                    code, body = handler.improve(
                        shop_id, request.headers.get("Authorization", ""), payload,
                        ai_mode=ai_mode)
                elif resource == "drafts" and method == "GET":
                    code, body = handler.list_drafts(
                        shop_id, request.headers.get("Authorization", ""))
                else:
                    code, body = handler.handle(
                        method, shop_id, request.headers.get("Authorization", ""), payload,
                        ai_mode=ai_mode)
    except (KeyError, ValueError):
        code, body = 503, {"error": "TREND_STORAGE_NOT_CONFIGURED"}
    except Exception:
        code, body = 500, {"error": "INTERNAL_ERROR"}
    return func.HttpResponse(
        json.dumps(body), status_code=code, mimetype="application/json",
        headers=diagnostics.complete(code, body),
    )


@app.route(route="shops/{shop_id}/trend-recommendations", methods=["GET"])
def get_retailer_trends(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch_feature2(req, req.route_params["shop_id"], method="GET")


@app.route(route="shops/{shop_id}/content-drafts", methods=["GET", "POST"])
def create_retailer_trend_draft(req: func.HttpRequest) -> func.HttpResponse:
    # Same registered route, distinct signed-in READ and verified WRITE methods;
    # avoid duplicate Azure route definitions during Flex Functions indexing.
    return dispatch_feature2(req, req.route_params["shop_id"],
                             method=req.method.upper(), resource="drafts")


@app.route(route="shops/{shop_id}/improve-prompt", methods=["POST"])
def improve_retailer_prompt(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch_feature2(req, req.route_params["shop_id"],
                             method="POST", resource="prompt")


# Both new model endpoints are additive; original template routes remain
# backwards-compatible and free. No model call without JWT/RLS plus DB budget.
@app.route(route="shops/{shop_id}/improve-prompt-ai", methods=["POST"])
def improve_retailer_prompt_with_ai(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch_feature2(req, req.route_params["shop_id"],
                             method="POST", resource="prompt_ai")


@app.route(route="shops/{shop_id}/content-drafts-ai", methods=["POST"])
def create_retailer_trend_draft_with_ai(req: func.HttpRequest) -> func.HttpResponse:
    return dispatch_feature2(req, req.route_params["shop_id"],
                             method="POST", resource="draft_ai")


@app.timer_trigger(schedule="0 15 5 * * *", arg_name="timer",
                   run_on_startup=False, use_monitor=True)
def feature2_collect_india_trends(timer: func.TimerRequest):
    # Once daily, 05:15 UTC (10:45 India). Leased Supabase claim is also
    # mandatory across host restarts and scale-out. Not per-shop, no GPU/LLM.
    if os.environ.get("RETAIL_FEATURE2_COLLECTION_ENABLED") != "true":
        return
    from datetime import datetime, timezone
    from feature2_store import TrendSnapshotStore
    from ai_agents.trend_runtime import run_daily_collection
    store = TrendSnapshotStore(AdminStore(
        os.environ["RETAIL_SUPABASE_URL"],
        os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"],
    ))
    run_daily_collection(datetime.now(timezone.utc), store)

# VoiceStudio integration route — SOURCE ONLY, independent security review
# required before merging this root Functions registration or enabling DEV.
# Default is OFF; no model is downloaded or started during function indexing.
def build_feature2_voicestudio_api():
    import re
    if (
        os.environ.get("RETAIL_VOICESTUDIO_HTTP_ENABLED") != "true"
        or os.environ.get("RETAIL_VOICESTUDIO_COMMERCIAL_MODEL_APPROVED") != "true"
    ):
        return None
    required = (
        "RETAIL_SUPABASE_URL",
        "RETAIL_SUPABASE_PUBLISHABLE_KEY",
        "RETAIL_SUPABASE_SERVICE_ROLE_KEY",
        "RETAIL_VOICESTUDIO_UPSTREAM_URL",
        "RETAIL_VOICESTUDIO_UPSTREAM_API_KEY",
        "RETAIL_VOICESTUDIO_MODEL_LICENSE_EVIDENCE_SHA256",
    )
    if not all(os.environ.get(k) for k in required):
        return None
    if not re.fullmatch(
        r"[0-9a-f]{64}", os.environ["RETAIL_VOICESTUDIO_MODEL_LICENSE_EVIDENCE_SHA256"]
    ):
        return None
    # This operator configuration is never a legal licence by itself. The
    # original-key SQL plan RPC must independently require actual reviewed
    # model/actor/script evidence and live RLS membership.
    from feature2_voicestudio_http import VoiceStudioSignedAPI
    from feature2_voicestudio_sql import VoiceStudioSqlStore
    from feature2_voicestudio_storage import VoiceStudioPrivateStorage

    origin = os.environ["RETAIL_SUPABASE_URL"]
    secret = os.environ["RETAIL_SUPABASE_SERVICE_ROLE_KEY"]
    return VoiceStudioSignedAPI(
        cached_supabase_verifier(origin),
        TenantStore(origin, os.environ["RETAIL_SUPABASE_PUBLISHABLE_KEY"]),
        lambda verified_actor: VoiceStudioSqlStore(origin, secret, verified_actor),
        VoiceStudioPrivateStorage(origin, secret),
        base_url=os.environ["RETAIL_VOICESTUDIO_UPSTREAM_URL"],
        api_key=os.environ["RETAIL_VOICESTUDIO_UPSTREAM_API_KEY"],
        enabled=True, commercial_model_verified=True,
    )


@app.route(route="shops/{shop_id}/voicestudio-jobs", methods=["POST"])
def create_private_voicestudio_job(req: func.HttpRequest) -> func.HttpResponse:
    # A synchronous source-only handler; no deployed production queue route.
    # Original request ID is one-shot and must never be blindly retried
    # after HTTP/SQL/Storage uncertainty.
    path = "/shops/{shop_id}/voicestudio-jobs"
    diagnostics = RequestDiagnostics("POST", path)
    try:
        handler = build_feature2_voicestudio_api()
        if handler is None:
            code, result = 503, {"error": "VOICESTUDIO_DISABLED"}
        else:
            try:
                payload = req.get_json()
            except ValueError:
                code, result = 400, {"error": "INVALID_REQUEST"}
            else:
                code, result = handler.generate(
                    req.route_params["shop_id"],
                    req.headers.get("Authorization", ""),
                    payload,
                )
    except (KeyError, ValueError, TypeError, RuntimeError):
        code, result = 503, {"error": "VOICE_STUDIO_UNAVAILABLE"}
    return func.HttpResponse(
        json.dumps(result), status_code=code, mimetype="application/json",
        headers=diagnostics.complete(code, result),
    )


# Feature 6 social publishing (formerly "Part 2"). Three HTTP routes, each
# OFF by default: with RETAIL_PART2_SOCIAL_ENABLED unset they return 404
# before any import, verifier or database call. OAuth and authoring need their
# own extra switch. No provider call happens from these routes; publishing is
# a separate worker that is not registered here.
_SOCIAL_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_SOCIAL_NOT_FOUND = '{"error":"NOT_FOUND"}'


def _social_enabled(*switches):
    return all(os.environ.get(name) == "true"
               for name in ("RETAIL_PART2_SOCIAL_ENABLED",) + switches)


def _social_body(req):
    try:
        return req.get_json()
    except ValueError:
        return None


@app.route(route="social/{resource}", methods=["GET"])
def read_social_workspace(req: func.HttpRequest) -> func.HttpResponse:
    """Metadata-only RLS reads for the signed-in retailer's own shop."""
    if not _social_enabled():
        return func.HttpResponse(_SOCIAL_NOT_FOUND, status_code=404, mimetype="application/json")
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
                             mimetype="application/json", headers=_SOCIAL_HEADERS)


@app.route(route="social/oauth/{operation}", methods=["POST"])
def manage_social_oauth(req: func.HttpRequest) -> func.HttpResponse:
    """Owner-authenticated OAuth start/complete/disconnect.

    No GET callback receives credentials: the SPA strips callback query data
    and submits a same-session POST. OAuth codes and state are never logged.
    """
    if not _social_enabled("RETAIL_PART2_OAUTH_ENABLED"):
        return func.HttpResponse(_SOCIAL_NOT_FOUND, status_code=404, mimetype="application/json")
    from social_oauth_http import build_oauth_api
    try:
        status, data = build_oauth_api().handle(
            req.route_params["operation"], req.headers.get("Authorization", ""),
            _social_body(req))
    except (KeyError, ValueError, TypeError):
        status, data = 503, {"error": "SERVICE_NOT_CONFIGURED"}
    return func.HttpResponse(json.dumps(data), status_code=status, mimetype="application/json",
                             headers={**_SOCIAL_HEADERS, "Referrer-Policy": "no-referrer"})


@app.route(route="social/jobs/{operation}", methods=["POST"])
def write_social_job(req: func.HttpRequest) -> func.HttpResponse:
    """POST-only draft/create, revise, reviewed approval or cancel."""
    if not _social_enabled("RETAIL_PART2_AUTHORING_ENABLED"):
        return func.HttpResponse(_SOCIAL_NOT_FOUND, status_code=404, mimetype="application/json")
    from social_jobs_http import build_social_jobs_api
    try:
        status, data = build_social_jobs_api().handle(
            req.route_params["operation"], req.headers.get("Authorization", ""),
            _social_body(req))
    except (KeyError, TypeError, ValueError):
        status, data = 503, {"error": "SERVICE_NOT_CONFIGURED"}
    return func.HttpResponse(json.dumps(data), status_code=status,
                             mimetype="application/json", headers=_SOCIAL_HEADERS)
