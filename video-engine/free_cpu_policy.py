"""Allowlisted experimental CPU routes; never selects a paid fallback.
This is a local qualification policy, not a provider billing meter or
authorization to run the hosted service. Unknown operations fail closed.
"""
from types import MappingProxyType

class CostPolicyError(ValueError):
    pass

FREE_CPU_ROUTES=MappingProxyType({
    "source_preview": ("kajiyama",),
    "face_framing": ("yunet_ffmpeg",),
    "sound_effect": ("earshot",),
    "compose": ("hyperframes",),
    "caption_review": ("local_contract",),
    "animation_layout": ("local_contract",),
})
ALLOWED_EXECUTION=frozenset(("github_standard_public_cpu","local_cpu"))

def require_free_route(*,operation,engine,execution,enabled=False):
    if enabled is not True:
        raise CostPolicyError("Opt-in CPU evaluation required")
    if type(execution) is not str or execution not in ALLOWED_EXECUTION:
        raise CostPolicyError("Only approved CPU evaluation environments")
    if type(operation) is not str or type(engine) is not str or engine not in FREE_CPU_ROUTES.get(operation,()):
        raise CostPolicyError("Unknown, paid, or unqualified engine; no fallback")
    return {"operation":operation,"engine":engine,"execution":execution,
            "paid_api_allowed":False,"gpu_allowed":False,"fallback":None}
