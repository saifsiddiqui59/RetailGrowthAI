# RetailGrowthAI progress tracker (maintained by Claude)

> **Author: Claude (Anthropic), via Claude Code.** Claude has owned development since **1 Dec 2026, 14:52 IST (09:22 UTC)**.
> Before that, work was done by ChatGPT agents. ChatGPT development is paused unless the owner says otherwise.
> AI agents: read this file first for current status. Then read `AGENTS.md` and the newest entries at the bottom of `docs/PROJECT_STATE.md`.

Last updated: 2026-12-01 15:51 IST · main `8632747`

## Who did what

| Period | Done by | How to tell |
|---|---|---|
| 22 Oct – 1 Dec 2026, 14:52 IST | ChatGPT agents (feature chats, integration chats, schedules) | All 918 merged PRs before the baseline. They appear under the owner's GitHub account. |
| From 1 Dec 2026, 14:52 IST | Claude | Branches start with `claude/`. PR titles start with `[Claude]`. Commits end with a `Co-Authored-By: Claude` line. PR bodies end with "Generated with Claude Code". |

The only Claude change before the baseline was commit `097a580` on branch `claude/project-thread-kl5v4n`. It fixes the F7 PR #1247 syntax error and has no PR yet.

## How progress is scored

Two views, both checked against evidence. A step counts only with proof: a merged PR, a successful workflow run, a DEV database check, or an issue checkbox.

**Code built**: is the software written and on `main`? Steps:
A merged on main · B no known open code gap or failing PR · C DB migration written · D backend code written · E website page written · F hosted acceptance test written · G security negative tests written.

**Live on DEV**: does it actually work for a signed-in retailer on DEV? Steps:
A merged on main · B no open or failing PR · C DB migration applied on DEV · D backend live with flags on · E page enabled on the DEV website · F hosted two-shop test passed · G hosted security test passed.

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

## Current — 1 Dec 2026, 15:51 IST

| Workstream | Code built | Live on DEV | Change since 15:00 | Main gap now |
|---|---|---|---|---|
| Y1 / #249 | 86% | 29% (2/7) | — | Task 3/4 run at 15:37 IST failed again; #1277 open |
| F1 Dashboard & credits | 86% | 14% | #1265 merged (credit watch + 1,000-credit pilot) | Credit tables still not on DEV; stale draft #1251 open |
| F2 Creative Director | 86% | 43% | #1267 merged (plan v1 for F3/F4/F5/F7) | Real AI activation (#403); no hosted test |
| F3 Poster Studio | 100% (+14) | 29% | #1263 merged: image stage on free GHCR, not paid ACR | DEV DB release |
| F4 CPU Video Studio | 86% | 29% | #1266 opened (scale-to-zero worker) | #1256 and #1266 open; Task 6 |
| F5 Motion (GPU off) | 86% (+15) | 29% | #1268 merged: default-off retailer panel | No DEV tables |
| F6 Social publishing | 71% (+28) | 29% (+29) | #1271 merged: publishing ported onto main, OFF | DB, backend, page not live; hosted tests |
| F7 Smart editing | 86% | 14% | #1262 merged (replaces #1247); #1275 merged | No F7 tables on DEV; stale draft #1229 open |
| Auto-deploy | 75% (+50) | 75% (+50) | retail-dev-auto-release.yml added; starts by itself after merges, no SHA/phrase | First real deploy failed at 15:46 IST ("back up, dispatch and verify") |
| **Overall** | **85% (+12)** | **32% (+8)** | 14 PRs merged since 15:00 | |

DEV database at 15:51 IST: still 32 migrations (latest `20261122183402`), with no credit, F5, F7 or social tables, and 0 render jobs.

## Hourly log (newest first)

| Time (IST) | Code built | Live on DEV | Change in the last hour | By |
|---|---|---|---|---|
| 1 Dec 15:51 | 85% | 32% | +12 / +8. 14 PRs merged (F1, F2, F3, F5, F6, F7, security, auto-deploy, Y1 fixes). Nothing new live on DEV yet. | Claude |
| 1 Dec 15:00 | 73% | 24% | Baseline recorded | Claude |
