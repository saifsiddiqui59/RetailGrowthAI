# GPU off audit and owner activation steps (2026-12-02)

Read-only code and config audit of main `a8bfca2`. No Azure call was made and no GPU was started.

## Verdict

- **GPU is OFF and cannot start by itself.** No workflow, template, timer, queue consumer or website route can start, create or allocate a GPU. A new CI guard (`tests/infra/test_gpu_stays_off_guard.py`) now fails any PR that adds one.
- **Not ready to switch on for customers yet.** F3 has a manual, one-run operator launcher only; the website's poster studio is not wired to a GPU queue consumer. F5 motion has no GPU job, launcher or admission route at all (status page only).

## What protects each feature

| Check | F3 poster studio (FLUX on T4) | F5 motion video (Wan 2.2 on A100) |
|---|---|---|
| Off by default | Y1 `RETAIL_FEATURE3_GPU_ENABLED` unset; website model review and private binary flags `false` | `RuntimeFlags` all `False`; worker `enabled=False`; route not registered |
| Accidental start | Only `scripts/ops/feature3_flux_gpu.py start --execute`, run by hand, with 6 approval values, a shared lease and no other running execution | No start code exists |
| Stops when idle | Job must be manual trigger, 1 replica, 0 retries, timeout 900 s or less (launcher refuses otherwise); serverless GPU bills only while running | n/a |
| Cost cap | Per run: worst case 900 s x rate must be at most $2.50. Monthly: **new** - refuses start unless the DEV resource group has a monthly Azure cost budget with an enabled e-mail alert | `external_gpu_budget.py` quote ceiling (offline only) |
| Azure state (last read 2026-10-28) | `rgai-f5-gpu-canary-eastus` has only the Consumption profile; no GPU job | `rgai-f5-wan22-a100-canary` absent |

Gap found and fixed: the last audit (2026-10-22) found **no** Azure cost budget on `rg-retailgrowth-dev`; the F3 launcher now requires one.

## Owner steps to turn GPU on later (F3 first)

1. Azure portal > Cost Management > Budgets on `rg-retailgrowth-dev`: monthly budget (for example $50) with e-mail alerts at 80% and 100%. Free.
2. Check T4 quota for `Consumption-GPU-NC8as-T4` in East US on `rgai-f5-gpu-canary-eastus` (read-only workflow `retail-dev-feature3-flux-t4-quota-once.yml`); request quota if 0.
3. Approve adding the serverless T4 GPU profile to `rgai-f5-gpu-canary-eastus` and creating one manual Container Apps job (manual trigger, timeout 900 s, 0 retries, parallelism 1, digest-pinned `ghcr.io/saifsiddiqui59/retailgrowthai-feature3-comfyui`, read-only `rgai-models-readonly` mount, tags project/environment/feature). Claude can prepare this as a reviewed PR.
4. One test run, always through `scripts/ops/gpu_run_guard.py run` (see `GPU_AUTO_DEALLOCATE.md`; the launcher refuses otherwise): `inspect` first, then `start --execute` with the current per-second rate and `--max-usd` of $2.50 or less; read back the execution and stop it with `stop --execution <name>` if needed.
5. Only after a good test run: wire the F3 GPU queue consumer, set Y1 `RETAIL_FEATURE3_GPU_ENABLED`, and turn on the website model review flags.
6. F5 motion needs its own reviewed A100 job, launcher and admission route before step 3 applies to it.
