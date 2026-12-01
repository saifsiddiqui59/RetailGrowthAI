# Feature 6 — Social media scheduling, approval and publishing

Feature 6 is social publishing: retailers connect LinkedIn, Facebook,
Instagram and YouTube accounts, schedule campaign posts, approve them, and
the platform publishes them. It was previously called **Part 2 — Platform
Integration** and was built on `feat/part2-integration` (PRs #112–#317,
last commit `205054c9`, 2026-10-26), which was never merged to `main`.
The owner confirmed this scope on 2026-12-01 and will connect the social
accounts themselves as the final step.

## Current state (this PR)

| Area | State |
|---|---|
| Backend source (`azure-functions/campaign-api/social_publishing/`) | Ported, 39 modules, **source-only** |
| Staged SQL (`supabase/part2/pending/`, 20 files) | Ported, **not applied** to any hosted database |
| Frontend (`frontend/src/features/social/`) | Ported, mounted at `/social` only when `VITE_PART2_SOCIAL_ENABLED=true` |
| Offline tests | 450 Python, 3 Node unit files, 4 Playwright browser tests |
| Disposable-Postgres SQL security test | `tests/security/part2_social_negative.sql`, CI only |
| Live posting / OAuth / provider calls | **OFF**. No accounts connected, no provider traffic |

## What "off" means, concretely

- `function_app.py` is unchanged. No social route, timer or queue trigger is
  registered, so the deployed route set and the Y1 route count are unchanged.
- The social modules live in a sub-folder that the Functions ZIP packager
  (`scripts/deploy/package.py`) does not include. `tests/api/test_social_feature6_off_by_default.py`
  checks this, plus 404 responses when switches are off.
- The DEV frontend bundle does not set `VITE_PART2_SOCIAL_ENABLED`, so `/social`
  is not routed and no nav entry is shown. The existing `/connections` and
  `/publishing` read-only pages are unchanged.
- Every backend path re-checks its own `RETAIL_PART2_*` switch and fails closed.

## Activation checklist (owner-approved release, later)

1. Owner creates the LinkedIn / Meta / Google OAuth apps and stores their
   secrets in the protected `dev` GitHub environment (never in source).
2. Review and apply the 20 staged SQL files to DEV Supabase as versioned
   migrations, in filename order.
3. Register `social_http_blueprint` (and, for the worker, `social_worker_blueprint`)
   in `function_app.py`, and add `social_publishing/` to the Functions package.
   This must update the reviewed baselines in
   `scripts/deploy/feature4_original_source_contract.py` and the Y1 route
   verifiers, so do it after Y1 (Issue #249) is closed.
4. Create the social queues, then set the `RETAIL_PART2_*` switches one stage
   at a time: read-only → OAuth → authoring → worker → outbound publish → video.
5. Build the frontend with `VITE_PART2_SOCIAL_ENABLED=true` (plus the OAuth
   and authoring flags), and add `/social` to the SWA route verifier.
6. Two-shop hosted acceptance: connect, draft, approve, publish, cross-tenant denial.

## Switches

Backend: `RETAIL_PART2_SOCIAL_ENABLED`, `RETAIL_PART2_OAUTH_ENABLED`,
`RETAIL_PART2_LINKEDIN_OAUTH_ENABLED`, `RETAIL_PART2_META_OAUTH_ENABLED`,
`RETAIL_PART2_AUTHORING_ENABLED`, `RETAIL_PART2_PUBLISH_WORKER_ENABLED`,
`RETAIL_PART2_OUTBOUND_PUBLISH_ENABLED`, `RETAIL_PART2_FUNCTIONS_REGISTER_ENABLED`,
`RETAIL_PART2_VIDEO_ENABLED`, `RETAIL_PART2_VIDEO_WORKER_ENABLED`,
`RETAIL_PART2_VIDEO_PROVIDER_ENABLED`, `RETAIL_PART2_VIDEO_NETWORK_TRANSPORT_ENABLED`,
`RETAIL_PART2_VAULT_VERSION`, `RETAIL_PART2_VAULT_KEY_B`.

Frontend: `VITE_PART2_SOCIAL_ENABLED`, `VITE_PART2_SOCIAL_AUTHORING_ENABLED`,
`VITE_PART2_SOCIAL_OAUTH_ENABLED`, `VITE_PART2_LINKEDIN_OAUTH_ENABLED`,
`VITE_PART2_META_OAUTH_ENABLED`.

Historical design notes, decisions and the platform-approval list are kept
unchanged in `docs/part2/`.
