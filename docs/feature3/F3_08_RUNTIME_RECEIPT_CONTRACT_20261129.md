# F3-08 — Private generated PNG runtime receipt contract (2026-11-29)

Source inspection on main 0411aa974b43095f0730ed79125a643a11fb5346 identified two concrete positive-path incompatibilities: the current runtime passed the minimal TenantStore generated-asset projection directly to a reader that requires exact asset/shop/source/bucket identity, then rejected the reader's real structured receipt because it expected bare bytes. Earlier mocked positive tests returned bytes rather than the real reader contract.

Use the existing VerifiedGeneratedAssetTenant adapter, then validate the exact scoped immutable structured receipt and preserve it for the canonical HTTP binary boundary. Add real Pillow PNG, real reader and real HTTP adapter composition with isolated synthetic JWT, RLS, current rights and Storage; add malformed/foreign/raw receipt negatives. Preserve project/JWKS/rights gates and post-read binding checks.

This patch does not bind a live authoritative rights provider, activate either private PNG HTTP route, modify Azure/Y1 or grant customer rights. The rights authority's output digest/revision must be pinned to the actual immutable output as part of the reviewed live binding; the synthetic composition explicitly pins the digest. Exact-head mandatory CI and latest-main review pending. GPU, paid inference, hosted SQL, PROD and WineShopPOS untouched.
