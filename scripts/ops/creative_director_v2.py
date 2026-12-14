#!/usr/bin/env python3
"""Creative Director v2: plan a reel like an ad agency (model calls live here;
the plan contract is ai-agents/src/ai_agents/feature2_creative_plan_v2.py).

  plan     photo(s) + retailer line -> v2 plan (brief, shoot, 8-12 shot
           storyboard, per-shot CPU/GPU routing, Wan prompts, INR cost) in
           three model passes: director draft, senior review, then (only if
           GPU shots remain) a prompt check of every GPU prompt against the
           photo. Any failed pass keeps the last valid plan; a GPU prompt
           that was not checked is dropped to its CPU fallback.
  quality  rendered shot frames + product photo -> keep / redo once / swap
           per GPU shot (model review + CPU colour-drift guard).
  report   plan JSON files -> HTML page + Markdown table (test photos only:
           it prints the plan, so never run it on a retailer's request)
  sample   offline example plans (no model, no network) as JSON + HTML so the
           owner can see what the planner produces.

Uses the existing DEV GPT-4.1 mini deployment and transport from
ad_reel_make.py (RGAI_FOUNDRY_ENDPOINT / _DEPLOYMENT / _API_KEY). Logs hold
only counts, sizes and costs, never the retailer's text or photo.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import unicodedata
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "ai-agents" / "src"))

from ai_agents import feature2_creative_plan_v2 as v2  # noqa: E402



def _llm():
    import ad_reel_make as arm  # heavy deps (PIL) only when a model call is made
    return arm


def _call(arm, system, user_parts, *, transport=None, sleep=time.sleep, max_tokens=2200, creds=None):
    """One JSON chat call; returns (obj, prompt_tokens, completion_tokens)."""
    endpoint, deployment, key = creds or (os.environ.get("RGAI_FOUNDRY_ENDPOINT", ""),
                                          os.environ.get("RGAI_FOUNDRY_DEPLOYMENT", ""),
                                          os.environ.get("RGAI_FOUNDRY_API_KEY", ""))
    if not endpoint or not deployment or len(key) < 8:
        raise arm.MakeError("LLM_NOT_CONFIGURED")
    old = arm.LLM_MAX_TOKENS
    arm.LLM_MAX_TOKENS = max_tokens  # a 12-shot plan needs more room than a 6-line script
    try:
        data = arm._chat(endpoint, deployment, key,
                         [{"role": "system", "content": system}, {"role": "user", "content": user_parts}],
                         transport or arm._urllib_transport, sleep)
    finally:
        arm.LLM_MAX_TOKENS = old
    try:
        obj = json.loads(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        raise arm.MakeError("PLAN_INVALID") from None
    usage = data.get("usage") or {}
    return obj, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)


def make_plan(photos, line, *, retailer, options, source=None, transport=None, sleep=time.sleep,
              creds=None, extra_rules=""):
    """Director draft -> senior review -> prompt check. Returns (plan, usage).
    `creds` = (endpoint, deployment, api_key), else the RGAI_FOUNDRY_* env;
    `extra_rules` is appended to the director's rules (e.g. long-reel part)."""
    arm = _llm()

    def _call(*args, **kw):
        return globals()["_call"](*args, creds=creds, **kw)
    images = [{"type": "image_url", "image_url": {"url": arm.photo_data_url(p), "detail": "high"}}
              for p in photos[:3]]
    ask = {"type": "text", "text": json.dumps({"retailer_line": v2.clean(line, 300),
                                               "photos": len(photos)}, ensure_ascii=False)}
    length = (options or {}).get("length_seconds", 30)
    system = v2.director_system(length) + (" " + extra_rules if extra_rules else "")
    usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "passes": []}

    def spend(pin, pout, name):
        usage["calls"] += 1
        usage["prompt_tokens"] += pin
        usage["completion_tokens"] += pout
        usage["passes"].append(name)

    plan = None
    try:
        raw, pin, pout = _call(arm, system, [ask, *images], transport=transport, sleep=sleep)
        spend(pin, pout, "director")
        plan = v2.build_plan(raw, retailer=retailer, options=options, source=source)
    except (arm.MakeError, v2.CreativePlanV2Error) as exc:
        usage["passes"].append("director failed: " + str(exc)[:60])
    if plan is not None:
        try:
            words = plan["voiceover"]["words"]
            target = int(length * 2.2)
            note = (f"The draft has {words} spoken words; the target is about {target} for {length} seconds. "
                    + ("Lengthen or add spoken lines so the voice fills the reel." if words < 0.85 * target
                       else "Keep the spoken length about the same."))
            draft = {"type": "text", "text": json.dumps({"retailer_line": v2.clean(line, 300), "draft": raw,
                                                         "word_count_note": note}, ensure_ascii=False)}
            better, pin, pout = _call(arm, v2.DIRECTOR_REVIEW + " Format rules: " + system, [draft, *images],
                                      transport=transport, sleep=sleep)
            spend(pin, pout, "senior review")
            plan = v2.build_plan(better, retailer=retailer, options=options, source=source)
        except (arm.MakeError, v2.CreativePlanV2Error) as exc:
            usage["passes"].append("review skipped: " + str(exc)[:60])
    if plan is None:
        # No model: an honest template plan from the line alone (no garment facts).
        plan = v2.build_plan(v2.draft_raw(product=v2.clean(line, 60) or "outfit", line=line),
                             retailer=retailer, options=options, source=source)
        usage["passes"].append("template fallback")
    gpu = [s for s in plan["storyboard"]["shots"] if s["gpu"]]
    if gpu:
        prompts = [{"shot_id": s["shot_id"], "seconds": s["seconds"],
                    "prompt": s["gpu"].get("wan_prompt") or s["gpu"]["image_prompt"]} for s in gpu]
        try:
            checks, pin, pout = _call(arm, v2.PROMPT_CHECK,
                                      [{"type": "text", "text": json.dumps({"garment": plan["garment"],
                                                                            "prompts": prompts})}, *images[:1]],
                                      transport=transport, sleep=sleep)
            spend(pin, pout, "gpu prompt check")
        except arm.MakeError as exc:
            checks = {"checks": []}
            usage["passes"].append("prompt check failed: " + str(exc)[:60])
        plan = v2.apply_prompt_review(plan, checks)
    usd = arm.llm_usd(usage["prompt_tokens"], usage["completion_tokens"])
    usage["inr"] = v2.inr(usd, plan["options"]["inr_per_usd"])
    return plan, usage


def quality(plan, photo, frames, *, transport=None, sleep=time.sleep, attempts=None):
    """frames: {shot_id: [frame image paths]} from the rendered GPU shots."""
    arm = _llm()
    drift = {}
    base = v2.mean_centre_rgb(photo)
    for sid, paths in frames.items():
        drift[sid] = max(v2.colour_drift(base, v2.mean_centre_rgb(p)) for p in paths)
    parts = [{"type": "text", "text": json.dumps({"shots": sorted(frames)})},
             {"type": "image_url", "image_url": {"url": arm.photo_data_url(photo), "detail": "high"}}]
    for sid in sorted(frames):
        for p in frames[sid][:2]:
            parts.append({"type": "text", "text": "frame of " + sid})
            parts.append({"type": "image_url", "image_url": {"url": arm.photo_data_url(p), "detail": "low"}})
    try:
        verdicts, _, _ = _call(arm, v2.QUALITY_REVIEW, parts, transport=transport, sleep=sleep, max_tokens=900)
    except arm.MakeError:
        verdicts = {"verdicts": []}  # unreviewed GPU shots are swapped, never shipped blind
    return v2.apply_quality_review(plan, verdicts, attempts=attempts, drift=drift)

# ---------------------------------------------------------------- narrative mode
# Reuse the V2 director / senior-review architecture, not its product-photo,
# advertising CTA or short-reel schema. The caller owns story schema, renderer,
# bounded transport and billing. All data here is untrusted model output.
STORY_DIMENSIONS = ("plot_fidelity", "causality", "continuity", "dialogue", "characters", "pacing", "renderability")
STORY_REVIEW = (
    "You are Creative Director V2's senior narrative editor. Review the ORIGINAL user premise against the ENTIRE "
    "screenplay, not merely the scene summaries. The premise and requested ending override mood defaults. "
    "Check each mandatory event for actual spoken or visible evidence, actor agency and consequence. "
    "A character suffering because of another person's lies is not the same as losing trust through their own lies. "
    "Check ordering, flashback boundaries, specific stakes, unique characters, natural colloquial Hindi dialogue, "
    "emotional progression, no redundant apologies or forced jokes, and actions achievable with the listed renderer moves. "
    "Do not accept vague loss, unsupported off-screen action, or dialogue claiming a missing event occurred. Reject literal English-to-Hindi calques, nonsensical replies, incorrect gender or verb agreement, stiff formal speech and unnatural idioms. Evaluate each dialogue turn in context as a native Hindi speaker; dialogue score below 85 if any materially confusing line remains. "
    "Score every dimension as integer 0-100; 85 means genuinely ready for human editorial review, not mere JSON validity. "
    "Return JSON only: {scores:{plot_fidelity:int,causality:int,continuity:int,dialogue:int,characters:int,pacing:int,"
    "renderability:int},events:[{id:string,scene:int,quote:string,pass:boolean}],"
    "issues:[{scene:int,severity:string,reason:string,fix:string}],pass:boolean}. Scene indices are 1-based. "
    "severity is \"blocker\" only for a defect a viewer would notice: a missing or contradicted event, broken cause "
    "and effect, a confusing or grammatically wrong line, a character acting out of identity, or an impossible action. "
    "Everything else (polish, a better word, a stronger joke) is \"minor\". Do not invent blockers to look strict. "
    "For each event give an exact nonempty quotation from spoken dialogue or a supported visible action in that scene. "
    "If any event is missing or contradicted, mark it false and add an actionable repair. "
    "Use scene 0 for a global defect. Never silently pass an unreviewed story."
)


STORY_PASS_SCORE = 80
_QUOTE_STRIP = re.compile(r"[\s.,!?;:'\"\u0964\u0965\u2018\u2019\u201c\u201d()\-\u2026]+", re.UNICODE)


def _norm_quote(text):
    """Quotes are matched without spaces and punctuation: reviewers often
    drop a danda or join two consecutive lines of the same scene."""
    return _QUOTE_STRIP.sub("", unicodedata.normalize("NFC", str(text or "")))


_SPEAKER = re.compile(r"^\s*[^:\uff1a\n]{1,30}[:\uff1a]\s*")
_ELLIPSIS = re.compile(r"\.\.\.+|\u2026|\s/\s|\n")
_WORD = re.compile(r"\w+", re.UNICODE)


def _words(text):
    return [w.lower() for w in _WORD.findall(unicodedata.normalize("NFC", str(text or "")))]


def quote_found(quote, texts):
    """Does the reviewer's quotation really appear in these beats?

    Tolerates common reviewer habits: a "Name:" speaker label in front,
    "..." joining two lines that are not next to each other, a dropped
    danda, or one changed word. The reviewer's words must still be in the
    screenplay. (DEV draft c95db279 failed on unmatched evidence, 2026-12-14.)
    """
    if not isinstance(quote, str):
        return False
    quote = _SPEAKER.sub("", quote.strip().strip('"\u201c\u201d'))
    joined = _norm_quote("".join(texts))
    pieces = [_norm_quote(x) for x in _ELLIPSIS.split(quote)]
    pieces = [x for x in pieces if len(x) >= 8]
    if pieces and all(any(x in _norm_quote(t) for t in texts) or x in joined for x in pieces):
        return True
    words = _words(quote)
    if len(words) < 4:
        return False
    have = set(_words(" ".join(texts)))
    return sum(w in have for w in words) >= 0.85 * len(words)


def review_story_quality(call, premise, events, cast, scenes, deterministic_issues=()):
    """V2 narrative senior review. Return a strict review receipt, not a product plan.

    Compact input contains every dialogue/action beat and the actual set/cast.
    The model's assessment is advisory and must also pass structural evidence
    validation. No model scores are represented as objective publication proof.

    A story passes when every mandatory event has real evidence, every score is
    at least STORY_PASS_SCORE and no BLOCKER issue remains. Minor polish notes
    no longer fail a story (before 2026-12-12 any single note, even a style
    nit, rejected the whole draft).
    """
    payload = {"premise": premise, "mandatory_events": events, "characters": cast,
               "scenes": scenes, "deterministic_issues": list(deterministic_issues)}
    raw = call(STORY_REVIEW, json.dumps(payload, ensure_ascii=False), 3200)
    if not isinstance(raw, dict):
        raise ValueError("STORY_REVIEW_INVALID")
    scores = raw.get("scores")
    if not isinstance(scores, dict) or set(scores) != set(STORY_DIMENSIONS) or any(
            type(v) is not int or not 0 <= v <= 100 for v in scores.values()):
        raise ValueError("STORY_REVIEW_INVALID")
    evidence = raw.get("events")
    if not isinstance(evidence, list) or len(evidence) != len(events):
        raise ValueError("STORY_REVIEW_INVALID")
    by_id = {e["id"]: e for e in events}
    seen, accepted, issues = set(), [], []
    for e in evidence:
        if not isinstance(e, dict) or e.get("id") not in by_id or e["id"] in seen:
            raise ValueError("STORY_REVIEW_INVALID")
        seen.add(e["id"])
        index, quote = e.get("scene"), e.get("quote")
        planned = by_id[e["id"]]["scenes"]
        valid = type(index) is int and 1 <= index <= len(scenes)

        def beats_text(n):
            beats = scenes[n - 1]["beats"]
            # A free-text action is not evidence unless it has an actual supported move.
            return ([b.get("line", "") for b in beats]
                    + [b.get("action", "") for b in beats if b.get("move") not in (None, "none")])
        # The event may land one scene earlier or later than the outline
        # planned (repairs and scene splits move lines); it must still be there.
        near = sorted({n for p in planned for n in (p - 1, p, p + 1) if 1 <= n <= len(scenes)})
        order = ([index] if valid and index in near else []) + [n for n in near if n != index]
        where = next((n for n in order if quote_found(quote, beats_text(n))), 0)
        claimed = e.get("pass") is True
        verified = claimed and where > 0
        accepted.append({"id": e["id"], "event": by_id[e["id"]]["event"], "scene": where or (index if valid else 0),
                         "verified": verified, "claimed": claimed})
        if not verified:
            issues.append({"scene": by_id[e["id"]]["scenes"][0], "severity": "blocker",
                           "fix": ("Check this part is clearly shown: " if claimed else "Show required event: ")
                           + by_id[e["id"]]["event"]})
    raw_issues = raw.get("issues")
    if not isinstance(raw_issues, list) or len(raw_issues) > 32:
        raise ValueError("STORY_REVIEW_INVALID")
    for i in raw_issues:
        if not isinstance(i, dict) or type(i.get("scene")) is not int or not 0 <= i["scene"] <= len(scenes):
            raise ValueError("STORY_REVIEW_INVALID")
        fix = i.get("fix")
        if not isinstance(fix, str) or not fix.strip():
            raise ValueError("STORY_REVIEW_INVALID")
        # A note without a severity counts as a blocker: the reviewer must say it is minor.
        severity = "minor" if i.get("severity") == "minor" else "blocker"
        issues.append({"scene": i["scene"], "severity": severity, "fix": fix[:600]})
    for i in deterministic_issues:
        issues.append({"scene": i["scene"], "severity": "minor" if i.get("severity") == "minor" else "blocker",
                       "fix": i["fix"][:600]})
    blockers = [i for i in issues if i["severity"] == "blocker"]
    passed = (not blockers and all(v >= STORY_PASS_SCORE for v in scores.values())
              and all(e["verified"] for e in accepted))
    return {"passed": passed, "scores": scores, "events": accepted, "issues": issues, "blockers": len(blockers)}


# ---------------------------------------------------------------- samples

SAMPLES = (
    {"name": "Diwali silk saree (GPU allowed, own model saved, stock key present)",
     "product": "maroon silk saree", "line": "Diwali collection, new arrivals in store",
     "garment": {"type": "saree", "colour": "deep maroon", "fabric": "silk", "work": "gold zari buttis",
                 "border": "broad gold zari temple border", "silhouette": "draped"},
     "options": {"allow_gpu": True, "stock_available": True, "self_model": {"available": True, "fits": "any"}}},
    {"name": "Wedding lehenga (GPU allowed, no saved model, no stock key)",
     "product": "red bridal lehenga", "line": "Bridal lehenga for the wedding season",
     "garment": {"type": "lehenga", "colour": "red", "fabric": "velvet", "work": "heavy gold zardozi",
                 "border": "scalloped gold border", "silhouette": "flared"},
     "options": {"allow_gpu": True, "stock_available": False}},
    {"name": "Cotton kurta, CPU only (GPU not ticked)",
     "product": "white cotton kurta", "line": "Everyday cotton kurta, comfortable for office",
     "garment": {"type": "kurta", "colour": "white", "fabric": "cotton", "work": "chikankari embroidery",
                 "border": "", "silhouette": "straight"},
     "options": {"allow_gpu": False}},
)


def samples():
    out = []
    for s in SAMPLES:
        raw = v2.draft_raw(product=s["product"], line=s["line"], garment=s["garment"])
        plan = v2.build_plan(raw, retailer={"business_name": "Sample Boutique", "city": "Nagpur"},
                             options=s["options"], source={"retailer_line": s["line"]})
        checks = {"checks": [{"shot_id": x["shot_id"], "ok": True} for x in plan["storyboard"]["shots"] if x["gpu"]]}
        plan = v2.apply_prompt_review(plan, checks)
        out.append({"name": s["name"], "line": s["line"], "plan": plan})
    return out


def html_report(items):
    e = html.escape
    parts = ["<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
             "<title>Creative Director v2 samples</title>",
             "<style>:root{color-scheme:light dark}:root[data-theme=light]{color-scheme:light}"
             ":root[data-theme=dark]{color-scheme:dark}*{box-sizing:border-box}"
             "body{font:15px/1.45 system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;"
             "background:light-dark(#fff,#151517);color:light-dark(#1d1d1f,#ececef);overflow-x:clip}"
             ".scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:8px 0 20px}"
             "td,th{border:1px solid light-dark(#ddd,#3a3a40);padding:6px 8px;vertical-align:top;text-align:left}"
             "th{background:light-dark(#f5f5f7,#222227)}.gpu{color:light-dark(#a3361d,#ff8a6a);font-weight:600}"
             ".cpu{color:light-dark(#1d6a3a,#6fd39a);font-weight:600}.note{color:light-dark(#666,#a0a0a8);font-size:13px}"
             "pre{white-space:pre-wrap;background:light-dark(#f7f7f9,#1f1f24);padding:8px;border-radius:6px;"
             "font-size:13px}</style>"
             "</head><body><h1>Creative Director v2: sample plans</h1>"
             "<p>Offline samples made by the planner's template path (no model call). In the app the director "
             "model reads the real photo and fills these fields; the routing, prompts and costs are computed "
             "the same way.</p>"]
    for it in items:
        p = it["plan"]
        b, sh = p["brief"], p["shoot"]
        parts.append(f"<h2>{e(it['name'])}</h2><p><b>Retailer line:</b> {e(it['line'])}</p>")
        parts.append("<h3>Brief</h3><table>" + "".join(
            f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in (
                ("Product", b["product"]), ("Audience", b["audience"]), ("Ad style", b["ad_style"]),
                ("Reel look", (b.get("style") or {}).get("name", "classic") + " (" +
                 (b.get("style") or {}).get("chosen_by", "") + "): " + (b.get("style") or {}).get("why", "")),
                ("Hook", b["hook"]), ("Key message", b["key_message"]), ("Occasion", b["occasion"]),
                ("Mood / music", f"{b['mood']}, {b['music']['bpm']} bpm")))
            + "</table>")
        parts.append("<h3>The shoot</h3><table>" + "".join(
            f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in (
                ("Model", sh["model"]["label"] + " (" + sh["model"]["why"] + ")"),
                ("Location", sh["name"] + ": " + sh["set"]), ("Light", sh["light"]), ("Grade", sh["grade"]),
                ("Continuity", sh["continuity"])))
            + "</table>")
        parts.append("<h3>Storyboard</h3><div class='scroll'><table><tr><th>Time</th><th>Shot</th><th>Camera / transition</th>"
                     "<th>How it is made</th><th>Why not your photo</th><th>Cost</th><th>Voice</th><th>On screen</th></tr>")
        for s in p["storyboard"]["shots"]:
            src = s["source"]
            note = src["limited"] or "; ".join(src["downgraded_because"])
            cls = "gpu" if src["runs_on"] == "GPU" else "cpu"
            parts.append(
                f"<tr><td>{s['start_seconds']:g}-{s['start_seconds'] + s['seconds']:g} s</td>"
                f"<td>{e(s['framing_label'])}<br><span class='note'>beat: {e(s['music_beat'])}</span></td>"
                f"<td>{e(s['camera'])}<br><span class='note'>in: {e(s['transition_in'])}</span></td>"
                f"<td><span class='{cls}'>{src['runs_on']}</span> {e(src['label'])}"
                + (f"<br><span class='note'>{e(note)}</span>" if note else "")
                + (f"<br><span class='note'>photo {s['photo_index'] + 1}</span>" if s["uses_retailer_photo"] else "")
                + "</td>"
                f"<td>{e(src['why_not_retailer_photo'] or '')}</td>"
                f"<td style='white-space:nowrap'>&#8377;{src['est_inr']:.2f}</td>"
                f"<td>{e(s['voice_line'])}</td><td>{e(s['on_screen_text'])}</td></tr>")
        parts.append("</table></div>")
        gpu = [s for s in p["storyboard"]["shots"] if s["gpu"]]
        if gpu:
            parts.append("<h3>GPU prompts (checked before any GPU spend)</h3>")
            for s in gpu:
                g = s["gpu"]
                parts.append(f"<p><b>{s['shot_id']} {e(s['framing_label'])}</b></p>")
                if "wan_prompt" in g:
                    parts.append(f"<pre>Wan video ({g['generate_seconds']:g} s): {e(g['wan_prompt'])}</pre>")
                parts.append(f"<pre>Image: {e(g['image_prompt'])}\nAvoid: {e(', '.join(g['negative']))}</pre>")
            gs = p["gpu_session"]
            parts.append(f"<p>All GPU work in one warm session: {len(gs['jobs'])} jobs, about "
                         f"{gs['est_seconds']} s of the {gs['session_max_seconds']} s limit.</p>")
        c = p["cost"]
        parts.append("<h3>Where the shots come from</h3><table><tr><th>Source</th><th>Runs on</th>"
                     "<th>Shots</th><th>Seconds</th><th>Cost</th></tr>" + "".join(
                         f"<tr><td>{e(r['label'])}</td><td>{r['runs_on']}</td><td>{r['shots']}</td>"
                         f"<td>{r['seconds']:g}</td><td>&#8377;{r['inr']:.2f}</td></tr>"
                         for r in c["by_source"].values()) + "</table>")
        parts.append("<h3>Cost before running (INR)</h3><table>" + "".join(
            f"<tr><td>{e(x['item'])}</td><td>{x['runs_on']}</td><td>&#8377;{x['inr']:.2f}</td></tr>"
            for x in c["lines"]) + f"<tr><th colspan=2>Total</th><th>&#8377;{c['total_inr']:.2f}</th></tr></table>")
        if p["limits"]:
            parts.append("<p class='note'>Honest limits: " + e(" ".join(p["limits"])) + "</p>")
    parts.append("</body></html>")
    return "".join(parts)


def markdown(items):
    out = []
    for it in items:
        p = it["plan"]
        b, sh = p["brief"], p["shoot"]
        out.append(f"### {it['name']}")
        out.append(f"Garment: {json.dumps(p['garment'], ensure_ascii=False)}")
        st = b.get("style") or {}
        out.append(f"Look: {st.get('name', 'classic')} ({st.get('chosen_by', '')}) - {st.get('why', '')}")
        out.append(f"Brief: {b['ad_style']} | hook '{b['hook']}' | {b['audience']} | {b['occasion']} | "
                   f"{b['mood']} {b['music']['bpm']} bpm | CTA '{b['cta']}'")
        out.append(f"Shoot: {sh['model']['label']} | {sh['name']} | {sh['light']} | {sh['grade']}")
        out.append("| Time | Shot | Camera | How | Why not your photo | INR | Voice | Text |")
        out.append("|---|---|---|---|---|---|---|---|")
        for r, s in zip(v2.preview_rows(p), p["storyboard"]["shots"]):
            how = f"{r['runs_on']} {r['how']}" + (f" ({r['note']})" if r["note"] else "")
            if s["uses_retailer_photo"]:
                how += f" [photo {s['photo_index'] + 1}]"
            out.append(f"| {r['time']} | {r['shot']} | {s['camera']}, {s['transition_in']} | {how} | "
                       f"{s['source']['why_not_retailer_photo'] or ''} | {s['source']['est_inr']:.2f} | "
                       f"{r['says']} | {r['text']} |")
        for s in p["storyboard"]["shots"]:
            if s["gpu"]:
                out.append(f"- {s['shot_id']} GPU prompt ({s['gpu']['prompt_review']['state']}): "
                           + (s["gpu"].get("wan_prompt") or s["gpu"]["image_prompt"]))
        out.append("By source: " + "; ".join(f"{r['label']} x{r['shots']} = INR {r['inr']:.2f}"
                                             for r in p["cost"]["by_source"].values()))
        out.append(f"Cost: " + "; ".join(f"{x['item']} INR {x['inr']:.2f}" for x in p["cost"]["lines"])
                   + f"; total INR {p['cost']['total_inr']:.2f}")
        if p["limits"]:
            out.append("Limits: " + " ".join(p["limits"]))
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--photo", action="append", required=True)
    pl.add_argument("--claim", required=True, help="JSON with line, shop_name, city, allow_gpu, length_seconds")
    pl.add_argument("--out", required=True)
    pl.add_argument("--self-model", choices=("none", "any", "menswear", "womenswear", "unknown"), default="none")
    pl.add_argument("--part", type=int, default=1, help="30-second part number of a long reel")
    pl.add_argument("--parts", type=int, default=1)
    pl.add_argument("--gpu-seconds-left", type=float,
                    help="parts after the first: GPU seconds left in part 1's warm session")
    q = sub.add_parser("quality")
    q.add_argument("--plan", required=True)
    q.add_argument("--photo", required=True)
    q.add_argument("--frames", required=True, help="JSON {shot_id: [frame paths]}")
    q.add_argument("--attempts", help="JSON {shot_id: redos done}")
    q.add_argument("--out", required=True)
    rp = sub.add_parser("report")
    rp.add_argument("--plan", action="append", required=True)
    rp.add_argument("--name", action="append", required=True)
    rp.add_argument("--line", default="")
    rp.add_argument("--html", required=True)
    sm = sub.add_parser("sample")
    sm.add_argument("--out-dir", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "plan":
        claim = json.loads(Path(a.claim).read_text())
        stock = bool(os.environ.get("PEXELS_API_KEY")) and \
            os.environ.get("RETAIL_FEATURE2_PEXELS_ENABLED", "").lower() == "true"
        options = {"allow_gpu": claim.get("allow_gpu") is True, "stock_available": stock,
                   "length_seconds": 30 if a.parts > 1 else claim.get("length_seconds", 30),
                   "photos": len(a.photo), "part": {"index": a.part, "count": a.parts},
                   "gpu_warm": a.part > 1, "gpu_seconds_left": a.gpu_seconds_left,
                   "self_model": {"available": a.self_model != "none",
                                  "fits": None if a.self_model in ("none", "unknown") else a.self_model}}
        plan, usage = make_plan(a.photo, claim.get("line", ""),
                                retailer={"business_name": claim.get("shop_name") or "Shop", "city": claim.get("city")},
                                options=options)
        Path(a.out).write_text(json.dumps(plan, ensure_ascii=False))
        print(json.dumps({**{k: usage[k] for k in ("calls", "prompt_tokens", "completion_tokens", "inr", "passes")},
                          "shots": len(plan["storyboard"]["shots"]),
                          "sources": [s["source"]["kind"] for s in plan["storyboard"]["shots"]],
                          "gpu_ready": v2.gpu_ready(plan) if plan["gpu_session"]["needed"] else None,
                          "cost_total_inr": plan["cost"]["total_inr"]}))
        return 0
    if a.cmd == "quality":
        plan = json.loads(Path(a.plan).read_text())
        frames = json.loads(Path(a.frames).read_text())
        attempts = json.loads(Path(a.attempts).read_text()) if a.attempts else None
        new, actions = quality(plan, a.photo, frames, attempts=attempts)
        Path(a.out).write_text(json.dumps(new, ensure_ascii=False))
        print(json.dumps({"actions": actions}))
        return 0
    if a.cmd == "report":
        items = [{"name": n, "line": a.line, "plan": v2.validate_plan(json.loads(Path(p).read_text()))}
                 for p, n in zip(a.plan, a.name)]
        Path(a.html).write_text(html_report(items))
        print(markdown(items))
        return 0
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    items = samples()
    for i, it in enumerate(items, 1):
        (out / f"sample{i}.json").write_text(json.dumps(it["plan"], indent=1, ensure_ascii=False))
    (out / "samples.html").write_text(html_report(items))
    print(json.dumps({"samples": len(items), "out": str(out)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
