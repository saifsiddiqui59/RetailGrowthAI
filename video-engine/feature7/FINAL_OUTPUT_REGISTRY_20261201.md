# F7 final-output registry and private delivery runtime (2026-12-01)

This closes the source side of "authoritative terminal worker output registry and storage signer" from `RELEASE_RUNTIME_SECURITY_20261201.md`.

- `supabase/candidates/feature7_final_output_registry_20261201.sql`
  - `retail_private.feature7_finish_with_output`: the trusted worker settles an approved edit after its own render QA and private byte readback. In one transaction the server computes the versioned evidence digest, settles credit through the existing `feature7_credit_finish_private`, and records the exact output (asset, storage object id, path, sha256, bytes). A denied finish leaves no registry row.
  - `public.feature7_final_output` (service role only): returns the terminal row `private_final_delivery.mjs` verifies. It returns null unless the job SUCCEEDED for the same actor, campaign and review; the review, rights snapshot and membership are still current; the bucket is private; and the stored object still has the same id, size and MIME type.
  - The SQL digest is pinned to the JS `finalOutputEvidenceSha256` with a shared constant asserted on both sides.
- `video-engine/feature7/private_final_delivery_runtime.mjs`: server-only readers for `deliverPrivateFinalVideo`. It calls the RPC, does a Storage read capped at the exact byte count, and produces a signed URL of 120 s or less for that exact object. Redirects are refused, and the key and URL are never logged.

Tests: `tests/security/feature7_credit_integration_negative.sql` (disposable Supabase, jobs `private-edit-credit` and credit P0) and `tests/frontend/feature7-private-final-delivery-runtime.test.mjs` (fake HTTP server, job A).

Not done here: the worker calling `feature7_finish_with_output` (F4 CPU worker, owned by the F4 thread), the DEV apply of this candidate (it needs adding to the DEV release bundle after the F7 and credit stages), and a hosted signed download.

## Retailer download (2026-12-01)

Retailers download a finished edit without any Azure Functions route, so the Y1 package is not affected.

1. The browser calls `public.feature7_my_final_output(p_review)`. Only authenticated users can call it, and it takes no identity from the browser.
   - It returns the job, asset, digest and size, and nothing else.
   - It returns them only while `feature7_final_output_internal` still holds for `auth.uid()`. That check covers the job and attempt, the current review and source rights, OWNER/EDITOR membership, and the private object.
2. The browser then asks the `private-media` gateway (#1292) for a 60 s link (`mode=sign`). The gateway rechecks the live session and the ACTIVE membership, and it signs with the server key.
3. The link must point at `retailgrowth-media/{shop}/renders/{job}/{token}.mp4`.

Storage is never signed with the user JWT.
