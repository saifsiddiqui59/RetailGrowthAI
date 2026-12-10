# Long video tab (owner request 2026-12-08)

Website page `/long-video` ("Long video" in the nav, behind `VITE_AD_REEL_ENABLED`).
CPU only: no GPU path exists on this page or in its database functions.

## Flow
1. The retailer picks the length on a **minutes slider (any whole minute, 1-15)**, 1-20 of the shop's own
   uploaded photos, one line, voice, and tick-box options: video type, audience, mood, style (Creative
   Director style library), language (English / Hinglish), captions, background music, notes.
2. **Write my script (free)** -> `long_video_draft` (OWNER/EDITOR, 10 a day per shop, 100 a day in all, one
   being written per shop). The ad reel worker (Azure job, woken by the 2-minute timer; `ad_reel_pending`
   now counts waiting scripts too) claims it (`long_video_claim`), the Creative Director v2 writes one
   script per 30-second part with the ticks as rules (`ad_reel_make.py draft`), and saves it
   (`long_video_save`) with the scene count per part.
3. The retailer reads it, **edits any spoken line or caption** (`long_video_edit`; 3-180 / 34 chars; the page
   keeps each 30-second part under 100 words) or **asks for a rewrite in their own words**
   (`long_video_revise`, 3 at most; the director gets the request and what each part said before; a failed
   rewrite keeps the earlier script).
4. **Looks good, make my video** -> `long_video_approve`: only now is an ad reel of that length queued
   through `ad_reel_request` (same credits reserved up front, caps, refunds, Azure Blob storage over 1
   minute). The worker reads the approved script with the reel's lease (`long_video_for_reel`),
   re-validates every part (`ad_reel_make.py parts-approved`) and renders it; unticked captions / music are
   honoured by the renderer.

## Release
DB stage `long_video` (`supabase/candidates/long_video_20261208.sql`, v20261208080000) via
`retail-dev-long-video-release.yml`, normally run by the automatic DEV release after green main CI.
Security rehearsal: `tests/security/long_video_negative.sql`. The worker image redeploys on push to main
(`retail-dev-ad-reel-azure-release.yml`) and tolerates a database without the stage.

## Cost (to us, INR, rate floor 95)
Script: director model ~INR 0.7 per call, ~2 calls per 30-second part, plus the worker's CPU time while it
waits -> about INR 3-4 per minute of video (a 15-minute script ~INR 50-60), each rewrite the same again.
Video: the ad reel's CPU render, ~20 min of the 4 vCPU job per minute of video -> about INR 14 per minute.

## Cartoon story (Hindi) type (owner 2026-12-08)

A seventh video type, **Cartoon story (Hindi)**, uses the Creative Director
story mode (`scripts/ops/creative_director_story.py`) instead of the product
script writer. Still CPU only: no GPU start path exists for it.

- **Ticks:** the retailer picks 2 to 9 characters from the fixed cast library
  (Sheru, Mishti, Chiku, Tiger, Kalu, Don, Bhalu, Aunty, Host), the audience
  and the mood. The dialogue is always Hindi in Devanagari, so the style,
  language, voice, caption and music ticks are hidden. About one scene per
  70 seconds (1 to 16 scenes).
- **Script first:** the story is saved as one part per scene with
  `kind: "story"` (schema `retailgrowthai.long_video_story.v1`); each beat is
  a line with `speaker`, `say` (empty for a silent beat), emotion, camera,
  action, fx and sfx. The app shows scene titles, speaker names and silent
  actions; the retailer edits any spoken line with the same `long_video_edit`
  RPC, or asks for a rewrite (up to 3).
- **Render:** after approval the worker (`ad_reel_job.story_reel`) runs
  `scripts/ops/story_video/story_render.py render`: every scene is
  re-validated by the story writer's own checks (a non-Hindi edit becomes a
  silent beat), Kokoro Hindi voices (CPU), cairo puppets, synthesised music
  and SFX, then a 4-second end card with the retailer's first photo and shop
  name. Over 1 minute it is stored in Azure Blob like any long reel.
- **Database:** stage `long_video_story` v20261208150000
  (`supabase/candidates/long_video_story_20261208.sql`) replaces only
  `long_video_options_ok` (type, cast, Hindi only for stories) and
  `long_video_save` (1 to 16 scenes for a story, `kind` must match).
- **Cost:** the story text costs us about INR 2 to 4 per scene (GPT text at
  the INR 95/USD floor); the render is CPU time on the existing worker.
  Credits are the same as any long video of that length.


## Custom Story (AI Creative Director) — 2026-12-11

Follow-up to merged PR #1430. The creation-mode selector is shown before the brief. The previous Cartoon story label is now Custom Story (AI Creative Director); it retains the database-supported `cartoon_story` value and existing CPU story pipeline. Users enter their own plot (up to 300 characters) and optional extra instructions (300 characters), then review the generated script and automatically designed human, cat or mixed cast before approval.

The automatic-cast writer now treats the requested plot, genre, character names and ending as authoritative rather than requiring comedy, romance or a happy ending. The same intent is carried into outline generation, scene writing and review. Legacy non-auto-cast writer behavior is retained. Existing age-appropriate-content and bounded renderer constraints remain. No new RPC, database migration, GPU, or additional model call is introduced.

Current limitations: Hindi animated dialogue; one owned photo is still required for the closing shop card by the existing server/render contract; the current frontend automatically allocates three actor slots. Standalone, unbranded, photo-free stories and other languages need separate contract work. Source changes require CI, normal DEV deployment and authenticated live validation before being described as live.
