"""Projection of the existing, server-verified F7 edit approval; review only.
No new approval, billing, storage, rendering, or mutation of original plan.
"""
import hashlib
import json
import math
import re

class PreparationPlanError(ValueError):
    pass

def digest(document):
    return hashlib.sha256(json.dumps(document,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def plan_source_preparation(request,manifest,*,approved_request_sha256,approved_manifest_sha256,enabled=False):
    if enabled is not True:
        raise PreparationPlanError("Experimental preparation disabled")
    if not isinstance(request,dict) or not isinstance(manifest,dict):
        raise PreparationPlanError("Server compiled request and manifest required")
    if any(not isinstance(x,str) or not re.fullmatch(r"[a-f0-9]{64}",x) for x in (approved_request_sha256,approved_manifest_sha256)):
        raise PreparationPlanError("Trusted review digests required")
    if digest(request)!=approved_request_sha256 or digest(manifest)!=approved_manifest_sha256:
        raise PreparationPlanError("Approved inputs changed")
    if not request.get("shop_id") or request["shop_id"]!=manifest.get("shop_id"):
        raise PreparationPlanError("Tenant mismatch")
    edit=request.get("edit_plan",{})
    if edit.get("source_feature")!="feature7" or edit.get("approved") is not True or edit.get("timeline_version")!="creative_reel_v1" or not edit.get("approval_id"):
        raise PreparationPlanError("Approved F7 edit required")
    from creative_contract import render_inputs
    bound=render_inputs(request,manifest)
    if bound.audit.get("source_edit_approval")!=edit["approval_id"] or bound.audit.get("video_job_id")!=request["video_job_id"] or bound.manifest.get("shop_id")!=request["shop_id"]:
        raise PreparationPlanError("Lineage mismatch")
    candidates,skipped=[],[]
    assets=bound.manifest["assets"]
    for index,scene in enumerate(bound.plan["scenes"]):
        asset=scene.get("asset_id")
        if not asset or assets[asset]["kind"]!="video":
            skipped.append({"scene_order":index,"reason":"not_video"})
            continue
        if "trim_start" not in scene:
            skipped.append({"scene_order":index,"reason":"no_explicit_trim"})
            continue
        start,span=scene["trim_start"],scene["duration"]
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in (start,span)):
            raise PreparationPlanError("Invalid trim interval")
        if start<0 or span<=0 or start+span>600:
            skipped.append({"scene_order":index,"reason":"outside_pilot_budget"})
            continue
        candidates.append({"scene_order":index,"asset_id":asset,"operation":"TRIM","start":start,"end":round(start+span,6),
                           "requires_source_probe":True,"requires_compositor_equivalence":True})
    return {"status":"ADVISORY_ONLY","request_sha256":approved_request_sha256,"manifest_sha256":approved_manifest_sha256,
            "approval_id":edit["approval_id"],"job_id":request["video_job_id"],"candidates":candidates,"skipped":skipped,
            "execution_enabled":False,"retain_original_compositor":True}
