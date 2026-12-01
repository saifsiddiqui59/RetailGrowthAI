# F7 consumes the Feature2 creative plan editing rules (2026-12-01)

`feature2_plan_constraints.mjs` takes the server-side output of Feature2
`to_feature7_review_inputs(plan)` (PR #1267) and narrows F7's existing
review-only advisories to the plan:

- **Silence trim:** each word-timed pause removal from `suggestGapCuts` is capped at
  `max_silence_trim_ms` (600 ms in plan v1), centred in the pause. A removal that would
  cross a planned voiceover segment (scene) boundary is dropped. Spoken words are never
  inside a removal (already guaranteed upstream; re-asserted in tests).
- **B-roll:** cues from `suggestOwnedCutaways` are kept only when they start inside a
  planned `broll_windows` entry, one per window, clipped to the window, forced to
  `inset` with original audio and captions preserved.
- **Caption preservation:** the plan's caption cues and B-roll windows are re-timed onto
  the trimmed timeline. Cues squeezed under 200 ms are flagged `needs_review`, never removed.
- Fails closed on a foreign shop or campaign, unknown or missing fields, a bad plan hash,
  preserve flags not true, an out-of-range trim, overlapping windows, footage shorter
  than the plan, an executable cue, or a gap preview of different footage.

Plan times are on the rendered reel timeline, so this applies to footage that follows the
plan (a Feature4 render of that plan). Output stays advisory: not approved, not
Feature4-executable, no network, model or credit calls.

Reading taken: `max_silence_trim_ms` is the most removed from any one pause (the plan doc
says only "max silence trim"). If Feature2 means something else, only the cap line changes.

Tests: `tests/media/test_feature7_feature2_plan_constraints.py` uses the real F2 builder
and the real F7 producers with synthetic word timings. No ASR or model inference.
Not wired into an HTTP route (Y1 file freeze) and not hosted-validated.
