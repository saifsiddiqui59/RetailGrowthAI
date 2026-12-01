"""Feature #2 Creative Director: one structured creative plan for F3/F4/F5/F7.

`build_creative_plan` turns ONE persisted, RLS-read saved campaign day (the
canonical v1 object validated by `schemas.validate_campaign`) plus a
server-verified retailer context into a versioned, hashed creative plan:

* strategy, script, voiceover text, timed captions, storyboard scene
  directions, music brief/discovery, poster brief, motion directions and
  intelligent-editing hints.

The plan is deterministic, offline and zero-cost: no network, model, GPU,
billing or publishing. It never invents prices, discounts, stock or claims;
offer text is only carried from a server-verified retailer context. Every plan
is a DRAFT. Downstream projections bind the exact `plan_sha256` and refuse a
stale, edited or unapproved plan:

* `to_feature3_poster_brief` -> exact `poster-engine/content_bridge_v2` brief.
* `to_feature4_render_source` -> saved day for the existing F4 proposal issuer,
  plus narration/caption tracks, rejected if the saved day has changed.
* `to_feature5_motion_directions` -> `motion_direction_v1` shots accepted by
  `feature5_motion.wan22_motion_adapter.compile_motion_direction` (compile
  only; inference stays separately approved and GPU stays OFF).
* `to_feature7_review_inputs` -> `creative_plan_sha256` + expected script for
  the F7 signed-ASR transcript review, B-roll windows and caption rules.

Authorization (JWT, active membership, rights, review records) remains the
calling server's responsibility; nothing here is proof of permission.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from uuid import UUID, uuid5

from .schemas import ContractError, validate_campaign

SCHEMA = "retailgrowth.feature2.creative_plan.v1"
DURATION_SECONDS = 30
MAX_WORDS_PER_SECOND = 2.5
CAPTION_MAX_WORDS = 6
CAPTION_MAX_CHARS = 42
MOTION_SHOT_SECONDS = 5
MAX_PLAN_BYTES = 96_000
CATEGORIES = ("clothing", "restaurant", "technology", "general")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_WORD = re.compile(r"\S+")
_PLAN_KEYS = frozenset({
    "schema", "plan_version", "source", "retailer", "strategy", "script",
    "voiceover", "captions", "storyboard", "music", "poster", "motion",
    "editing", "review", "plan_sha256",
})
_RETAILER_KEYS = frozenset({"business_name", "category", "city", "verified_offer"})
_REFERENCE_KEYS = frozenset({
    "reference_media_id", "product_sku", "garment_lock", "reference_facts_sha256",
    "subject", "wardrobe", "character_continuity",
})
_GARMENT_LOCKS = ("color", "neckline", "sleeves", "hem", "embroidery")

_STYLE = {
    "clothing": {
        "audience": "Local shoppers looking for everyday and occasion outfits",
        "objective": "Bring shoppers into the store to try the featured looks",
        "middle": "Find a look that feels like you, and try it in store.",
        "poster_template": "fashion",
        "music": {"mood": "elegant", "energy": "medium", "tempo_bpm": [90, 115],
                  "instrumentation": "light percussion with warm melodic strings"},
        "environment": "bright, tidy boutique interior with soft depth of field",
        "lighting": "soft, even key light with a warm fill",
    },
    "restaurant": {
        "audience": "Nearby diners and families planning a meal out",
        "objective": "Invite diners to visit or order",
        "middle": "Come and share a good meal with the people you love.",
        "poster_template": "restaurant",
        "music": {"mood": "playful", "energy": "medium", "tempo_bpm": [95, 120],
                  "instrumentation": "acoustic guitar with light hand percussion"},
        "environment": "welcoming dining room with warm table-level detail",
        "lighting": "warm practical lighting with gentle highlights",
    },
    "technology": {
        "audience": "Learners and professionals exploring practical technology",
        "objective": "Encourage viewers to learn more and get in touch",
        "middle": "Here is one practical idea you can try this week.",
        "poster_template": "general",
        "music": {"mood": "modern", "energy": "medium", "tempo_bpm": [100, 124],
                  "instrumentation": "clean electronic pads with a steady pulse"},
        "environment": "clean, modern workspace with uncluttered background",
        "lighting": "neutral daylight-balanced soft light",
    },
    "general": {
        "audience": "Local customers who follow the business",
        "objective": "Grow awareness and invite customers to get in touch",
        "middle": "Here is an idea worth exploring with us.",
        "poster_template": "general",
        "music": {"mood": "calm", "energy": "low", "tempo_bpm": [80, 105],
                  "instrumentation": "soft piano with light ambient texture"},
        "environment": "clean storefront interior with natural depth",
        "lighting": "soft natural window light",
    },
}
_SHOT_TYPES = ("establishing medium wide", "medium product detail", "close-up hero detail")
_CAMERA = (
    {"framing": "medium wide", "lens": "35mm", "composition": "centered subject, rule of thirds headroom",
     "movement": "slow steady push-in"},
    {"framing": "medium", "lens": "50mm", "composition": "subject offset left with clear negative space",
     "movement": "gentle lateral glide"},
    {"framing": "close-up", "lens": "85mm", "composition": "tight centered detail",
     "movement": "near-static hold with subtle drift"},
)
_NEGATIVES = ["no extra people", "no clothing or product changes", "no malformed hands or faces",
              "no embedded text, letters or logos", "no flicker or warping"]


class CreativePlanError(ValueError):
    """The input or plan violates the Feature #2 creative plan contract."""


def _canonical(value) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise CreativePlanError("Creative plan is not canonical JSON") from exc


def _sha256(value) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _clean(value, label, maximum, *, required=True):
    if value is None and not required:
        return None
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or any(ord(ch) < 32 for ch in value) or "<" in value or ">" in value
            or "://" in value):
        raise CreativePlanError("Invalid " + label)
    return " ".join(value.split())


def _words_limit(text, limit):
    words = _WORD.findall(text)
    if len(words) <= limit:
        return " ".join(words)
    return " ".join(words[:limit]).rstrip(",;:-") + "."


def _sentence(text):
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def _retailer(value):
    if type(value) is not dict or not {"business_name", "category"} <= set(value) \
            or set(value) - _RETAILER_KEYS:
        raise CreativePlanError("Retailer context needs exact server-verified fields")
    category = value["category"]
    if category not in CATEGORIES:
        raise CreativePlanError("Unsupported retailer category")
    return {
        "business_name": _clean(value["business_name"], "business name", 70),
        "category": category,
        "city": _clean(value.get("city"), "city", 60, required=False),
        "verified_offer": _clean(value.get("verified_offer"), "verified offer", 85, required=False),
    }


def _captions(segments):
    cues = []
    for index, seg in enumerate(segments):
        words = _WORD.findall(seg["text"])
        chunks, current = [], []
        for word in words:
            candidate = current + [word]
            if current and (len(candidate) > CAPTION_MAX_WORDS
                            or len(" ".join(candidate)) > CAPTION_MAX_CHARS):
                chunks.append(current)
                candidate = [word]
            current = candidate
        if current:
            chunks.append(current)
        span = seg["end_ms"] - seg["start_ms"]
        total = sum(len(c) for c in chunks)
        cursor, used = seg["start_ms"], 0
        for chunk in chunks:
            used += len(chunk)
            end = seg["start_ms"] + (span * used) // total
            cues.append({"start_ms": cursor, "end_ms": end,
                         "text": " ".join(chunk)[:CAPTION_MAX_CHARS],
                         "voiceover_segment_index": index})
            cursor = end
    return cues


def build_creative_plan(*, campaign, day_id, retailer, music_recommendations=None):
    """Return a DRAFT creative plan for one saved day. Offline and deterministic.

    `music_recommendations` is optional output of
    `feature2_music_recommender.recommend_audio` computed by the caller (kept
    out of this module so the HTTP runtime closure stays small).
    """
    try:
        checked = validate_campaign(copy.deepcopy(campaign))
    except ContractError as exc:
        raise CreativePlanError("Saved campaign fails the v1 contract") from exc
    if checked["status"] != "DRAFT":
        raise CreativePlanError("Only a saved DRAFT campaign can be planned")
    matches = [d for d in checked["days"] if d["id"] == day_id]
    if len(matches) != 1:
        raise CreativePlanError("Day is not part of this shop's campaign")
    day = matches[0]
    ctx = _retailer(retailer)
    style = _STYLE[ctx["category"]]
    reel = day["instagram"]["reel"]
    shots = reel["storyboard"]
    if len(shots) > 12:
        raise CreativePlanError("Storyboard exceeds twelve scenes")
    business, topic, cta = ctx["business_name"], day["topic"], reel["cta"]
    day_uuid = UUID(day["id"])

    hook = _sentence(f"{topic}, from {business}")
    segments, scenes = [], []
    for index, shot in enumerate(shots):
        start, length = shot["start_seconds"], shot["duration_seconds"]
        if index == 0:
            line = hook
        elif index == len(shots) - 1:
            line = _sentence(cta)
        else:
            line = style["middle"]
        line = _words_limit(line, max(1, int(length * MAX_WORDS_PER_SECOND)))
        segments.append({"start_ms": start * 1000, "end_ms": (start + length) * 1000,
                         "text": line, "scene_index": index})
        variant = min(index, 2) if index < len(shots) - 1 or len(shots) == 1 else 2
        scenes.append({
            "scene_id": str(uuid5(day_uuid, f"scene:{index}")),
            "start_seconds": start, "duration_seconds": length,
            "asset_id": shot["asset_id"], "overlay_text": shot["overlay_text"],
            "direction": {
                "shot_type": _SHOT_TYPES[variant],
                "camera_movement": _CAMERA[variant]["movement"],
                "transition_in": "cut" if index == 0 else "fade",
                "animation_preset": "subtle_zoom",
                "on_screen_action": "Feature the retailer's own authorized photo; "
                                    "overlay text appears in the safe area",
            },
            "voiceover_segment_index": index,
        })

    full_text = " ".join(s["text"] for s in segments)
    music_recs = []
    if music_recommendations is not None:
        rec = music_recommendations
        if (type(rec) is not dict or rec.get("mode") != "DRAFT_AUDIO_RECOMMENDATIONS"
                or rec.get("shop_id") != day["shop_id"]
                or rec.get("selected_audio_id") is not None
                or rec.get("can_publish") is not False
                or type(rec.get("recommendations")) is not list
                or len(rec["recommendations"]) > 3):
            raise CreativePlanError("Music recommendations must be review-only for this shop")
        for row in rec["recommendations"]:
            if type(row) is not dict or row.get("can_attach_to_export") is not False:
                raise CreativePlanError("Music recommendation cannot be attached")
            music_recs.append({
                "audio_id": _clean(row.get("audio_id"), "audio ID", 100),
                "source": _clean(row.get("source"), "audio source", 40),
                "title": _clean(row.get("title"), "track title", 180),
                "relevance_score": row.get("relevance_score"),
                "rights_status": _clean(row.get("rights_status"), "rights status", 60),
            })
            if type(music_recs[-1]["relevance_score"]) not in (int, float):
                raise CreativePlanError("Invalid relevance score")

    motion_shots = []
    for scene_index, scene in enumerate(scenes):
        count = scene["duration_seconds"] // MOTION_SHOT_SECONDS
        variant = min(scene_index, 2)
        for j in range(count):
            motion_shots.append({
                "shot_id": str(uuid5(day_uuid, f"shot:{scene_index}:{j}")),
                "scene_id": scene["scene_id"],
                "shot_start_seconds": scene["start_seconds"] + j * MOTION_SHOT_SECONDS,
                "duration_seconds": MOTION_SHOT_SECONDS,
                "scene_goal": _words_limit(
                    f"Present {topic.lower()} for {business} with the product in clear focus", 30),
                "camera": dict(_CAMERA[variant]),
                "lighting": style["lighting"],
                "environment": style["environment"],
                "choreography": [
                    {"start_seconds": 0, "end_seconds": 2,
                     "human_action": "begins in a relaxed natural pose and turns slightly toward camera",
                     "camera_action": _CAMERA[variant]["movement"],
                     "fabric_response": "fabric moves gently and naturally with the turn"},
                    {"start_seconds": 2, "end_seconds": MOTION_SHOT_SECONDS,
                     "human_action": "settles into a confident still pose showing the product",
                     "camera_action": "eases to a steady centered hold",
                     "fabric_response": "fabric settles without changing shape or pattern"},
                ],
                "negative_constraints": list(_NEGATIVES),
            })
    for i, shot in enumerate(motion_shots):
        shot["previous_shot_id"] = motion_shots[i - 1]["shot_id"] if i else None
        shot["next_shot_id"] = motion_shots[i + 1]["shot_id"] if i + 1 < len(motion_shots) else None

    broll = []
    for scene in scenes[1:]:
        broll.append({"at_ms": scene["start_seconds"] * 1000, "max_duration_ms": 2000,
                      "reason": "scene boundary; keep narration audible under cutaway"})

    plan = {
        "schema": SCHEMA, "plan_version": 1,
        "source": {
            "shop_id": day["shop_id"], "campaign_id": day["campaign_id"],
            "day_id": day["id"], "day_index": day["day_index"],
            "scheduled_date": day["scheduled_date"],
            "source_day_sha256": _sha256(day),
        },
        "retailer": ctx,
        "strategy": {
            "objective": style["objective"],
            "audience": style["audience"] + (f" in {ctx['city']}" if ctx["city"] else ""),
            "angle": topic, "key_message": hook, "cta": cta,
            "channels": ["instagram_reel", "instagram_post", "linkedin_post", "poster"],
            "posting_date": day["scheduled_date"],
        },
        "script": {"hook": hook, "beats": [s["text"] for s in segments[1:-1]],
                   "cta_line": segments[-1]["text"], "duration_seconds": DURATION_SECONDS,
                   "instagram_caption": day["instagram"]["caption"],
                   "linkedin_post": day["linkedin"]["post_text"],
                   "hashtags": list(day["linkedin"]["hashtags"])},
        "voiceover": {"language": "en-IN", "max_words_per_second": MAX_WORDS_PER_SECOND,
                      "segments": segments, "full_text": full_text,
                      "voice_selected": None, "synthesis_approved": False},
        "captions": {"max_chars_per_cue": CAPTION_MAX_CHARS, "burn_in": True,
                     "cues": _captions(segments)},
        "storyboard": {"duration_seconds": DURATION_SECONDS, "aspect_ratio": "9:16",
                       "scenes": scenes},
        "music": {"brief": copy.deepcopy(style["music"]), "recommendations": music_recs,
                  "selected_audio_id": None, "music_asset_id": None,
                  "rights_gate": "CURRENT_PRIVATE_LICENSE_AND_PLATFORM_REVIEW_REQUIRED"},
        "poster": {
            "headline": _words_limit(topic, 14)[:100],
            "cta": cta, "offer_text": ctx["verified_offer"],
            "visual_brief": _words_limit(
                f"{style['poster_template'].replace('_', ' ')} poster for {business}: {topic}. "
                "Use only the retailer's authorized product photo and brand colors; "
                "no prices, discounts or claims unless approved.", 120)[:800],
            "template": style["poster_template"], "format": "square",
        },
        "motion": {"shot_seconds": MOTION_SHOT_SECONDS, "shots": motion_shots,
                   "requires_feature3_reference": True, "inference_approved": False},
        "editing": {"preserve_voiceover": True, "preserve_captions": True,
                    "max_silence_trim_ms": 600, "broll_windows": broll,
                    "subtitle_source": "voiceover.segments"},
        "review": {"state": "DRAFT", "human_review_required": True, "can_publish": False,
                   "can_submit_provider": False, "gpu_enabled": False,
                   "paid_calls_performed": 0},
    }
    plan["plan_sha256"] = _sha256(plan)
    return validate_creative_plan(plan)


def validate_creative_plan(plan):
    """Fail closed on unknown keys, tampering, timeline drift or approval flags."""
    if type(plan) is not dict or set(plan) != _PLAN_KEYS or plan["schema"] != SCHEMA \
            or plan["plan_version"] != 1:
        raise CreativePlanError("Unknown creative plan version")
    if len(_canonical(plan).encode("utf-8")) > MAX_PLAN_BYTES:
        raise CreativePlanError("Creative plan exceeds size bound")
    digest = plan["plan_sha256"]
    if not isinstance(digest, str) or not _SHA.fullmatch(digest) or \
            _sha256({k: v for k, v in plan.items() if k != "plan_sha256"}) != digest:
        raise CreativePlanError("Creative plan hash mismatch (edited or corrupted)")
    review = plan["review"]
    if review != {"state": "DRAFT", "human_review_required": True, "can_publish": False,
                  "can_submit_provider": False, "gpu_enabled": False,
                  "paid_calls_performed": 0}:
        raise CreativePlanError("A plan never self-approves, publishes or enables GPU")
    board = plan["storyboard"]
    cursor = 0
    for index, scene in enumerate(board["scenes"]):
        if scene["start_seconds"] != cursor or scene["voiceover_segment_index"] != index:
            raise CreativePlanError("Storyboard gap or overlap")
        cursor += scene["duration_seconds"]
    if cursor != DURATION_SECONDS or board["duration_seconds"] != DURATION_SECONDS:
        raise CreativePlanError("Storyboard must total thirty seconds")
    for seg in plan["voiceover"]["segments"]:
        seconds = (seg["end_ms"] - seg["start_ms"]) / 1000
        if len(_WORD.findall(seg["text"])) > seconds * MAX_WORDS_PER_SECOND:
            raise CreativePlanError("Voiceover segment too long to speak naturally")
    last = 0
    for cue in plan["captions"]["cues"]:
        if cue["start_ms"] != last or cue["end_ms"] <= cue["start_ms"] or \
                len(cue["text"]) > CAPTION_MAX_CHARS:
            raise CreativePlanError("Caption cue timing or length invalid")
        last = cue["end_ms"]
    if last != DURATION_SECONDS * 1000:
        raise CreativePlanError("Captions must cover the narration timeline")
    music = plan["music"]
    if music["selected_audio_id"] is not None or music["music_asset_id"] is not None:
        raise CreativePlanError("Music needs a separate rights-cleared selection")
    if plan["motion"]["inference_approved"] is not False:
        raise CreativePlanError("Motion inference is approved outside the plan")
    return plan


def _approved(plan, approved_plan_sha256, approved_version):
    validate_creative_plan(plan)
    if approved_plan_sha256 != plan["plan_sha256"]:
        raise CreativePlanError("Approval belongs to a different plan revision")
    if type(approved_version) is not int or approved_version < 1:
        raise CreativePlanError("Approved version required")


def to_feature3_poster_brief(plan, *, approved_plan_sha256, approved_version):
    """Exact `content_bridge_v2` approved brief, after the server's review record."""
    _approved(plan, approved_plan_sha256, approved_version)
    src, poster = plan["source"], plan["poster"]
    return {
        "shop_id": src["shop_id"], "campaign_id": src["campaign_id"],
        "day_id": src["day_id"], "approved_version": approved_version,
        "review_state": "APPROVED", "headline": poster["headline"],
        "cta": poster["cta"], "offer_text": poster["offer_text"],
        "visual_brief": poster["visual_brief"],
    }


def to_feature4_render_source(plan, *, campaign):
    """Inputs for the existing F4 saved-campaign proposal + narration tracks.

    The caller re-reads the campaign with the retailer JWT. A day edited after
    planning is refused so F4 never renders narration for different copy.
    """
    validate_creative_plan(plan)
    src = plan["source"]
    if type(campaign) is not dict or campaign.get("id") != src["campaign_id"] \
            or campaign.get("shop_id") != src["shop_id"]:
        raise CreativePlanError("Campaign belongs to another shop or campaign")
    days = [d for d in campaign.get("days") or [] if isinstance(d, dict)
            and d.get("id") == src["day_id"]]
    if len(days) != 1 or _sha256(days[0]) != src["source_day_sha256"]:
        raise CreativePlanError("Saved day changed after planning; re-plan first")
    return {
        "campaign": copy.deepcopy(campaign), "day_id": src["day_id"],
        "creative_plan_sha256": plan["plan_sha256"],
        "narration": copy.deepcopy(plan["voiceover"]["segments"]),
        "captions": copy.deepcopy(plan["captions"]["cues"]),
        "scene_directions": [copy.deepcopy(s["direction"]) for s in plan["storyboard"]["scenes"]],
        "music_brief": copy.deepcopy(plan["music"]["brief"]),
    }


def to_feature5_motion_directions(plan, *, approved_reference):
    """`motion_direction_v1` shots; F3 supplies the approved reference facts."""
    validate_creative_plan(plan)
    if type(approved_reference) is not dict or set(approved_reference) != _REFERENCE_KEYS:
        raise CreativePlanError("Feature3 approved reference facts required")
    ref = approved_reference
    if not isinstance(ref["reference_facts_sha256"], str) or \
            not _SHA.fullmatch(ref["reference_facts_sha256"]):
        raise CreativePlanError("Invalid Feature3 reference fingerprint")
    garment = ref["garment_lock"]
    if type(garment) is not dict or set(garment) != set(_GARMENT_LOCKS):
        raise CreativePlanError("Garment preservation facts required")
    garment = {k: _clean(garment[k], "garment " + k, 120) for k in _GARMENT_LOCKS}
    subject = _clean(ref["subject"], "subject", 300)
    wardrobe = _clean(ref["wardrobe"], "wardrobe", 300)
    continuity = _clean(ref["character_continuity"], "continuity", 300)
    sku = _clean(ref["product_sku"], "product SKU", 80)
    media = _clean(ref["reference_media_id"], "reference media", 80)
    src = plan["source"]
    out = []
    for shot in plan["motion"]["shots"]:
        prompt = (
            f"{subject}, wearing {wardrobe}. {shot['scene_goal']}. One continuous "
            f"{shot['camera']['framing']} shot on a {shot['camera']['lens']} lens with a "
            f"{shot['camera']['movement']}; {shot['lighting']}; {shot['environment']}. "
            f"Keep the garment exactly as in the approved first frame: color {garment['color']}, "
            f"neckline {garment['neckline']}, sleeves {garment['sleeves']}, hem {garment['hem']}, "
            f"embroidery {garment['embroidery']}. Natural stable hands and face, realistic fabric motion."
        )
        if len(prompt) > 1600:
            raise CreativePlanError("Motion prompt exceeds the reviewed budget")
        out.append({
            "contract": "motion_direction_v1", "shop_id": src["shop_id"],
            "campaign_id": src["campaign_id"], "scene_id": shot["scene_id"],
            "shot_id": shot["shot_id"], "shot_start_seconds": shot["shot_start_seconds"],
            "duration_seconds": shot["duration_seconds"], "reference_media_id": media,
            "product_sku": sku, "garment_lock": dict(garment),
            "scene_goal": shot["scene_goal"], "subject": subject,
            "character_continuity": continuity, "wardrobe": wardrobe,
            "camera": dict(shot["camera"]), "lighting": shot["lighting"],
            "environment": shot["environment"],
            "choreography": copy.deepcopy(shot["choreography"]),
            "generation_prompt": prompt,
            "negative_constraints": list(shot["negative_constraints"]),
            "requested_profile": {"kind": "image_to_video", "aspect_ratio": "9:16",
                                  "target_width": 1080, "target_height": 1920,
                                  "target_fps": 24, "provider_profile_verified": False,
                                  "inference_approved": False},
            "previous_shot_id": shot["previous_shot_id"], "next_shot_id": shot["next_shot_id"],
            "reference_facts_sha256": ref["reference_facts_sha256"],
        })
    return out


def to_feature7_review_inputs(plan):
    """Script and editing rules F7 uses for signed-ASR review and B-roll edits."""
    validate_creative_plan(plan)
    src = plan["source"]
    return {
        "shop_id": src["shop_id"], "campaign_id": src["campaign_id"],
        "day_id": src["day_id"], "creative_plan_sha256": plan["plan_sha256"],
        "expected_script": plan["voiceover"]["full_text"],
        "voiceover_segments": copy.deepcopy(plan["voiceover"]["segments"]),
        "caption_cues": copy.deepcopy(plan["captions"]["cues"]),
        "broll_windows": copy.deepcopy(plan["editing"]["broll_windows"]),
        "preserve_voiceover": True, "preserve_captions": True,
        "max_silence_trim_ms": plan["editing"]["max_silence_trim_ms"],
    }
