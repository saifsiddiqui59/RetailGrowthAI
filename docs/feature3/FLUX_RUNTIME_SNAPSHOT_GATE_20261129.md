# Feature3 E — FLUX runtime full snapshot gate, 2026-11-29

## Licensing evidence (reviewed public upstream, not blanket deployment approval)
- FLUX.2 Klein **4B** exact pinned model revision: https://huggingface.co/black-forest-labs/FLUX.2-klein-4B/blob/e7b7dc27f91deacad38e78976d1f2b499d76a294/README.md — Apache-2.0, commercial use allowed. Do not substitute 9B: https://github.com/black-forest-labs/flux2.
- FASHN VTON 1.5 core/model: https://github.com/fashn-AI/fashn-vton-1.5 and https://huggingface.co/fashn-ai/fashn-vton-1.5 — Apache-2.0 core; automatic human-parser download is a separate dependency. https://github.com/fashn-AI/fashn-human-parser/blob/main/README.md explicitly inherits NVIDIA SegFormer terms; see unresolved commercial-use question https://github.com/fashn-AI/fashn-human-parser/issues. Do not mark parser approved or install/download it automatically. Replacement needs evidence for both code and trained weights, matching semantic labels and visual regression.
- No assumption that a core model license approves every dependency or retailer's source rights. GPU remains OFF.

## Implemented
Previously the concrete OfflineFluxKlein4B constructor accepted an arbitrary existing directory, while full shard/config verification lived only in the standalone sample entrypoint. Require the same full verifier for every concrete worker instance before CUDA imports, return a defensive copy of its verification receipt, and reuse that receipt in the one-shot entrypoint instead of hashing the multi-GB model twice. Mocked CUDA and real synthetic-file digest regressions exercise absent, incomplete and altered manifests. Operator must stage the exact reviewed snapshot as read-only for the worker lifetime; hash verification is not a mount/TOCTOU guarantee. No new runtime ZIP file, model download, GPU start, paid inference, or deployed change.

## Status
#1208 merged to main 8ed084ee; previous exact-head mandatory 4/4, consolidated 6/6 with disposable SQL and offline Y1 artifact passed. Canonical migration/release approval still separate. This candidate requires fresh CI. Full container/model provenance, VTON parser commercial permission, deployed private rights-reader composition and hosted two-shop acceptance remain outstanding. No WineShopPOS changes.
