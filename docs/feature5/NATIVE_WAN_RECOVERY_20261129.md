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
