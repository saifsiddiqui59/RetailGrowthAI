# RetailGrowthAI frontend design lock — 2026-12-02

Status: owner-approved design direction; implementation not yet accepted. Recorded on draft PR #1328 for Claude and future agents. Supersedes the earlier proposal to use one generic premium AI Studio theme or rebuild individual pages.

## Global design
Owner requested "global design exactly like boomberg" and accepted seven feature themes. Interpret Bloomberg as the Bloomberg Terminal professional workspace (not Bloomberg news website). Reproduce the visual language with original RetailGrowthAI branding and assets, not third-party logos or proprietary source. Dark-first near-black #101010, charcoal #242424, amber #FF9700, off-white #F2F2F2; green/red semantic statuses with text/icons and verified contrast. Keep light mode. Dense but readable data panels, compact common sidebar/header, accessible controls, responsive layout, consistent typography and spacing. Suggested palette is a starting point; tune contrast against real screens.

## Locked feature design references
| Feature | Reference | Accent | Scoped visual behavior |
|---|---|---|---|
| F1 Dashboard / Super Admin | Linear + Stripe | #2563EB blue | compact KPI panels, verified charts, subtle counter transitions |
| F2 Creative Director | Jasper + ChatGPT | #8B5CF6 purple | conversational editing, storyboard panel transitions, truthful loading/streaming states |
| F3 Poster Studio | Canva + Adobe Express | #EC4899 pink | canvas, existing editing toolbars, gallery transitions, zoom interactions |
| F4 Professional Video Studio | CapCut | #0891B2 cyan | dark preview workspace, existing timeline and controls, subtle scene transitions |
| F5 Premium AI Motion | Runway + Kling AI | #7C3AED violet | cinematic panels and real job progress, no fake generation |
| F6 Social Publishing | Buffer | #059669 emerald | existing calendars, platform cards, verified schedule indicators |
| F7 Intelligent Editing / Voice | Descript + ElevenLabs | #EA580C orange | existing waveform/transcript/caption/voice controls and B-roll interactions, where implemented |

## Implementation boundaries
- Styling-only by default. Preserve existing routes, component behavior, handlers, labels/accessible names, keyboard shortcuts, feature flags, forms, auth, role checks, tenant scoping, API contracts, credit/billing, actual loading/error/empty and progress states, private downloads and backend behavior.
- Audit main and active PRs before changes. Use global CSS semantic tokens and scoped per-feature overrides; no arbitrary global resets or framework migration. Existing React/Vite/React Router/Tailwind/Konva remain. CSS first; new animation dependencies only if justified, free and reviewed. No new pages/buttons or sample data in live mode. No new AI/media features inferred from design references.
- Animate user-triggered UI transitions (roughly 150–250ms), honor prefers-reduced-motion, keep focus visible, avoid motion that disrupts editing/playback, do not simulate processing or generate fake waveforms. Verify contrast, desktop/mobile, keyboard, light/dark, and reduced motion.
- Lovable is an isolated design reference tool, free credits only; no production data, credentials, public publishing, new backend/database, or paid dependencies. GPU OFF. No Azure/Supabase deployment, WineShopPOS or PROD changes.
- Earlier PR #1328 navigation-card prototype is NOT the locked theme implementation; hold merge and revise/reconcile any added navigation with the styling-only scope. No existing functional work should be overwritten.
- Next: baseline inventory and screenshot comparisons of actual screens using safe test fixtures if permitted; shared token/style implementation, then scoped F1–F7 visual overrides and accessibility/functional regression testing. One coordinated PR, exact-head four-job CI plus desktop/mobile Playwright, no deployment until separately authorized. Update canonical project documentation after accepted integration.

## Work log
2026-12-02: Owner confirmed Bloomberg global visual direction and all seven feature reference themes. Documentation only; no theme applied or tested in application. Bloomberg Terminal interpretation and initial palette are implementation assumptions recorded for review.

## 2026-12-02 implementation checkpoint — PR #1328
First consolidated source styling pass committed: frontend/src/retail-terminal-theme.css contains the terminal shell plus F1–F7 scoped CSS. Entry imports it after existing CSS. App.jsx adds only a visual data attribute to main for calendar, connections, publishing and social routes. Prior dashboard navigation-card prototype fully reverted to base. No new dependencies, routes, controls, handlers, backend calls, feature flags or generated media. Existing persisted light/dark preference and default retained; terminal dark palette is used when dark mode is selected. F4 retains its professional dark editor in either shell mode. F3/F5/F7 remain subject to existing availability and authorization; no new voice or AI capability implied.

Source inspection: verified DashboardOverview.jsx and dashboard-v2.css byte-for-byte identical to base a74e1908d78792b56fee4efa3485f022f41128dc; App.jsx and main.jsx identical after removing only the intended styling hooks. CSS balanced-brace and no remote asset import checks passed. Added tests/frontend/retail-terminal-theme.test.mjs (source-level assertions; execution pending). This is one consolidated batch with parallel read-only feature inventory, not seven separate agent runs or seven new Lovable projects. No additional Lovable credits used.

Remaining: exact-head four-job CI, full computed-style contrast and keyboard checks, desktop/mobile browser regression and live authenticated acceptance. Check nested feature palette conflicts and Chart.js label contrast; no new waveform, playback animation or simulated job progress. Coordinate active Claude work before merge. No deployment authorized; draft stays open. Canonical project state/next task/decisions/work log receipts after accepted integration.

## Second styling/animation acceptance checkpoint
Prior exact head 1d7aeb559096b42e792af3cc1bd9ec0bc8bf7b74 passed all four mandatory CI jobs (run 46834636077), including JavaScript tests, Vite build and existing mocked browser E2E. That receipt does not certify the subsequent changes.

Second pass: terminal-branded existing login form, improved campaign secondary/request/preview contrast, chart-axis colors subscribed to the existing theme preference (no new network or analytics changes), seven restrained motion treatments (bounded shimmer on real skeletons, focus/selection/card highlights). No animation of playhead, canvas geometry, numerical counts, synthetic audio or progress. Existing feature flags and handlers unchanged.

Added frontend/e2e/retail-terminal-theme.spec.mjs: four isolated Chromium CSS fixtures across 1280/390px and light/dark, seven accent assertions, representative contrast, focus, reduced motion, overflow, and an actual unauthenticated login route check with all external requests blocked. Tests use current Playwright CI configuration, no new workflow, no hosted data or credentials. They are not a full visual audit or all-feature authenticated acceptance. Exact latest-head CI pending; no claim of green until inspected. No screenshots requested, generated media, extra Lovable credits, GPU or deployment. Main auto-release policy means keep draft unmerged until explicitly authorized and visual review completed.

## Owner-requested isolated Azure preview
Owner explicitly requested a browser link for the new design before main integration. Candidate exact head 598298334344c670f98457ececab9c38a59808b8 passed Part 1 CI 46835693366 (4/4; 492 JS, 154 browser suite tests) and three supplementary workflows. Individual new browser-test names were not visible in retrieved logs. Prepare a named SWA preview environment theme1328 on existing DEV SWA retailgrowthai-dev-preview; never use the production deployment target. Preserve existing protected dev environment and Azure OIDC approvals, current main website, backend flags and credential scanner. No extra SKU or resource, GPU activation, migrations or paid AI call. Preview requires a verified successful upload and matching served source SHA before sharing a URL; possible capacity, branch/environment protection, CORS or auth redirect blockers must not be worked around. Full feature availability depends on existing DEV gates. No hosted preview claim yet.

## Owner-requested main integration and home polish
Owner could not review the complete design in the offline preview and explicitly requested merge into main and an addition on the home page. Interpreted the latter as a noninteractive seven-workspace color guide and a visually prominent black/amber home masthead. No new navigation, capability claims, sample metrics, business handlers or API calls. Existing campaign CTA, RLS-scoped metrics, routes, role checks and saved light/dark preference remain unchanged. Failed isolated preview workflow 46837299683 had zero deployment steps, twice, despite a successful exact-head CI gate; remove that PR-only workflow from the merge candidate. No protected settings changed. Normal main-based DEV release remains unchanged and retains its own protection. Latest-head CI and actual main/hosted acceptance required; prior 4/4 passes do not certify the home addition. The owner requested actual main integration; record merge only upon GitHub confirmation and hosted release only after verified served build. No paid AI/GPU/PROD/WineShopPOS.
