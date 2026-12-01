# RetailGrowthAI progress tracker (maintained by Claude)

> **Author: Claude (Anthropic), via Claude Code.** Claude has owned development since **1 Dec 2026, 14:52 IST (09:22 UTC)**.
> Before that, work was done by ChatGPT agents. ChatGPT development is paused unless the owner says otherwise.
> AI agents: read this file first for current status. Then read `AGENTS.md` and the newest entries at the bottom of `docs/PROJECT_STATE.md`.

Last updated: 2026-12-01 23:51 IST · main `e93dca8`

## Who did what

| Period | Done by | How to tell |
|---|---|---|
| 22 Oct – 1 Dec 2026, 14:52 IST | ChatGPT agents (feature chats, integration chats, schedules) | All 918 merged PRs before the baseline. They appear under the owner's GitHub account. |
| From 1 Dec 2026, 14:52 IST | Claude | Branches start with `claude/`. PR titles start with `[Claude]`. Commits end with a `Co-Authored-By: Claude` line. PR bodies end with "Generated with Claude Code". |

The only Claude change before the baseline was commit `097a580` on branch `claude/project-thread-kl5v4n`. It fixes the F7 PR #1247 syntax error and has no PR yet.

## How progress is scored

Two views, both checked against evidence. A step counts only with proof: a merged PR, a successful workflow run, a DEV database check, or an issue checkbox.

**Code built**: is the software written and on `main`? Steps:
A merged on main · B no known code gap and no failing, stale or superseded-but-open PR · C DB migration written · D backend code written · E website page written · F hosted acceptance test written · G security negative tests written.

**Live on DEV**: does it actually work for a signed-in retailer on DEV? Steps:
A merged on main · B no failing, stale or superseded-but-open PR · C DB migration applied on DEV · D backend live with flags on · E page enabled on the DEV website · F hosted two-shop test passed · G hosted security test passed.

Y1 uses the 7 checkboxes on issue #249 for "live". Feature % = steps done / 7. Overall % = the plain average of the 9 workstreams. GPU live inference and social account sign-in are left out, because the owner does them last. GPU-off and connector-off readiness still counts.

The "Code built" view is Claude's estimate from repo contents, checked at a high level. The "Live on DEV" view is checked directly.

## Baseline — 1 Dec 2026, 15:00 IST

| Workstream | Merged PRs so far* | Code built | Live on DEV | Main gap |
|---|---|---|---|---|
| Y1 / #249 | 189 | 86% | 29% (2/7) | Tasks 3–7. Release run 46612948161 fails at "publish long CPU renderer". |
| F1 Dashboard & credits | 51 | 86% | 14% | Credit DB release never run; #1251 draft |
| F2 Creative Director | 93 | 86% | 43% | Real AI activation (#403); no hosted test |
| F3 Poster Studio | 145 | 86% | 29% | DEV DB release; image stage still needs paid ACR → GHCR |
| F4 CPU Video Studio | 132 | 86% | 29% | #1256 open; Task 6 two-shop test |
| F5 Motion (GPU off) | 48 | 71% | 29% | No website page; no DEV tables |
| F6 Social publishing | 96 | 43% | 0% | Code only on `feat/part2-integration` (802 commits behind main) |
| F7 Smart editing | 37 | 86% | 14% | #1247 failing; no DEV tables |
| Auto-deploy (no manual steps) | — | 25% | 25% (1/4) | Dev approval removed; auto-start and no SHA/phrase still to do |
| Shared CI, docs, security | 138 | — | — | — |
| **Overall** | **918** | **73%** | **24%** | |

*Merged PRs are classified by title, so the counts are approximate. 88 of the F6 PRs were merged into the side branch, not main.

DEV database at baseline: 32 migrations (latest `20261122183402`), 4 users, 4 shops, 2 campaigns, 0 render jobs. It has no credit, F5, F7 or social tables.

## Current — 1 Dec 2026, 23:33 IST

| Workstream | Code built | Live on DEV | Change since 18:51 (updated 23:33) | Main gap now |
|---|---|---|---|---|
| Y1 / #249 | 86% | **71% (5/7, +42)** | **Tasks 3, 4 and 5 done** (run 46661974551, 19:27 IST): auth/media/API acceptance, workers moved, website switched to Y1. #1301, #1303 merged | Task 6 two-shop E2E and Task 7 retire Flex |
| F1 Dashboard & credits | 100% | 29% | #1302 merged (credit names in limit messages) | Credit tables not on DEV yet |
| F2 Creative Director | 86% | 43% | #1287 merged (plan panel in campaign editor, flag off) | Real AI activation (#403); no hosted test |
| F3 Poster Studio | 100% | 29% | #1300 merged; #1304 open (backup upload fix) | F3 acceptance still failing (latest 19:32 IST) |
| F4 CPU Video Studio | 86% | 29% | #1266 merged at 23:33 IST (scale-to-zero worker, F3 stills, F7 edit wiring) | Superseded #1256 still open; Task 6 |
| F5 Motion (GPU off) | 86% | 29% | — | No DEV tables |
| F6 Social publishing | 71% | 29% | — | DB, backend, page not live; hosted tests |
| F7 Smart editing | 100% | 29% | #1297 merged (render approved edit) | No F7 tables on DEV |
| Security (cross-feature) | — | — | #1299 still open (on hold) | — |
| Auto-deploy | 75% | 75% | 2 green runs, 1 failed and 2 cancelled this hour | No real DEV deploy yet; DB still at 32 migrations |
| **Overall** | **88% (±0)** | **40% (+4)** | 5 PRs merged this hour | |

DEV database at 19:50 IST: still 32 migrations (latest `20261122183402`), with no credit, F5, F7 or social tables. There are 2 render jobs, both SUCCEEDED.

## Hourly log (newest first)

| Time (IST) | Code built | Live on DEV | Change in the last hour | By |
|---|---|---|---|---|
| 1 Dec 23:51 | 88% | 40% | ±0. Y1 Task 6 two-shop E2E run started (23:45 IST); #1306 (Task 6 runner) and #1310 (Task 7 Flex retirement workflow) merged. | Claude |
| 1 Dec 23:33 | 88% | 40% | ±0 since 19:50. Quiet evening: #1287 and #1266 merged. No log rows 20:50–22:50 because this session was offline; nothing was lost. DEV DB still at 32 migrations. | Claude |
| 1 Dec 19:50 | 88% | 40% | +0 / +4. Y1 Tasks 3, 4 and 5 done (#249 now 5/7); the DEV website now talks to Y1. 5 PRs merged. | Claude |
| 1 Dec 18:51 | 88% | 36% | ±0 on the scale. 11 PRs merged; Y1 live package refreshed and first 2 DEV render jobs created; no checkbox ticked yet. | Claude |
| 1 Dec 17:50 | 88% | 36% | ±0. 7 PRs merged (#1280–#1286). Nothing new live on DEV; the automatic release hasn't reached its release step yet. | Claude |
| 1 Dec 16:50 | 88% | 36% | +3 / +4. #1277, #1278, #1279 merged; stale drafts #1251 and #1229 closed. Automatic DEV release still failing. | Claude |
| 1 Dec 15:51 | 85% | 32% | +12 / +8. 14 PRs merged (F1, F2, F3, F5, F6, F7, security, auto-deploy, Y1 fixes). Nothing new live on DEV yet. | Claude |
| 1 Dec 15:00 | 73% | 24% | Baseline recorded | Claude |
