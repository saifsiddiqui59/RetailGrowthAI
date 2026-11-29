# Feature 7 consolidated source acceptance — 2026-11-29

Keeper #1196, current main snapshot ecdb830e931f1069e2608617ddb0dfc226db3143. Five previously independent exact-head 4/4 CI-green candidates are consolidated with all 17 changed blobs byte-for-byte preserved. No overlap with intervening main files. Original PRs remain open until combined verification and equivalent main integration.

| Workstream | Source proof | Pending operational proof |
|---|---|---|
| A | #1189 / 46242123861 — private staging/preflight, tenant and symlink/reference denial | Authenticated hosted intake, storage RLS and signed delivery |
| B | #1192 / 46245557366 and #1195 / 46243283608 — CPU WER/reference digest, VoiceStudio transport and timestamp fences | Actual licensed CPU model, independent human speech, quality measurement |
| C | #1188 / 46241876855 — Unicode/Indic semantic matching, retake and B-roll advice | Human-approved executable hosted cuts/B-roll |
| D | #1196 / 46245245901 and #1192 — actual F4 compiler, original MP4/audio local composition, invalid trim denial, caption handoff | Hosted durable approval and encoded final render |
| E | Existing offline fixture tests | Hosted two-shop isolation, signed downloads and release E2E |

Combined acceptance requires all four mandatory CI jobs on exact combined head and inspection of relevant tests and skips. After serialized merge verify fresh exact-main CI 4/4 and all original blob SHAs; do not infer DONE from test skips or close original PRs without that evidence. Source closure is not hosted acceptance. No shared workflow changes, GPU, paid inference, deployment, production, or WineShopPOS.

## Original exact heads
- #1188 2bfdd6acadd35e0827a12d016c9f1f2253146d5f
- #1189 20dda81f07772479bcb8440f23052ad5c0c96455
- #1192 4e628085934791c6a16b0e9dee8a93bea2b861a7
- #1195 e4b435f89a6134fc53ab924587858ca5ba57d814
- #1196 0533e5c589778320b359dc8f34bd815cc3b760fb
