"""Translate an existing canonical F4 storyboard to the F7 review-only view.

The caller supplies a current server-owned approval snapshot, never browser
rights. This bridge does not issue grants, human approval, or render jobs.
F4's canonical fingerprint and F7's review-view hash are distinct contracts.
"""
from __future__ import annotations

from creative_contract import CreativeContractError
import json

from feature4_edit_execution import draft_fingerprint
from feature4_intent_compiler import compile_approved_storyboard


def build_feature7_review_view(draft, trusted_snapshot):
    """Validate the real F4 contract before exposing a minimal F7 review view."""
    compiled = compile_approved_storyboard(draft, trusted_snapshot)
    request = compiled["request"]
    scenes = []
    for raw in request["scenes"]:
        if (raw.get("asset_type") != "video"
                or raw.get("source_feature") != "retailer"):
            raise CreativeContractError(
                "Feature7 review currently supports retailer video scenes only")
        scenes.append({
            "asset_id": raw["asset_id"],
            "asset_type": "video",
            "source_feature": "retailer",
            "start": raw["start_time"],
            "duration": raw["duration"],
        })
    return {
        "draft": {
            "shop_id": request["shop_id"],
            "campaign_id": request["campaign_id"],
            "duration_seconds": request["duration_seconds"],
            "scenes": scenes,
        },
        "canonical_draft_sha256": draft_fingerprint(draft),
        # Exact draft_fingerprint bytes; persisted server-side with the review
        # (feature7_attach_review_draft) so the render worker can compile it.
        "canonical_draft_text": json.dumps(draft, sort_keys=True, ensure_ascii=False,
                                           separators=(",", ":"), allow_nan=False),
        "requires_current_source_grants": True,
        "requires_authoritative_db_persistence": True,
        "approved": False,
        "renderable": False,
    }
