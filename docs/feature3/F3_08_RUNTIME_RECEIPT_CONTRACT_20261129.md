# F3-08 — Private generated PNG runtime receipt contract (2026-11-29)

Source inspection on main 0411aa974b43095f0730ed79125a643a11fb5346 identified two concrete positive-path incompatibilities: the current runtime passed the minimal TenantStore generated-asset projection directly to a reader that requires exact asset/shop/source/bucket identity, then rejected the reader's real structured receipt because it expected bare bytes. Earlier mocked positive tests returned bytes rather than the real reader contract.

Use the existing VerifiedGeneratedAssetTenant adapter, then validate the exact scoped immutable structured receipt and preserve it for the canonical HTTP binary boundary. Add real Pillow PNG, real reader and real HTTP adapter composition with isolated synthetic JWT, RLS, current rights and Storage; add malformed/foreign/raw receipt negatives. Preserve project/JWKS/rights gates and post-read binding checks.

This patch does not bind a live authoritative rights provider, activate either private PNG HTTP route, modify Azure/Y1 or grant customer rights. The rights authority's output digest/revision must be pinned to the actual immutable output as part of the reviewed live binding; the synthetic composition explicitly pins the digest. Exact-head mandatory CI and latest-main review pending. GPU, paid inference, hosted SQL, PROD and WineShopPOS untouched.

## Authoritative digest/revision follow-up
The real current-rights adapter now exposes a validated immutable SHA/revision pair while retaining its boolean API for existing callers. The private reader rejects a rights digest that differs from the registered SHA-named object before Storage, and rejects a changed revision during the second rights read. Real-reader/HTTP synthetic regressions cover the unpinned runtime success, wrong digest and revision drift; no hosted activation or independent rights authority is claimed. Exact updated-head CI required.

### Package-closure compatibility correction

Inject the authoritative snapshot callback explicitly from the source-only runtime and rights binding; the packaged reader must not import excluded source-only modules. Its legacy `_current` triple remains unchanged for isolated callers; `read` opts into a four-field digest/revision snapshot and checks both ends. Malformed snapshot callbacks or receipts fail closed. No package allowlist expansion, hosted activation, or rights grant.
