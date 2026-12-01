# Security and cross-feature integration audit, 1 Dec 2026

Scope: `main` at a06aaa5 plus the live DEV Supabase project (read-only queries only).
Nothing was changed in DEV, Azure or repository settings.

## Checked and found sound

- **Tenant isolation (DEV database).** Every table in `public` has RLS. `anon` can execute no
  function in `public`/`retail_private` and has no table grants there. All 31 RPCs callable by
  `authenticated` pin `search_path=''`; platform-admin RPCs call `assert_platform_admin()` first.
  `retail_private` tables without RLS have no `anon`/`authenticated` grants.
- **Writable columns.** `authenticated` UPDATE is column-scoped (shops: name/timezone/slug only,
  memberships: role/active only, owner role cannot be granted or edited by policy).
- **Private media.** Bucket `retailgrowth-media` is private, 50 MB cap. Storage policies scope
  read/write to the shop folder via `has_role(media_path_shop(name))`; GPU-output paths are
  blocked by RESTRICTIVE policies. Signed URLs are 60 seconds and path-checked in the browser.
- **API auth.** All HTTP routes go through `SupabaseJWTVerifier` (ES256/RS256 only, issuer,
  audience, exp/iat required, zero leeway, anonymous users rejected). CORS is the single SWA origin.
- **Workers.** Planning re-checks membership and same-shop licensed media before any paid call.
- **Credits (candidate bundle).** Hooks reject a non-initial status on insert, refunds cannot
  restart, and every status value on DEV render/poster/GPU/F4 job tables matches what the hook expects.
- **Automatic DEV release (PR #1261).** Release job only runs for a `push` CI run of this
  repository's `main`, re-checks the main tip, and passes derived identities to existing gates.
- **Secrets in git.** History scan found only synthetic fixtures (`sb_secret_FAKE…`,
  `postgres…:synthetic…`). `frontend/.env.production` holds only the publishable key.

## Fixed in this PR

| Finding | Risk | Fix |
|---|---|---|
| Frontend had no lockfile; 29 workflow steps ran `npm install` with floating transitive versions and install scripts, inside `environment: dev` jobs that also hold Azure OIDC (`id-token: write`). A hijacked transitive package could mint a DEV Azure token. | High (supply chain) | Commit `frontend/package-lock.json`. Existing `if [ -f package-lock.json ]; then npm ci` steps now install exactly the reviewed tree. |
| `react-router-dom` 7.18.4 (GHSA-2rq8-3rm6-2w8f, GHSA-qhgm-jj2j-75wj, high). App is a client-only SPA so not directly exploitable. | Low | Patch bump to 7.18.7; `npm audit` now 0. |

Verified locally: `npm ci`, `npm test` (442 pass), `npm run build`.

## Open findings handed to owners

| # | Finding | Severity | Owner |
|---|---|---|---|
| 1 | `main` has no branch protection or ruleset, while DEV deploys automatically from `main`. Any direct push skips CI. | High (governance) | Repository owner: add a ruleset requiring a PR and the "RetailGrowthAI Part 1 CI" checks. |
| 2 | Repository is public with secret scanning, push protection and Dependabot alerts disabled. | Medium | Repository owner: Settings, Code security, enable all three (free for public repos). |
| 3 | `PyJWT[crypto]==2.10.1` in the campaign API has advisories fixed in 2.13 to 2.15 (unknown-`kid` JWKS refetch DoS, JWKS redirect follow, payload decode before verify). The HMAC/alg-confusion ones do not apply (ES256/RS256 only, raw key). | Medium | Y1 thread: the pin is also asserted by Y1 staging (`stage_five_get_sources.py`, `http-runtime-constraints.txt`), so bump to 2.15.1 together after the Y1 cutover. |
| 4 | Feature 4 plan issuance accepts only `source='UPLOAD'` images, so Feature 3 posters (`GENERATED`) cannot feed a video, which the spec requires ("Image ingestion from Feature 3"). | Integration gap | Feature 4 thread. |
| 5 | `hono` / `@hono/node-server` (moderate) are transitive under `@hyperframes/producer` 0.8.185 in the F4 renderer. Local render only, so low exposure. | Low | Feature 4 thread, at the next producer bump (lock is hash-pinned). |
| 6 | `authenticated` may INSERT `campaigns.status` and `planning_*` columns directly. With credits on, the credit hook rejects non-`PLANNING` inserts; without credits a retailer can create an empty `READY` campaign (still charged a quota unit). | Low | Next schema release: drop those columns from the INSERT grant. |
| 7 | Supabase Auth leaked-password protection is off. | Low | Repository owner (dashboard toggle). |

## Follow-up: revoked member could keep reading cached private media (1 Dec, 11:45 UTC)

Y1 run 46637771988 showed a revoked VIEWER's same JWT still got a private PNG
(200, `cf_cache_status=HIT`, no Storage-origin authorization call) about 4 s after the
revoke, while RLS on `media_assets` already denied it. Supabase Smart CDN caches the
per-JWT Storage authorization decision for up to about 60 s.

Fix, step 1 (this change): `supabase/functions/private-media`, an Edge Function that
on every request checks the live session (`/auth/v1/user`) and the ACTIVE membership
(RLS read of `media_assets`), then streams bytes or issues a 60 s link with the server
key, always `Cache-Control: no-store`. The browser no longer reads or signs Storage
objects with the user JWT (`lib/supabase.js`, F7 review transport, render fallback).
Feature 3 GPU outputs stay on their own current-rights route.

Remaining steps (after the Y1 freeze lifts): move `tenant_store.sign_download` and
`feature3_private_png_reader._read` to the server key after their existing RLS reads,
update `video-engine/feature7/dev_private_transport.mjs`, then drop the
`retailgrowth_media_read` Storage SELECT policy (keeping orphan-upload delete working)
and make the Y1 revoked-viewer test strict again.
