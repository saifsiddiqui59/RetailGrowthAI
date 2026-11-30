"""Review-only fullscreen B-roll projection using existing F4 scene primitives.

No rights issuance, audio registration, approval, persistence or rendering.
The coordinator must review the NEW storyboard, register the exact derived
original audio with current same-shop rights, and approve its caption timing
before passing any result to the existing F4 compiler. No inset simulation.
"""
from __future__ import annotations

import copy
import math

from creative_contract import CreativeContractError, safe_ref
from feature4_edit_execution import draft_fingerprint
from feature4_review_bridge import build_feature7_review_view


def require(ok, reason):
    if not ok:
        raise CreativeContractError(reason)


def millis(value):
    require(type(value) in (float,int) and math.isfinite(value)
            and value>=0 and value<=3600 and abs(value*1000-round(value*1000))<.000001,
            "Invalid reviewed millisecond clock")
    return round(value*1000)


def build_fullscreen_broll_review(draft, snapshot, proposal):
    """Narrow one-source fullscreen cutaway proposal, no automatic approval."""
    view=build_feature7_review_view(draft,snapshot)
    require(len(draft["scenes"])==1 and draft["mode"]=="media" and
            draft.get("voiceover_asset_id") is None and draft["music_asset_id"] is None,
            "One original speaking scene without another audio bed required")
    require(type(proposal) is dict and proposal.get("source_feature")=="feature7" and
            proposal.get("approved") is False and proposal.get("renderable") is False and
            proposal.get("review_status")=="NEEDS_REVIEW" and
            proposal.get("shop_id")==snapshot["shop_id"] and
            proposal.get("campaign_id")==snapshot["campaign_id"],
            "Current review-only tenant/campaign proposal required")
    # The review-view digest is only a stale-data fence, not authorization.
    hint=copy.deepcopy(view["draft"])
    for row in hint["scenes"]:
        for key in ("start","duration"):
            if type(row[key]) is float and row[key].is_integer():
                row[key]=int(row[key])
    require(proposal.get("draft_sha256_hint")==draft_fingerprint(hint),
            "Stale source review view")
    edits=proposal.get("scenes")
    cues=proposal.get("broll_advisory")
    require(type(edits) is list and len(edits)==1 and type(cues) is list and
            1<=len(cues)<=3,"Bounded fullscreen cutaway review required")
    edit=edits[0]
    original=draft["scenes"][0]
    require(not any(original.get(key) is not None for key in
                    ("offer","poster_overlay_asset_id","sfx_asset_id")) and
            original.get("mute_source",False) is False and
            not snapshot["script"].get("transcript"),
            "Existing overlays or caption/audio changes require separate review")
    source_id=original["asset_id"]
    total=millis(draft["duration_seconds"])
    require(type(edit) is dict and edit.get("source_scene_index")==0 and
            millis(edit.get("duration"))==total and edit.get("mute_source") is False,
            "Unreviewed original source edit")
    trim=millis(edit.get("trim_start"))
    next_draft=copy.deepcopy(draft)
    scenes=[]
    cursor=0
    def add_scene(start,end,asset_id,video_trim_ms=None):
        require(end-start>=500,"Cutaway leaves a sub-half-second scene")
        row={"start":start/1000,"duration":(end-start)/1000,
             "asset_id":asset_id,"headline":original["headline"],
             "transition":"cut","animation_preset":original.get("animation_preset","subtle_zoom")}
        if video_trim_ms is not None:
            # This is a proposed split: one continuous, separately reviewed
            # derived audio track is REQUIRED before a render may be approved.
            row.update(trim_start=video_trim_ms/1000,mute_source=True)
        scenes.append(row)
    for cue in cues:
        require(type(cue) is dict and cue.get("source_scene_index")==0 and
                cue.get("mode")=="fullscreen" and cue.get("review_required") is True and
                cue.get("feature4_insertion_supported") is False,
                "Only explicit review-only fullscreen cutaways supported")
        asset=safe_ref(cue.get("asset_id"),"B-roll asset")
        row=snapshot["assets"].get(asset)
        require(asset!=source_id and type(row) is dict and row.get("shop_id")==snapshot["shop_id"]
                and row.get("approved") is True and row.get("kind") in ("image","video")
                and row.get("source_feature")=="retailer","Current owned same-shop image or video required")
        a,b=cue.get("source_start_ms"),cue.get("source_end_ms")
        require(type(a) is int and type(b) is int and trim<=a<b<=trim+total,
                "Invalid source-anchored cutaway clock")
        start,end=a-trim,b-trim
        require(cue.get("timeline_start_ms")==start and start>=cursor+500 and
                end-start>=500 and end<=total-500,"Overlapping or out-of-range cutaway")
        add_scene(cursor,start,source_id,trim+cursor)
        # The cutaway video starts at zero and is ALWAYS muted: its own
        # audio cannot replace the independently reviewed original track.
        # Existing F4 native validation rejects any short cutaway media.
        add_scene(start,end,asset,0 if row["kind"]=="video" else None)
        cursor=end
    add_scene(cursor,total,source_id,trim+cursor)
    next_draft["scenes"]=scenes
    # Never give the proposed draft an independently unverified narration ID.
    return {"version":"feature7_fullscreen_broll_review_v1",
            "shop_id":snapshot["shop_id"],"campaign_id":snapshot["campaign_id"],
            "original_draft_sha256":view["canonical_draft_sha256"],
            "proposed_draft_sha256":draft_fingerprint(next_draft),
            "proposed_draft":next_draft,
            "original_audio_extraction":{"asset_id":source_id,"start_ms":trim,
                                         "duration_ms":total},
            "requires_verified_original_audio_registration":True,
            "requires_independent_caption_and_storyboard_review":True,
            "requires_authoritative_db_persistence":True,
            "approved":False,"renderable":False}
