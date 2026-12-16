#!/usr/bin/env python3
"""Creative Director story mode: write a long cartoon story script
(several minutes, many scenes, character dialogue) for a CPU-only 2D video.

  write   brief JSON -> story JSON + Markdown script, in passes:
          1. outline   - title, logline, one scene per ~70 s, each with a
                         set, music mood, summary and comic beats;
          2. scene     - one call per scene: beats of dialogue and action
                         (speaker, line, emotion, camera, fx, sfx);
          3. review    - one call per scene: a senior writer punches up the
                         jokes, keeps it kind and age-appropriate, keeps
                         continuity, and fixes line length.
          A failed review keeps the valid draft. Everything the model returns
          is checked against fixed lists (sets, cameras, emotions, fx, sfx,
          cast), so the renderer only ever sees things it can draw.
  sample  offline example story (no model, no network).

No GPU and no images: the only cost is AI text tokens (about INR 2-4 per
scene on GPT-5.4 mini). Uses the existing DEV Foundry deployment and the
transport from ad_reel_make.py (RGAI_FOUNDRY_ENDPOINT / _DEPLOYMENT /
_API_KEY, optional RGAI_DIRECTOR_DEPLOYMENT). Logs hold counts, tokens and
cost only. The brief is fiction written by the owner, not retailer data.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

SCHEMA = "retailgrowthai.story_script.v1"
SETS = {
    "classroom": "a daytime school classroom with blackboard, desks and chairs",
    "village": "a sunny village courtyard with houses and trees, suitable for a narrated flashback",
    "room": "a cosy flat: desk with laptop by a window, golden hour",
    "room_night": "the same flat at night, curtains closed, lamp light",
    "lane": "the lane below the flat: brick wall, the flat's window above, a pile of soft cushions",
    "mwindow": "night street under the heroine's window, a grumpy neighbour's window above",
    "door": "the heroine's front door and doorstep, daytime",
    "stage": "a college stage with spotlights, a host's podium and an audience",
    "roof": "a rooftop terrace at night under stars and a city skyline",
    "roof_party": "the same rooftop decorated: fairy lights, cushions, snacks, a projector screen",
}


def _library_sets():
    """Ready backgrounds from the story asset library (story_video/library/catalog.json)."""
    try:
        cat = json.loads((Path(__file__).resolve().parent / "story_video/library/catalog.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return {b["set"]: b["writer"] for b in cat.get("backgrounds", [])
            if b.get("status") == "ready" and b.get("file") and b.get("set") and b.get("writer")}


SETS.update(_library_sets())
EMOTIONS = ("neutral", "happy", "sad", "angry", "surprised", "shy", "smug", "crying", "laughing", "singing",
            "dancing", "cheering", "worried", "sleepy", "loving", "serious", "busy_typing")
FX = ("hearts", "bulb", "sweat", "anger", "stars", "sparkle", "money", "confetti", "fireworks", "notes",
      "splash", "drips", "bigheart", "drama", "flash")
SFX = ("typing", "hop", "land", "whistle", "run", "skid", "cheer", "giggle", "boing", "slam", "kaching",
       "strum", "splash", "knock", "door", "drumroll", "crowd", "gasp", "crickets", "aww", "chime", "fail",
       "record", "idea", "glint", "fireworks", "steps", "huff")
MOVES = ("none", "enter_left", "enter_right", "exit_left", "exit_right", "approach", "back_away", "jump",
         "spin", "fall", "run_across", "hug", "nuzzle", "dance", "wave", "point", "facepalm", "hide", "peek",
         "shiver", "sneeze", "shrug", "high_five", "kneel", "slip")
MUSIC = ("theme", "sneak", "guitar", "drop", "piano", "dance", "stop")
CAMERA = re.compile(r"^(wide|(cu|mcu):[a-z]+|two:[a-z]+,[a-z]+)$")
CAST_LIBRARY = {
    "sheru": "orange tabby tomcat, round glasses, navy hoodie",
    "mishti": "fluffy white she-cat, pink bow, pearl collar",
    "chiku": "small ginger cat in a red cap",
    "grey": "grey tomcat with a red bandana (gang leader)",
    "black": "black cat with a gold chain",
    "tux": "tuxedo cat in sunglasses",
    "fluffy": "big fluffy brown cat",
    "aunty": "lilac neighbour aunty cat with hair curlers",
    "host": "beige cat in a red bow tie (stage host)",
}
# Stable actor IDs are transport slots, not character identities. Only bounded
# renderer values from model-created character designs survive validation.
APPEARANCE_VALUES = {
    "species": ("human", "cat"),
    "age": ("child", "teen", "adult", "older"),
    "skin": ("light", "medium", "deep"),
    "hair": ("short", "long", "bun", "curly", "bald"),
    "hair_color": ("black", "brown", "grey"),
    "outfit": ("casual", "formal", "traditional", "school_uniform"),
    "color": ("blue", "red", "green", "purple", "gold", "teal"),
    "accessory": ("none", "glasses"),
    "voice": ("male", "female"),
    # Who the voice sounds like (CPU Kokoro voice + pitch/tempo profile in story_render.VOICE_TYPES).
    "voice_type": ("boy", "girl", "teen_boy", "teen_girl", "man", "man_deep", "woman", "woman_warm",
                   "old_man", "old_woman"),
}
SHEET_FIELDS = ("personality", "want", "flaw", "speech", "arc")


def default_voice_type(age, voice):
    male = voice != "female"
    return {"child": "boy" if male else "girl", "teen": "teen_boy" if male else "teen_girl",
            "older": "old_man" if male else "old_woman"}.get(age, "man" if male else "woman")


def voice_type_fits(vt, voice):
    female = vt in ("girl", "teen_girl", "woman", "woman_warm", "old_woman")
    return female == (voice == "female")


def character_sheet(raw):
    """Who the character is, in short bounded English: every scene writer
    and the reviewer see it, so the character acts and talks the same way."""
    raw = raw if isinstance(raw, dict) else {}
    return {k: clean(raw.get(k), 160) for k in SHEET_FIELDS}


def cast_line(k, v):
    sheet = v.get("sheet") or {}
    extra = "; ".join(f"{f}: {sheet[f]}" for f in SHEET_FIELDS if sheet.get(f))
    return f"{k} = {v['name']}, {v['look']}, {v['role']}" + (f" [{extra}]" if extra else "")
SLOT_NAMES = {"sheru": "आरव", "mishti": "मीरा", "chiku": "कबीर", "grey": "रोहन",
              "black": "अमन", "tux": "विवान", "fluffy": "राज", "aunty": "कविता", "host": "अर्जुन"}


def character_appearance(raw, slot):
    if not isinstance(raw, dict):
        return None
    if raw.get("species") not in APPEARANCE_VALUES["species"]:
        return None
    female = slot in ("mishti", "aunty")
    defaults = {"species": "human", "age": "adult", "skin": "medium", "hair": "long" if female else "short",
                "hair_color": "black", "outfit": "casual", "color": "teal" if female else "blue",
                "accessory": "none", "voice": "female" if female else "male"}
    out = {key: raw[key] if raw.get(key) in values else defaults[key]
           for key, values in APPEARANCE_VALUES.items() if key != "voice_type"}
    vt = raw.get("voice_type")
    if out["species"] == "human" and vt in APPEARANCE_VALUES["voice_type"] and voice_type_fits(vt, out["voice"]):
        out["voice_type"] = vt
    else:
        out["voice_type"] = default_voice_type(out["age"], out["voice"])
    return out


def design_cast(raw, b):
    """Apply outline-supplied character designs to the existing safe actor slots."""
    supplied = raw.get("characters") if isinstance(raw, dict) else None
    supplied = supplied if isinstance(supplied, dict) else {}
    cats_requested = bool(re.search(r"\b(cats?|kittens?|feline)\b|बिल्ली|बिल्लियाँ", b["premise"], re.I))
    result = {}
    for slot, original in b["cast"].items():
        candidate = supplied.get(slot)
        candidate = candidate if isinstance(candidate, dict) else {}
        appearance = character_appearance(candidate.get("appearance"), slot)
        if appearance is None and not cats_requested:
            appearance = character_appearance({"species": "human"}, slot)
        if appearance is None:
            result[slot] = original
            continue
        name = clean(candidate.get("name"), 40)
        if not name:
            name = SLOT_NAMES[slot] if appearance["species"] == "human" else original["name"]
        role = clean(candidate.get("role"), 200) or ("story character" if appearance["species"] == "human" else original["role"])
        result[slot] = {"name": name, "role": role, "appearance": appearance,
                        "look": ", ".join(v for k, v in appearance.items() if k != "voice_type"),
                        "sheet": character_sheet(candidate.get("sheet"))}
    return result


SECONDS_PER_SCENE = 70
MAX_STORY_CALLS = 44
MAX_LINE = 140


class StoryError(ValueError):
    pass


def clean(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:n]


def devanagari_ratio(s):
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return 1.0
    return sum(1 for c in letters if "ऀ" <= c <= "ॿ") / len(letters)


def speakable(s):
    """A line a Hindi voice can say: mostly Devanagari, at least two
    Devanagari letters (so "..." or "!!" is a silent beat), and no letter
    run like "jjjjjj" or "ाााा" that the voice reads as noise."""
    letters = [c for c in s if c.isalpha() or "\u0900" <= c <= "\u097f"]
    deva = sum(1 for c in letters if "\u0900" <= c <= "\u097f")
    if deva < 2 or devanagari_ratio(s) < 0.6:
        return False
    return not re.search(r"(.)\1{3,}", "".join(letters))


def scene_count(minutes):
    return max(1, min(16, round(minutes * 60 / SECONDS_PER_SCENE)))


def validate_brief(brief):
    if not isinstance(brief, dict):
        raise StoryError("BRIEF_INVALID")
    minutes = float(brief.get("minutes") or 0)
    if not 0.5 <= minutes <= 15:
        raise StoryError("MINUTES_OUT_OF_RANGE")
    cast = brief.get("cast") or {}
    if not isinstance(cast, dict) or not cast or any(k not in CAST_LIBRARY for k in cast):
        raise StoryError("CAST_INVALID")
    return {
        "minutes": minutes,
        "auto_cast": brief.get("auto_cast") is True,
        "language": clean(brief.get("language") or "hi", 8),
        "audience": clean(brief.get("audience"), 200),
        "tone": clean(brief.get("tone"), 200),
        "premise": clean(brief.get("premise"), 4000),
        "must_have": [clean(x, 200) for x in (brief.get("must_have") or [])][:12],
        "cast": {k: {"name": clean(v.get("name"), 40), "role": clean(v.get("role"), 200),
                     "look": CAST_LIBRARY[k]} for k, v in cast.items()},
    }


# ------------------------------------------------------------------ prompts
def _rules(b):
    if b.get("auto_cast"):
        cast = ("; ".join(b["cast"]) if not b.get("cast_designed") else
                "; ".join(cast_line(k, v) for k, v in b["cast"].items()))
        return (
            "You are the Creative Director of a 2D animated story. Follow the user's actual premise, "
            "characters, relationships, setting, genre and requested ending. Do not add a retail pitch, "
            "romance, comedy, tragedy or a happy ending unless appropriate to the premise. "
            "The audience and tone are preferences, not permission to replace the plot. "
            f"Audience: {b['audience']}. Tone: {b['tone']}. "
            "All dialogue is natural spoken Hindi in Devanagari. Keep it kind and age-appropriate: "
            "no violence, injury, insults about bodies, alcohol or sexual content. "
            "Open with a compelling story moment; develop a coherent beginning, middle and ending. "
            "Give each character a distinct voice. When a character has a sheet [personality, want, flaw, speech, arc], "
            "every line and action must fit it: they talk in their speech style, pursue their want, show their flaw, "
            "and change only as their arc says. Keep continuity, avoid repeated dialogue, "
            "and use physical actions the animation can perform. Keep spoken lines under 15 words. "
            "Use age and school uniforms when appropriate, and keep identities consistent across scenes. "
            "For a story within a story, clearly establish the narrator, show the flashback as separate scenes, then return to the framing story. "
            "Only these actor keys exist: " + cast
            + ". Only these sets exist (key: description): "
            + "; ".join(f"{k}: {v}" for k, v in SETS.items())
            + ". Reply with JSON only."
        )
    return (
        "You are the Creative Director of a cartoon studio writing a funny, warm 2D cartoon for social media. "
        f"Audience: {b['audience']}. Tone: {b['tone']}. Language of all dialogue: Hindi in Devanagari script, "
        "everyday spoken Hindi (Hinglish words like laptop, app, deadline are fine, written in Devanagari). "
        "Keep it kind and age-appropriate: no violence, injury, insults about bodies, alcohol, or anything "
        "sexual; romance means sweetness, blushing, hugs and a cheek nuzzle at most. Comedy comes from "
        "character, timing, callbacks and running gags. Write like a top Hindi comedy sketch writer for "
        "Instagram and YouTube: the first 5 seconds must hook (a funny problem, not an introduction); build "
        "on situations young couples instantly recognise (left on seen, phone vs partner, late replies, "
        "'khana khaya?', couple selfies, jealousy over a pet or a laptop, forgotten dates); every joke is "
        "setup, a reaction shot, then a punchline that twists expectation; escalate each running gag three "
        "times and pay it off at the end; every character speaks in their own voice about THIS situation "
        "(no generic catchphrase repeated scene after scene, never repeat a line, never write '...' or "
        "filler); romance lands through small specific gestures and one honest line, not speeches; each "
        "scene ends on a button (a final laugh or an 'aww'). Silent beats must show a physical action the "
        "animation can perform (the move field), never an action only a narrator could describe. "
        "Each spoken line must be short (under 15 words) "
        "so a voice can say it in 2-4 seconds. Only these characters exist (key: look): "
        + ("; ".join(b["cast"]) if b.get("auto_cast") and not b.get("cast_designed") else
           "; ".join(f"{k} = {v['name']}, {v['look']}, {v['role']}" for k, v in b["cast"].items()))
        + ". Only these sets exist (key: description): "
        + "; ".join(f"{k}: {v}" for k, v in SETS.items())
        + ". Reply with JSON only."
    )


def outline_prompt(b):
    n = scene_count(b["minutes"])
    design = ""
    if b.get("auto_cast"):
        design = (" The keys above are internal actor slots, not fixed cats. Invent characters that fit the retailer's actual premise: "
                  "human, cat or mixed. Choose humans unless the premise calls for animals; honor the user's stated cast. "
                  "Give each slot a distinct role and consistent visual design; preserve any names specified in the premise. "
                  "Use only as many actors as needed; scenes may use different subsets for flashbacks or a story within a story. "
                  "Include a top-level characters object mapping each used slot to {name, role, appearance: {"
                  + ", ".join(k + ": " + "/".join(v) for k, v in APPEARANCE_VALUES.items())
                  + "}, sheet: {personality, want, flaw, speech, arc}}. The sheet is short English (under 25 words each): "
                  "personality = 2-3 specific traits; want = what they want in this story; flaw = what gets in their way; "
                  "speech = how they talk (age, vocabulary, catchwords, tu/tum/aap, pace); arc = how they change by the end. "
                  "Pick voice_type to match age and gender (a child gets boy/girl, an elderly person old_man/old_woman); "
                  "give characters who share scenes clearly different voices. "
                  "Match voice and wardrobe to the character. Never invent extra slot keys. ")
    arc = ("Give the story a clear beginning, development and ending that follow the requested plot and genre. "
           "Do not force a joke, romance or happy ending. " if b.get("auto_cast") else
           "Give the story a clear beginning, a funny middle with escalating failures, a sad "
           "turn near three-quarters, and a happy ending. ")
    return _rules(b) + design + (
        f" Write the outline of a {b['minutes']:g}-minute story in exactly {n} scenes. Return "
        '{"title": str (Hindi), "logline": str (one sentence, English), "callback_line": str (Hindi, the '
        'recurring line if appropriate, otherwise empty), "scenes": [{"title": str (Hindi, 1-4 words), "set": one set key, "music": one of '
        + ", ".join(MUSIC) + ', "summary": str (English, 2 sentences), "jokes": [str], "cast": [character keys '
        'in the scene]}]}. ' + arc + "Every must-have item must appear somewhere."
    )


def scene_prompt(b, outline, i):
    sc = outline["scenes"][i]
    lines = max(8, round(SECONDS_PER_SCENE / 3.2))
    return _rules(b) + (
        f" Write scene {i + 1} of {len(outline['scenes'])} as beats. Each beat is one shot (a camera cut), "
        f"so a scene has 20-26 shots of 3-5 seconds: AT LEAST {lines} spoken lines (count them) plus 3-5 "
        "silent action or reaction shots, together about 70 seconds. Vary the camera between shots. Return {\"beats\": [{\"speaker\": character key or "
        "\"all\" or \"\" for a silent beat, \"line\": Hindi line or \"\", \"emotion\": one of "
        + ", ".join(EMOTIONS) + ", \"camera\": \"wide\" or \"cu:<key>\" or \"mcu:<key>\" or "
        "\"two:<key>,<key>\", \"move\": one of " + ", ".join(MOVES) + " (what the subject or speaker "
        "physically does in this shot; use moves often, especially in silent shots), \"subject\": character "
        "key doing the move, \"action\": short English stage direction, \"seconds\": seconds for a silent "
        "beat (1-6), \"fx\": [up to 2 of " + ", ".join(FX) + "], \"sfx\": [up to 2 of " + ", ".join(SFX)
        + "]}]}. Only use characters in this scene's cast."
    )


CUSTOM_REVIEW = (
    "You are the senior story editor. Improve clarity, pacing, natural dialogue and continuity without changing "
    "the requested plot, genre, characters or ending. Do not inject jokes or a happy ending. "
    "Give silent shots a real supported move. Keep at least as many spoken lines as the draft, "
    "each under 15 words in Devanagari Hindi. Keep it age-appropriate, preserve the same JSON shape "
    "and allowed values. Reply with JSON only."
)

REVIEW = (
    "You are the senior writer. Improve this scene: make the jokes land (setup, pause, punchline), add one "
    "callback if natural, cut any repeated or catchphrase-only line and replace it with a fresh joke about "
    "this exact situation, give silent shots a real move, rewrite flat lines (do not delete them: the scene must keep at least as many spoken "
    "lines as the draft, add more if it has fewer than the target), keep every line under 15 words and in Devanagari Hindi, "
    "keep it kind and age-appropriate, keep continuity with the outline, and keep the same JSON shape "
    "({\"beats\": [...]}) and the same allowed values. Reply with JSON only."
)


# ------------------------------------------------------------------ validation
def build_outline(raw, b):
    if not isinstance(raw, dict) or not isinstance(raw.get("scenes"), list) or not raw["scenes"]:
        raise StoryError("OUTLINE_INVALID")
    scenes = []
    for sc in raw["scenes"][:16]:
        if not isinstance(sc, dict):
            continue
        cast = [k for k in (sc.get("cast") or []) if k in b["cast"]] or list(b["cast"])[:2]
        scenes.append({
            "title": clean(sc.get("title"), 40) or f"सीन {len(scenes) + 1}",
            "set": sc.get("set") if sc.get("set") in SETS else "room",
            "music": sc.get("music") if sc.get("music") in MUSIC else "theme",
            "summary": clean(sc.get("summary"), 400),
            "jokes": [clean(j, 200) for j in (sc.get("jokes") or [])][:6],
            "cast": cast,
        })
    if not scenes:
        raise StoryError("OUTLINE_INVALID")
    return {"title": clean(raw.get("title"), 80), "logline": clean(raw.get("logline"), 300),
            "callback_line": clean(raw.get("callback_line"), MAX_LINE), "scenes": scenes}


# A silent shot never holds the screen longer than this (owner 2026-12-14:
# 4-6 s silent beats back to back felt like dead air).
SILENT_MAX = 3.0
# The voice-only storyteller: no body on screen, no lip-sync.
NARRATOR = "narrator"


def _seconds(v):
    try:
        return float(v or 2)
    except (TypeError, ValueError):
        return 2.0


def min_lines():
    return max(8, round(SECONDS_PER_SCENE / 3.2 * 0.8))


def build_beats(raw, scene):
    if not isinstance(raw, dict) or not isinstance(raw.get("beats"), list):
        raise StoryError("SCENE_INVALID")
    cast = set(scene["cast"])
    beats = []
    for bt in raw["beats"][:60]:
        if not isinstance(bt, dict):
            continue
        spk = bt.get("speaker") or ""
        line = clean(bt.get("line"), MAX_LINE)
        if spk and spk not in ("all", NARRATOR) and spk not in cast:
            spk, line = "", ""
        if line and not speakable(line):
            line = ""
        if not line:
            spk = ""
        cam = str(bt.get("camera") or "wide")
        names = re.split(r"[:,]", cam)[1:]
        if not CAMERA.match(cam) or any(n not in cast for n in names):
            cam = f"cu:{spk}" if spk and spk not in ("all", NARRATOR) else "wide"
        beats.append({
            "speaker": spk, "line": line,
            "emotion": bt.get("emotion") if bt.get("emotion") in EMOTIONS else "neutral",
            "camera": cam, "action": clean(bt.get("action"), 200),
            "move": bt.get("move") if bt.get("move") in MOVES else "none",
            "subject": bt.get("subject") if bt.get("subject") in cast else (spk if spk in cast else ""),
            "seconds": 0 if line else max(0.8, min(SILENT_MAX, _seconds(bt.get("seconds")))),
            "fx": [f for f in (bt.get("fx") or []) if f in FX][:2],
            "sfx": [s for s in (bt.get("sfx") or []) if s in SFX][:2],
        })
    if sum(1 for x in beats if x["line"]) < 3:
        raise StoryError("SCENE_TOO_SHORT")
    return beats

# ------------------------------------------------------------------ narrative V2
NATIVE_HINDI = (
    "Think and compose the dialogue directly in colloquial Hindi, not an English draft translated word for word. "
    "Use everyday Indian speech, appropriate तू/तुम/आप and natural gender/number agreement. "
    "Every reply must make sense in response to the previous line; no literal English idioms or vague pronouns. "
    "Avoid slogans, filler, invented metaphors, unnecessary formal words and unnatural sentence order. "
    "Examples: prefer 'मुझे लगा सब मेरी तारीफ़ करेंगे' over 'मैं बड़ा दिखना चाहता था'; "
    "prefer 'किसी ने मेरी बात पर यकीन नहीं किया' over 'मेरी बात भारी नहीं लगी'. "
    "These are register examples, not lines to copy into unrelated plots. Read dialogue aloud mentally. "
    "Children speak like children, teachers like teachers, villagers like ordinary people. "
)

ARCHITECT = (
    "You are a professional story architect. Extract ALL explicit plot events and constraints from the original "
    "premise, including who caused what, the consequence, the requested order and ending. Preserve the user's "
    "causal chain exactly; fill only unspecified story details. Separate framing story and flashbacks. "
    "Do not invent new requirements, convert a dramatic story to comedy, or resolve the climax early. "
    "Return JSON only: {events:[{id:string,event:string}], story_bible:string}. "
    "Use unique ids e1 through e12, 1-12 events in chronological screenplay order. "
    "Each event must describe a specific visible or spoken occurrence, not an abstract theme. "
    "The story bible should describe character identities, stakes, timeline and emotional progression."
)


def plot_contract(raw, b):
    if not isinstance(raw, dict) or not isinstance(raw.get("events"), list) or not 1 <= len(raw["events"]) <= 12:
        raise StoryError("PLOT_CONTRACT_INVALID")
    events, seen = [], set()
    for item in raw["events"]:
        if not isinstance(item, dict):
            raise StoryError("PLOT_CONTRACT_INVALID")
        eid, event = item.get("id"), item.get("event")
        if not isinstance(eid, str) or not re.fullmatch(r"e(?:[1-9]|1[0-2])", eid) or eid in seen or not isinstance(event, str) or not event.strip():
            raise StoryError("PLOT_CONTRACT_INVALID")
        seen.add(eid)
        events.append({"id": eid, "event": clean(event, 350)})
    bible = clean(raw.get("story_bible"), 1800) if isinstance(raw.get("story_bible"), str) else ""
    if not bible:
        raise StoryError("PLOT_CONTRACT_INVALID")
    return {"events": events, "story_bible": bible}


def bind_plot(contract, raw, outline, target):
    """Every mandatory event must be explicitly scheduled; no silent fallback."""
    src = raw.get("scenes", [])
    if len(src) != len(outline["scenes"]) or not all(isinstance(x, dict) for x in src):
        raise StoryError("PLOT_OUTLINE_INVALID")
    known = {e["id"] for e in contract["events"]}
    mapping = {k: [] for k in known}
    seconds = []
    for i, (original, scene) in enumerate(zip(src, outline["scenes"]), 1):
        ids = original.get("event_ids")
        dur = original.get("target_seconds")
        if not isinstance(ids, list) or any(not isinstance(k, str) or k not in known for k in ids) or len(set(ids)) != len(ids):
            raise StoryError("PLOT_OUTLINE_INVALID")
        if type(dur) is not int or not 10 <= dur <= 150:
            raise StoryError("PLOT_TIMING_INVALID")
        if original.get("set") != scene["set"] or not original.get("cast") or original["cast"] != scene["cast"]:
            raise StoryError("PLOT_OUTLINE_INVALID")
        seconds.append(dur)
        scene["target_seconds"] = dur
        scene["event_ids"] = ids
        for k in ids:
            mapping[k].append(i)
    if sum(seconds) != target or any(not v for v in mapping.values()):
        raise StoryError("PLOT_OUTLINE_INCOMPLETE")
    # Each event's first appearance must follow the architect's specified sequence.
    order = [mapping[e["id"]][0] for e in contract["events"]]
    if order != sorted(order):
        raise StoryError("PLOT_ORDER_INVALID")
    return [{**e, "scenes": mapping[e["id"]]} for e in contract["events"]]


def story_outline_prompt(b):
    return outline_prompt(b) + (
        " This is Narrative V2. In each scene also return event_ids (array of mandatory event IDs shown here) "
        "and target_seconds (integer, 10-150). The target_seconds across scenes must sum to exactly "
        + str(round(b["minutes"] * 60)) + ". Include each event in its required order; do not resolve an event twice. "
        "Use a separate scene for any setting change, including flashback and return. "
        "Use enough distinct actors for genuine conversations; never describe absent speakers or invisible props as if rendered. "
        "Give human characters original names, consistent age/role/voice, and do not inherit names or genders from slot keys. "
        "Use different character identities for the framing story and the narrated story."
    )


def narrative_scene_prompt(b, outline, i):
    sc = outline["scenes"][i]
    # Keep the renderer's allowed JSON/shot schema; replace the legacy shot quota.
    base = scene_prompt(b, outline, i)
    start = base.index("so a scene has")
    end = base.index("Return {", start)
    duration = sc["target_seconds"]
    base = base[:start] + (
        f"target about {duration} seconds, using roughly {round(duration * 1.65)}-{round(duration * 2.1)} spoken words "
        "when dialogue drives the scene. Fewer, meaningful shots are better than forced filler. "
        "One spoken sentence per shot, up to 15 words; a longer natural turn may span consecutive shots. "
        "Use natural conversational Hindi, specific observations, questions and answers that respond to each other. "
        "Never repeat a scene's moral, apology, or outcome from a previous scene. "
        "Show the event assigned to this scene; do not jump to future events. "
        "Only this scene's physical set and listed actors can appear. A setting change needs a new scene. "
        "Do not rely on props or actions absent from the renderer; communicate specific stakes with dialogue and supported moves. "
        "Use effects/music sparingly and appropriate to the emotional moment; do not insert giggles in grief or confession. "
        "Vary camera only when it adds meaning. "
    ) + base[end:]
    return NATIVE_HINDI + base


def compact_scene(sc):
    return {k: sc[k] for k in ("title", "set", "cast", "summary", "target_seconds", "event_ids")} | {
        "beats": [{k: bt[k] for k in ("speaker", "line", "action", "move", "seconds", "emotion", "sfx")} for bt in sc["beats"]]
    }


def narrative_issues(scenes, cast, target):
    """Deterministic floor; the semantic reviewer still must pass."""
    issues, seen = [], {}
    total = 0.0
    def issue(i, msg, category, severity="blocker"):
        if len(issues) < 24:
            issues.append({"scene": i, "fix": msg, "category": category, "severity": severity})
    names = [v["name"].strip() for v in cast.values()]
    if not all(names) or len(set(names)) != len(names):
        issue(0, "Use distinct character names.", "characters")
    for i, sc in enumerate(scenes, 1):
        duration = 0.0
        for bt in sc["beats"]:
            line = bt["line"]
            if line:
                words = len(line.split())
                duration += max(1.3, words / 2.0 + 0.3)
                if words > 15:
                    issue(i, "Split overlong dialogue into natural spoken turns.", "dialogue", "minor")
                normal = re.sub(r"[\s.,!?।॥\-]+", "", line, flags=re.UNICODE)
                if words >= 5 and normal in seen:
                    issue(i, "Replace repeated substantive dialogue from scene " + str(seen[normal]) + ": " + line, "dialogue", "minor")
                elif words >= 5:
                    seen[normal] = i
                if bt["emotion"] in ("sad", "crying", "serious") and any(s in ("giggle", "boing") for s in bt["sfx"]):
                    issue(i, "Remove comic sound effects from serious emotional beats.", "renderability", "minor")
            else:
                duration += bt["seconds"]
                if bt["move"] == "none":
                    issue(i, "Replace empty silent shot with a meaningful supported movement.", "renderability", "minor")
        total += duration
        if not 0.55 * sc["target_seconds"] <= duration <= 1.65 * sc["target_seconds"]:
            issue(i, "Adjust spoken content and meaningful actions to the assigned scene duration.", "pacing", "minor")
    if not 0.72 * target <= total <= 1.30 * target:
        issue(0, "Adjust estimated total screenplay duration toward the requested length without filler.", "pacing")
    return issues, round(total)


def quality_failure(receipt, structural=()):
    """Fixed diagnostic categories only; never persist model text, prompts or dialogue."""
    scores = receipt.get("scores", {})
    if any(not e.get("verified") for e in receipt.get("events", [])):
        return "STORY_QUALITY_REJECTED_PLOT"
    categories = {x.get("category") for x in structural if x.get("severity", "blocker") == "blocker"}
    if "dialogue" in categories:
        return "STORY_QUALITY_REJECTED_DIALOGUE"
    if "pacing" in categories:
        return "STORY_QUALITY_REJECTED_PACING"
    if "characters" in categories:
        return "STORY_QUALITY_REJECTED_CHARACTERS"
    if "renderability" in categories:
        return "STORY_QUALITY_REJECTED_RENDERABILITY"
    from creative_director_v2 import STORY_PASS_SCORE
    failed = [(scores[k], k) for k in ("plot_fidelity","causality","continuity","dialogue","characters","pacing","renderability")
              if type(scores.get(k)) is int and scores[k] < STORY_PASS_SCORE]
    if failed:
        _, key = min(failed)
        suffix = {"plot_fidelity":"PLOT","causality":"PLOT","continuity":"CONTINUITY",
                  "dialogue":"DIALOGUE","characters":"CHARACTERS","pacing":"PACING","renderability":"RENDERABILITY"}[key]
        return "STORY_QUALITY_REJECTED_" + suffix
    return "STORY_QUALITY_REJECTED"


def repair_targets(receipt, count, limit=6):
    """Prioritize actual affected scenes, then failed event evidence.
    Global-only defects get a bounded pass; the final review still checks ALL scenes.
    """
    fixes = [x for x in receipt.get("issues", []) if x.get("severity", "blocker") == "blocker"] or receipt.get("issues", [])
    priority = [x["scene"] - 1 for x in fixes if type(x.get("scene")) is int and 1 <= x["scene"] <= count]
    priority += [e["scene"] - 1 for e in receipt.get("events", []) if not e.get("verified")
                 and type(e.get("scene")) is int and 1 <= e["scene"] <= count]
    if not priority or any(x.get("scene") == 0 for x in fixes):
        priority += list(range(count))
    return list(dict.fromkeys(priority))[:limit]


REVIEW_ROUNDS = 3          # owner rule: at most 3 attempts, then stop
NEAR_PASS_SCORE = 70       # complete story, every event shown, but some scores 70-79
_SPLIT_AT = re.compile(r"[,\u0964?!;]\s+")
_SERIOUS = ("sad", "crying", "serious")


def _split_line(line, limit=15):
    """Split one spoken line into turns of at most `limit` words, at the
    punctuation nearest the middle (else the middle word)."""
    words = line.split()
    if len(words) <= limit:
        return [line]
    mid = len(line) / 2
    cuts = [m.end() for m in _SPLIT_AT.finditer(line) if 0 < m.end() < len(line)]
    if cuts:
        cut = min(cuts, key=lambda c: abs(c - mid))
        a, c = line[:cut].strip(), line[cut:].strip()
    else:
        half = len(words) // 2
        a, c = " ".join(words[:half]), " ".join(words[half:])
    if not a or not c or not speakable(a) or not speakable(c):
        return [" ".join(words[:limit])]
    return _split_line(a, limit) + _split_line(c, limit)


def tidy_scenes(scenes):
    """Fix mechanical defects in code instead of failing the story on them:
    overlong lines become consecutive turns, comic sounds leave serious
    beats, silent shots that show nothing are dropped."""
    for sc in scenes:
        out = []
        for bt in sc["beats"]:
            if not bt["line"] and bt["move"] == "none" and not bt.get("fx"):
                continue
            if bt["emotion"] in _SERIOUS:
                bt["sfx"] = [x for x in bt["sfx"] if x not in ("giggle", "boing")]
            parts = _split_line(bt["line"]) if bt["line"] else [bt["line"]]
            out.append({**bt, "line": parts[0]})
            for extra in parts[1:]:
                out.append({**bt, "line": extra, "move": "none", "fx": [], "sfx": []})
        if sum(1 for x in out if x["line"]) >= 3:
            sc["beats"] = out
    return scenes


def near_pass(receipt):
    """Every event is shown and no score is far off: worth showing the
    retailer with the reviewer's notes rather than throwing the story away."""
    # An event the reviewer itself confirmed, but whose quotation could not be
    # matched word for word, is shown to the retailer as a note to check
    # instead of throwing away a complete story (DEV draft c95db279).
    return (all(e["verified"] or e.get("claimed") for e in receipt["events"])
            and all(v >= NEAR_PASS_SCORE for v in receipt["scores"].values()))


def review_notes(receipt, limit=8):
    """Short, bounded reviewer notes (scene + fix) the retailer can act on."""
    notes = sorted(receipt.get("issues", []), key=lambda x: x.get("severity") != "blocker")
    return [{"scene": int(x["scene"]), "severity": x.get("severity", "blocker"), "fix": clean(x["fix"], 220)}
            for x in notes[:limit]]


PLOT_EDITOR = (
    "You are a senior story editor checking a plot BEFORE any dialogue is written. Check: every premise event "
    "happens in order with clear cause and effect; each character's sheet makes their choices believable; the "
    "main character's change is earned step by step, not by one sudden speech; every scene has its own conflict "
    "or turn and does not repeat another; the ending pays off the setup. Fix weak spots by rewriting scene "
    "summaries (same number and order of scenes; keep each scene's set, cast, events and timing) and character "
    "sheets. Return JSON only: {notes:[up to 6 short English notes: what you changed or what is still weak], "
    "scenes:[{summary:string}], characters:{slot:{sheet:{personality,want,flaw,speech,arc}}}}."
)


def plot_check(b, plan, plan_call, log):
    """One editor pass over the plot and character sheets. A malformed answer
    changes nothing (the plan stays as written)."""
    scenes = plan["outline"]["scenes"]
    payload = {**plan["premise"], "plot_contract": plan["contract"],
               "characters": {k: {"name": v["name"], "role": v["role"], "sheet": v.get("sheet") or {}}
                              for k, v in b["cast"].items()},
               "scenes": [{k: sc[k] for k in ("title", "set", "cast", "summary", "target_seconds", "event_ids")}
                          for sc in scenes]}
    try:
        raw = plan_call(PLOT_EDITOR, json.dumps(payload, ensure_ascii=False), 2500)
    except StoryError as exc:
        if str(exc) in ("STORY_COST_BUDGET_EXCEEDED", "STORY_CALL_BUDGET_EXCEEDED"):
            raise
        raw = None
    if not isinstance(raw, dict):
        log("plot check: no usable answer; plan kept")
        plan["plot_check"] = []
        return plan
    got = raw.get("scenes")
    if isinstance(got, list) and len(got) == len(scenes):
        for sc, new in zip(scenes, got):
            text = clean(new.get("summary"), 400) if isinstance(new, dict) else ""
            if text:
                sc["summary"] = text
    chars = raw.get("characters")
    if isinstance(chars, dict):
        for k, v in b["cast"].items():
            new = chars.get(k)
            sheet = character_sheet(new.get("sheet")) if isinstance(new, dict) else {}
            v["sheet"] = {f: sheet.get(f) or (v.get("sheet") or {}).get(f, "") for f in SHEET_FIELDS}
    notes = raw.get("notes")
    plan["plot_check"] = [clean(n, 220) for n in notes[:6] if isinstance(n, str) and n.strip()] if isinstance(notes, list) else []
    log(f"plot check: {len(plan['plot_check'])} notes")
    return plan


def plan_to_doc(b, plan):
    """The plan the retailer reads and edits in Manual mode (no dialogue yet).
    Same shape as a story review document, so the database stores it the
    same way; stage "plan" stops it from being approved as a video."""
    parts = []
    for i, sc in enumerate(plan["outline"]["scenes"], 1):
        parts.append({"index": i, "title": sc["title"], "hook": sc["title"], "set": sc["set"], "music": sc["music"],
                      "summary": sc["summary"], "cast": sc["cast"], "target_seconds": sc["target_seconds"],
                      "event_ids": sc["event_ids"], "scenes": 0, "cta": "", "lines": []})
    cast = {k: {"name": v["name"], "role": v["role"], "appearance": v["appearance"],
                "sheet": v.get("sheet") or character_sheet({})} for k, v in b["cast"].items()}
    return {"kind": "story", "schema": "retailgrowthai.long_video_story.v1", "stage": "plan",
            "title": plan["outline"].get("title", ""), "logline": plan["outline"].get("logline", ""),
            "cast": cast, "parts": parts, "scenes": 0, "words": 0,
            "plan": {"contract": plan["contract"], "events": plan["events"], "plot_check": plan.get("plot_check") or []}}


def plan_from_doc(b, doc):
    """A saved plan (with the retailer's Manual edits) -> the plan the
    dialogue writer uses. Everything is re-validated; edits can only change
    names, roles, sheets, voices and scene summaries."""
    if not isinstance(doc, dict) or doc.get("stage") != "plan" or not isinstance(doc.get("parts"), list) \
            or not isinstance(doc.get("cast"), dict) or not isinstance(doc.get("plan"), dict):
        raise StoryError("STORY_PLAN_INVALID")
    edits = doc.get("plan_edits") if isinstance(doc.get("plan_edits"), dict) else {}
    cast_edits = edits.get("characters") if isinstance(edits.get("characters"), dict) else {}
    cast = {}
    for k, v in doc["cast"].items():
        if k not in CAST_LIBRARY or not isinstance(v, dict):
            raise StoryError("STORY_PLAN_INVALID")
        e = cast_edits.get(k) if isinstance(cast_edits.get(k), dict) else {}
        appearance = character_appearance(v.get("appearance"), k)
        if appearance is None:
            raise StoryError("STORY_PLAN_INVALID")
        if e.get("voice_type") in APPEARANCE_VALUES["voice_type"] and appearance["species"] == "human":
            want = e["voice_type"]
            appearance["voice"] = "female" if voice_type_fits(want, "female") else "male"
            appearance["voice_type"] = want
        sheet = character_sheet(v.get("sheet"))
        for f, val in character_sheet(e.get("sheet")).items():
            if val:
                sheet[f] = val
        name = clean(e.get("name"), 40) or clean(v.get("name"), 40)
        role = clean(e.get("role"), 200) or clean(v.get("role"), 200)
        if not name:
            raise StoryError("STORY_PLAN_INVALID")
        cast[k] = {"name": name, "role": role, "appearance": appearance, "sheet": sheet,
                   "look": ", ".join(x for key, x in appearance.items() if key != "voice_type")}
    scene_edits = edits.get("scenes") if isinstance(edits.get("scenes"), list) else []
    scenes = []
    for i, part in enumerate(doc["parts"]):
        if not isinstance(part, dict):
            raise StoryError("STORY_PLAN_INVALID")
        sc_cast = [k for k in (part.get("cast") or []) if k in cast]
        dur = part.get("target_seconds")
        if not sc_cast or part.get("set") not in SETS or type(dur) is not int or not 10 <= dur <= 150:
            raise StoryError("STORY_PLAN_INVALID")
        e = scene_edits[i] if i < len(scene_edits) and isinstance(scene_edits[i], dict) else {}
        scenes.append({"title": clean(part.get("title"), 40) or f"सीन {i + 1}", "set": part["set"],
                       "music": part.get("music") if part.get("music") in MUSIC else "theme",
                       "summary": clean(e.get("summary"), 400) or clean(part.get("summary"), 400),
                       "jokes": [], "cast": sc_cast, "target_seconds": dur,
                       "event_ids": [x for x in (part.get("event_ids") or []) if isinstance(x, str)][:12]})
    if not 1 <= len(scenes) <= 16:
        raise StoryError("STORY_PLAN_INVALID")
    try:
        contract = plot_contract(doc["plan"].get("contract"), b)
    except StoryError:
        raise StoryError("STORY_PLAN_INVALID") from None
    events = []
    for e in doc["plan"].get("events") or []:
        if not isinstance(e, dict) or not isinstance(e.get("scenes"), list) \
                or any(type(x) is not int or not 1 <= x <= len(scenes) for x in e["scenes"]) or not e["scenes"]:
            raise StoryError("STORY_PLAN_INVALID")
        events.append({"id": clean(e.get("id"), 4), "event": clean(e.get("event"), 350), "scenes": e["scenes"]})
    if [e["id"] for e in events] != [e["id"] for e in contract["events"]]:
        raise StoryError("STORY_PLAN_INVALID")
    b["cast"] = cast
    b["cast_designed"] = True
    outline = {"title": clean(doc.get("title"), 80), "logline": clean(doc.get("logline"), 300),
               "callback_line": "", "scenes": scenes}
    return {"outline": outline, "contract": contract, "events": events, "target": round(b["minutes"] * 60),
            "premise": {"premise": b["premise"], "must_have": b["must_have"]},
            "plot_check": [clean(n, 220) for n in (doc["plan"].get("plot_check") or []) if isinstance(n, str)][:6]}


def write_narrative_v2(b, call, progress, log, plan_call=None):
    """Bounded story architect -> characters + plot -> plot check ->
    screenplay -> dialogue editor -> V2 global review -> repair.

    plan_call answers the plot passes and the review (the stronger story
    model); call writes and repairs scene dialogue."""
    plan_call = plan_call or call
    plan = plan_narrative(b, plan_call, progress, log)
    return write_dialogue(b, plan, call, plan_call, progress, log)


def plan_narrative(b, plan_call, progress, log):
    """Premise -> plot contract -> outline with designed characters (sheets,
    voices) -> plot check. No dialogue yet: in Manual mode the retailer
    reads and edits this plan first."""
    if not b.get("premise"):
        raise StoryError("BRIEF_INVALID")
    target = round(b["minutes"] * 60)
    premise = {"premise": b["premise"], "must_have": b["must_have"]}
    progress("planning")
    contract = plot_contract(plan_call(ARCHITECT, json.dumps(premise, ensure_ascii=False), 2000), b)
    outline_input = {**premise, "plot_contract": contract}
    outline = None
    original_cast = b["cast"]
    for attempt in range(2):
        try:
            b["cast"] = original_cast
            raw = plan_call(story_outline_prompt(b), json.dumps(outline_input, ensure_ascii=False), 3800)
            b["cast"] = design_cast(raw, b)
            outline = build_outline(raw, b)
            if len(outline["scenes"]) != scene_count(b["minutes"]):
                raise StoryError("PLOT_OUTLINE_INVALID")
            used = {k for scene in outline["scenes"] for k in scene["cast"]}
            designs = raw.get("characters")
            if not isinstance(designs, dict) or any(not isinstance(designs.get(k), dict)
                    or not clean(designs[k].get("name"), 40) or not clean(designs[k].get("role"), 200)
                    or character_appearance(designs[k].get("appearance"), k) is None for k in used):
                raise StoryError("PLOT_CHARACTERS_INVALID")
            events = bind_plot(contract, raw, outline, target)
            break
        except StoryError as exc:
            outline = None
            outline_input["correction"] = str(exc)
    if outline is None:
        raise StoryError("PLOT_OUTLINE_INCOMPLETE")
    b["cast_designed"] = True
    used = {key for sc in outline["scenes"] for key in sc["cast"]}
    b["cast"] = {k: v for k, v in b["cast"].items() if k in used}
    plan = {"outline": outline, "contract": contract, "events": events, "premise": premise, "target": target}
    plot_check(b, plan, plan_call, log)
    return plan


def write_dialogue(b, plan, call, plan_call, progress, log):
    """Scene dialogue from an (approved) plan, then up to REVIEW_ROUNDS reviews."""
    from creative_director_v2 import review_story_quality
    outline, contract, events, premise, target = (plan["outline"], plan["contract"], plan["events"],
                                                  plan["premise"], plan["target"])
    scenes = outline["scenes"]
    count = len(scenes)
    covered = 0
    for i, sc in enumerate(scenes):
        progress("writing", i, count, covered, target)
        ctx = {**premise, "plot_contract": contract, "outline": [{k: v for k, v in x.items() if k != "beats"} for x in scenes],
               "this_scene": sc, "previous_scene": compact_scene(scenes[i - 1]) if i else None,
               "next_scene": scenes[i + 1] if i + 1 < count else None}
        prompt = narrative_scene_prompt(b, outline, i)
        beats = build_beats(call(prompt, json.dumps(ctx, ensure_ascii=False), 3500), sc)
        progress("reviewing", i, count, covered, target)
        # A dedicated dialogue pass can reduce line count; do not choose a draft on quantity alone.
        edit_prompt = ("You are a native Hindi dialogue editor. Write in Hindi from meaning, not English syntax. Check grammar, gender, agreement, idiomatic phrasing, every response's meaning, and character voices. "
                       "emotional subtext and continuity. Remove filler, repeated moral slogans and forced humour. "
                       "Keep every assigned plot event and duration, use only supported actions. Return the revised beats JSON. " + prompt)
        ctx["draft"] = {"beats": beats}
        sc["beats"] = build_beats(call(edit_prompt, json.dumps(ctx, ensure_ascii=False), 3500), sc)
        covered += sc["target_seconds"]
        progress("writing", i + 1, count, covered, target)
        log(f"narrative scene {i + 1}: {len(sc['beats'])} beats")
    receipt = issues = None
    for attempt in range(REVIEW_ROUNDS):
        progress("reviewing", 0, 0, target, target)
        tidy_scenes(scenes)
        issues, estimated = narrative_issues(scenes, b["cast"], target)
        try:
            receipt = review_story_quality(plan_call, premise, events, b["cast"], [compact_scene(s) for s in scenes], issues)
        except (ValueError, TypeError, KeyError):
            raise StoryError("STORY_QUALITY_REVIEW_INVALID") from None
        log("narrative review: " + json.dumps({"attempt":attempt + 1, "scores":receipt["scores"],
            "missing_events":sum(not e["verified"] for e in receipt["events"]),
            "unmatched_quotes":sum(e.get("claimed", False) and not e["verified"] for e in receipt["events"]),
            "events":[[e["id"], e["scene"], int(bool(e.get("claimed"))), int(e["verified"])] for e in receipt["events"]],
            "structural_categories":sorted({x["category"] for x in issues}), "issues":len(receipt["issues"]),
            "blockers":receipt["blockers"], "passed":receipt["passed"]}, sort_keys=True))
        quality = {"engine": "creative_director_v2_narrative", "passed": receipt["passed"],
                   "scores": receipt["scores"], "events": receipt["events"],
                   "estimated_seconds": estimated, "target_seconds": target,
                   "repair_rounds": attempt, "notes": review_notes(receipt),
                   "plot_check": plan.get("plot_check") or []}
        if receipt["passed"]:
            outline["quality"] = quality
            return outline
        targets = repair_targets(receipt, count)
        # Bounded: stop repairing when this is the last round or the call budget
        # cannot pay for the repairs plus one more review.
        if attempt == REVIEW_ROUNDS - 1 or not getattr(call, "has_room", lambda n: True)(len(targets) + 1):
            break
        fixes = [x for x in receipt["issues"] if x.get("severity") == "blocker"] or receipt["issues"]
        log("narrative repair scenes: " + ",".join(str(i + 1) for i in targets))
        for i in targets:
            sc = scenes[i]
            progress("reviewing", 0, 0, target, target)
            payload = {**premise, "plot_contract": contract, "events": events,
                       "screenplay": [compact_scene(s) for s in scenes],
                       "this_scene": i + 1, "fixes": [x for x in fixes if x["scene"] in (0, i + 1)] or fixes,
                       "scores": receipt["scores"]}
            repair = ("Repair the identified defects in this scene only. Preserve all other events and the ending. "
                      "Keep every line that is already good; rewrite only what the fixes name. ")
            sc["beats"] = build_beats(call(repair + narrative_scene_prompt(b, outline, i),
                                          json.dumps(payload, ensure_ascii=False), 3500), sc)
    if receipt is not None:
        # OWNER 2026-12-14: never throw away a finished story (two paid drafts
        # were lost). Every scene is written, so give it to the retailer with the
        # editor's notes; they approve, edit or rewrite. Near-pass stories and
        # ones the editor still has doubts about differ only in the notes shown.
        quality["needs_check"] = True
        if not near_pass(receipt):
            quality["review_failed"] = quality_failure(receipt, issues)
        outline["quality"] = quality
        log("narrative review: saved with notes after " + str(attempt + 1) + " rounds"
            + ("; " + quality["review_failed"] if "review_failed" in quality else ""))
        return outline
    raise StoryError("STORY_QUALITY_REVIEW_INVALID")




def revise_existing_story(b, previous, mode, call, progress, plan_call=None):
    """Edit selected scenes only, preserving the previous approved-draft structure.
    Whole-story validation is still mandatory; if any unrelated defect remains,
    reject and preserve the earlier draft rather than changing unrelated scenes.
    """
    import story_render
    from creative_director_v2 import review_story_quality
    plan_call = plan_call or call
    try:
        restored = story_render.from_review(previous)
    except (story_render.RenderError, ValueError, TypeError, KeyError):
        raise StoryError("STORY_QUALITY_PREVIOUS_INVALID") from None
    scenes = restored["scenes"]
    if not scenes or len(scenes) > 16:
        raise StoryError("STORY_QUALITY_PREVIOUS_INVALID")
    target = round(b["minutes"] * 60)
    prior = previous["parts"]
    if len(prior) != len(scenes) or any(len(p["lines"]) != len(sc["beats"]) for p,sc in zip(prior,scenes)):
        raise StoryError("STORY_QUALITY_PREVIOUS_INVALID")
    # No hidden filtering or sanitization may alter unselected dialogue.
    if any((line.get("say") or "") != bt["line"] or (line.get("speaker") or "") != bt["speaker"]
           for p,sc in zip(prior,scenes) for line,bt in zip(p["lines"],sc["beats"])):
        raise StoryError("STORY_QUALITY_PREVIOUS_INVALID")
    b["cast"] = restored["brief"]["cast"]
    b["cast_designed"] = True
    if mode == "hindi":
        selected = list(range(len(scenes)))
    elif type(mode) is int and 1 <= mode <= len(scenes):
        selected = [mode - 1]
    else:
        raise StoryError("STORY_QUALITY_PREVIOUS_INVALID")
    premise = {"premise": b["premise"], "must_have": b["must_have"]}
    progress("planning")
    contract = plot_contract(plan_call(ARCHITECT, json.dumps(premise, ensure_ascii=False), 2000), b)
    # Let the editor map the original events to existing scenes, not invent a new outline.
    mapping = call("Map each mandatory event to the existing screenplay scene(s), in order. "
                   "Return JSON {events:[{id:string,scenes:[int]}]}; 1-based indices. "
                   "If absent, map to the scene where it belongs; the final review must still verify evidence.",
                   json.dumps({"events":contract["events"],"scenes":[{"scene":i+1,"summary":sc["summary"],
                       "dialogue":[bt["line"] for bt in sc["beats"] if bt["line"]]} for i,sc in enumerate(scenes)]},
                       ensure_ascii=False), 1800)
    if not isinstance(mapping,dict) or not isinstance(mapping.get("events"),list):
        raise StoryError("STORY_QUALITY_EVENT_MAPPING")
    byid = {}
    for item in mapping["events"]:
        if not isinstance(item,dict) or not isinstance(item.get("id"),str) or item["id"] in byid:
            raise StoryError("STORY_QUALITY_EVENT_MAPPING")
        ids = item.get("scenes")
        if not isinstance(ids,list) or not ids or any(type(i) is not int or not 1 <= i <= len(scenes) for i in ids):
            raise StoryError("STORY_QUALITY_EVENT_MAPPING")
        byid[item["id"]] = ids
    if set(byid) != {e["id"] for e in contract["events"]}:
        raise StoryError("STORY_QUALITY_EVENT_MAPPING")
    events = [{**e,"scenes":byid[e["id"]]} for e in contract["events"]]
    outline = {"title":restored["title"],"logline":previous.get("logline",""),"scenes":scenes}
    for i,sc in enumerate(scenes):
        planned = prior[i].get("target_seconds")
        sc["target_seconds"] = planned if type(planned) is int and planned > 0 else target//len(scenes)+(i<target%len(scenes))
        sc["event_ids"] = [e["id"] for e in events if i+1 in e["scenes"]]
    for k,i in enumerate(selected):
        progress("reviewing",k,len(selected))
        sc = scenes[i]
        ctx = {**premise,"plot_contract":contract,"this_scene":compact_scene(sc),
               "previous_scene":compact_scene(scenes[i-1]) if i else None,
               "next_scene":compact_scene(scenes[i+1]) if i+1<len(scenes) else None}
        if mode == "hindi":
            original = sc["beats"]
            raw = call(NATIVE_HINDI + "Rewrite spoken Hindi lines only. Do not change the speaker, meaning, plot, "
                       "or actions. Return JSON {lines:[{index:int,line:string}]} for EVERY spoken beat, zero-based indices.",
                       json.dumps(ctx,ensure_ascii=False),3500)
            lines = raw.get("lines") if isinstance(raw,dict) else None
            if not isinstance(lines,list):
                raise StoryError("STORY_QUALITY_DIALOGUE_INVALID")
            indices = {j for j,bt in enumerate(original) if bt["line"]}
            found = set()
            for item in lines:
                if not isinstance(item,dict) or type(item.get("index")) is not int:
                    raise StoryError("STORY_QUALITY_DIALOGUE_INVALID")
                j = item["index"]
                line = clean(item.get("line"),MAX_LINE)
                if j not in indices or j in found or not speakable(line) or len(line.split())>15:
                    raise StoryError("STORY_QUALITY_DIALOGUE_INVALID")
                found.add(j)
                original[j]["line"] = line
            if found != indices:
                raise StoryError("STORY_QUALITY_DIALOGUE_INVALID")
        else:
            sc["beats"] = build_beats(call("Regenerate only this selected scene, keeping the original story arc, "
                                           "cast, setting, and assigned events. " + narrative_scene_prompt(b,outline,i),
                                           json.dumps(ctx,ensure_ascii=False),3500),sc)
        progress("reviewing",k+1,len(selected))
    issues, estimated = narrative_issues(scenes,b["cast"],target)
    progress("reviewing",0,0,target,target)
    try:
        receipt = review_story_quality(plan_call,premise,events,b["cast"],[compact_scene(s) for s in scenes],issues)
    except (ValueError,TypeError,KeyError):
        raise StoryError("STORY_QUALITY_REVIEW_INVALID") from None
    if not receipt["passed"] and not near_pass(receipt):
        raise StoryError(quality_failure(receipt, issues))
    outline["quality"]={"engine":"creative_director_v2_narrative","passed":receipt["passed"],"scores":receipt["scores"],
                        "events":receipt["events"],"estimated_seconds":estimated,"target_seconds":target,
                        "repair_rounds":0,"notes":review_notes(receipt)}
    if not receipt["passed"]:
        outline["quality"]["needs_check"] = True
    return outline



# ------------------------------------------------------------------ narrator writer
# Owner 2026-12-14 (review of our school story vs a top Hindi kids' channel):
# a NARRATOR carries the story in short lines, characters say only short
# emotional lines, rule of three, one clear flaw and its consequence shown,
# the moral once as the last narrator line. ONE model call per script
# (about INR 5-15 by length) instead of plot + scenes + 3 review rounds
# (about INR 40-70). Checks after the call are code only: they fix what they
# can and leave notes for the retailer, they never call the model again.
NARRATOR_VOICES = ("woman_warm", "woman", "old_woman", "man", "man_deep", "old_man")
NARRATOR_SPLIT_WORDS = 10      # the prompt asks <= 8; longer lines become two turns
SILENT_RUN_MAX = 4.0           # silent shots back to back never hold longer than this
SECONDS_PER_WORD = 0.42        # Kokoro Hindi pace, measured on DEV renders
LINE_OVERHEAD = 0.3            # lead-in + gap between two lines
NARRATOR_SHARE = (0.4, 0.7)
MAX_NARRATOR_CALLS = 2         # one call; a second only if the first reply is unusable

_BEAT_KEYS = {"s": "speaker", "t": "line", "e": "emotion", "c": "camera", "m": "move", "w": "subject",
              "d": "seconds", "a": "action", "fx": "fx", "sfx": "sfx"}


def narrator_writer_enabled():
    return os.environ.get("RGAI_STORY_WRITER", "narrator").strip().lower() != "v2"


def narrator_targets(minutes):
    seconds = round(minutes * 60)
    lines = max(12, round(seconds / 2.8))
    return seconds, lines, scene_count(minutes)


def narrator_prompt(b):
    seconds, lines, scenes = narrator_targets(b["minutes"])
    slots = "; ".join(b["cast"])
    return NATIVE_HINDI + (
        "You are the head writer of a top Hindi kids' and family story channel (folk tale, Panchatantra, "
        "dadi-nani ki kahani style), writing a narrated 2D cartoon. Follow the user's premise: its characters, "
        "setting, events and ending. Write ONE story told straight from start to end: do not add a frame story "
        "(if the premise asks for one, keep the frame to one short opening and one short closing scene). "
        f"Audience: {b['audience']}. Tone: {b['tone']}. "
        "Template (adapt it to the premise, never copy any existing channel's lines): "
        "1) A NARRATOR (speaker \"narrator\", voice only, never on screen) carries the story: 50-60% of all "
        "spoken lines, simple past tense, everyday Hindi, 5-8 words per line, one idea per line, so a child "
        "follows it. 2) Characters say only short, natural, emotional lines (2-8 words): a cry, a question, a "
        "boast, a joke, a plea. Children talk like children and never preach or explain the moral. "
        "3) One hero plus 2-3 side characters (crowd extras only if needed). 4) The hero has ONE clear flaw, "
        "shown in an action or a line early on; its consequence is SHOWN on screen, not just told. "
        "5) Rule of three: one refrain line (a cry, a trick, a promise) comes back three times with rising "
        "stakes; the third time is different (real, failed or reversed). Write the refrain the same way each "
        "time. 6) The moral appears exactly once, as the LAST narrator line, short and warm. "
        "7) Each shot is 2-5 seconds: one line per shot, change the camera often (wide only to open a scene, "
        "then medium and close shots of who speaks or acts). Silent shots are rare, at most 3 seconds, never "
        "two in a row, and only for a visible move. 8) Kind and age-appropriate: no violence, injury, "
        "insults about bodies, alcohol or romance beyond sweetness. Write मैडम or टीचर जी, never मैम. "
        f"Length: about {seconds} seconds = about {lines} spoken lines in {max(1, scenes - 1)}-{scenes + 1} "
        "scenes. A scene changes only when the place or time changes. "
        "Actor slots (internal keys, not characters; invent the characters for the premise): " + slots + ". "
        "Sets (key: description): " + "; ".join(f"{k}: {v}" for k, v in SETS.items()) + ". "
        "Return JSON only: {\"title\": Hindi title, \"logline\": one English sentence, "
        "\"refrain\": the Hindi refrain line, \"moral\": the Hindi moral line (same as the last narrator line), "
        "\"narrator\": {\"voice_type\": one of " + "/".join(NARRATOR_VOICES) + "}, "
        "\"characters\": {slot: {\"name\": Hindi name, \"role\": short English, \"appearance\": {"
        + ", ".join(k + ": " + "/".join(v) for k, v in APPEARANCE_VALUES.items())
        + "}, \"sheet\": {\"personality\", \"want\", \"flaw\", \"speech\", \"arc\"} (English, under 20 words each)}}, "
        "\"scenes\": [{\"title\": Hindi 1-4 words, \"set\": set key, \"music\": one of " + "/".join(MUSIC)
        + ", \"summary\": one English sentence, \"cast\": [slots on screen], \"beats\": [{\"s\": \"narrator\" or a "
        "slot or \"\" for a silent shot, \"t\": the Hindi line in Devanagari (\"\" if silent), \"c\": camera "
        "(\"wide\", \"mcu:<slot>\", \"cu:<slot>\" or \"two:<slot>,<slot>\"), \"w\": slot the shot shows (for narrator "
        "and silent shots), \"m\": one move of " + "/".join(MOVES) + ", \"e\": emotion of the shown character, one of "
        + "/".join(EMOTIONS) + ", \"d\": seconds for a silent shot (1-3), \"sfx\": [up to 1 of " + "/".join(SFX)
        + "]}]}]}. Omit a beat key when it is the default (c wide, m none, e neutral, no sfx). "
        "Pick voice_type by age and gender (a child gets boy/girl); characters in the same scene get different "
        "voice types; the narrator voice differs from the hero's."
    )


def _narrator_scene_cast(raw_scene, cast):
    """Scene cast = listed slots plus every slot that speaks or is shown."""
    listed = [k for k in (raw_scene.get("cast") or []) if k in cast]
    for bt in raw_scene.get("beats") or []:
        if isinstance(bt, dict):
            for key in ("s", "w"):
                k = bt.get(key)
                if k in cast and k not in listed:
                    listed.append(k)
    return listed[:6]


def _expand_beat(bt):
    return {_BEAT_KEYS[k]: v for k, v in bt.items() if k in _BEAT_KEYS} if isinstance(bt, dict) else None


def cap_silence(beats):
    """No silent shot over SILENT_MAX, no silent run over SILENT_RUN_MAX:
    later shots of a long run are shortened, then dropped."""
    out, run = [], 0.0
    for bt in beats:
        if bt["line"]:
            run = 0.0
            out.append(bt)
            continue
        room = SILENT_RUN_MAX - run
        if room < 0.8:
            continue
        bt = {**bt, "seconds": round(min(bt["seconds"], SILENT_MAX, room), 2)}
        run += bt["seconds"]
        out.append(bt)
    return out


def split_long_lines(beats, limit=NARRATOR_SPLIT_WORDS):
    out = []
    for bt in beats:
        parts = _split_line(bt["line"], limit) if bt["line"] else [""]
        out.append({**bt, "line": parts[0]})
        out.extend({**bt, "line": p, "move": "none", "fx": [], "sfx": []} for p in parts[1:])
    return out


def estimate_seconds(scenes):
    total = 0.0
    for sc in scenes:
        for bt in sc["beats"]:
            total += (len(bt["line"].split()) * SECONDS_PER_WORD + LINE_OVERHEAD) if bt["line"] else bt["seconds"]
    return round(total)


def _norm(s):
    return re.sub(r"[^ऀ-ॿA-Za-z0-9 ]+", " ", s or "").split()


def refrain_times(refrain, scenes):
    """How many spoken lines carry the refrain (>= 70% of its words, in any order)."""
    words = set(_norm(refrain))
    if not words:
        return 0
    return sum(1 for sc in scenes for bt in sc["beats"]
               if bt["line"] and len(words & set(_norm(bt["line"]))) >= 0.7 * len(words))


def narrator_checks(scenes, cast, refrain, minutes):
    """Code-only checks: numbers for the retailer plus short notes. They never
    fail the story (the retailer reads it before anything is rendered)."""
    target = round(minutes * 60)
    spoken = [bt for sc in scenes for bt in sc["beats"] if bt["line"]]
    narr = sum(1 for bt in spoken if bt["speaker"] == NARRATOR)
    share = round(narr / len(spoken), 2) if spoken else 0.0
    estimated = estimate_seconds(scenes)
    used = sorted({bt["speaker"] for bt in spoken} - {NARRATOR, "all"})
    times = refrain_times(refrain, scenes)
    moral_last = bool(spoken) and spoken[-1]["speaker"] == NARRATOR
    long_lines = sum(1 for bt in spoken if len(bt["line"].split()) > NARRATOR_SPLIT_WORDS)
    notes = []
    if not NARRATOR_SHARE[0] <= share <= NARRATOR_SHARE[1]:
        notes.append({"scene": 0, "fix": f"The narrator says {round(share * 100)}% of the lines; about half reads best."})
    if refrain and times < 3:
        notes.append({"scene": 0, "fix": f"The repeated line comes back {times} time(s); three times works best."})
    if not moral_last:
        notes.append({"scene": len(scenes), "fix": "End with one short narrator line that gives the moral."})
    if not 0.7 * target <= estimated <= 1.3 * target:
        notes.append({"scene": 0, "fix": f"The story reads as about {estimated // 60}:{estimated % 60:02d} for a "
                                          f"{target // 60}:{target % 60:02d} video."})
    if len(used) > 5:
        notes.append({"scene": 0, "fix": f"{len(used)} characters speak; 3-4 are easier to follow."})
    checks = {"narrator_share": share, "refrain_times": times, "moral_last": moral_last, "speaking_characters": len(used),
              "spoken_lines": len(spoken), "long_lines": long_lines}
    return {"engine": "narrator_v1", "writer": "narrator", "passed": not notes, "needs_check": bool(notes),
            "estimated_seconds": estimated, "target_seconds": target, "checks": checks, "notes": notes[:8]}


def build_narrator_story(raw, b):
    """One model reply -> the usual outline (title, scenes with beats, cast)
    the review page and renderer already read."""
    if not isinstance(raw, dict) or not isinstance(raw.get("scenes"), list):
        raise StoryError("NARRATOR_STORY_INVALID")
    src = [sc for sc in raw["scenes"] if isinstance(sc, dict) and isinstance(sc.get("beats"), list)][:16]
    if not src:
        raise StoryError("NARRATOR_STORY_INVALID")
    b["cast"] = design_cast(raw, b)
    b["cast_designed"] = True
    for sc in src:
        sc["cast"] = _narrator_scene_cast(sc, b["cast"]) or list(b["cast"])[:2]
    outline = build_outline({**raw, "scenes": src}, b)
    scenes = []
    for sc, raw_sc in zip(outline["scenes"], src):
        beats = [x for x in (_expand_beat(bt) for bt in raw_sc["beats"][:80]) if x]
        try:
            sc["beats"] = cap_silence(split_long_lines(build_beats({"beats": beats}, sc)))
        except StoryError:
            continue          # a scene without 3 spoken lines is dropped, the story stays
        scenes.append(sc)
    seconds, lines, _ = narrator_targets(b["minutes"])
    spoken = sum(1 for sc in scenes for bt in sc["beats"] if bt["line"])
    if not scenes or spoken < 0.4 * lines:
        raise StoryError("NARRATOR_STORY_TOO_SHORT")
    moral = clean(raw.get("moral"), MAX_LINE)
    last = [bt for bt in scenes[-1]["beats"] if bt["line"]]
    if moral and speakable(moral) and last and not (last[-1]["speaker"] == NARRATOR
                                                    and refrain_times(moral, [{"beats": last[-1:]}])):
        scenes[-1]["beats"].append({"speaker": NARRATOR, "line": moral, "emotion": "happy", "camera": "wide",
                                    "action": "", "move": "none", "subject": "", "seconds": 0, "fx": [], "sfx": []})
    used = {k for sc in scenes for k in sc["cast"]}
    b["cast"] = {k: v for k, v in b["cast"].items() if k in used}
    vt = (raw.get("narrator") or {}).get("voice_type") if isinstance(raw.get("narrator"), dict) else None
    outline.update(scenes=scenes, writer="narrator", refrain=clean(raw.get("refrain"), MAX_LINE), moral=moral,
                   narrator={"voice_type": vt if vt in NARRATOR_VOICES else "woman_warm"})
    outline["quality"] = narrator_checks(scenes, b["cast"], outline["refrain"], b["minutes"])
    return outline


def _story_lines(previous):
    """A saved script -> compact text the writer can read (earlier draft)."""
    cast = previous.get("cast") or {}
    out = []
    for i, part in enumerate(previous.get("parts") or [], 1):
        out.append(f"[{i}] {part.get('title') or ''}")
        for ln in part.get("lines") or []:
            if isinstance(ln, dict) and ln.get("say"):
                who = "कथावाचक" if ln.get("speaker") == NARRATOR else (cast.get(ln.get("speaker")) or {}).get("name", "")
                out.append(f"{who}: {ln['say']}")
    return "\n".join(out)[:12000]


def write_narrator_story(b, plan_call, progress, log, previous=None):
    if not b.get("premise"):
        raise StoryError("BRIEF_INVALID")
    seconds, lines, _ = narrator_targets(b["minutes"])
    user = {"premise": b["premise"], "must_have": b["must_have"]}
    if isinstance(previous, dict) and previous.get("parts"):
        user["earlier_draft"] = _story_lines(previous)
    original = b["cast"]
    last = None
    for attempt in range(MAX_NARRATOR_CALLS):
        progress("writing", attempt, MAX_NARRATOR_CALLS)
        b["cast"] = original
        try:
            raw = plan_call(narrator_prompt(b), json.dumps(user, ensure_ascii=False), 800 + lines * 16)
            outline = build_narrator_story(raw, b)
        except StoryError as exc:
            if str(exc) in ("STORY_COST_BUDGET_EXCEEDED", "STORY_CALL_BUDGET_EXCEEDED", "STORY_PROVIDER_UNAVAILABLE"):
                raise
            last = exc
            log(f"narrator writer: attempt {attempt + 1} unusable ({exc})")
            user["correction"] = "The last reply was unusable (" + str(exc) + "). Follow the JSON shape exactly."
            continue
        q = outline["quality"]
        log("narrator writer: " + json.dumps({"scenes": len(outline["scenes"]), **q["checks"],
                                              "estimated_seconds": q["estimated_seconds"], "notes": len(q["notes"])}))
        return outline
    raise StoryError(str(last) if last else "NARRATOR_STORY_INVALID")


def revise_narrator_story(b, previous, mode, plan_call, progress, log):
    """Scoped rewrite of a narrator story in ONE call: "hindi" = the same
    shots with better Hindi words; N = scene N written again."""
    import story_render
    try:
        restored = story_render.from_review(previous)
    except (story_render.RenderError, ValueError, TypeError, KeyError):
        raise StoryError("STORY_QUALITY_PREVIOUS_INVALID") from None
    scenes = restored["scenes"]
    b["cast"] = restored["brief"]["cast"]
    b["cast_designed"] = True
    if mode != "hindi" and not (type(mode) is int and 1 <= mode <= len(scenes)):
        raise StoryError("STORY_QUALITY_PREVIOUS_INVALID")
    seconds, lines, _ = narrator_targets(b["minutes"])
    progress("writing", 0, 1)
    story = {"premise": b["premise"], "story": _story_lines(previous)}
    if mode == "hindi":
        ask = ("Improve only the Hindi wording of every spoken line: natural, simple, short (narrator 5-8 words). "
               "Keep each line's meaning, speaker and position. Return JSON {\"scenes\": [[line, line, ...], ...]}: "
               "for every scene, exactly its spoken lines in the same order and count. Write मैडम, never मैम.")
        raw = plan_call(narrator_prompt(b) + " TASK: " + ask, json.dumps(story, ensure_ascii=False), 800 + lines * 8)
        got = raw.get("scenes") if isinstance(raw, dict) else None
        if not isinstance(got, list) or len(got) != len(scenes):
            raise StoryError("STORY_QUALITY_DIALOGUE_INVALID")
        for sc, new in zip(scenes, got):
            spoken = [bt for bt in sc["beats"] if bt["line"]]
            if not isinstance(new, list) or len(new) != len(spoken):
                raise StoryError("STORY_QUALITY_DIALOGUE_INVALID")
            for bt, text in zip(spoken, new):
                text = clean(text, MAX_LINE)
                if speakable(text):
                    bt["line"] = text
    else:
        sc = scenes[mode - 1]
        ask = (f"Write scene {mode} again (same place, same characters, same part of the plot) following the request "
               "in the premise. Return JSON {\"beats\": [...]} in the beat format above, for this scene only.")
        raw = plan_call(narrator_prompt(b) + " TASK: " + ask, json.dumps(story, ensure_ascii=False), 800 + 40 * 16)
        beats = [x for x in (_expand_beat(bt) for bt in (raw.get("beats") or [] if isinstance(raw, dict) else [])[:80]) if x]
        sc["beats"] = cap_silence(split_long_lines(build_beats({"beats": beats}, sc)))
    outline = {"title": restored["title"], "logline": previous.get("logline", ""), "callback_line": "",
               "scenes": scenes, "writer": "narrator", "refrain": clean(previous.get("refrain"), MAX_LINE),
               "moral": clean(previous.get("moral"), MAX_LINE),
               "narrator": restored.get("narrator") or {"voice_type": "woman_warm"}}
    outline["quality"] = narrator_checks(scenes, b["cast"], outline["refrain"], b["minutes"])
    log("narrator revision: " + json.dumps({"mode": mode, **outline["quality"]["checks"]}))
    return outline


# ------------------------------------------------------------------ model passes
def _call(arm, system, user, *, transport, sleep, creds, max_tokens, model=""):
    """model: a deployment to ask directly (the story plan model). No
    fallback inside: the caller decides what to do if it fails."""
    endpoint, deployment, key = creds
    old = arm.LLM_MAX_TOKENS
    arm.LLM_MAX_TOKENS = max_tokens
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        if model:
            data = arm._chat_one(endpoint, model, key, messages, transport or arm._urllib_transport, sleep)
            arm.LAST_MODEL = str(data.get("model") or model) if isinstance(data, dict) else model
        else:
            data = arm._chat(endpoint, deployment, key, messages, transport or arm._urllib_transport, sleep)
    finally:
        arm.LLM_MAX_TOKENS = old
    try:
        obj = json.loads(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        raise StoryError("MODEL_REPLY_INVALID") from None
    u = data.get("usage") or {}
    return obj, int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)

class StoryBudgetTransport:
    """Conservative per-draft transport budget, including provider fallback/retries.

    Reserve for UTF-8 request bytes (a conservative input-token estimate)
    and the actual wire output cap before each send. Reconcile successful
    usage at the reservation price; unknown/failed responses retain reserve.
    Prices come from the existing model table or configured prices.
    """
    def __init__(self, arm, transport, minutes):
        self.arm = arm
        self.transport = transport or arm._urllib_transport
        self.limit = min(5.0, max(1.5, 0.5 + 0.30 * minutes))
        self.reserved = 0.0
        self.attempts = 0

    def __call__(self, url, headers, body):
        req = json.loads(body)
        name = str(req.get("model") or "").lower()
        # Deployment names carry the model with dashes (rgai-cd-gpt-5-4-mini):
        # match those too, so a known model is not budgeted at the top price.
        prices = [self.arm.MODEL_USD[k] for k in sorted(self.arm.MODEL_USD, key=len, reverse=True)
                  if name == k or name.startswith(k + "-2")
                  or re.search(r"(?:^|[-_.])" + re.escape(k.replace(".", "-")) + r"$", name)]
        price = prices[0] if prices else (max(p[0] for p in self.arm.MODEL_USD.values()),
                                         max(p[1] for p in self.arm.MODEL_USD.values()))
        pin, pout = max(price[0], self.arm.LLM_IN_USD), max(price[1], self.arm.LLM_OUT_USD)
        input_bound = len(json.dumps(req, ensure_ascii=False).encode("utf-8")) + 1024
        output_bound = int(req.get("max_completion_tokens") or req.get("max_tokens") or 0)
        reserve = (pin * input_bound + pout * output_bound) / 1e6
        if self.attempts >= 48 or not 0 < reserve <= self.limit - self.reserved:
            raise self.arm.MakeError("STORY_COST_BUDGET_EXCEEDED")
        self.reserved += reserve
        self.attempts += 1
        response = self.transport(url, headers, body)
        usage = response.get("usage") if isinstance(response, dict) else None
        if isinstance(usage, dict) and all(type(usage.get(k)) is int and usage[k] >= 0
                                           for k in ("prompt_tokens", "completion_tokens")):
            used = (pin * usage["prompt_tokens"] + pout * usage["completion_tokens"]) / 1e6
            self.reserved += used - reserve
        return response


def write_story(brief, *, transport=None, sleep=time.sleep, creds=None, review=True, log=print, progress=lambda *args: None, previous=None, revision_mode=None, stage=None):
    """stage: None = whole story (Auto); "plan" = characters + plot only
    (Manual, returns {"plan_doc": ...}); "dialogue" = dialogue from the
    saved plan in `previous` (Manual, after the retailer's edits)."""
    import ad_reel_make as arm
    b = validate_brief(brief)
    creds = creds or (os.environ.get("RGAI_FOUNDRY_ENDPOINT", ""), os.environ.get("RGAI_FOUNDRY_DEPLOYMENT", ""),
                      os.environ.get("RGAI_FOUNDRY_API_KEY", ""))
    if not creds[0] or not creds[1] or len(creds[2]) < 8:
        raise StoryError("LLM_NOT_CONFIGURED")
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "review_failed": 0, "usd": 0.0}
    budget = StoryBudgetTransport(arm, transport, b["minutes"]) if b.get("auto_cast") else None
    if budget is not None:
        transport = budget

    plan_model = os.environ.get("RGAI_STORY_PLAN_DEPLOYMENT", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", plan_model):
        plan_model = ""

    def call(system, user, max_tokens, model=""):
        if b.get("auto_cast") and usage["calls"] >= MAX_STORY_CALLS:
            raise StoryError("STORY_CALL_BUDGET_EXCEEDED")
        try:
            obj, pin, pout = _call(arm, system, user, transport=transport, sleep=sleep, creds=creds,
                                   max_tokens=max_tokens, model=model)
        except arm.MakeError as exc:
            if b.get("auto_cast"):
                raise StoryError(str(exc) if str(exc) == "STORY_COST_BUDGET_EXCEEDED" else "STORY_PROVIDER_UNAVAILABLE") from None
            raise
        usage["calls"] += 1
        usage["prompt_tokens"] += pin
        usage["completion_tokens"] += pout
        usage["usd"] += arm.llm_usd(pin, pout)
        return obj

    call.has_room = lambda n: usage["calls"] + n <= MAX_STORY_CALLS

    def plan_call(system, user, max_tokens):
        """Plot and review passes go to the stronger story model when one is
        configured; it falls back to the normal writer if that call fails."""
        if plan_model:
            try:
                return call(system, user, max_tokens, model=plan_model)
            except StoryError as exc:
                if str(exc) in ("STORY_COST_BUDGET_EXCEEDED", "STORY_CALL_BUDGET_EXCEEDED", "MODEL_REPLY_INVALID"):
                    raise
                log("story plan model unavailable; using the writer model")
        return call(system, user, max_tokens)

    if b.get("auto_cast"):
        try:
            if stage == "plan":
                plan = plan_narrative(b, plan_call, progress, log)
                doc = plan_to_doc(b, plan)
                doc["usd"] = round(usage["usd"], 6)
                return {"plan_doc": doc, "usage": usage}
            if stage == "dialogue":
                plan = plan_from_doc(b, previous)
                outline = write_dialogue(b, plan, call, plan_call, progress, log)
            elif revision_mode is not None and isinstance(previous, dict) and previous.get("writer") == "narrator":
                outline = revise_narrator_story(b, previous, revision_mode, plan_call, progress, log)
            elif revision_mode is None and narrator_writer_enabled():
                outline = write_narrator_story(b, plan_call, progress, log, previous)
            else:
                outline = (revise_existing_story(b, previous, revision_mode, call, progress, plan_call)
                           if revision_mode is not None else write_narrative_v2(b, call, progress, log, plan_call))
        finally:
            log(f"narrative provider attempts: {budget.attempts}; metered/reserved USD: {budget.reserved:.4f}")
        count = len(outline["scenes"])
    else:
        brief_text = json.dumps({"premise": b["premise"], "must_have": b["must_have"]}, ensure_ascii=False)
        progress("planning")
        raw_outline = call(outline_prompt(b), brief_text, 3000)
        if b.get("auto_cast"):
            b["cast"] = design_cast(raw_outline, b)
            b["cast_designed"] = True
        outline = build_outline(raw_outline, b)
        if b.get("auto_cast"):
            used = {key for scene in outline["scenes"] for key in scene["cast"]}
            b["cast"] = {key: value for key, value in b["cast"].items() if key in used}
        log(f"outline: {len(outline['scenes'])} scenes")
        count = len(outline["scenes"])
        for i, sc in enumerate(outline["scenes"]):
            progress("writing", i, count)
            ctx = json.dumps({"premise": b["premise"], "outline": outline, "this_scene": sc}, ensure_ascii=False)
            last, beats = None, None
            for attempt in range(2):
                try:
                    got = build_beats(call(scene_prompt(b, outline, i), ctx, 3500), sc)
                except StoryError as exc:
                    last = exc
                    continue
                if beats is None or sum(1 for x in got if x["line"]) > sum(1 for x in beats if x["line"]):
                    beats = got
                if sum(1 for x in beats if x["line"]) >= min_lines():
                    break
                ctx = ctx[:-1] + ', "note": "The last draft was too short. Write at least ' + str(min_lines() + 4) + ' spoken lines."}'
            if beats is None:
                raise StoryError(f"SCENE_{i + 1}_FAILED_{last}")
            if review:
                progress("reviewing", i, count)
                try:
                    rv = json.dumps({"outline": outline, "this_scene": sc, "draft": {"beats": beats}}, ensure_ascii=False)
                    better = build_beats(call((CUSTOM_REVIEW if b.get("auto_cast") else REVIEW) + " " + scene_prompt(b, outline, i), rv, 3500), sc)
                    if sum(1 for x in better if x["line"]) >= 0.9 * sum(1 for x in beats if x["line"]):
                        beats = better
                    else:
                        usage["review_failed"] += 1
                except StoryError:
                    usage["review_failed"] += 1
            sc["beats"] = beats
            progress("writing", i + 1, count)
            log(f"scene {i + 1}: {sum(1 for x in beats if x['line'])} lines, {len(beats)} beats")
    progress("saving", count, count)
    usd = usage["usd"]
    usage["est_inr"] = round(usd * max(arm.INR_PER_USD_FLOOR, float(os.environ.get("RGAI_USD_INR", "0") or 0)), 2)
    return {"schema": SCHEMA, "brief": b, **outline, "usage": usage,
            "model": getattr(arm, "LAST_MODEL", "") or creds[1]}


def to_markdown(story):
    total = sum(len(sc.get("beats", [])) for sc in story["scenes"])
    out = [f"# {story['title']}", "", story.get("logline", ""), "",
           f"{len(story['scenes'])} scenes, {total} shots (each beat is one shot: a camera cut)", ""]
    names = {k: v["name"] for k, v in story["brief"]["cast"].items()}
    names["all"] = "सब"
    for i, sc in enumerate(story["scenes"], 1):
        shots = len(sc.get("beats", []))
        out += [f"## {i}. {sc['title']} ({sc['set']}, music: {sc['music']}, {shots} shots)", "", sc["summary"], ""]
        for bt in sc.get("beats", []):
            if bt["line"]:
                out.append(f"- **{names.get(bt['speaker'], bt['speaker'])}** ({bt['emotion']}): {bt['line']}")
            elif bt["action"]:
                out.append(f"- _{bt['action']}_")
        out.append("")
    return "\n".join(out)


def sample_story():
    brief = {"minutes": 1, "audience": "young couples", "tone": "funny, sweet", "premise": "busy cat, bored girlfriend",
             "cast": {"sheru": {"name": "शेरू", "role": "busy coder"}, "mishti": {"name": "मिष्टी", "role": "girlfriend"}}}
    b = validate_brief(brief)
    outline = build_outline({"title": "मिष्टी मोड", "scenes": [{"title": "डेडलाइन", "set": "room",
                                                              "cast": ["sheru", "mishti"]}]}, b)
    outline["scenes"][0]["beats"] = build_beats({"beats": [
        {"speaker": "mishti", "line": "शेरू, सुनो ना!", "emotion": "happy", "camera": "cu:mishti"},
        {"speaker": "sheru", "line": "अभी नहीं, डेडलाइन है.", "emotion": "busy_typing", "camera": "cu:sheru"},
        {"speaker": "mishti", "line": "मैं भी तो डेडलाइन हूँ!", "emotion": "angry", "camera": "two:sheru,mishti"},
    ]}, outline["scenes"][0])
    return {"schema": SCHEMA, "brief": b, **outline, "usage": {"calls": 0}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--brief", required=True)
    w.add_argument("--out", required=True)
    w.add_argument("--md")
    w.add_argument("--no-review", action="store_true")
    s = sub.add_parser("sample")
    s.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "sample":
        story = sample_story()
    else:
        story = write_story(json.loads(Path(a.brief).read_text(encoding="utf-8")), review=not a.no_review)
    Path(a.out).write_text(json.dumps(story, ensure_ascii=False, indent=1), encoding="utf-8")
    if getattr(a, "md", None):
        Path(a.md).write_text(to_markdown(story), encoding="utf-8")
    u = story["usage"]
    print(f"story: {len(story['scenes'])} scenes, {sum(1 for sc in story['scenes'] for x in sc.get('beats', []) if x['line'])} lines; "
          f"calls={u.get('calls')} tokens in={u.get('prompt_tokens', 0)} out={u.get('completion_tokens', 0)} "
          f"est INR {u.get('est_inr', 0)}")


if __name__ == "__main__":
    main()
