"""The single owner-approved Feature 2 real AI profile on DEV Y1 (issue #403).

Standalone (stdlib only) so protected workflows can check a Y1 settings map
without importing Azure or fixture helpers. Owner approved 2026-12-02: real
GPT-4.1 Mini campaign text on DEV with a hard USD 5 project-wide cap enforced
in SQL (feature2_ai_global_cap). Exactly the existing South India provider,
the verified Microsoft public rates and the USD 0.05 per-call bound.
"""
import re

PROVIDER_ACCOUNT = "rgai-dev-openai-d4e5ddbd"
PROVIDER_DEPLOYMENT = "rgai-gpt-41-mini"
PROVIDER_ORIGIN = "https://" + PROVIDER_ACCOUNT + ".openai.azure.com"
PROVIDER_STAGE_OWNER = "RGAI_P0249_PROVIDER_STAGE_RUN_ID"
METERED_FLAG = "RETAIL_ENABLE_METERED_CAMPAIGN_PLANNER"
REAL_AI_FLAG = "RETAIL_FEATURE2_REAL_AI_ENABLED"
FOUNDRY = ("RETAIL_FOUNDRY_ENDPOINT", "RETAIL_FOUNDRY_DEPLOYMENT", "RETAIL_FOUNDRY_API_KEY")
APPROVED_REAL_AI_RATES = {"RETAIL_FEATURE2_INPUT_USD_PER_MILLION": "0.44",
                          "RETAIL_FEATURE2_OUTPUT_USD_PER_MILLION": "1.76",
                          "RETAIL_FEATURE2_MAX_CALL_USD": "0.05"}
REAL_AI_ENABLE_OWNER = "RGAI_F2_REAL_AI_ENABLE_RUN_ID"


def zero_paid_profile(target):
    return (all(target.get(k, "false") == "false" for k in (REAL_AI_FLAG, METERED_FLAG))
            and not any(k in target for k in (*FOUNDRY, PROVIDER_STAGE_OWNER)))


def approved_real_ai_profile(target):
    """Exact provider, rates, both flags and the protected enable run marker."""
    key = target.get(FOUNDRY[2])
    return (target.get(REAL_AI_FLAG) == "true" and target.get(METERED_FLAG) == "true"
            and target.get(FOUNDRY[0]) in (PROVIDER_ORIGIN, PROVIDER_ORIGIN + "/")
            and target.get(FOUNDRY[1]) == PROVIDER_DEPLOYMENT
            and isinstance(key, str) and 8 <= len(key) <= 4096
            and all(32 < ord(c) < 127 for c in key)
            and all(target.get(k) == v for k, v in APPROVED_REAL_AI_RATES.items())
            and bool(re.fullmatch(r"[1-9][0-9]{1,19}", target.get(REAL_AI_ENABLE_OWNER) or ""))
            and PROVIDER_STAGE_OWNER not in target)
