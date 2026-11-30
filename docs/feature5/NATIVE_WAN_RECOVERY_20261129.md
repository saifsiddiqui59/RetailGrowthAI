# Feature 5 native Wan recovery — 2026-11-29

## Project state / work log
Original #323 and #465 were closed without main merge. Current main b6bc8488c2acc640b6194514e9e2a17a59e6d2cb has contracts, artifact locks, shared model mount and human visual QA, but lacks the native Wan compiler and media screening. Recover seven exact original blobs from #465 head 2106caa6563f952a6db2942f08bd6701d5f4f9c8, not its oversized historical branch. No existing file overwritten.

- `feature5_motion/infra/feature35_comfy_api_graphs.py`: `dae3adf93f15c515da03bbe6768cd8a5d30d7e1a`
- `feature5_motion/wan22_motion_adapter.py`: `d6cd79a5d7f2150897c43e5d1f529534d42e62b3`
- `tests/ai/test_feature5_wan22_motion_adapter.py`: `a33295c838f0e2fea8b12805719366aa1a40ff67`
- `feature5_motion/wan22_clip_validation.py`: `05345019099417b41c3d6bff3cd19e6a9da18c6d`
- `tests/ai/test_feature5_wan22_clip_validation.py`: `ccf8bb8d8ef2064b822f5fcdef419187be367620`
- `feature5_motion/wan22_frame_screening.py`: `0653f52843d5f9c63bf2a1c758a936362b04e7ac`
- `tests/ai/test_feature5_wan22_frame_screening.py`: `c0ccfe1daaacf5808b95885dd6fc1af914c7f58f`

## Decision
Restore pure offline graph compilation and native 704x1280 / 24 fps / 121 frame I2V validation, bounded file-only FFprobe and motion screening. Graph builders do not submit requests. Retain explicit unapproved output and human-review flags. Native validation is not proof of a real provider clip, signed authorization, or billing. Trusted worker must independently verify leases, actual private bytes, current rights, graph/lineage integrity and quota; no runtime registration or cloud changes in this batch. Shared FLUX graph is restored solely as an existing exact source dependency; no Feature3 owner files changed.

## Next tasks
- F5-06, F5-17, F5-18: partial source prerequisites only; run targeted offline tests and exact-head four mandatory CI jobs; review and integrate only when eligible, then verify fresh main CI. No task marked DONE.
- F5-02: reconcile original Feature2 exporter with current main and verify real Node stdout in a separate batch.
- F5-13 through F5-15: recover native runtime/preflight and checkpoint audit source; immutable reviewed runtime, real mounted weights and actual node readback still unverified.
- F5-07 through F5-12: Part3 signed claims, durable credit/reservation, ambiguity recovery, private storage readback/download and RLS; coordinate with owner rather than create a second ledger.
- F5-16 through F5-21: keep GPU and paid calls OFF; licensed input, cost approval, live Wan, human QA, final F4 composition and hosted two-tenant E2E remain separate gates. No PROD, WineShopPOS, protected release or GPU action.
- Canonical docs and shared status receipts follow accepted integration, not this source-only proposal.

## Workstream D continuation — GPU-off runtime preparation

First batch exact head `aabe41a85fc14ef1cea50fc98ae4525f09b6c060` passed four mandatory jobs in [run 46251237962](https://github.com/saifsiddiqui59/RetailGrowthAI/actions/runs/46251237962). This receipt applies only to that head; the expanded batch must pass fresh CI.

Recovered the following exact original #465 blobs for F5-13/F5-15 source prerequisites:
- `feature5_motion/infra/wan22_native_preflight.py`: `2ecb2ff184d48213fa038a00091ab5104ac2878f`
- `feature5_motion/infra/wan22_build_context_gate.py`: `9efbb1a77ddea487a23b699910f30d4dac717bf3`
- `feature5_motion/infra/wan22_source_audit.py`: `c15b4c74b2b9d1270a83d480bbe0756f5bd0d56d`
- `feature5_motion/infra/Containerfile.wan22.REVIEW_REQUIRED`: `1019a4f6803e23b5adc067d78c674461df1d311d`
- `feature5_motion/infra/extra_model_paths.feature35.yaml`: `719ac4c1715e57a6f0c4874a0c11453c58ec594a`
- `tests/ai/test_feature5_wan22_native_preflight.py`: `d4daff94868992ca16b6d27f6030ee4723441394`
- `tests/ai/test_feature5_wan22_build_context_gate.py`: `c8e7905179e9e31b4273ad75ef349c51b17c4328`
- `tests/ai/test_feature5_wan22_source_audit.py`: `0d1fb4b6d7320d23fd8501119166d7feb7b1da34`
- `tests/ai/test_feature5_wan22_containerfile_guard.py`: `1eff0cbc9afb080281d00def89a2f8bd0b84bfcc`
- `tests/ai/test_feature5_wan22_wheelhouse_audit.py`: `06fcae0e5996dc508964432162c92029ffa63b4e`

New regression ties the static Comfy model path config to the existing current-main shared mount generator. Existing main `shared_model_mount.py` already performs opt-in full-byte SHA256 verification of all six staged files using no-follow descriptor opens; do not restore the older duplicate three-file auditor or automatically scan 34 GB. No full real mount scan has been performed here. The build scaffold is deliberately non-executable without separately reviewed base image, pinned complete vendor source, wheelhouse and manifests. Private runtime binds loopback, non-root UID and restricted staging directories. Native graph/schema and wheel/source checks are local only. No Docker build, image pull, model download, CUDA, GPU, cloud mutation or paid operation. Independent runtime/licensing/cost approvals and actual private runtime node readback remain unverified. No F5 task marked DONE.

## Workstream E — private claim and settlement adapter recovery

Exact preceding head f499a287063d311baae2075410d605933396688a passed all four mandatory jobs in run 46254154487. Current main has no live Part3 premium video implementation; original #125 closed without merge. Recover Feature5-only default-off dispatcher, native reservation validator, one-shot private import, private attempt intake and F4 review handoff with original regression suites. The current main VisualReview requires an independently supplied authoritative reviewer UUID; adapt the historical F4 adapter and both test suites to pass that UUID explicitly and deny a foreign reviewer. No self-attestation fallback.

The dispatch and private import callbacks require existing authoritative service-owned lease/credit/rights records and atomic durable intent CAS. Ambiguous POST/storage/settlement is UNKNOWN and must not be retried/refunded automatically. Upload must be private/non-overwriting and byte readback is required before settlement. Nothing is wired to hosted API or registered as a worker. Synthetic FFmpeg and mocked service tests are not real signed two-shop acceptance. No actual GPU, paid inference, cloud writes or alternate billing ledger. F5-07 through F5-12 and F5-17/18/19 remain partial source only. The remaining Part3 backend implementation requires coordinated source recovery and actual hosted proof. Fresh exact-head CI required.

## Cross-feature GPU-off batch — F2/F3 real producer adapters

Preceding head eb61ab857e76bd368680815a58500cf64dd6087d passed all four mandatory checks in run 46255559037. Main 8ed084ee3db79ba490c387813263e15d27da30e6 has the real Feature2 Node fixture exporter and the Feature3 private three-image worker resolver; both are reused, not copied. Recover source-only editorial verification, first-frame preparation, packet routing, and explicitly labelled non-AI CPU image review with original automated tests. The actual producer tests invoke Node and the existing Feature3 Python modules, with test-only synthetic source media and mocked rights/lease callbacks. No sample is published. F5-02/03/04/05 partial source prerequisites; no hosted rights, genuine wearer image, provider inference, or customer approval. Synchronized current main using a non-force two-parent commit after checking all old/new paths are absent on main. Fresh exact-head CI required. Part3 service recovery still separate; no GPU, paid model, PROD or WineShopPOS.

## Dispatcher security self-review

Found nested mutable graph/lineage dictionaries in a frozen package could drift across external service callbacks after validation. Snapshot canonical JSON before callbacks, rehash lineage and check original graph/lineage at both sides of durable intent. Pre-intent drift denies the request; post-intent drift remains UNKNOWN with no POST/retry. Added three regressions; no live provider or billing action. Current full batch still requires exact-head CI.

## Shared Feature1 credit contract integration (2026-11-30)

Prior exact head 577f23c6b6f1ec2cf76642a1cc346c389a38e25f passed four mandatory checks in run 46256363104. Feature1 #1212 head 91503f317cad3a84c42014cf9dc8344aaaa08461 provides shared proposed feature57 job/credit primitives; do not restore archived #125 Wan2.7 reservation SQL or build another ledger. New server-only adapter binds immutable approved shot/source/profile/prompt/lineage to the shared job ID and translates a fresh existing shared credit reservation/attempt/lease row after independent rights and USD budget readback. Six offline regressions cover cross-tenant and cross-operation denial, expiry, drift, mutation, exact reader scope and real reservation UUID propagation. No hosted approval or wallet is synthesized. Shared SQL remains unmerged; authoritative current-claim reader, atomic submission/import intent persistence and terminal settlement wrappers still need implementation in the actual service. One job per per-shot approval UUID is required by the shared coordinator uniqueness contract. No GPU or paid operation. Main synchronized to e32be6a05006ec3ee2ff4577a077d6c5ae47894b, no overlapping paths. New CI required.

## Durable shared coordinator batch

Feature1 #1212 now merged on main cedd57dc87766340c232e63b967ed2ceae5cee91; SQL remains candidate-only. Previous CI 46313179195 failed one Python regression due to over-escaped decimal regex (3386 passed); fix the real parser without relaxing budget bounds. Add candidate private current-claim, single-use submission/import CAS, settlement and uncertain-error primitives using the existing shared job and reservation transaction, with disposable SQL acceptance via existing poster*.sql CI discovery. SQL metadata fixture is not actual private byte readback or hosted proof; trusted worker still must verify rights, budget, storage bytes, and use the dedicated wrappers, not generic feature57_finish. The existing 50 MiB Storage limit is enforced, no bucket change. No deployed migration, live credential, GPU or spend. No duplicate ledger. Fresh exact-head CI required; service entrypoints, durable queue/outbox registration, authoritative source/USD approval and hosted verification remain pending.

## Native worker transaction wiring

Previous exact head 30a9a555a6d04f075df0a01f5e0ff53bafff97c8 passed 4/4 in run 46366602540. Synchronized to main e1e2e3ffe8df11b54eca945c52c91c7bb8ae0ba3 without touching other feature files. New disabled-by-default SharedNativeWorker binds existing Python Comfy and private import adapters to fixed parameterized SQL calls and a trusted per-transaction approval/rights/USD guard. Requires a non-autocommit connection; current claim, import/submit CAS and generated media registration + shared credit settlement run in real transaction boundaries; registration conflict or failed settlement rolls back. Unknown holds only. Python import cap now matches actual 50 MiB bucket, without increasing cost. Added five DB-API wiring regressions; fake connection is not actual deployed proof. No worker trigger, service credential, route, SQL deployment, live rights/compute authorization or GPU enabled. Still need approved narrow runtime DB access, actual authoritative guard, outbox registration and live acceptance. Existing SQL candidate remains source only. Fresh exact head CI required.

## Six-group consolidated execution batch

Head a2a239f765fc1f7ad659b36417873469ef7839d8 passed CI 46374303263. Preserve worker implementation; add original F3 byte bridge and tests, CPU-first cost routing, offline Azure/external GPU quote guards, strict no-skip FFmpeg test bridge and 50 MiB early intake/inspection cap. All source scoped to F5. Price computation rejects nonfinite/negative manually constructed rates and rounds upward. Detailed 22-ID ownership/dependency/acceptance plan: docs/feature5/F5_EXECUTION_GROUPS_20261130.md. Main synchronized to 1c8afed37d53b782d2c320c18934c37a72ea5437; fresh four-job CI required. No actual GPU, paid operation, provider pricing assertion, hosted release, duplicate wallet or WineShopPOS.

## Worker recovery and delivery composition

Previous exact head 785b00260b5e849f41d7358854955d5e76b45dd0 passed four-job CI 46376381439. Feature1-owned child #1228 and shared P0 #1235 are active; avoid their credit SQL/tests/workflows. Wire a restart-safe worker continuation to the existing durable submission intent: validate current scope before and after read-only Comfy history, never POST during recovery; require the independent isolated runtime output scope, actual FFprobe/frame intake and existing non-overwriting private importer before atomic settlement. Pending/failed history does not upload or settle; provider filenames ignored; completed technical import remains pending human review. Five protocol regressions cover durable scope denial, revocation, pending, exact root and no POST. No hosted service registration, GPU, paid call or new queue. Fresh CI required.

## Group D — complete mount scan identity fence

The existing shared read-only six-checkpoint scan verified each open descriptor but did not recheck previously hashed named paths after later files were read. Retain initial file/ancestor identities, compare every descriptor before reading and revalidate the full tree after scanning. Two tiny CPU-only tests deny same-byte path replacement and earlier-file rewrite with restored mtime. No actual 34 GB scan, Azure storage read, GPU or paid operation performed. Group D remains pending actual protected mounted-byte proof. Existing full scan stays explicitly opt-in. Prior recovery head a026f5ca0eb79ec23759372b9780c686b9d4d339 CI in progress at patch time; fresh exact-head CI required.

## Group C — JWT-scoped review delivery

Prior exact head d1c60761 passed four jobs in 46378260536. Add disabled-by-default F5 review-link adapter reusing existing tenant_store member/feature4_media/sign_download contract and user JWT. Requires independently verified identity, current role, settled job/charged reservation/rights, exact generated object and matching HTTPS origin/path; rechecks after signing, never exposes a public URL or certifies visual QA. Six offline tests. Existing bucket RLS is not changed; signed links retain existing 60-second expiry, not instant revocation. Actual hosted handler, authoritative settlement reader, signed two-shop test remain pending. No credit-owned changes, GPU or deployment.

## Group C — concrete private Storage callbacks

Prior head ebf43e8bb60a41effc5faf9d50db5bb49928df2f passed 4/4 (#46380671903). Synchronize merged shared credit P0 #1235 via main 7482929b75f5a1d49cf0ddb39d9cbdebbac8f0e7 without editing its SQL or child #1228 files. Add disabled-by-default backend-only MP4 adapter compatible with existing private importer: exact reviewed HTTPS project, durable scope guard, private descriptor SHA/size check, no redirects, non-overwriting upload, single-attempt fence and independent bounded GET stream. Seven offline tests. The existing importer still independently hashes every byte and owns settlement. Actual injected authoritative IMPORT_INTENT reader, configured backend credential, live private Storage acceptance and runtime registration remain required. No credentials accessed, hosted changes or GPU calls.

## Worker-to-Storage composition

Prior 5c23e3e51cf6b9648e60021f733e43a4edc5afec passed 4/4 (#46383563836). Compose concrete private transport inside the existing recovery worker; fixed parameterized query requires exact persisted IMPORT_INTENT digest, current claim, rights and budget before upload and every readback boundary. No generic route or direct upload bypass. Two offline integration tests use actual transport callbacks with fake DB/HTTP, not real hosted proof. Separate credit acceptance #1228 remains untouched. Remaining source/release gates: authoritative rights and budget provider, restricted runtime role, queue registration, hosted deployment, signed end-to-end acceptance. GPU OFF.

## Group B — guarded admission and durable queue selection

Prior 4c232ca31dd3797d351b9eb0d563ccab0126a493 passed CI 46388053783. Main advanced to ac2bfda26a6aa152a5e0e06bf2b23e0eb9ed2140; no overlapping feature paths. Implement disabled-by-default internal admission from verified JWT actor and authoritative locked package/rights/budget, using the existing shared feature57_admit (five-second reservation) and feature57_claim transaction, bounded per-shop queued job lookup and conversion to the existing SharedNativeWorker after committed exact current lease/credit readback. Seven offline DB protocol regressions cover idempotent identity inputs, role/budget guard, queue bounds, stale and foreign rows, receipt drift and lost ACK no replay. Existing DB table used as queue source (no extra queue cost); no Azure trigger, hosted DB or actual auth rights proof. Need trusted locked package/rights/USD reader, reviewed narrow DB role, actual trigger and runtime configuration, hosted E2E. GPU OFF; no credit-owned child changes.

## Native worker restart and real CPU composed acceptance

Prior fcff8722ab013bb97d6395421ab8b97d48ed0e97 exact-head 4/4 (#46407305596). Reconstruct a current submitted attempt under locked shared job and original binding, exact persisted submission intent, same lease/reservation and fresh rights/budget. A guarded one-invocation service adapter separates new submit from restart-only recovery, defaults OFF, never starts GPU or registers a cloud trigger, and routes uncertain paid/storage outcomes to the existing fenced hold (no auto retry/refund). Three additional restart regressions and a mandatory real FFmpeg/ffprobe CPU fixture integration exercising actual worker admission, Comfy history, native intake, private upload/readback and settlement with fake DB/HTTP. Credit child #1228 remains untouched. Real protected runtime identity, rights and budget readers, narrow DB grants and actual cloud registration still required. Fresh exact-head CI mandatory.

## Expired attempt recovery and runtime reauthorization

Exact parent 3d30f208eab70f34c19723f442381e639acd4e66 passed mandatory 4/4 CI #46409749011 including real CPU MP4 worker acceptance. Credit child #1228 head 0eb24218 passed dedicated and mandatory checks, but is still draft; do not merge or modify its owned paths without handoff. Add bounded maintenance-only expiry scan of locked native RUNNING rows using existing shared coordinator expiry semantics and verify UNKNOWN before commit. No new claim, refund or replay. Recheck protected runtime authorization at provider transport, first-frame proof and private Storage guards. Five offline regressions cover scope, duplicate rows, unexpected claims, unauthorized expiry and post-intent runtime revocation. No cloud registration, runtime approval or GPU start. Fresh exact-head CI required.

## Final consolidated source integration — 2026-12-01 IST

All four remaining group PRs passed their reconciled mandatory four-job CI and the existing two-job credit gate: A #1241 at 106fd3b219f4e2600f0d73d9126ff43d95ce6cdc, C #1242 at 2e1dd6957a9fb9da308b50e9ad1092c040e6787f, D #1243 at 84828303e8e10d3ea667b35790d25a3240554d64, E #1244 at 2a93bb59f46656d7eef9f6a6cd7a466c8908489e. B credit #1228 already merged into #1206. Owner-directed single merge commit includes all group heads and latest main 133a03ce7604fdaa6f4a4f51a0ffea088aae4be4; no new PR, no separate group commit, no hosted writes. Replaced existing credit-only CI at the same workflow path with one F5 consolidated source acceptance covering all F5 Python/media tests, mandatory non-skipped A-E producer/worker/real CPU fixtures, actual exact settlement-reader SQL in disposable PostgreSQL, and a fail-closed final source gate. Existing mandatory repository four-job CI remains unchanged. This does not perform actual hosted release. Remaining protected gates: signed current retailer garment and likeness/source grants; reviewed runtime DB role/authoritative budget and source readers; protected Y1/worker registration; original six checkpoint bytes and reviewed immutable OCI/CUDA/SBOM/runtime object_info; explicit budget/teardown and GPU authorization; genuine native MP4, human review, F4 reel and two real signed shop E2E. No GPU or billing activation. Fresh consolidated and mandatory CI required before source merge. Canonical accepted task progress only after actual applicable release evidence.
