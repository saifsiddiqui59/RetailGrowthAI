# Automatic DEV release (Feature 3, Feature 7, Feature 1 credit)

Workflow: `.github/workflows/retail-dev-auto-release.yml` · script: `scripts/deploy/dev_auto_release.py`

## What it does
After **RetailGrowthAI Part 1 CI** passes on a push to `main`, the workflow:

1. Checks the commit is still the tip of `main` and its four mandatory CI jobs are green.
2. Reads the DEV migration ledger **read-only** and finds which bundles are still missing,
   in version order: Feature 3 `20261130120000` → Feature 7 `20261130150000` → credit `20261130160000` → Feature 4 poster sources `20261201120000` (`retail-dev-f4-poster-sources-release.yml`) → Feature 7 final-output registry `20261201130000` (`retail-dev-f7-final-output-release.yml`) → Feature 5 status `20261201160000` (`retail-dev-f5-status-release.yml`) → Feature 6 social tables `20261201170000` (moved from `20261201150000`, which the private-media release already uses) (`retail-dev-f6-social-release.yml`).
3. If nothing is missing it stops (about a minute, no backup, no database change).
4. Otherwise, for the next missing bundle it makes a fresh private logical backup
   (Feature 3's existing verified backup routine; Feature 3's own workflow makes its own),
   computes the exact bundle and history identities, and dispatches that feature's
   **existing** protected workflow with them. It waits for the run, then confirms the
   ledger row exists before moving on.

No one types a commit SHA, confirmation phrase, hash or backup reference.

## What did not change
Each stage's workflow and script still enforce: main only, exact main SHA, green four-job
main CI, exact bundle identity, exact history snapshot inside the transaction, atomic
apply with ledger receipt, RLS/ACL verification, default-OFF activation, `dev`
environment secrets and branch policy. GPU stays OFF. No image publish, no Y1/#249
resources. Manual dispatch of each stage workflow still works as before.

The credit stage accepts the orchestrator's backup only after checking, through the
GitHub API, that it was made by the in-progress automatic release run of the same commit;
otherwise `vars.RETAIL_CREDIT_VERIFIED_BACKUP_REF` applies as before.

## Owner setting (one time)
Settings → Environments → `dev`: untick **Required reviewers**. Keep
**Deployment branches** limited to `main`.

## Not automated yet
Feature 4 Task 6 hosted acceptance needs a deployed F4 CPU worker release receipt
(PR #1256 and the shared CPU environment). Add it as a stage once that exists.

## Database login
The release connects with the existing dev secret `RETAIL_SUPABASE_ACCESS_TOKEN`
(the same passwordless route the earlier Supabase CLI migrations used): it asks the
Supabase Management API for a short-lived login role, connects through the
ap-northeast-1 session pooler with `verify-full` TLS against the pinned Supabase root
CA, and switches the session to `postgres`. `RETAIL_SUPABASE_DB_URL` is only used if
no access token is configured.
