# Feature #2 Creative Plan v1 — one structured output for F3, F4, F5 and F7

2026-12-01. Source module: `ai-agents/src/ai_agents/feature2_creative_plan.py`. Tests: `tests/ai/test_feature2_creative_plan.py`.

## What it is

`build_creative_plan(campaign=..., day_id=..., retailer=...)` turns one saved DRAFT campaign day (the canonical v1 object from `schemas.validate_campaign`, read by the server with the retailer JWT) plus a server-verified retailer context into a single versioned, SHA-256-bound plan (`retailgrowth.feature2.creative_plan.v1`):

| Section | Contents |
|---|---|
| `strategy` | objective, audience (with city), angle, key message, CTA, channels, posting date |
| `script` | hook, beats, CTA line, saved Instagram caption, LinkedIn post, hashtags |
| `voiceover` | per-scene timed narration text (max 2.5 words/second), full text; voice not selected, synthesis not approved |
| `captions` | contiguous timed cues (max 6 words / 42 chars) covering 0–30 000 ms |
| `storyboard` | the saved scenes unchanged (timing, asset, overlay) plus shot type, camera movement, transition, animation |
| `music` | mood/energy/tempo brief, optional review-only discovery passed in from `recommend_audio` (caller-computed); never a selected or attached track |
| `poster` | headline, CTA, offer text only from `retailer.verified_offer`, visual brief, template, format |
| `motion` | 5-second shots with camera, lighting, environment, two-part choreography, negatives, shot linkage |
| `editing` | keep narration and captions, max silence trim, B-roll windows at scene boundaries |
| `review` | always `DRAFT`, `can_publish=false`, `can_submit_provider=false`, `gpu_enabled=false`, 0 paid calls |

Deterministic, offline, zero cost. No prices, discounts or claims are invented. Any edit changes `plan_sha256` and `validate_creative_plan` rejects the plan.

## Downstream projections (each tested against the real consumer)

| Consumer | Function | Real validator exercised in tests |
|---|---|---|
| F3 Poster Studio | `to_feature3_poster_brief(plan, approved_plan_sha256, approved_version)` | `poster-engine/content_bridge_v2.compose_approved_content` |
| F4 Video Studio | `to_feature4_render_source(plan, campaign)` | `azure-functions/campaign-api/feature2_saved_campaign_proposal.saved_campaign_creative_proposal`; refuses a day edited after planning |
| F5 Motion | `to_feature5_motion_directions(plan, approved_reference)` | `feature5_motion.wan22_motion_adapter.compile_motion_direction` (compile only, GPU off) |
| F7 Editing | `to_feature7_review_inputs(plan)` | supplies `creative_plan_sha256` + `expected_script` for `feature2_voice_quality.review_signed_audio_transcript` |

F3 and F5 projections require the server's approval of the exact plan hash (F3) or F3's approved reference facts (F5). Authorization, membership, rights and review records stay with the calling server.

## Not in this change (deliberate)

- No new HTTP route or Functions package member: the Y1 release pins an exact 38-route package and `scripts/deploy/package.py` uses an explicit module allowlist. Exposing the plan over HTTP and persisting approved revisions is a follow-up that must be coordinated with the Y1 owner.
- No database migration, deployment, paid model call or GPU use.
- Status: implementation complete, offline CI only. Not hosted, not accepted end to end.

## App panel (added 2026-12-01, off by default)

`frontend/src/features/campaigns/CreativePlanPanel.jsx` shows the plan for the selected saved day in the campaign editor (strategy, voiceover script, scenes, captions, music brief, poster). It appears only when `VITE_FEATURE2_CREATIVE_PLAN_ENABLED=true`, is disabled while the day has unsaved edits, and refuses a plan for another shop, campaign or day, or one that is not a review-only DRAFT. It calls `GET /api/campaigns/{campaign_id}/days/{day_id}/creative-plan`, which is held until the Y1 file freeze lifts. Until then the server answers 404 and the panel stays hidden in hosted builds.

Tests: `tests/frontend/feature2-creative-plan.test.mjs` and three mocked Playwright journeys in `frontend/e2e/campaign-journey.spec.mjs` against a real builder-generated fixture (`frontend/e2e/fixtures/feature2-creative-plan.json`, kept in sync by a Python test).

The music step now takes `recommend_audio` output from the caller instead of importing the recommender, so the HTTP route adds only one module to the 120-member Functions package.
