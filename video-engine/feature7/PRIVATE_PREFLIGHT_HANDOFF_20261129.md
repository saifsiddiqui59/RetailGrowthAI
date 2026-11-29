# Feature7 F7-A/G/AB — private MP4 preflight

Current-main source hardening: explicit local file protocol, MOV demuxer, external data references disabled; reject intermediate directory symlinks even within private root. Existing real H264/AAC tests plus new positive/negative direct preflight test. Exact-head four-job CI pending. This is defense in depth, not atomic filesystem isolation, authenticated upload, hosted registry or RLS. No GPU/paid inference, PROD or WineShopPOS changes. Canonical status remains pending reviewed integration.
