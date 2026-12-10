# Long video — automatic casting and submit feedback (2026-12-10)

## Source checkpoint
Owner reported the mobile “Write my script (free)” control not working and asked to remove manual character selection. On main the button silently required an accessible shop, a selected uploaded photo, a 3-character brief, an available API and at least two manually selected story characters. The UI displayed RPC errors only at the bottom, and a confirmed draft could remain visually unchanged until the history fetch. The specific hosted failure is not yet reproduced.

- Automatically select three supported characters from brief keywords, audience and mood, with default cast fallback. This is a deterministic no-extra-model-call policy, not model inference; the existing director writes the dialogue. Preserve explicit valid cast in the API for compatibility, Hindi story mode, existing DB RPC contract and retailer approval before render.
- Remove character checkboxes and the manual cast gate; show actionable input prerequisites near the script button, submission loading, immediate confirmed queued state, history refresh and mapped unavailable/session/network errors. Block duplicate clicks while the request is in flight or a confirmed script is pending.
- Regression tests in tests/frontend/long-video-api.test.mjs cover supported automatic casts, payload, blockers and mapped errors.

## Acceptance / next task
1. Exact-head frontend tests, build and existing CI; inspect actual results.
2. Authenticated DEV mobile/desktop browser: select one owned photo and enter a brief, choose cartoon story, submit once, verify returned draft UUID and QUEUED -> WRITING -> READY; review cast and script. Verify missing inputs, stale session, missing RPC, network failure and refresh. Do not automatically replay uncertain POSTs.
3. Verify deployed long_video_draft/long_videos RPCs and script worker if the symptom persists; distinguish a frontend failure from queued worker unavailability. No live login, worker health or hosted failure cause verified in this source checkpoint.
4. Release through normal reviewed DEV frontend deployment; preserve approval-before-render, trial/credit checks and tenant scopes. No hosted DB, worker, paid inference, GPU, PROD or WineShopPOS changes.
5. After accepted integration, update canonical PROJECT_STATE/NEXT_TASK/WORK_LOG/DECISIONS in a separate reviewed docs PR per feature self-merge policy.

## Expanded owner request: story-designed humans and cats
- The existing bounded outline request now returns character designs (name, role, species, hair, skin, outfit, color, accessory, voice); existing DB-approved actor IDs are compatibility slots, not fixed identities. New ordinary retail stories default to human designs, while explicit cat stories retain legacy fallback. The renderer accepts mixed casts.
- The approved script carries validated character appearance into the scene rig, CPU vector drawing, voice selection, and subtitle names. Older saved cat-only scripts still render. No new model call, provider, SQL migration, GPU or paid render is introduced by these source changes.
- CPU vector humans are customizable templates, not unconstrained text-to-image or photorealistic character generation. Human appearance remains consistent within a script. Existing cat shapes have wardrobe/accessory variation. The web UI uses three actor slots automatically; arbitrary cast size and additional species are future scope.
- DEV read-only diagnosis confirmed matching draft/list RPC signatures and authenticated execution grants. No long-video records created in the preceding 24 hours at the time of inspection; exact browser failure is still unverified. First CI failed due to the Bhalu ID mismatch (fluffy is canonical); corrected and added regression tests.
- Acceptance still requires exact-head CI, worker-image build (including human frame rendering), real authorized mobile browser draft submission and human/mixed render; do not label source changes as deployed.
