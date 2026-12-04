# One DEV GPU session: F3 posters + F5 motion on one serverless T4 (2026-12-02)

Owner approval: "Go for gpu" (2026-12-02 21:02 UTC), inside the DEV monthly budget
`rgai-dev-monthly-usd10` (900 INR, alerts at 80/100%).

## What runs

Workflow `retail-dev-gpu-session-once.yml` (manual dispatch on `main`, confirm
`YES-RGAI-DEV-ONE-GPU-SESSION`, digest-pinned private GHCR image, operator RSA public key):

1. Reads the official Azure retail price for serverless T4 (GPU + 8 vCPU + 56 GiB)
   and refuses if 900 s would cost more than $2.50 per execution.
2. `gpu_run_guard.py run --limit-minutes 60 -- gpu_dev_session_run.py ...`
   (teardown always runs after the session).
3. `gpu_dev_session_run.py` checks the cost budget, adds the serverless
   `Consumption-GPU-NC8as-T4` profile (`gpu-t4`, no idle cost) to
   `rgai-f5-gpu-canary-eastus` if missing, and writes two manual jobs:
   `rgai-dev-f3-flux-t4` (feature3) and `rgai-dev-f5-wan-t4` (feature5, its own
   job). Both: manual trigger, 1 replica, 0 retries, replicaTimeout 900 s,
   shared read-only model mount. It runs F3, waits, then F5 (never together).
4. In the container, `poster-engine/gpu_dev_session.py`:
   - F3: FLUX.2 Klein 4B poster (1024), synthetic adult model (768), garment
     image (768), and a FLUX garment preview (the repo's "virtual try-on":
     image editing, not a specialist try-on model).
   - F5: Wan 2.2 TI2V 5B, animated from the F3 poster, T4 preview profile
     480x832, 49 frames at 24 fps (~2 s). Frames are encoded to MP4 on the runner.
   - Outputs, receipts (timings, simple quality signals) and the ComfyUI log go
     to private blob container `gpu-session-outputs` on `rgaimodelseastus26`
     through a 2-hour SAS held only as a job secret.
5. Outputs are encrypted to the operator key before becoming an artifact
   (public repository).
6. `release-gpu` calls the watchdog in teardown mode (`if: always()`), and
   `verify-nothing-billing` reads back that nothing GPU is running.

At rest the jobs and the serverless profile cost nothing; only a running
execution bills. The 10-minute watchdog stops any execution older than 15 minutes.
