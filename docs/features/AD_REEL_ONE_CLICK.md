# One-click "Make my ad reel" (DEV, 2026-12-04)

Owner decision 2026-12-04: one uploaded cloth photo + one line -> a ~30 s
vertical ad reel, credits shown up front and charged per step.

| Step | Where | Credit operation (rate in `retail_private.credit_rates`) |
|---|---|---|
| Improve the prompt | GPT-4.1 mini (DEV Foundry), sees the photo at 512 px | `prompt` |
| Script + captions + shot list | same call | `campaign_copy` |
| Voice-over | OmniVoice on CPU (VoiceStudio's default engine) | `voiceover` |
| Music, captions, render | generated music bed + PIL/FFmpeg on CPU | `feature4_cpu_render` |

- Browser: `public.ad_reel_quote`, `public.ad_reel_request`, `public.ad_reels`
  (OWNER/EDITOR queue; any member lists). Worker (service role only):
  `ad_reel_pending/claim/progress/finish/report`.
- Credits are reserved for all steps when the reel is queued; each step is
  charged when it finishes; a failed or lost reel refunds every unfinished
  step. Caps: 1 open per shop, 5 per shop per day, 60 per day overall.
- Worker: `.github/workflows/retail-dev-ad-reel.yml` (every 5 min + manual),
  CPU runner, nothing about the retailer printed or uploaded as an artifact.
  Output `<shop>/renders/<request>.mp4`, served by the private-media gateway.
- Cost to us: only the script call (about INR 0.2-0.5 at the 95 INR/USD floor);
  GitHub-hosted runners are free for this public repository.
- Licences: OmniVoice weights are CC-BY-NC. Owner allowed them for the
  pilot/testing only; swap to a commercial voice model before paid launch.
  Music is generated from scratch by `scripts/ops/ad_reel_make.py`.
- Not yet: Pexels stock clips (no Pexels API key exists), GPU motion shots
  (F5, ~INR 7 per second), cloned owner voice, face try-on.
- Photos: any of the shop's own uploads (owned, CC0, royalty-free or
  commercial licence) can start an ad reel; generated posters cannot.
- DEV checks: `retail-dev-ad-reel-walkthrough-once.yml` (the page's API calls,
  plus shop B denial) and `retail-dev-ad-reel-ui-walkthrough-once.yml` (a real
  browser clicks through the live website; the scheduled worker makes the reel).
- First live reel 2026-12-05: 30.0 s, 1080x1920, ~11 min from button to
  download, 39 credits, INR 0.07 model cost. The DEV GPT-4.1 mini deployment
  was raised from 1K to 10K tokens/min (pay-per-token, no idle cost) because one
  script request did not fit in 1K.
