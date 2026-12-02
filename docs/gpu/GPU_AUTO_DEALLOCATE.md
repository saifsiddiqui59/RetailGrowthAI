# GPU is always released after a run (2026-12-02)

Owner rule: do one complete GPU run (Feature 1 through the last GPU feature), then stop and deallocate the GPU straight away, whether the run succeeded or failed, so idle GPU never bills.

## How it is guaranteed

| Layer | What it does | Where |
|---|---|---|
| 1. Run wrapper | `python3 scripts/ops/gpu_run_guard.py run --subscription <DEV> --limit-minutes 60 -- <whole GPU session command>`. Hard wall-clock limit (max 120 min). A `finally` block and SIGTERM/SIGINT/SIGHUP handlers always run teardown after the session: success, failure, timeout or cancel. Exit code is non-zero if teardown could not confirm the GPU is off. | `scripts/ops/gpu_run_guard.py` |
| 2. Launcher lock-in | `feature3_flux_gpu.py start --execute` now refuses unless it runs inside the wrapper (`RETAIL_GPU_RUN_GUARD_ACTIVE=1`, set only by the wrapper). | `scripts/ops/feature3_flux_gpu.py` |
| 3. Per-run hard timeouts | F3 ACA job: manual trigger, 1 replica, 0 retries, `replicaTimeout` <= 900 s (Azure kills it). Image entrypoint is one-shot and wrapped in `timeout 900s`. | existing launcher + Dockerfile |
| 4. Same-workflow teardown | Any workflow that runs GPU work must call `retail-dev-gpu-watchdog.yml` with `mode: teardown` from a job with `if: always()`. CI test fails otherwise. | `tests/infra/test_gpu_run_guard.py` |
| 5. Independent watchdog | Scheduled every 10 min (GitHub may delay a few minutes). Stops/deallocates any GPU resource running 15 min or more. Runs with existing Azure DEV OIDC secrets. | `.github/workflows/retail-dev-gpu-watchdog.yml` |

## What teardown touches (stop-only, GPU-only)

- GPU Container Apps job executions: `job stop`.
- Container apps on a GPU workload profile: min replicas 0 and active revisions deactivated.
- Dedicated GPU workload profiles: minimum nodes 0 so idle GPU nodes are released.
- GPU VMs (`Standard_N*`): `vm deallocate`. A VM that is only "stopped" still bills compute, so it is always deallocated.

It never creates, starts, scales up or deletes anything, and never touches CPU jobs, apps or VMs. After acting it reads Azure back (up to ~2 min) and fails red if anything GPU is still billing.

## Example future GPU run workflow shape

```yaml
jobs:
  gpu-session:
    # ... run the whole F1 -> end session through gpu_run_guard.py run
  release-gpu:
    needs: gpu-session
    if: always()
    uses: ./.github/workflows/retail-dev-gpu-watchdog.yml
    with: { mode: teardown }
    secrets: inherit
```

Budget: the $10/month DEV budget (PR #1355) alerts by e-mail but does not stop spend; the layers above are what stop it. Start paths stay blocked in workflows by `tests/infra/test_gpu_stays_off_guard.py` (PR #1336) until the owner turns GPU on.
