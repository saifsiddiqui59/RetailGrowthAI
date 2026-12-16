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

Follow-up to merged PR #1430. Choose the story mode before entering a brief. The previous Cartoon story label is now Custom Story (AI Creative Director), retaining the database-supported `cartoon_story` value and existing CPU story pipeline. Custom stories accept up to 2,000 characters, use zero uploaded photos and end on the final scene with no retail branding. The AI chooses from up to nine actor slots; it invents the character names, ages, roles, appearances and voices, and keeps the used cast consistent across scenes. Classroom and village backgrounds and school uniforms support educational stories, including a story narrated within another story.

The automatic-cast writer follows the user's plot, genre and ending rather than forcing comedy, romance or a happy ending. Legacy non-auto-cast writer behavior is retained. Product video modes still require owned photos. Hindi dialogue, bounded CPU 2D animation and the existing user approval, credits, tenant authorization, private output and no-GPU boundaries remain.

**Release gate:** the new `supabase/candidates/long_video_standalone_20261211.sql` is a separate protected DEV candidate, not an already applied migration. The frontend checks the read-only authenticated capability RPC before allowing a zero-photo request. Deploy the updated worker before enabling the database capability; review the sensitive shared schema, claim, and credit reservation changes and rehearse `tests/security/long_video_standalone_negative.sql` on disposable local Supabase. Do not apply directly to hosted DEV or PROD, bypass protection, or alter historical applied bundles. Verify the exact release SHA, backup, migration history, tenant/ACL/credit behavior and authorized photo-free end-to-end render before marking DONE. Existing approved photo-backed story scripts are rendered without a shop card by the updated worker; retail product outputs remain unchanged.

### DEV release wiring (PR #1431)
The standalone candidate is now a separate versioned stage in the existing automatic DEV release. It runs its own disposable SQL rehearsal, exact-main 4/4 CI and worker build/deploy verification, then verifies a fresh backup reference and migration history inside the protected DEV path. The earlier disposable run 48643642722 recorded LONG_VIDEO_STANDALONE_NEGATIVE_PASS and LONG_VIDEO_STORY_NEGATIVE_PASS; this is not hosted activation evidence. New release wiring requires its own exact-head CI. No direct hosted writes were made. If the exact-main CPU worker deployment is missing/failed, the migration refuses to activate and the frontend capability remains false. Reconcile the worker release before retrying the existing protected release; do not bypass gates. Hosted authorized script-to-private-MP4 testing remains required.


## Live progress and readiness notifications (2026-12-11)

Owner requested live script/video progress for Custom Story and product Long Video. The shared JobProgress component displays measured current-stage completion, completed scene/part or voice-line counts, actual encoded-input animation frame counts, estimated script coverage and measured-rate remaining-stage ETA, last worker update, elapsed/waiting time, and automatic reconnect/polling. No elapsed-time-generated percentages. Product animation reports finished parts, story animation reports frames. Story final stream checks verify audio/video presence (not artistic quality). All jobs remain durable and run independently of the page; retry pre-fills the original request and requires a new explicit submission/approval. The workspace banner polls only the latest authorized shop's recent terminal result, deduplicated for the current session; no external push/email delivery, no new paid infrastructure. Existing terminal statuses and billing/refund/lease rules are unchanged.

Release: additive `supabase/candidates/long_video_progress_20261211.sql` and its protected exact-main stage after standalone story. Service-role write RPC checks the active job lease and phase; browser read RPCs validate current tenant membership; private table RLS and deny direct grants. Old workers/older schemas continue processing without telemetry. The source and disposable tests require full CI, review, merge and protected DEV activation; actual authenticated UI/video acceptance remains pending. GPU stays OFF; no PROD/WineShopPOS changes. This is reusable UI infrastructure, not rollout into all seven features yet.

## Live job progress — 2026-12-11

Reusable JobProgress projection and responsive status panel, initially connected to Long Video. Reports real scene/part completion, per-scene review, synthesized lines, animation frames (product videos use completed parts), assembly, output stream checking and private upload. Script minutes are explicitly approximate coverage, rendered minutes come from the worker timeline. Current-stage ETA is computed from two actual samples and omitted when unknown; 100% overall is reserved for terminal success. Polls every 10 seconds with reconnect and stale-update warnings. Existing retry is manual, with prefilled brief/options; never auto-resubmit an uncertain request. Authenticated workspace completion banner reads bounded recent tenant events, dismissible per browser session, available while navigating other app pages; no OS push delivery while app is closed. No new compute, GPU or model calls. Reusable component does not imply the other six features are already instrumented.

Progress telemetry is a new additive private table and three narrowly granted RPCs. The service worker reports only against the current job lease; the browser must prove current tenant membership. No progress report mutates job state, credits or lease lifetime. Reporting is throttled and best effort, with safe fallback before migration or on transport failure. Older running workers cannot report detailed metrics retroactively. Protected DEV release version 20261211100000 follows the standalone story release; exact-main CI, disposable negative tests, worker deployment, verified backup and migration-history/ACL checks remain required. Source tests and actual signed browser/worker acceptance are separate. Canonical docs/acceptance receipts only after verified integration.


## Narrative V2 quality upgrade — 2026-12-11

The owner's DEV six-minute school story audit identified a missing causal chain (a habitual liar's own lies must lead to loss of trust and a concrete consequence), repeated apologies, forced jokes, inconsistent role/appearance, and setting transitions not representable by the renderer. Prior script remains intact. Do not copy private retailer dialogue into tests/logs.

Custom Story now uses Creative Director V2's narrative reviewer (`creative_director_v2.review_story_quality`), not the product-photo plan. The story architect extracts mandatory plot events and a story bible; the outline must map every event in order, use explicit original character designs and allocate exactly the requested planned seconds. The screenplay writer sees previous/next scene context and uses natural, short Hindi turns rather than a fixed shot quota; a separate dialogue editor improves each scene. A full-story review checks plot fidelity, causality, continuity, dialogue, characters, pacing and renderability against the original premise and actual beats. Every required event needs exact evidence in its assigned scene. Deterministic duplicate/silent-action/pacing/serious-sound checks also gate acceptance. One repair round (up to four affected scenes) followed by a second full review; failure saves an error rather than a new READY draft. Earlier script survives failed rewrite. Legacy non-auto-cast CLI path and product V2 remain unchanged.

The review document carries scores, event-to-scene coverage, planned and estimated seconds and repair count. UI labels AI assessment rather than guaranteed publishing quality; edits invalidate the displayed review. An explicit user-triggered rewrite is offered for earlier drafts; no automatic paid regeneration. Script progress reports measured scene completion and planned duration coverage while global review stays indeterminate. Cost controls: max 36 successful logical calls, 48 actual transport sends, conservative per-request token-price reservation and per-draft estimated cost ceiling USD min(5,max(1.5,0.5+0.30*minutes)), including fallback/retry attempts; reconcile successful provider usage, retain reserve for uncertain failures. These are conservative internal limits, not a customer charge or provider billing guarantee. No new model service/GPU or schema required by writer changes. Existing CPU renderer remains bounded 2D sets/poses; prose actions unsupported by the rig cannot magically render. Estimated duration is not exact rendered runtime. Offline regression uses synthetic school story events and mocked model replies; actual generated dialogue and video require separately authorized DEV editorial acceptance. Progress PR #1432 must finish exact-main protected migration before merging this follow-up. GPU OFF, no PROD or WineShopPOS.


## Native Hindi, scoped revisions, draft history and rewrite clock — 2026-12-11

Reported DEV screenshot showed 612m waiting immediately after a rewrite. Live read-only DB evidence: original created_at 2026-12-10T21:19:16Z; rewrite enqueue updated_at 2026-12-11T07:31:27Z. The old queue clock used original creation. Corrected frontend queued clock uses current enqueue update, and additive protected migration corrects progress RPC queue and claimed timestamps. Removed unsupported promise of worker pickup within two minutes. Actual pickup was 07:39:56Z (8m29s); at 07:40:16Z active script reviewing scene 1/5. Do not requeue or duplicate this job. Timer cadence and actual Azure cold-start/pickup latency are distinct; no confirmed root cause for the 8m29s actual delay.

Native Hindi instructions and V2 whole-story rubric now explicitly reject translation-like wording, incoherent responses, wrong grammar/gender/number, stiff phrasing and unsupported idioms; use natural speech per character. Scoped Hindi-only revision rewrites spoken lines while preserving all prior non-dialogue fields; selected-scene regeneration preserves other parts and the cast. Both use original premise, event mapping and whole-story quality gate; if unrelated defects prevent acceptance, preserve prior script and report rejection rather than silently change the rest. These use an existing explicit rewrite request and the same budget/three-rewrite limit. Whole-story rewrite remains available. No extra paid test or video initiated.

Protected draft controls migration adds soft discard for QUEUED/READY/FAILED unapproved drafts, membership+row lock checks and persistent filtered list/events/progress. No hard deletion, no quota reset or approved media mutation, no cancelling in-flight provider calls. WRITING/APPROVED not discardable. Prior script versions captured on changed script only, max ten, read-only tenant authorized history. Before release history cannot reconstruct earlier overwritten drafts. Frontend capability check gates new actions; discard requires confirmation and opens fresh composer. Release candidate, exact-main workflow, auto-release stage, offline tests and disposable SQL isolation/clock/history/discard assertions are prepared. No protected gates bypassed; hosted deployment/acceptance pending until exact-head and main CI plus protected release succeed. GPU OFF; PROD/WineShopPOS untouched.


### Failed rewrite presentation — 2026-12-11
A failed rewrite retains the earlier script in READY with an error_code. The progress view must report the latest attempt as failed, without a 100% bar or successful review checklist. Earlier draft remains editable and discardable. The screenshot confirms deployed discard control; actual quality rejection reason is not retained beyond the coarse worker error code, which also covers some planning/budget failures. No automatic resubmission or extra credits/model calls. Hosted UI acceptance pending.

The follow-up extends the same PR with fixed, allowlisted story failure categories using the existing lease-fenced error_code: planning, reviewer output, plot/causality, dialogue, continuity, characters, pacing, renderability, budget, provider, scoped edit and malformed scenes. No new schema or prompt/dialogue persisted to public logs. Final review logs bounded scores/counts/categories only. For the prior generic rejection no precise historical reason can be reconstructed from the saved code. One bounded repair pass now selects up to six affected scenes (rather than aborting on more than four), retaining exact evidence and 85/100 thresholds, all original request/token/cost ceilings and a second whole-story review. Old draft remains unchanged if rejection persists. UI explains the latest attempt and saved draft separately. Tests are synthetic; actual model quality not established. No job submitted, GPU/PROD/WineShopPOS untouched.

## Fair review gate, stronger plot model, three review rounds — 2026-12-12

Owner report: a rewrite failed with "did not pass quality review" and no reason, and stories read weak.

Root causes found:
- The draft that failed ran at 13:49 UTC on 2026-12-11, before #1435 (specific failure categories) was deployed at 14:42 UTC, so only the generic `STORY_QUALITY_REJECTED` was stored.
- The review gate failed a story on **any** reviewer note, even a style nit, and on any deterministic note (one line over 15 words, one scene a little long). With one repair round, almost every story failed.
- Every pass (plot, outline, dialogue, review) ran on GPT-5.4 mini at low reasoning.
- No `long_video_revise` request reached the database on 2026-12-12: the "Rewrite script" button is disabled until the box has text, with no hint saying so.

Changes:
- Reviewer notes carry `severity` (`blocker` / `minor`); an unlabelled note counts as a blocker. A story passes with all events evidenced, all scores >= 80 (`STORY_PASS_SCORE`) and no blocker.
- Event quotes match after removing spaces and punctuation, also across consecutive lines of the same scene (still at least 8 characters, still in the assigned scene).
- `tidy_scenes` fixes mechanical defects in code before review: lines over 15 words are split into turns, comic sounds leave serious beats, empty silent shots are dropped. Those checks are now `minor`.
- Up to 3 review rounds (owner rule: at most 3 attempts), with scene repairs between rounds while the call budget allows (44 calls, same USD cap).
- If the last review still fails but every event is shown and every score is >= 70, the story is saved with `quality.needs_check` and up to 8 reviewer notes; the page shows them. Otherwise the earlier draft stays and the specific category is shown.
- `RGAI_STORY_PLAN_DEPLOYMENT` (worker setting, `rgai-cd-gpt-5-2`) answers the architect, outline and review passes; scene dialogue stays on the director model. If the plan model fails, the writer model answers.
- The budget prices dashed deployment names (`rgai-cd-gpt-5-4-mini`) at their model price instead of the top price.
- The page explains why "Rewrite script" cannot be tapped (empty box or no rewrites left).

## Character sheets, plot check, child/older voices, Auto and Manual — 2026-12-12

Owner: "add it and we need child and other voices as well ... selection should be automatic and only when we say manual then we should have this customisation".

- **Character sheet** per character (`cast[slot].sheet`: personality, want, flaw, speech, arc; short English, 160 chars each). The outline pass (GPT-5.2) writes it; every scene writer, the Hindi editor and the reviewer see it in the cast line (`cast_line`).
- **Voice types** (`appearance.voice_type`): boy, girl, teen_boy, teen_girl, man, man_deep, woman, woman_warm, old_man, old_woman. Default from age + gender; a type that does not match the gender is replaced. `story_render.voice_plan` maps each to a Kokoro Hindi voice + pitch + tempo (CPU, no download) and nudges characters who share a type by +-1-2 semitones so no two sound the same.
- **Plot check** (`PLOT_EDITOR`, GPT-5.2, one call): before any dialogue, a senior editor checks causality, earned change, distinct scenes and payoff; it may rewrite scene summaries and character sheets (structure, sets, casts, events and timing stay fixed). Notes are kept in `quality.plot_check` (Auto) or `plan.plot_check` (Manual).
- **Automatic** (default): all of the above happens without stopping.
- **Manual** (`options.control = "manual"`, shown when `long_video_manual_available()` exists): the worker saves a plan (`script.stage = "plan"`: cast with sheets and voices, scenes with plot summaries, no dialogue). The page lets the retailer edit names, roles, sheet fields, voices and scene plots (`long_video_plan_save` stores `script.plan_edits`; the worker re-validates every field) and tap **Write the dialogue** (`long_video_write_dialogue`: queues `DIALOGUE_FROM_PLAN`, does not use a rewrite). A plan cannot be approved as a video (`long_video_approve` refuses `stage = plan`).
- DB stage `long_video_manual_plan` v20261212060000 (candidate `supabase/candidates/long_video_manual_plan_20261212.sql`, negative test `tests/security/long_video_manual_plan_negative.sql`), released by the automatic DEV release after the worker deploy.
- Cost: about INR 5-10 more per script (one plot check call on GPT-5.2).

## Simple page layout and drafts (2026-12-13)

- The form has three steps: 1 what to make (story or product video), 2 the story idea or photos plus one line and the length, 3 Automatic (default) or Manual.
- Automatic sends only the video type (`autoOptions`); the director picks audience, mood, look, characters and voices. Audience, mood, look, language, voice, extras and notes appear only under Manual; a story in Manual also asks for the plot first (`control: manual`) when the DB supports it.
- The unfinished form autosaves per business in this browser (`rg-long-video-draft:<shop>`, validated on load) and is cleared after a successful submit. "Save as draft" saves on demand; "Start empty" clears it. Nothing reaches the server before "Write my script".
- Scoped tools (Hindi only, redo one scene, older versions) and review scores sit in collapsed sections.

## Cancel (2026-12-13)

- Everything runs on the server: closing the app never stops or loses a script or video in progress. The page says so while work runs.
- **Cancel** (RPC `long_video_cancel`, OWNER/EDITOR) stops what is running. A first script is dropped and the idea goes back into the form. A rewrite or "write the dialogue" step keeps the earlier script, and the rewrite is not counted. A video being made is closed as `CANCELLED_BY_USER` (every credit step not yet charged is refunded by `ad_reel_refund_open`), and the long video goes back to READY so it can be approved again.
- The worker stops early. When a progress report is refused, it asks `long_video_job_cancelled` (service role). If the answer is yes, it exits with code 75 (`JobCancelled`), so it makes no more AI calls and uses no more CPU. If the server refuses the reel's finish call, the worker does not crash.
- DB stage `long_video_cancel` v20261213220000 (`scripts/deploy/long_video_cancel_dev_release.py`, negative test `tests/security/long_video_cancel_negative.sql`).

## Finished stories are kept; worker status lines are traced (2026-12-14)

- OWNER 2026-12-14: never throw away a finished story. After the review rounds, a story the editor still rejects is saved with `quality.needs_check` and `quality.review_failed` (the failure category), plus the editor's notes. The page says "Your story is ready, but the editor has doubts". Only an unusable review (`STORY_QUALITY_REVIEW_INVALID`) or a writing error still fails a draft.
- The ad reel worker's Container Apps environment keeps no console logs. The worker therefore sends its status lines (an allow-list in `long_video_log_filter.py`: counts, scores, codes, never story text) to the existing App Insights / `rgai-dev-law` (cap 0.15 GB/day) through `worker_trace.py`. The App Insights connection string comes from the Y1 app settings at release and is stored as job secret `appinsights`.
- To read them, dispatch `retail-dev-long-video-log-read.yml` on main (read only).

## Narrator-led story writer and free video fixes (2026-12-14)
Owner review of a rendered school story against a top Hindi kids' channel
(narrator ~60% of lines, short lines, rule of three, moral once at the end) and
the cost of three review rounds (about INR 40-70 per draft).

- Automatic cartoon stories now use `write_narrator_story` in
  `scripts/ops/creative_director_story.py`: ONE call on the story plan model
  (GPT-5.2) returns characters, narrator voice, refrain, moral and every
  scene's shots. A second call happens only when the first reply is unusable
  (`MAX_NARRATOR_CALLS = 2`). Estimated cost about INR 5-15 per script by length.
- Checks after the call are code only (`narrator_checks`): narrator share
  40-70%, refrain three times, moral as the last narrator line (added from the
  reply's `moral` if missing), length estimate, speaking characters. They leave
  notes (`quality.needs_check`), they never call the model again.
- `speaker: "narrator"` is a voice-only storyteller: own Kokoro voice
  (`narrator.voice_type`, planned apart from the cast), no lip-sync, subtitle
  without a name in warm yellow. Rewrites: a plain rewrite shows the writer the
  earlier draft; "Hindi only" and "this scene" rewrites of a narrator story are
  one call each (`revise_narrator_story`).
- Manual mode (plan first) and `RGAI_STORY_WRITER=v2` keep Narrative V2.
- Renderer (all stories, CPU, free): silent shot max 3 s and silent run max 4 s,
  ~0.25 s between lines, "मैम" spoken as "मैडम" (subtitle unchanged), "Name — line"
  subtitles, no chapter cards (`RGAI_STORY_CHAPTERS=1` brings them back), only the
  first shot of a scene is wide: speakers get medium shots, narrator lines show a
  two-shot, and classroom/village actors stand closer together.

## 100-character library and cast preflight — 2026-12-16 (source proposal)

- Reusable, original, globally non-tenant-specific character metadata is in `frontend/src/features/longvideo/character-catalog.mjs`: 100 stable profiles (76 human, 8 cat, 16 other animals), English/Hindi names, role, age, visual continuity description, personality and proposed voice type. Retains all 12 existing art manifest IDs from #1445. Actor slots remain separate identities; current story limit remains nine concurrent cast slots, not 100 per story.
- Asset state is separate from metadata. Raju sheet and face are partial candidates with private Blob readback receipt #49641972988; poses missing; no custom rig is accepted or connected. Other profiles are planned artwork. The two uploaded backgrounds remain preview-only, not character assets. No access token, signed URL, private shop data or Blob key is exposed to the browser.
- A searchable profile library appears before script generation on the Cartoon story form. A cast availability report appears for Manual plan (before dialogue) and Automatic/final script (before existing render approval). Exact normalized name/alias matches are advisory, not identity or rig approval. Generic human/cat rig support is distinguished from exact painted puppet support; unknown/other animal species are reported unverified. No auto substitution, paid call, API/schema or credit gate change. The report is a static evidence snapshot, not a live Azure probe and not a server authorization gate.
- Next: introduce a reviewed shared catalog contract and server-side asset registry/preflight with immutable hashes and rig acceptance receipts; bind approved character IDs to the writer's slot mapping, show missing assets and alternatives before rendering, and consume approved custom rigs in the worker. Preserve original plot, user cast, shop isolation, private storage, CPU-only cost guard and approval. Generate and validate missing art in small consistent batches: 76 people × 3 sheets + 24 cats/animals × 2 sheets = 276 planned character PNGs, 2 verified candidates already stored, 274 still missing under this proposal. The renderer currently supports human and cat only; other animals require new rigs. Do not claim 100 playable characters or hosted deployment.
- Tests: `tests/frontend/story-character-availability.test.mjs` covers exact count, unique IDs, Hindi/English matching, original IDs, Raju partial proof, slot/identity separation and fail-closed availability. Full CI and hosted UX verification are pending. No GPU, new storage account, deployment, WineShopPOS or PR #1445 art edits.
