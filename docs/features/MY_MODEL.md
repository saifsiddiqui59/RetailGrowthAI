# My model (owner's own consented try-on model)

Owner request 2026-12-06: use the owner's own photos as the virtual try-on
model, saved in the app, as the default model, with an in-app option to add
photos and tick "my own face" with consent.

- Page: `/my-model` (nav "My model"), flag `VITE_SELF_MODEL_ENABLED`.
  The shop OWNER uploads 1-10 photos (normal private upload, licence
  "owned"), marks each as face / full body / hand, ticks the consent
  statement and saves. The newest saved model becomes the shop default;
  the owner can switch the default or remove a model at any time.
- DB: `supabase/candidates/self_model_20261206.sql`, released by the
  automatic DEV release (stage `self_model`, version 20261206050000).
  Tables `retail_private.self_models` (consent version + statement hash,
  default flag, ACTIVE/REVOKED) and `retail_private.self_model_photos`.
  Always private to one shop; the Feature 3 synthetic model library is not
  changed and never lists real people.
- RPCs: browser `self_model_consent`, `self_model_save` (OWNER, own "owned"
  uploads only, consent ticked, at least one face, max 3 active models),
  `self_models` (OWNER/EDITOR; labels and roles only, never object paths),
  `self_model_revoke`, `self_model_set_default` (OWNER). Worker
  `self_model_refs(shop, model|null, use)` (service role only; null = the
  shop default; revoked models are never returned).
- Not built yet: the GPU identity step (zero-shot PuLID-FLUX / InfiniteYou,
  no training) that puts the saved face on try-on images. It reads the
  references through `self_model_refs` and must run inside the guarded GPU
  session (budget 900 INR/month).
- Security negatives: `tests/security/self_model_negative.sql`
  (run by `retail-dev-self-model-release.yml` on a disposable Supabase).
