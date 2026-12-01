# Feature 6 — Social media scheduling, approval and publishing

Feature 6 is social publishing: retailers connect LinkedIn, Facebook,
Instagram and YouTube accounts, schedule campaign posts, approve them, and
the platform publishes them. It was previously called **Part 2 — Platform
Integration** and was built on `feat/part2-integration` (PRs #112–#317,
last commit `205054c9`, 2026-10-26), which was never merged to `main`.
The owner confirmed this scope on 2026-12-01 and will connect the social
accounts themselves as the final step.

## Current state

| Area | State |
|---|---|
| Social tables (20 files in `supabase/part2/pending/`) | Released to DEV by the automatic DEV release as one atomic bundle, `20261201150000 feature6_social_publishing_release_bundle` (`scripts/deploy/feature6_social_dev_release.py`, `retail-dev-f6-social-release.yml`). Tables are created empty. |
| HTTP routes in `function_app.py` | `read_social_workspace` (GET `social/{resource}`), `manage_social_oauth` (POST `social/oauth/{operation}`), `write_social_job` (POST `social/jobs/{operation}`). **404 until switched on.** Included in the Y1 HTTP baseline (38 → 41). |
| Route code in the Functions ZIP | The 13-module import closure of the three routes ships flat in `campaign-api/`. |
| Publishing worker (`campaign-api/social_publishing/`) | **Source-only**: not registered and not in the ZIP. It can't publish anything until accounts are connected, so it ships together with that step. |
| Frontend | `/social` is mounted only when the build sets `VITE_PART2_SOCIAL_ENABLED=true`. |
| Live posting / OAuth / provider calls | **OFF**. No accounts are connected. |

## Turning it on

Everything below waits for the owner to connect the social accounts.

1. Owner creates the LinkedIn / Meta / Google OAuth apps and stores their secrets in the protected `dev` environment (never in source).
2. Set `RETAIL_PART2_SOCIAL_ENABLED=true` (read-only routes), then `RETAIL_PART2_OAUTH_ENABLED` plus the provider switches, then `RETAIL_PART2_AUTHORING_ENABLED`.
3. Register the publishing worker (timer + queue triggers in `function_app.py`), add its modules to the package, create its queue in the existing DEV storage account, and update the Y1 worker baselines (`WORKERS` in `prepare_http_only.py`, `QUEUE_FUNCTIONS` / `TIMER_FUNCTIONS` in `retirement_gate.py`, `feature4_original_source_contract.py`). Then set the worker and outbound-publish switches.
4. Build the frontend with `VITE_PART2_SOCIAL_ENABLED=true` and its OAuth/authoring flags.
5. Run hosted acceptance with two shops: connect, draft, approve, publish, and check that each shop is denied access to the other's data.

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
