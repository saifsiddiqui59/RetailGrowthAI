#!/usr/bin/env python3
"""Story room: the Creative Director's top-down story writer for cartoon videos.

Why: the scene-by-scene story mode (creative_director_story.write_story) wrote
each scene on its own from a one-line summary, with a fixed line quota. The
result read as disconnected sentences. This module writes top-down instead:

  1. idea       logline, theme, stakes, and characters (want, flaw, voice).
  2. plot       a story spine ("once upon a time... every day... one day...
                because of that... until finally...") cut into a few scenes.
                Each scene has a dramatic role, a goal, an obstacle and an
                outcome, plus a "because" link to the scene before it.
  3. check      a script editor checks that each scene is caused by the one
                before it, that the stakes and motivations are clear, that
                set-ups pay off and that the plot follows the category's beat
                sheet. It returns a fixed plot (two tries at most).
  -- the owner reads and approves the plot (stage "plot" stops here) --
  4. dialogue   each scene is written with the whole plot, the story so far and
                the last lines of the previous scene. There is no line quota:
                every line must move the scene's beat or land a joke.
  5. polish     a senior writer tightens each scene and keeps continuity.

The method follows DeepMind's Dramatron (hierarchical generation: logline, then
characters, then plot points, then locations, then dialogue; Apache-2.0,
github.com/google-deepmind/dramatron). The check step follows StoryWriter's
event validator (THU-KEG). The code is our own. It uses no GPU: only AI text
tokens. The output schema is the same as story mode
(retailgrowthai.story_script.v1), so the CPU renderer and the Long video tab
can read it unchanged. Categories and their original reference plots are in
story_briefs/categories.json.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import creative_director_story as cds  # noqa: E402

CATEGORIES_PATH = Path(__file__).resolve().parent / "story_briefs" / "categories.json"
PLOT_SCHEMA = "retailgrowthai.story_plot.v1"
ROLES = ("hook", "setup", "inciting", "rising", "midpoint", "low_point", "climax", "resolution")
# list prices per 1M tokens (USD): input, output
PRICES = {"gpt-5-4-mini": (0.75, 4.5), "gpt-5-2": (1.75, 14.0), "gpt-5-5": (5.0, 30.0)}


def load_categories(path=CATEGORIES_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))["categories"]


def scene_target(minutes):
    """Few, full scenes: about 90-120 s each, never more than 7."""
    return max(3, min(7, round(minutes * 60 / 100)))


def _price(deployment):
    for k, v in PRICES.items():
        if k in (deployment or ""):
            return v
    return PRICES["gpt-5-4-mini"]


# ------------------------------------------------------------------ prompts
def _base(b, cat):
    return (
        "You are the head writer of an Indian cartoon studio known for short, funny, heartfelt stories. "
        f"Audience: {b['audience']}. Tone: {b['tone']}. Dialogue language: everyday spoken Hindi in Devanagari "
        "(common English words like phone, laptop, sorry are fine, written in Devanagari or Latin as people text). "
        "Keep it kind and age-appropriate: no violence, injury, body insults, alcohol or anything sexual; romance is "
        "sweetness, teasing, blushing, a hug. "
        "Storytelling rules: one clear story, not a list of events; every scene happens BECAUSE of the scene before "
        "(never 'and then'); the hero wants something specific and something stands in the way; the stakes are "
        "clear early; trying matters more than succeeding; coincidences may cause trouble but never solve it; set up "
        "every payoff early and pay off every set-up; know the ending first; keep the cast small and give each "
        "character an opinion and a way of speaking. "
        f"Category: {cat['name']} - {cat['promise']} Category beat sheet: " + " | ".join(cat["beat_sheet"])
        + ". Reference story for STRUCTURE ONLY (never copy its events, names or jokes): "
        + json.dumps(cat["reference"], ensure_ascii=False)
        + ". Only these characters exist (key: name, look, role): "
        + "; ".join(f"{k}: {v['name']}, {v['look']}, {v['role']}" for k, v in b["cast"].items())
        + ". Only these sets exist: " + "; ".join(f"{k}: {v}" for k, v in cds.SETS.items())
        + ". Reply with JSON only."
    )


def idea_prompt(b, cat):
    return _base(b, cat) + (
        ' Step 1, the idea. Return {"title": Hindi title (1-4 words), "logline": one English sentence: who wants '
        'what, what stands in the way, what is at stake, "theme": the one truth the story shows (English, under 12 '
        'words), "ending": how it ends and why it feels earned (English, 2 sentences), "characters": [{"key": '
        'character key, "want": str, "flaw": str, "arc": "how they change", "voice": "how they talk, with one sample '
        'Hindi line"}]}. Use only the characters the story needs (2-6).'
    )


def plot_prompt(b, cat, n):
    return _base(b, cat) + (
        f" Step 2, the plot, in exactly {n} scenes for a {b['minutes']:g}-minute video (about "
        f"{round(b['minutes'] * 60 / n)} seconds each). First write the story spine, then the scenes. Return "
        '{"spine": {"once_upon_a_time": str, "every_day": str, "one_day": str, "because_of_that": [str, str, str], '
        '"until_finally": str, "ever_since": str}, "running_gag": {"setup": str, "escalations": [str, str], '
        '"payoff": str}, "scenes": [{"title": Hindi 1-4 words, "role": one of ' + ", ".join(ROLES)
        + ', "set": set key, "music": one of ' + ", ".join(cds.MUSIC) + ', "cast": [keys], "because": "why this '
        'scene happens, caused by the previous scene (first scene: the hook)", "goal": "what the hero wants in this '
        'scene", "obstacle": str, "turn": "the surprise or reversal", "outcome": "how it ends, which causes the next '
        'scene", "beat": "what happens, 3-5 English sentences, concrete and visual", "jokes": ["2-4 specific comic '
        'moments"], "button": "the last laugh or aww"}]}. English for everything except titles.'
    )


CHECK = (
    "You are the script editor. Check the plot in the user message, scene by scene: (1) is each scene caused by the "
    "one before it (because, not and-then)? (2) are the hero's want and the stakes clear by scene 2? (3) does every "
    "character act from their want and flaw? (4) is every set-up paid off, and every payoff set up? (5) does it follow "
    "the category beat sheet, with a real low point before the ending? (6) is anything confusing, repeated or "
    "filler? (7) would young couples in India relate to it and share it? Then fix every problem. Return "
    '{"score": 1-10 for the plot before your fixes, "issues": [short English notes], "plot": the full fixed plot '
    "in the same JSON shape as the input (spine, running_gag, scenes)}."
)


def dialogue_prompt(b, cat, idea, plot, i):
    sc = plot["scenes"][i]
    secs = round(b["minutes"] * 60 / len(plot["scenes"]))
    return _base(b, cat) + (
        f" Step 4, the dialogue for scene {i + 1} of {len(plot['scenes'])} (role: {sc['role']}), about {secs} seconds "
        "on screen. Write it as shots: each beat is one camera shot. Every spoken line must either move this scene's "
        "beat forward or land a joke; no filler, no line that only restates what we saw, never repeat an earlier line "
        "(except the running gag, on purpose). Characters talk like real young Indians, in their own voice, reacting "
        "to what the other just said. Show actions with moves instead of describing feelings. Use silent reaction "
        "shots for comic timing. End on the scene's button. Each line under 15 words. Return {\"beats\": [{"
        "\"speaker\": character key or \"all\" or \"\" for a silent shot, \"line\": Hindi line or \"\", \"emotion\": "
        "one of " + ", ".join(cds.EMOTIONS) + ", \"camera\": \"wide\" or \"cu:<key>\" or \"mcu:<key>\" or "
        "\"two:<key>,<key>\", \"move\": one of " + ", ".join(cds.MOVES) + ", \"subject\": character key doing the "
        "move, \"action\": short English stage direction the animation can show, \"seconds\": 1-6 for a silent shot, "
        "\"fx\": [up to 2 of " + ", ".join(cds.FX) + "], \"sfx\": [up to 2 of " + ", ".join(cds.SFX) + "]}]}. "
        "Only use characters in this scene's cast."
    )


POLISH = (
    "You are the senior writer doing the final polish of this scene. Keep the plot and the order of events exactly. "
    "Make each line sound like natural spoken Hindi between young people; sharpen set-ups and punchlines; cut any "
    "line that is filler or repeats earlier dialogue; make sure the scene opens by following from the previous "
    "scene's last moment and ends on its button. Keep the same JSON shape and allowed values. Reply with JSON only."
)


# ------------------------------------------------------------------ validation
def build_idea(raw, b):
    if not isinstance(raw, dict) or not raw.get("logline"):
        raise cds.StoryError("IDEA_INVALID")
    chars = []
    for c in raw.get("characters") or []:
        if isinstance(c, dict) and c.get("key") in b["cast"]:
            chars.append({k: cds.clean(c.get(k), 300) for k in ("key", "want", "flaw", "arc", "voice")})
    if not chars:
        raise cds.StoryError("IDEA_NO_CHARACTERS")
    return {"title": cds.clean(raw.get("title"), 80), "logline": cds.clean(raw.get("logline"), 400),
            "theme": cds.clean(raw.get("theme"), 200), "ending": cds.clean(raw.get("ending"), 500),
            "characters": chars}


def build_plot(raw, b, n):
    if not isinstance(raw, dict) or not isinstance(raw.get("scenes"), list) or not raw["scenes"]:
        raise cds.StoryError("PLOT_INVALID")
    scenes = []
    for sc in raw["scenes"][: n + 2]:
        if not isinstance(sc, dict):
            continue
        cast = [k for k in (sc.get("cast") or []) if k in b["cast"]] or list(b["cast"])[:2]
        scenes.append({
            "title": cds.clean(sc.get("title"), 40) or f"सीन {len(scenes) + 1}",
            "role": sc.get("role") if sc.get("role") in ROLES else "rising",
            "set": sc.get("set") if sc.get("set") in cds.SETS else "room",
            "music": sc.get("music") if sc.get("music") in cds.MUSIC else "theme",
            "cast": cast,
            **{k: cds.clean(sc.get(k), 600) for k in ("because", "goal", "obstacle", "turn", "outcome", "beat",
                                                       "button")},
            "jokes": [cds.clean(j, 200) for j in (sc.get("jokes") or [])][:5],
        })
    if len(scenes) < max(2, n - 1):
        raise cds.StoryError("PLOT_TOO_SHORT")
    spine = raw.get("spine") if isinstance(raw.get("spine"), dict) else {}
    gag = raw.get("running_gag") if isinstance(raw.get("running_gag"), dict) else {}
    for sc in scenes:   # the story-mode renderer reads summary
        sc["summary"] = sc["beat"]
    return {"spine": json.loads(json.dumps(spine, ensure_ascii=False)[:3000]) if spine else {},
            "running_gag": gag, "scenes": scenes}


# ------------------------------------------------------------------ passes
class Room:
    def __init__(self, transport=None, sleep=time.sleep, creds=None, plot_deployment=None, log=print):
        import ad_reel_make as arm
        self.arm, self.transport, self.sleep, self.log = arm, transport, sleep, log
        self.creds = creds or (os.environ.get("RGAI_FOUNDRY_ENDPOINT", ""), os.environ.get("RGAI_FOUNDRY_DEPLOYMENT", ""),
                               os.environ.get("RGAI_FOUNDRY_API_KEY", ""))
        if not self.creds[0] or not self.creds[1] or len(self.creds[2]) < 8:
            raise cds.StoryError("LLM_NOT_CONFIGURED")
        self.plot_creds = (self.creds[0], plot_deployment or self.creds[1], self.creds[2])
        self.usage = {"calls": 0, "usd": 0.0, "by_model": {}}

    def call(self, system, user, max_tokens, plot=False):
        creds = self.plot_creds if plot else self.creds
        # ad_reel_make._chat sends RGAI_DIRECTOR_DEPLOYMENT first; pin it to the model this pass wants.
        old = os.environ.get("RGAI_DIRECTOR_DEPLOYMENT")
        os.environ["RGAI_DIRECTOR_DEPLOYMENT"] = creds[1]
        try:
            obj, pin, pout = cds._call(self.arm, system, user, transport=self.transport, sleep=self.sleep,
                                       creds=creds, max_tokens=max_tokens)
        finally:
            if old is None:
                os.environ.pop("RGAI_DIRECTOR_DEPLOYMENT", None)
            else:
                os.environ["RGAI_DIRECTOR_DEPLOYMENT"] = old
        pi, po = _price(creds[1])
        self.usage["calls"] += 1
        self.usage["usd"] += pin / 1e6 * pi + pout / 1e6 * po
        m = self.usage["by_model"].setdefault(creds[1], {"calls": 0, "in": 0, "out": 0})
        m["calls"] += 1; m["in"] += pin; m["out"] += pout
        return obj

    def inr(self):
        rate = max(self.arm.INR_PER_USD_FLOOR, float(os.environ.get("RGAI_USD_INR", "0") or 0))
        return round(self.usage["usd"] * rate, 2)

    # stage 1-3
    def plot(self, brief, category_key, categories=None):
        b = cds.validate_brief(brief)
        cats = categories or load_categories()
        if category_key not in cats:
            raise cds.StoryError("CATEGORY_UNKNOWN")
        cat = cats[category_key]
        n = scene_target(b["minutes"])
        brief_text = json.dumps({"premise": b["premise"], "must_have": b["must_have"]}, ensure_ascii=False)
        idea = build_idea(self.call(idea_prompt(b, cat), brief_text, 2500, plot=True), b)
        self.log(f"idea: {idea['logline'][:80]}")
        ctx = json.dumps({"brief": json.loads(brief_text), "idea": idea}, ensure_ascii=False)
        plot = build_plot(self.call(plot_prompt(b, cat, n), ctx, 5000, plot=True), b, n)
        checks = []
        for _ in range(2):
            rv = self.call(_base(b, cat) + " " + CHECK, json.dumps({"idea": idea, "plot": plot}, ensure_ascii=False),
                           6000, plot=True)
            score = int(rv.get("score") or 0) if isinstance(rv, dict) else 0
            issues = [cds.clean(x, 300) for x in (rv.get("issues") or [])][:12] if isinstance(rv, dict) else []
            checks.append({"score": score, "issues": issues})
            try:
                fixed = build_plot(rv.get("plot"), b, n)
                fixed["spine"] = fixed["spine"] or plot["spine"]          # keep what the editor left out
                fixed["running_gag"] = fixed["running_gag"] or plot["running_gag"]
                plot = fixed
            except (cds.StoryError, AttributeError):
                pass
            self.log(f"check: score {score}, {len(issues)} issues")
            if score >= 8:
                break
        return {"schema": PLOT_SCHEMA, "brief": b, "category": category_key, "idea": idea, **plot,
                "checks": checks, "usage": {**self.usage, "est_inr": self.inr()}}

    # stage 4-5
    def dialogue(self, plot_doc, categories=None, polish=True):
        b = plot_doc["brief"]
        cat = (categories or load_categories())[plot_doc["category"]]
        idea = plot_doc["idea"]
        scenes = [dict(sc) for sc in plot_doc["scenes"]]
        plot = {"spine": plot_doc.get("spine"), "running_gag": plot_doc.get("running_gag"), "scenes": scenes}
        said = []
        for i, sc in enumerate(scenes):
            prev_tail = [f"{x['speaker']}: {x['line']}" for x in (scenes[i - 1].get("beats") or []) if x["line"]][-6:] \
                if i else []
            ctx = json.dumps({"idea": idea, "plot": {k: v for k, v in plot.items() if k != "scenes"},
                              "scenes": [{k: s.get(k) for k in ("title", "role", "beat", "outcome")} for s in scenes],
                              "this_scene": {k: v for k, v in sc.items() if k != "beats"},
                              "previous_scene_last_lines": prev_tail, "lines_already_used": said[-60:]},
                             ensure_ascii=False)
            beats, last = None, None
            for _ in range(2):
                try:
                    beats = cds.build_beats(self.call(dialogue_prompt(b, cat, idea, plot, i), ctx, 4000), sc)
                    break
                except cds.StoryError as exc:
                    last = exc
            if beats is None:
                raise cds.StoryError(f"SCENE_{i + 1}_FAILED_{last}")
            if polish:
                try:
                    better = cds.build_beats(self.call(POLISH + " " + dialogue_prompt(b, cat, idea, plot, i),
                                                       json.dumps({"context": json.loads(ctx), "draft": {"beats": beats}},
                                                                  ensure_ascii=False), 4000), sc)
                    if sum(1 for x in better if x["line"]) >= 0.7 * sum(1 for x in beats if x["line"]):
                        beats = better
                except cds.StoryError:
                    pass
            sc["beats"] = beats
            said += [x["line"] for x in beats if x["line"]]
            self.log(f"scene {i + 1}: {sum(1 for x in beats if x['line'])} lines, {len(beats)} shots")
        usage = {k: plot_doc.get("usage", {}).get(k, 0) for k in ("calls",)}
        usage.update(calls=usage["calls"] + self.usage["calls"], est_inr=round(
            plot_doc.get("usage", {}).get("est_inr", 0) + self.inr(), 2), by_model=self.usage["by_model"])
        return {"schema": cds.SCHEMA, "brief": b, "category": plot_doc["category"], "title": idea["title"],
                "logline": idea["logline"], "idea": idea, "spine": plot_doc.get("spine"),
                "callback_line": (plot_doc.get("running_gag") or {}).get("setup", ""), "scenes": scenes,
                "usage": usage}


# ------------------------------------------------------------------ review documents
def plot_markdown(doc):
    idea = doc["idea"]
    names = {k: v["name"] for k, v in doc["brief"]["cast"].items()}
    out = [f"# {idea['title']}", "", f"**Category:** {doc['category']}", "", f"**Logline:** {idea['logline']}", "",
           f"**Theme:** {idea['theme']}", "", f"**Ending:** {idea['ending']}", "", "## Characters", ""]
    for c in idea["characters"]:
        out.append(f"- **{names.get(c['key'], c['key'])}**: wants {c['want']}; flaw: {c['flaw']}; arc: {c['arc']}; "
                   f"voice: {c['voice']}")
    sp = doc.get("spine") or {}
    if sp:
        out += ["", "## Story spine", ""]
        for k in ("once_upon_a_time", "every_day", "one_day"):
            if sp.get(k):
                out.append(f"- **{k.replace('_', ' ').capitalize()}:** {sp[k]}")
        for x in sp.get("because_of_that") or []:
            out.append(f"- **Because of that:** {x}")
        for k in ("until_finally", "ever_since"):
            if sp.get(k):
                out.append(f"- **{k.replace('_', ' ').capitalize()}:** {sp[k]}")
    out += ["", "## Scenes", ""]
    for i, sc in enumerate(doc["scenes"], 1):
        out += [f"### {i}. {sc['title']} ({sc['role']}, {sc['set']})", "",
                f"- **Because:** {sc['because']}", f"- **Goal:** {sc['goal']}", f"- **Obstacle:** {sc['obstacle']}",
                f"- **Turn:** {sc['turn']}", f"- **Outcome:** {sc['outcome']}", f"- **What happens:** {sc['beat']}",
                f"- **Jokes:** " + "; ".join(sc["jokes"]), f"- **Button:** {sc['button']}", ""]
    for j, c in enumerate(doc.get("checks") or [], 1):
        out += [f"_Script editor check {j}: score {c['score']}/10. " + " ".join(c["issues"][:6]) + "_", ""]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plot")
    p.add_argument("--brief", required=True)
    p.add_argument("--category", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--md")
    d = sub.add_parser("dialogue")
    d.add_argument("--plot", required=True)
    d.add_argument("--out", required=True)
    d.add_argument("--md")
    a = ap.parse_args(argv)
    room = Room(plot_deployment=os.environ.get("RGAI_DIRECTOR_PLOT_DEPLOYMENT") or None)
    if a.cmd == "plot":
        doc = room.plot(json.loads(Path(a.brief).read_text(encoding="utf-8")), a.category)
        md = plot_markdown(doc)
    else:
        doc = room.dialogue(json.loads(Path(a.plot).read_text(encoding="utf-8")))
        md = cds.to_markdown(doc)
    Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.md:
        Path(a.md).write_text(md, encoding="utf-8")
    u = doc["usage"]
    print(f"{a.cmd}: {len(doc['scenes'])} scenes; calls={u.get('calls')} est INR {u.get('est_inr', 0)}")


if __name__ == "__main__":
    main()
