# F7 approved-edit execution for the F4 CPU worker (2026-12-01)

`video-engine/feature7/edit_execution.py` runs one fenced attempt per queue message
(queue name `retail-feature7-edit-render`):

claim → load server-held F4 draft and snapshot plus the approved F7 edit → compile with F4 `execute_approved_edit` → record dispatch → stage private sources → native CPU render → `verify_mp4` (H.264/AAC, 1080x1920, 24 fps, planned duration) → store private output at `{shop}/renders/{job}/{token}.mp4` and read it back → `feature7_worker_finish` (records the output in the final-output registry and settles credit).

The failure policy matches the credit SQL. A definitive failure **before** dispatch is `FAILED`, which is refundable. Any failure **after** dispatch is `UNKNOWN`, so the credit hold is retained for reconciliation. A failure that can't be recorded raises, and the job must not be retried blindly.

Wiring (F4 thread): `process_feature7_edit(shop_id, job_id, deps=...)`.
- `Feature7WorkerRpc(rpc)` supplies `claim`, `record_dispatch`, `finish` and `finish_error` over the new service-role RPCs (`public.feature7_worker_*`, in `feature7_final_output_registry_20261201.sql`). `review(shop, job, token)` returns the approved F7 review for the running attempt.
- The F4 worker supplies `load_approved_edit` (it returns `{draft, snapshot, approved_edits}` from the F4 plan bound to the review's `canonical_draft_sha256`), `stage_sources` and `store_output`.

Tests: `tests/media/test_feature7_edit_execution.py` uses the real F4 compile and the real `verify_mp4` on an FFmpeg-encoded file, with a fake renderer, DB and storage. `tests/security/feature7_credit_integration_negative.sql` covers the worker RPC fencing and privileges. No hosted call, model or GPU is used. The queue trigger and the job admission (outbox) are not wired yet.

## Admission and dispatch (follow-on)
- `public.feature7_request_edit_render(p_review)` (authenticated only): the reviewer of an APPROVED, still-current review requests the render. One credit is held through the existing coordinator. A replay returns the same job and its status. Other users, unapproved reviews and unknown reviews get null.
- `public.feature7_worker_pending(p_limit)` (service role only) lists QUEUED edit jobs. `enqueue_pending_feature7_edits(rpc, send)` turns them into `"<shop_id>:<job_id>"` queue messages, and `parse_queue_message` validates them in the queue trigger. Duplicates are harmless because claims are fenced.
- Still needed: the retailer-facing "Render approved edit" button in the F7 review UI (to be coordinated with the Y1 backend move) and the F4 worker timer and queue trigger.

## Worker contract for the F4 CPU worker (2026-12-01)

These live in the registry candidate. All are service-role only, and every function except `feature7_attach_review_draft` is fenced on the live attempt.

- `feature7_attach_review_draft(p_shop, p_review, p_draft text)`: the staging backend stores the exact F4 `draft_fingerprint` bytes (`build_feature7_review_view(...)["canonical_draft_text"]`).
  - Accepted only while the review is PENDING, and only if `sha256(p_draft)` equals `canonical_draft_sha256`. It is write-once.
  - `feature7_request_edit_render` refuses a review that has no attached draft.
- `feature7_worker_approved_edit(p_shop, p_job, p_token)` returns four things:
  - `draft_canonical`
  - `approved_edits`, the same shape as `review_fence.buildFeature4EditHandoff`, with `approval_id` set to the review id
  - `edit_plan`
  - `media_snapshot`, the review's frozen retailer videos, rechecked against current rows
- `approved_edit_from_worker_row(row, f4_snapshot, shop_id=...)` maps that row plus F4's own trusted snapshot into the `load_approved_edit` result.
- `feature7_worker_register_output(p_shop, p_job, p_token, p_bytes, p_sha256)` registers the uploaded private render as the job's GENERATED/owned asset.
  - The object must exist at the canonical path, as video/mp4 with the exact size.
  - It requires a recorded dispatch. The actor is taken from the job. Calling it again is idempotent.
