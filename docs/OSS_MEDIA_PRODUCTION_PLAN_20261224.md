# OSS media production qualification — 2026-12-24

Status: SOURCE CANDIDATE; first actual upstream qualification pending GitHub runner result.
Baseline main: b66e339ed95b8c8e35ec2201d3f7a035ea39b96a. Owner authorized standard public GitHub CPU runners for source development; Azure/GPU/paid APIs, automatic deployment and schedules remain out of scope. No main merge.

## Plan and acceptance gates
1. Actual pinned Kajiyama/FFmpeg and Earshot CPU runtime: two independent synthetic fixture jobs. Verify portrait dimensions, codecs, duration, original audio and order; verify non-silent unclipped WAV. No artifacts uploaded, no secrets or environments, no ID token.
2. On actual successful engine results, reuse existing F4/F7 rights- and approval-bound adapters; source clips only, no replacement of HyperFrames or existing credit/lease handling. Include failure tests, tenant isolation, output provenance, no duplicate charges. Earshot generated assets require per-source license review and private storage registration before approved scene SFX.
3. Original animation templates compatible with HyperFrames; no CC-BY-NC Lemo docs/prompts. VideoLingo Apache-2.0 candidate, align subtitles, review translations, TTS opt-in only. No model or provider calls in this batch.
4. OpenHiggsfield workflows require model/node license and VRAM verification; interactive free Colab only. Operator Clipper GPL and OpenMontage AGPL architectural references only. Remotion deferred until commercial eligibility reviewed. Keep current renderer.
5. After independent workflow/security/feature review, draft feature PR, exact-head mandatory four CI checks and review; main merge separately gated because existing auto-release can contact DEV. Hosted two-tenant acceptance and cost/quality sign-off remain required for production.

Pinned public upstream: kajisho5/video-editing-skill 4512dbf5c904402354ef396b39233f12cdb8678a (MIT); kajisho5/ffmpeg-skill 6e452fe4f3f1d15787a02c061e4a7736bf1fa2b6 (MIT); Leonxlnx/earshot 613c86743cc912c1dbbbf7a8c54ac472184b5b05 (MIT). Earshot transitive pip dependencies not yet fully hash-locked; runtime install on disposable runner only. No third-party code copied into proprietary paths. No claim of production acceptance.

## Proposed canonical documentation receipts
- PROJECT_STATE: new lab-only real upstream qualification; existing feature readiness unchanged.
- NEXT_TASK: inspect exact lab head run and fix actual failures, then integrate approved source and SFX adapters.
- DECISIONS: standard public runner one-shot CPU only; isolated lab branch avoids known main release and ordinary CI chain; retain licensing and review gates.
- WORK_LOG: record commit and exact workflow results after observation; no simulated pass as hosted proof.

This branch's workflow is a review candidate, not a release workflow. No workflow permissions beyond read; no secrets, schedules, or paid runners. Existing workflows are unchanged. Canonical updates proposed for coordinator review.
