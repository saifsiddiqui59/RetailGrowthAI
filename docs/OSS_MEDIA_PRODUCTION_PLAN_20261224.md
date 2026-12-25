# OSS media production qualification — 2026-12-24

Status: SOURCE CANDIDATE; upstream, adapter and synthetic composition qualification passed. Highlight ranking qualification pending.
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

## First real upstream acceptance — PASS (source lab only)
Run 51446042385, commit 1ef24bd7e9793dc84ddf52be4b6e8ac8423a34d7: both jobs succeeded. Kajiyama two-second 1080x1920 24fps H264/AAC edit in 8.035s; audio 438.75 and 878.75 Hz in correct order; 43,474 bytes; SHA256 48bfb4d18c7b72c099da9c6b0b9c519160483d29bc4158e141789e2ae988d5e6. Earshot 0.8s WAV in 3.615s; 230,444 bytes, peak PCM16 15994; SHA256 bee3a125118e1d2eacefb8c3650134465415fa7e2968ccf5b895be8f8aa6f108. Both actual upstream engines ran, no Azure or model calls. This is synthetic evidence, not production or realistic story quality. Follow-up source adapters are disabled by default; F7 projection uses the actual existing approval compiler, no final render replacement. Second run pending at commit. Earshot dependencies still not hash-locked. No claim of completed hosted integration or exact-head mandatory Part 1 CI.

## 2026-12-25 — Adapter evidence and free-only handoff
Run 51447160784 at ee7d7fc213eb5499540171131dfa50b6b4019dfc: 2/2 jobs and 8/8 contract tests passed; actual Kajiyama adapter 7.81s, Earshot adapter 3.175s, same output SHA values as first run. Owner explicitly excludes commercial Higgsfield; deny unknown/paid engines, no automatic fallback, no paid compute. Free route policy is lab-only; existing deployment/provider code untouched. Added independently reviewed WAV digest/draft/snapshot binding using existing F4 compiler, real synthetic Earshot-to-HyperFrames qualification and negative tests. Candidate pending third run; no DB writes, hosted approval, deployment, main merge or commercial rights certification. Production still requires transitive license/dependency review, immutable asset registration, claim fences, exact mandatory CI and two-tenant hosted acceptance. Proposed canonical PROJECT_STATE/NEXT_TASK/DECISIONS/WORK_LOG append after review.

Run 51678347979: Kajiyama job failed during added SFX test fixture setup; approved brand requires explicit logo_asset_id (None for no logo). Fixed fixture and assert equivalent numeric HTML start value without altering compiler/rights gates. Other jobs not yet verified at this checkpoint; rerun uses unchanged acceptance thresholds.

## 2026-12-25 — Composed audio acceptance and Feature 7 highlight batch
Run 51678460491 on 75c38e4e8d730acb72c4b664fd140bd2de420f54 passed 3/3 jobs, 19/19 contract tests. Actual 15s 540x960 H264/AAC HyperFrames output (616873 bytes); decoded RMS before/after cue 0, during cue 329.619 PCM16. Kajiyama 9.058s and Earshot 2.561s, identical fixture output hashes to earlier runs. This is synthetic proof only. Added source-private highlight advisory reusing existing grant/hash preflight, signed ASR, FFmpeg audio/visual/scene detection. Whole word boundaries, disjoint bounded candidates, transparent pacing/activity scores, no virality or emotion inference, no automated cut or publish. New tests use synthetic word timings and actual FFmpeg media; no model calls. Next: verify run, bind independently reviewed candidate to preview executor, then hosted rights/approval/lease integration after separate authorization. No Higgsfield, paid fallback, GPU, cloud deployment or main changes.
