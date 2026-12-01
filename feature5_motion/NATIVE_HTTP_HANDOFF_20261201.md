# F5 retailer surface handoff — 2026-12-01

GPU OFF. Nothing here is registered, deployed or visible to pilot users.

## What exists (source only)
| Piece | File | Default |
|---|---|---|
| Retailer status read RPC `public.feature5_motion_jobs(shop, limit)` | `supabase/candidates/feature5_motion_status_20261201.sql` | candidate, not a migration |
| SQL negative fixture (owner/viewer read, foreign/anon/service_role/revoked denied, no internal fields, limits) | `tests/security/poster_feature5_motion_status_negative.sql` | runs in F5 consolidated CI |
| HTTP handlers `NativeMotionHttp.submit/status` + `postgrest_status_reader` | `feature5_motion/native_http.py` | `enabled=False` → 503 `premium_motion_disabled` |
| Browser client + retailer panel | `frontend/src/features/motion/` | renders nothing unless `VITE_FEATURE5_PREMIUM_MOTION_ENABLED=true`; not mounted |

## Contract
- `POST shops/{shop_id}/premium-motion/jobs` body exactly `{shop_id,campaign_id,approval_id,job_id}` (canonical UUIDs). Host passes the path shop as `route_shop_id`. 202 `{job_id,status:"QUEUED"}`; 409 `premium_motion_not_admitted` (any tenant/approval/rights/budget/disabled denial, reason never echoed); 503 `premium_motion_unavailable`.
- `GET shops/{shop_id}/premium-motion/jobs?limit=1..50` → 200 `{jobs:[{job_id,campaign_id,status,created_at,output_ready,output_asset_id}]}`; 403 on membership denial. Host passes path shop as `query["shop_id"]`.
- Status read uses the caller's own JWT through PostgREST, never the service role. Output bytes are delivered through the existing private review/signed URL path (`private_review_delivery.py`), not this route.

## Activation order (owner-controlled, not automatic)
1. Apply F1 credit, F57 coordinator, F5 intents and this status candidate to DEV through the protected release path.
2. Y1 owner registers the two routes in `function_app.py` with real `NativeJobAdmission` readers (locked package, signed approval, rights, USD budget) and `enabled=True` only for DEV.
3. Mount `PremiumMotionPanel` in the video studio with `client`/`shopId`, set the Vite flag in DEV only.
4. GPU activation and genuine Wan2.2 output remain the owner's final step.
