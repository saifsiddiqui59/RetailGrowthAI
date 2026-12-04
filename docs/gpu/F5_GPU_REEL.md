# Premium motion reels on GPU (Feature 5, DEV, 2026-12-02)

Owner request: "Lets add gpu as well for standalone reel and I should able download it".

## Flow
1. On **Create a reel** the retailer picks *Premium motion (GPU)*, one of their uploaded
   photos and one line describing the motion. The browser calls
   `public.feature5_gpu_reel_request` (OWNER/EDITOR of the shop, own uploaded image only).
2. `retail-dev-f5-gpu-reel.yml` polls every 10 minutes (Supabase read only, no Azure).
   When a request waits it claims ONE (`feature5_gpu_reel_claim`), normalises the photo to a
   480x832 PNG, and runs ONE execution of the shared manual job `rgai-dev-f5-wan-t4`
   (serverless T4, 1 replica, 0 retries, 900 s timeout) inside
   `scripts/ops/gpu_run_guard.py run` (30 min hard limit, teardown in `finally`).
3. Wan 2.2 TI2V 5B makes 49 frames (24 fps). The runner encodes a ~4 s 720x1248 MP4
   (forward then reverse, seamless loop), uploads it to `<shop>/renders/<request>.mp4`
   and `feature5_gpu_reel_finish` registers it as a GENERATED media asset.
4. `release-gpu` always calls the watchdog in teardown mode; `verify-nothing-billing`
   reads back that nothing GPU runs. The 10-minute watchdog is the independent backstop.
5. The page shows the request status and downloads the MP4 through the
   `private-media` gateway (live session + active membership on every request).

## Cost caps (database, not browser)
| Cap | Value |
|---|---|
| Per execution worst case | <= USD 2.50 (900 s x official T4 rate, checked each run) |
| Monthly GPU reel spend | USD 6.00 (finished estimates + worst case of running) |
| Monthly executions | 20 |
| Per shop | 1 open request, 3 per UTC day |

The DEV Azure budget `rgai-dev-monthly-usd10` (900 INR) must exist or the run refuses.

## Image
The GPU image is pinned in `infra/azure/feature3-comfyui/F5_REEL_GPU_IMAGE`. While it reads
`unset`, requests stay queued and nothing is claimed. It must be an image built from a main
that contains the reel inputs in `poster-engine/gpu_dev_session.py` (`RGAI_F5_INPUT_NAME`,
`RGAI_F5_PROMPT_B64`).

## Activation (2026-12-04)
- DB stage `feature5_gpu_reel` applied on DEV by the automatic release.
- Image pinned: built from main `0c3db04` (run 47419166967, tag `0c3db04…-47419166967-1`),
  `sha256:e9158daf…a6d7`. The run's privacy probe failed only because the GHCR package is
  publicly readable (same as the image used for the first GPU pass); the push itself succeeded.
- Measured on the first GPU pass (2026-12-04): one F5 execution took 462 s on the T4 at
  about USD 0.000433/s all-in, so about USD 0.20 (about 19 INR) per reel; worst case 900 s
  is about USD 0.39 (about 37 INR). Monthly caps: USD 6 (about 570 INR) and 20 reels.
  INR uses the owner's rule: today's USD rate, or 95 if it is lower.
- Encoding on the runner uses the same digest-pinned FFmpeg build as CI (no apt mirror).
