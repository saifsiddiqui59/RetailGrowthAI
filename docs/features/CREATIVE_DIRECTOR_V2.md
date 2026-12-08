# Creative Director v2 (smart shot planner)

Owner request 2026-12-06: the Feature 2 Creative Director should plan a reel
like an ad agency, because reel quality and the prompts sent to the GPU depend
on it. v1 (`feature2_creative_plan`, schema `...creative_plan.v1`) stays as is
for the live campaign-day route; v2 is a new contract used by the one-click ad
reel and the GPU workers.

- Contract (pure, offline): `ai-agents/src/ai_agents/feature2_creative_plan_v2.py`,
  schema `retailgrowth.feature2.creative_plan.v2`, hashed DRAFT, never
  self-approves GPU or publishing. Not in the Functions ZIP (no Y1 route).
- Model calls: `scripts/ops/creative_director_v2.py` (reuses the ad reel
  maker's DEV GPT-4.1 mini transport and retry/backoff).
- Tests: `tests/ai/test_feature2_creative_plan_v2.py` (the ad reel projection
  is checked by the real `ad_reel_make.validate_script`).
- Real-model sample (test photo, no GPU, about INR 1-2):
  `retail-dev-creative-director-v2-once.yml`, confirm
  `YES-RGAI-DEV-DIRECTOR-V2-SAMPLE`.

## What a plan holds

1. **Brief**: garment facts read from the photo (type, colour, fabric, work,
   border, silhouette), audience, ad style, hook, key message, occasion, mood,
   music tempo (original music bed, no rights question), CTA.
2. **Shoot**: model (the shop's default consented model from My model via
   `self_model_refs` when it suits the garment, else an AI-made adult model
   from F3; none when GPU is not allowed), location per occasion / garment /
   city (festive home, mandap, garden, cafe, heritage courtyard, city street,
   studio) with one light and one colour grade for every shot.
3. **Storyboard**: 8-12 shots of 1.5-4 s adding up to the reel length, each
   with framing (wide, walk-in, mid, border close-up, macro, low angle, twirl,
   pallu, hero pose, end card), camera move, transition, music beat, voice
   line (voice may run over following silent shots) and on-screen text.
4. **Routing** per shot, with a fallback chain and the reason for any
   downgrade:

   | Source | Runs on | Used when |
   |---|---|---|
   | photo_move | CPU | always available |
   | poster_card | CPU | key message / end card (max 2 + end card) |
   | stock_video | CPU | mood cutaway only, needs a Pexels key on the server; else stock_image, else photo_move |
   | stock_image | CPU | Pexels still of the place / mood, never the product; same key |
   | ai_image | GPU | model wearing it / new angle; retailer ticked allow GPU |
   | ai_video | GPU (Wan) | only twirl / pallu / walk-in style motion; 2 s generated, slowed on CPU |

   Honest limit: without GPU, model and new-angle shots are camera moves on
   the photo and are labelled "limited".

   Owner 2026-12-06: the retailer gives a few photos, never one per shot. Every
   shot therefore carries `uses_retailer_photo`, `photo_index` (the director's
   choice, else photos in turn; part k of a long reel starts at photo k) and
   `source.why_not_retailer_photo` (needs a person wearing it, a new angle,
   real movement, the place/mood, a text card, or "no GPU/stock, so your photo
   is used"). `source.est_inr` prices each shot and `cost.by_source` totals
   shots, seconds and INR per source (GPU start-up is its own row).
   Photos that already show a person (`photos_show_model`) need no GPU for
   model shots.

   Long reels (1-15 min) are planned as 30-second parts (`options.part`,
   `parts_for`). Later parts reuse part 1's warm GPU session (`gpu_warm`,
   `gpu_seconds_left`): no second cold start, and never more than the 900 s
   one session allows.
5. **GPU prompts**: image prompt (F3 try-on) and Wan prompt per GPU shot: exact
   garment words, ONE slow movement, camera, light, place, garment lock, 16
   negatives. Linted in code, then checked against the photo by the model
   (`PROMPT_CHECK`); an unchecked or failed prompt drops its shot to CPU, so
   nothing unreviewed reaches the GPU (`gpu_ready`).
6. **One warm GPU session**: try-on images first, then Wan clips; the batch
   must fit one 900 s execution (cold start counted) and the per-reel cap
   (default INR 60). Steady T4 cost about $0.00043/s.
7. **Cost preview in INR** (today's rate, never below 95): planning calls,
   CPU render, stock (free), GPU session.
8. **Quality review after render**: model verdict vs the product photo
   (garment colour, pattern/border, shape, hands, face, identity, stray text,
   smooth motion) plus a CPU colour-drift guard. Failed GPU shot: redo once in
   the same warm session, then swap to its CPU fallback.
9. **No invented claims**: any price / discount / offer / stock wording is
   dropped unless it matches the server-verified offer.

## Projections

- `to_ad_reel_script(plan, bridge=None)`: the exact dict the one-click reel
  maker renders (`bridge` for a non-final 30 s part of a long reel).
- `to_feature3_jobs`: poster cards (CPU) and try-on images (GPU).
- `to_feature5_motion_jobs`: Wan jobs; refuses until every GPU prompt passed review.
- `to_feature4_timeline`, `to_feature7_review_inputs`, `preview_rows` (retailer table).

## Not done yet

- One-click ad reel uses v2 by default since 2026-12-06 (`write_script` ->
  `write_script_v2`; `RGAI_AD_REEL_DIRECTOR=v1` selects the old writer). Each
  30 s part is planned by v2 (parts after the first end on a spoken bridge);
  the plan is saved as `partNN.plan.json`. Only Wan motion runs on GPU there
  (the reel maker does not render try-on images yet). If v2 fails, the v1
  writer makes the script, so no reel is lost. The worker image copies the
  v2 files.
- Stock video needs a Pexels key (free) on the server; until then it degrades.
- The GPU identity step for My model (PuLID-FLUX / InfiniteYou) is not built;
  the plan already carries `model_ref` for it.

## Reel style library (2026-12-06)

The director picks one built-in look per reel (`brief.style`: key, name, why, chosen_by
director|rules, pace_kept). Library: `feature2_creative_plan_v2.STYLES` (when to use, shot
pace, allowed transitions, music mood/tempo). The CPU reel maker renders it from
`ad_reel_make.RENDER_STYLES`: transition length (0 = hard cut), longest hold before an extra
cut, colour grade (lookup tables), caption look, letterbox. Unknown/missing style = rules pick
(kids, bridal, festive, luxury, bold, street, everyday); scripts without a style keep the
original "classic" look. All CPU, no extra cost.

| Style | For | Pace | Transitions | Look |
|---|---|---|---|---|
| festive_glow | festivals, celebration wear | 2.5-3.5 s | crossfade 0.45 s | warm gold grade, maroon/gold captions |
| luxury_editorial | premium silk, designer | 3-4 s | slow crossfade 0.7 s | muted grade, text-only captions |
| bridal_cinematic | bridal, wedding | 3-4 s | crossfade 0.8 s | soft warm grade, letterbox |
| everyday_clean | daily wear, cotton | 2-3 s | short crossfade | natural grade, white pill captions |
| bold_sale | new arrivals, verified offer | 2-3 s, cuts every 2 s | hard cut | punchy saturation, big red captions |
| street_trend | denim, tees, polos | 2-3 s, cuts every 1.8 s | hard cut | contrast, black/lime captions |
| kids_playful | kidswear, birthdays | 2-3 s, cuts every 2.4 s | quick crossfade | bright, blue/yellow captions |

Phone photos are now rotated by their EXIF tag before planning and rendering.

## Director model (2026-12-06)

Side-by-side run 47659054248 (`retail-dev-director-model-compare-once.yml`, same CC0 photo, GPU and
CPU sample): GPT-5.4 mini gave complete, shot-fitting lines and a 10-shot story at ~INR 2 per plan
(~22 s); GPT-5.2 most accurate but ~2 min and ~INR 9; GPT-5.5 lines too long (~INR 10-14);
GPT-4.1 mini ~INR 0.6, generic. Reels now use `RGAI_DIRECTOR_DEPLOYMENT=rgai-cd-gpt-5-4-mini`
(Global Standard, pay per token, 50K TPM) set in the ad reel workflows; any failure falls back to
the Y1 GPT-4.1 mini deployment. Campaign text (F2 API) is unchanged. Cost is computed from the
model that answered (`ad_reel_make.MODEL_USD`). gpt-5.2 and gpt-5.5 deployments are kept (no idle
cost); switching is a one-line change of `RGAI_DIRECTOR_DEPLOYMENT`.

## Story mode (long cartoon scripts, 2026-12-08)

`scripts/ops/creative_director_story.py write --brief <brief.json> --out story.json --md story.md`
writes a multi-minute cartoon story (Hindi dialogue) for the CPU-only 2D renderer:
outline (one scene per ~70 s) -> one call per scene (14-20 shots of 3-5 s) -> senior
review per scene. All model output is checked against fixed sets, cameras, emotions,
fx, sfx and the cast library, so the renderer only sees what it can draw. Briefs live in
`scripts/ops/story_briefs/`. Run it with `retail-dev-director-story-once.yml`
(confirm `YES-RGAI-DEV-DIRECTOR-STORY`); cost is AI text only, about INR 2-4 per scene.
No GPU, no database, no retailer data.
