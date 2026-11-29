# Task 5: offline frontend cutover and rollback build verification

2026-11-29. Task 2 is hosted accepted; signed Task 3 and worker Task 4 are not.
Keep tracked `frontend/.env.production` pointing at original Flex. This PR
builds Y1 and Flex variants of the same reviewed source with the single public
Vite origin override, preserving other feature flags. Both builds must have
valid SPA fallback, a consistent reachable asset graph and no mixed, stale
or foreign Azure Functions origin in any emitted JS. This is offline build
proof only, not a real signed browser test, a deployment, or proof of a
rollback on Azure. No deployment token, uploaded artifact, new cloud
resource or auto-cutover. The actual protected switch must wait for
Tasks 3–4 acceptance and review; preserve a tested rollback and verify served
SWA assets and live signed browser/latency behavior afterward.
