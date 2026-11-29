# Feature #1 phase 2 — credits (source candidate; OFF)

One consolidated PR on `feat/feature1-credit-enhancement-20261129`. Preserve existing subscriptions, quotas, AI USD budgets, and all release guards. No payments, new server, GPU, PROD or WineShopPOS.

## Reuse
Adapted selected reserve/refund patterns from Ledger Fortress at pinned Apache-2.0 commit ea9bacdc741e53b4298ec9d8d130209429535865. Names, locking, period allocation, permissions, terminal states and grants are modified for RetailGrowthAI. Full license accompanies the source. No imported Stripe code or external runtime.

## Delivered candidate
- Additive migration `supabase/candidates/feature1_credit_pilot_20261129.sql` with per-shop opt-in OFF, candidate plan allowances/rate card, period-scoped wallets, durable reservation states, audited manual grants/rates, owner/admin summary, service-only adapter.
- Original subscription row lock serializes wallet changes. Existing quotas and cost controls remain unchanged. Credits are reserved and settled transactionally for existing campaign/render jobs. Refund goes to original period; ambiguous outcomes stay held. No browser mutation of wallets.
- Existing subscription/admin screens gain a manually opened credit panel (no extra requests for existing users by default).
- Initial disposable SQL regression covers disabled defaults, actor permission, idempotency, insufficient credits, refund, opposite terminal, campaign integration and cross-shop denial. Existing CI picks up test via poster SQL glob; no shared workflow changes.

## Open within this same PR before activation
- Verify exact stable actor fields and terminal states for poster/GPU and separately installed Feature4 CPU candidate tables, then wire their transactions without double billing. Feature2 synchronous prompt/copy completion must distinguish confirmed failure from actual zero-cost success. Feature5 and Feature7 hosted durable admission/terminal paths are not present in the reviewed main tree; wire when their owners expose the accepted contracts. The generic service RPC is a boundary, not evidence these paths are connected.
- Add real concurrent PostgreSQL tests, period rollover/refund tests, admin grant/rate audit negatives, browser tests, per-action quotes, and all feature integration proof. Validate migration ordering and exact-head four-job CI. No activation until full coverage, approved rates and protected DEV acceptance. Source-only draft; not merged, deployed or charged.

## Decisions
No separate service; integer credits, per-period snapshots and period-local manual grants; candidate rates not paid pricing. Credit controls are service-only release configuration. Existing job quotas remain additional guardrails. No automatic credit renewal beyond existing operator-managed subscription period transitions. Do not reset a period merely to grant credits. Recovery must use terminal evidence rather than blindly releasing unknown provider spend.

## Follow-up source checkpoint
Verified actor fields in the existing poster, GPU image and F4 CPU job definitions: all use requested_by; all three use QUEUED/RUNNING/SUCCEEDED/FAILED. Added poster/GPU lifecycle hooks and conditional F4 CPU hook with separately staged attachment script. Existing poster SQL fixture now checks one credit reservation despite replay and CHARGED state on real fenced completion; GPU SQL checks hook presence, not hosted inference. Campaign editorial DRAFT/READY changes no longer re-settle previously charged work. CI for updated head required. F2 direct, F5 and F7 integrations remain open; no opt-in or deployment.

## CI migration guard fix
Exact-head run 46256117078 refused an unreviewed canonical migration. Moved the unchanged accounting candidate outside canonical migrations and load it only in the existing disposable poster SQL regression sequence, preserving the deployment allowlist, no shared CI changes and no hosted DDL. Fresh CI required.

## F2 adapter and CI correction
Run 46256290092 reached disposable SQL and failed on the conditional F4 hook's dollar-quoted block. Corrected its delimiters. Added F2 prompt/copy credit admission to its existing USD reservation transaction, and explicit accepted/rejected settlement through the opt-in backend adapter; unknown outcomes remain held. Legacy behavior remains the default. Added Python adapter regression tests; SQL execution and exact-head CI pending. F5/F7 durable hosted integration and concurrency coverage remain open.

## Manual consolidated follow-up
Prior head 4be20e9c: mandatory 4/4 CI #46257085625, F3 acceptance #46257085637, Y1 offline artifact #46257085632 all successful. Added real concurrent PostgreSQL overspend gate to existing disposable concurrency runner; F2 SQL refund/replay retaining USD spend; manual grant/rate audit and original-period renewal/refund tests; full existing F4 candidate fixture with credit admission, replay, bounded retry and terminal refund assertions; operation estimate panel and unit tests. Rate estimate is not a locked quote. Existing F5 MotionSpec is a source contract and F7 LocalApprovedEditDispatch is a local SQLite prototype; neither is a durable hosted billing boundary on main. Do not meter them from the browser/local journal or count them as integrated. Keep opt-in OFF. Exact-head CI for this batch pending; no hosted changes.

## Manual regression fixture correction
CI #46258386964 executed the extended F1 SQL fixture successfully (F2 rejection refund, admin grants/rates, period renewal). F4 wrapper then refused a preexisting plan schema. Make both existing F4 fixture entry points reuse only complete disposable schema inventories; still execute every original and added credit test, fail on partial setup. No production schema changes or weakened assertions. Next exact-head CI pending.

## Exact-head evidence and browser follow-up
Head fcf825b6: mandatory CI #46258664050 4/4 success, including actual two-session overspend denial (one 60-credit hold, one denied, 40 balance), F2/admin/renewal regression and F4 full SQL fixture. F3 #46258664071 and Y1 offline artifact #46258664075 passed. Added mocked browser acceptance for lazy owner/admin balance, duration estimate, foreign summary rejection and identical grant retry after ambiguous acknowledgement; fresh CI required. The current estimator is informational and not a price lock at generation submission. F5 PR #1206 explicitly requires existing authoritative Part3 lease/credit record; F7 #1210 remains private local media proof, not hosted billing. No new ledger, no automatic activation. Grant request reference is retained while the panel remains mounted; cross-reload reconciliation must be solved before live manual grants are enabled.

## Grant recovery batch
Head a029d7d9 passed mandatory 4/4 (#46259224862) and all three supplementary workflows. New candidate uses a browser-persisted request ID, amount, original period and SHA-256 audit-reason digest, scoped to actor/shop; Web Locks serializes same-browser tabs. A reload requires re-entering the original reason; the DB enforces original period for new grants and exact replay for old committed grants. No raw audit reason, token or service key persisted by this journal. Storage/locking failure blocks new grant requests. Cross-device/storage-cleared recovery still requires operator reconciliation; no automatic retry of ambiguous billing. Added real SQL rollover grant replay/denial and browser reload acceptance. Fresh CI required. F5/F7 hosted contracts and locked per-generation quote remain outstanding; default OFF.

## Generation-surface credit estimates
Prior head 9fd326f6: mandatory #46260587208 4/4, all three supplemental workflows successful. Add read-only owner/editor authorized estimate RPC and lazy action previews beside campaign planning, legacy reel render, cloud PNG and reviewed F4 CPU render. F4 checks the actual attachment trigger; unsupported F5/F7 are not quoted here. No wallet/history exposed to editors, no added request on initial load, no mutation or bypass of existing admission. Estimates intentionally do not lock the rate or guarantee admission; exact quote acceptance would require a coordinated job API version change. SQL negative and JS validation tests added. Fresh CI pending. F5/F7 hosted transactions remain blocked; no activation or deployment.
