# F5 consolidated source handoff — 2026-12-02

**Owner instruction: source PR only. Do not merge or deploy from this chat. No workflow dispatch, SQL apply, Azure changes, GPU, paid providers, PROD or WineShopPOS. Claude verifies and coordinates later.**

Baseline main 5f045d269daa958a8e95e91c9945f9f659dd820a; #1206 and #1268 merged. Claude #1307 is open at ba5107d0f3dd02035daa9229a2a9825fbf9160ab; do not duplicate its status SQL release, automatic-release stage or UI mounting. Reconcile it separately with current main. #1313 fixes temporary DB login refresh. Existing F7/credit release machinery owns migrations, do not replay or add a second migration. Last read-only DEV observation: 33 migrations, F3 receipt only of these recent bundles; F7, credit, F5 intents and status absent. Re-read before any future release.

## Owner's work packages

| # | Source / action in this batch | Still needed by Claude |
|---|---|---|
| 1 F7 migration | Reuse existing release, fixed catalog receipt check | Existing auto release and exact F7 statement receipt |
| 2 Credit/F5 migration | Same existing credit bundle; catalog checks private tables/functions and bucket | Existing verified backup, exact history/statement receipts and protected apply |
| 4 Status/UI | Separate GET flag, host adapter, release ACL check | Reconcile #1307, validate direct JWT RPC in DEV; mount with flag OFF |
| 5 Y1 routes | Explicit register_motion_route(app,response_type,host_factory) candidate | Y1 owner review root call site, package/vendoring and exact function inventory; no root edit here |
| 6 Worker | MotionWorker poll/recover/expire bounded existing DB queue integration | Wire actual narrow DB role and trusted readers; deploy separate protected runtime later |
| 7 Security | Read-only operator catalog, fixed roles, strict scopes, no-store, denial and ambiguity regression tests | Live two-shop signed JWT/rights/credit/private gateway revocation, exact worker ACL |
| 8 Runtime | Default-off flags and existing native release/build/budget gates preserved | Actual immutable OCI/base/wheel/source/SBOM receipts, model bytes, current quota and approved budget/teardown |

## Wiring and acceptance

- `release_readiness.inspect_catalog` accepts a trusted operator DB connection factory with autocommit off; performs one read-only transaction and rolls it back. A passing catalog is not exact statement receipt, hosted security, runtime or GPU authorization. Never grant the worker migration history access just for this check.
- `runtime_host.MotionHost` composes existing NativeMotionHttp. GET uses the caller JWT through the existing PostgREST reader. POST requires explicit admission+worker+GPU flags and verified current release. Keep GET/POST separate in configuration. Do not enable POST in the GPU-off pilot. Route registration is an explicit function, not a side effect or existing root change. Claude/Y1 must confirm package and manifest compatibility before mounting.
- `runtime_host.MotionWorker` uses the existing NativeJobAdmission and NativeWorkerInvocation. No separate wallet/queue or provider start. The protected execution host must authenticate its own scope and inject real connection factory, current signed locked approval/package, source-rights and USD budget reader, current first-frame reader, immutable runtime verifier and attempt-local recovery resolver. None of these may be browser supplied or a hardcoded true callback. Poll selects one DB-ready job; recovery uses the existing attempt without resubmit. Ambiguous ACK stays reconciliation-required. Maintenance is independently guarded and can be allowed with GPU off. No hosted scheduler or queue trigger is registered here.
- Existing `private_review_delivery.py` is a short-lived review-link candidate. Prefer the newer membership-rechecking private-media gateway (#1292/#1299) for actual bytes, and verify current source rights/settlement before exposing output. Never infer immediate revocation from a previously issued signed URL.
- Continue using `wan22_build_context_gate.py`, `wan22_release_evidence.py`, `shared_model_mount.py`, `external_gpu_budget.py` and the reviewed Containerfile. The vendor sources, wheels, immutable image, original checkpoint bytes, running object_info and budget are not supplied or proven by this PR. Do not substitute fake attestations. Native inference and human QA/F4 final reel remain separately gated.
- Claude: run existing mandatory four CI jobs, consolidated F5 tests including `tests/ai/test_feature5_runtime_host.py`, and real disposable SQL fixture. Inspect all new source and integrate root, trusted authorization and deployment only after review. This is not a claim of complete hosted code or acceptance; no new workflow is added. Canonical original 22 task receipts stay unchanged until verified acceptance.
 
## Additional hardening in the same PR

- Native HTTP rejects duplicate JSON fields. The worker runtime guard now rechecks both release and invocation scope every time NativeWorkerInvocation authorizes external I/O. Scope or release revocation denies the next I/O. 
- `private_gateway_authorization.read_private_motion_bytes` is a server-only candidate for full MP4 byte delivery without creating a signed URL. Requires current owner/editor JWT, exact settled charged asset, current source rights, private generated media identity, bounded byte stream and exact SHA before returning, then rechecks authorization. No Range passthrough or gateway route mounted; Claude must wire reviewed existing backend transport and avoid using the API host for unbounded reads. 
- Existing consolidated offline CI script now requires the new Python test modules and executes the exact catalog query after existing local SQL fixtures; expects ACLs but no protected migration receipts. No workflow file changed.
