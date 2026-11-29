# Issue #249 — consolidated Task 3 and Task 4 gate (2026-11-29)

Source proposal, not live acceptance. The seven-item issue tracker stays at 2/7.

One manually dispatched main-only workflow: `.github/workflows/p0249-task3-task4-completion.yml`.
Exact reviewed main SHA and an explicit DEV retained-fixture consent are required.
Offline tests run before any protected environment credentials. The two protected
jobs can run in parallel, with existing live-canary and Y1 release concurrency
groups respectively. The consolidated readback runner rotates only the marked pair once, reuses their signed sessions for all checks, and logs out locally. No account creation, deploy,
queue writes, API valid writes, paid model, GPU, PROD or WineShopPOS.

| Job | Live evidence currently executed | Remaining required evidence |
|---|---|---|
| Task 3 | Retained signed auth parity, invalid writes, private PNG ownership / foreign denial, positive saved campaign parity | Revoked membership, valid POST/PATCH, private signed API downloads, status and job/quota/billing/queue/outbox parity |
| Task 4 | Read-only worker registrations and planning queue inventory | Exclusive eight short Y1 consumers, proven old listener drain, distinct CPU render worker with exclusive queue/lease/poison/rollback and private MP4 proof |

The explicit red completion steps are deliberate until the actual protected full
acceptance runners are implemented and reviewed. Replace each blocked step only
with its corresponding real live verification; never remove it to manufacture
green. Worker inventory success alone cannot prove drain or ownership transfer.
The final job requires all three prerequisite jobs to report success, including
preflight; failure, cancellation or skip cannot mark the gate green. Keep the
original Flex, frontend and retirement unchanged. PR #1197 owns inert 46-function
staging; this workflow does not duplicate it or authorize activation.

When both complete jobs pass on reviewed main, record the exact run and full
hosted evidence on issue #249 before marking tasks 3 and 4 DONE. This source PR
does not close either task and does not dispatch a protected workflow.
