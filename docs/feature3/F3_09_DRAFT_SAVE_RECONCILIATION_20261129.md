# F3-09 / F3-13 — Private draft save reconciliation across navigation (2026-11-29)

Source review based on main 0411aa974b43095f0730ed79125a643a11fb5346, separate from PR #1178's advanced editor. A pending or uncertain save was forgotten by the old component-local guard after a day/shop/provider change. Returning to the same signed scope could allow a duplicate POST or let a stale receipt overwrite the new revision.

- Retain unresolved operations per signed API instance and exact day scope, with no browser persistence or stored credentials. Only an explicitly reconciled history and deliberate choice can unlock an uncertain POST.
- Use visit identity to prevent stale acknowledgement/CAS revision updates after navigation away and back. A late completion in a returned scope updates only generic pending/uncertain presentation, not old private metadata. Independent scopes can continue.
- Deterministic unit regressions cover simultaneous independent scopes, stale ticket settlement, required fresh history after navigation, and duplicate prevention. JSX checks cover visit identity and busy gate wiring.
- Limitation: component-local protection does not persist across a full unmount/page reload or replacement of the signed API object. Hosted cross-session and durable server idempotency acceptance remain separate. No automatic replay added; server JWT/RLS/CAS remains authoritative.

Exact-head full CI and latest-main review pending. No hosted deployment, cloud mutation, paid model, GPU, PROD, or WineShopPOS changes. Original F3-09/F3-13 acceptance unchanged.

## Mounted-workspace correction
The real PosterStudio keys its child by campaign/day and can hide it, so a component-local ref alone cannot retain pending/uncertain state. This follow-up reuses a provider-keyed in-memory guard across those remounts and subscribes current views to generic state changes. Old mounts settle only their own tickets, and new mounts must read fresh history before recovery. No browser-persistent data or API-session replacement continuity is claimed. Exact updated-head CI required.
