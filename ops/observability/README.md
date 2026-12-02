# Flow observability (OpenTelemetry trace context to App Insights)

Owner decision 2026-12-02: no per-feature E2E runs; evaluate the pilot from
telemetry instead. This adds one sanitized event per API request with a
**session id** and **thread id**, so each retailer flow
(brief -> plan -> poster -> reel -> edit -> download) can be followed per shop.

## How it works
- **Website** (`frontend/src/lib/otel-propagation.mjs`): every request to the
  campaign API gets OpenTelemetry W3C headers. `traceparent` uses the thread id
  as the trace id, so the whole flow shares one App Insights operation id.
  `baggage` carries `rgai.session_id` (random, per browser tab) and
  `rgai.thread_id` (random, one per campaign; a new brief starts a new thread).
  Requests to Supabase or other origins are untouched.
- **Y1 backend** (`azure-functions/campaign-api/request_diagnostics.py`): the
  existing single response path logs one JSON event (`schema_version` 2) with
  `stage`, `route`, `status_code`, `latency_ms`, `error_code`, `session_id`,
  `thread_id`, `otel_trace_id` and `shop_key`.
- **Host** (`ops/p0249-y1-cutover/host-short-workers.json`): exports requests
  and these events, keeps timers at Warning, adaptive sampling at 2 items/s,
  no dependency tracking, no live metrics.

## What never goes into telemetry
Request/response bodies, campaign text, JWTs, signed URLs, emails, exception
text, raw shop/user/campaign ids. Session/thread ids are accepted only as 32
random hex chars; anything else is dropped. `shop_key` is an HMAC of the shop
id (keyed with an existing server-only secret, truncated to 16 hex) and is
taken only from an already-authorized successful response. IP masking stays on.

## Cost guard
Reuses `rgai-dev-appinsights` on `rgai-dev-law` (30-day retention). The
protected workflow sets a **0.15 GB/day** ingestion cap (about 4.5 GB/month,
inside the 5 GB free grant). No new resources.

## Saved queries (Log Analytics > Queries > "RetailGrowthAI flow")
| Query | Use |
|---|---|
| `rgai_flow_funnel_by_shop` | Per shop: flows reaching brief, plan, poster, reel, edit, download |
| `rgai_flow_completion` | Per flow: stages reached, failures, error codes, minutes, completed |
| `rgai_stage_latency_errors` | Per stage/route: volume, p50/p95, failure rate |
| `rgai_thread_timeline` | One flow step by step (paste the thread id) |
| `rgai_telemetry_cost` | Billable GB per day, to watch the cap |

## Evaluating the pilot
1. Run `rgai_flow_funnel_by_shop`: drop-off between columns shows where shops stop.
2. Run `rgai_flow_completion` filtered to `completed == false and failures > 0`.
3. Open a failing thread in `rgai_thread_timeline` to see the exact step and error code.
4. Check `rgai_stage_latency_errors` for slow stages (p95).

Limits: queue workers (planning/poster render) are not yet tagged with the
thread id; their outcome shows up through the next status poll in the same
thread. A shop is known for a thread once a campaign create/read succeeds.

Release: `.github/workflows/retail-dev-observability-protected.yml`
(manual, DEV only) after the Y1 package refresh carries this code.
