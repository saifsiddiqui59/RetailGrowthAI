#!/usr/bin/env python3
"""First live DEV pilot walk-through on the retained synthetic shops (DEV only).

Drives the real CPU pilot flow the website uses, as the signed-in synthetic
owner of Synthetic Boutique A (the credit pilot shop with the $1 AI budget):

  brief -> campaign text (real metered AI) -> creative plan -> poster ->
  reel (F4 CPU render) -> Auto-edit this video (spoken MP4) -> review ->
  final edit render -> download

and checks that Synthetic Boutique B cannot see any of it. Every request
carries one W3C traceparent + baggage (rgai.session_id / rgai.thread_id) so
the run can be evaluated from the "RetailGrowthAI flow" telemetry.

Each step is recorded as PASS / FAIL / SKIP with a short reason; a failing
step skips only the steps that depend on it. No GPU, no social publish, no
real retailer. Prints no token, key or private URL.
"""
import json
import os
import secrets
import subprocess
import sys
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

import f4_reusable_dev_campaign as campaign
import f4_reusable_dev_fixtures as fixtures
import p0249_task6_reliability as t6
import p0249_y1_api_denials as denials

helper = fixtures.helper
Y1 = denials.Y1
SB = helper.SUPABASE
CONFIRM = "YES-RGAI-DEV-PILOT-WALKTHROUGH"
BRIEF = ("One day of friendly styling tips for our synthetic test boutique's "
         "new cotton kurtas, using our owned test image. No discounts or prices.")
SESSION = secrets.token_hex(16)
THREAD = secrets.token_hex(16)
STEPS = []
# Owner-approved (2026-12-02) clean-up: 3 poison rows from 2026-10-23 test
# planning jobs whose campaigns no longer exist. Exact ids only.
ORPHAN_POISON = ("4ed4fd5c-2ea8-4e9a-8307-a0155710d9ad",
                 "57cbd9b3-a38f-4cde-9ec6-0319a8fca4c6",
                 "8d79e9ef-5548-46f5-9acc-19f56a20e769")


class StepFailed(Exception):
    pass


def record(name, state, detail=""):
    STEPS.append({"step": name, "result": state, "detail": str(detail)[:300]})
    print(f"[{state}] {name}: {detail}", flush=True)


def call(url, method="GET", token=None, body=None, headers=None, raw=False,
         limit=1024 * 1024, timeout=60):
    if not (url.startswith(Y1 + "/") or url.startswith(SB + "/")):
        raise StepFailed("UNTRUSTED_HOST")
    meta = {"traceparent": "00-" + THREAD + "-" + secrets.token_hex(8) + "-01",
            "baggage": "rgai.session_id=" + SESSION + ",rgai.thread_id=" + THREAD,
            "Cache-Control": "no-store"}
    if url.startswith(SB + "/"):
        meta["apikey"] = helper.PUBLIC
    if token:
        meta["Authorization"] = "Bearer " + token
    meta.update(headers or {})
    data = body
    if body is not None and not isinstance(body, (bytes, bytearray)):
        data = json.dumps(body, separators=(",", ":")).encode()
        meta["Content-Type"] = "application/json"
    req = Request(url, data=data, method=method, headers=meta)
    try:
        res = helper.NO_REDIRECT_OPENER.open(req, timeout=timeout)
    except HTTPError as exc:
        res = exc
    except (URLError, TimeoutError, OSError) as exc:
        return 0, type(exc).__name__
    with res:
        payload = res.read(limit + 1)
        status = res.code
    if raw:
        return status, payload
    try:
        return status, json.loads(payload) if payload else None
    except ValueError:
        return status, payload[:200].decode("utf8", "replace")


def api(method, path, token, body=None):
    return call(Y1 + "/api" + path, method, token, body)


def rpc(name, token, body):
    return call(SB + "/rest/v1/rpc/" + name, "POST", token, body)


def rest(path, token):
    return call(SB + "/rest/v1/" + path, "GET", token)


def need(ok, why):
    if not ok:
        raise StepFailed(why)


def first(obj, *keys):
    if isinstance(obj, dict):
        for k in keys:
            if obj.get(k):
                return obj[k]
    return None


def poll(fn, done, seconds, every=15):
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        last = fn()
        if done(last):
            return last
        time.sleep(every)
    raise StepFailed("TIMEOUT_AFTER_%ss last=%s" % (seconds, str(last)[:160]))


def fetch_bytes(url):
    status, data = call(url, raw=True, limit=60 * 1024 * 1024, timeout=120)
    need(status == 200 and isinstance(data, bytes), "DOWNLOAD_HTTP_%s" % status)
    return data


def spoken_mp4(path):
    """A 25 s H.264/AAC MP4 with synthetic English speech (espeak-ng)."""
    text = ("Hello from Synthetic Boutique A. Today we are showing three easy ways "
            "to style a cotton kurta for the office, for a weekend lunch and for an "
            "evening out. First, pair it with straight trousers and simple flats. "
            "Second, add a light denim jacket. Third, choose bold earrings. "
            "Thank you for watching, and visit our test store soon.")
    wav = path + ".wav"
    subprocess.run(["espeak-ng", "-s", "135", "-w", wav, text], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=c=0x2a4d69:s=720x1280:r=30", "-i", wav, "-af",
                    "apad=whole_dur=25", "-t", "25", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", "-movflags", "+faststart", path], check=True)
    data = open(path, "rb").read()
    need(data[4:8] == b"ftyp" and 100 < len(data) < 25 * 1024 * 1024, "BAD_TEST_MP4")
    return data


def step(name, fn, *deps):
    if any(d is None for d in deps):
        record(name, "SKIP", "earlier step failed")
        return None
    start = time.monotonic()
    try:
        out = fn()
        record(name, "PASS", "%.0fs %s" % (time.monotonic() - start, (out or {}).get("note", "")))
        return out
    except StepFailed as exc:
        record(name, "FAIL", "%.0fs %s" % (time.monotonic() - start, exc))
    except Exception as exc:  # report and continue with independent steps
        record(name, "FAIL", "%.0fs %s" % (time.monotonic() - start, type(exc).__name__ + ": " + str(exc)[:200]))
    return None


def write_report():
    out = {"session_id": SESSION, "thread_id": THREAD, "steps": STEPS}
    with open(os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "walkthrough.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as fh:
            fh.write("session_id=%s\nthread_id=%s\n" % (SESSION, THREAD))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write("## DEV pilot walk-through\n\nsession `%s` thread `%s`\n\n| step | result | detail |\n|---|---|---|\n" % (SESSION, THREAD))
            for s in STEPS:
                fh.write("| %s | %s | %s |\n" % (s["step"], s["result"], s["detail"].replace("|", "/")))
    # Deliberate SKIPs (reuse/rerender modes) are not failures; a SKIP after
    # an earlier failure always comes with that FAIL.
    return 0 if STEPS and not any(s["result"] == "FAIL" for s in STEPS) else 1


def main():
    env = dict(os.environ)
    need(env.get("RGAI_WALKTHROUGH_CONFIRM") == CONFIRM, "CONFIRM_REQUIRED")
    pilot_shop = fixtures.canonical(env.get("RGAI_PILOT_SHOP_ID", ""))
    key, _, subjects = t6.signed_pair(env, print)
    by_shop = {fixtures.canonical(s[1]["id"]): s for s in subjects}
    need(pilot_shop in by_shop, "PILOT_SHOP_NOT_A_RETAINED_FIXTURE")
    bearer, shop, slot, today = by_shop[pilot_shop]
    other = [s for sid, s in by_shop.items() if sid != pilot_shop][0]
    tok = bearer["Authorization"].split(" ", 1)[1]
    tok_b = other[0]["Authorization"].split(" ", 1)[1]
    sid = shop["id"]
    print("session_id=%s thread_id=%s pilot_slot=%s" % (SESSION, THREAD, slot), flush=True)
    admin_h = helper.admin_headers(key)

    def ai_spend():
        st, rows = call(SB + "/rest/v1/shop_ai_spend_reservations?" + urlencode(
            {"shop_id": "eq." + sid, "select": "operation,state,actual_usd,created_at"}),
            headers=admin_h)
        return rows if st == 200 and isinstance(rows, list) else []

    spend_before = len(ai_spend())

    def clear_orphan_poison():
        ids = ",".join(ORPHAN_POISON)
        st, rows = call(SB + "/rest/v1/job_poison_events?" + urlencode(
            {"id": "in.(" + ids + ")", "select": "id,job_id"}), headers=admin_h)
        need(st == 200 and isinstance(rows, list), "POISON_READ_HTTP_%s" % st)
        if not rows:
            return {"note": "already clear"}
        jobs = ",".join(r["job_id"] for r in rows)
        st, live = call(SB + "/rest/v1/campaigns?" + urlencode(
            {"id": "in.(" + jobs + ")", "select": "id"}), headers=admin_h)
        need(st == 200 and live == [], "POISON_JOB_STILL_HAS_CAMPAIGN")
        st, gone = call(SB + "/rest/v1/job_poison_events?" + urlencode(
            {"id": "in.(" + ids + ")"}), "DELETE", headers={**admin_h, "Prefer": "return=representation"})
        need(st == 200 and isinstance(gone, list) and len(gone) == len(rows), "POISON_DELETE_HTTP_%s" % st)
        return {"note": "deleted %d orphan rows" % len(gone)}
    if env.get("RGAI_CLEAR_ORPHAN_POISON") == "true":
        step("0 clear 3 orphan failed-job rows", clear_orphan_poison)

    def refund_failed_campaign():
        # Owner-approved refund of one Trial campaign slot consumed by a
        # campaign that FAILED in planning (never produced a plan or text).
        cid = fixtures.canonical(env.get("RGAI_REFUND_CAMPAIGN_ID", ""))
        st, rows = call(SB + "/rest/v1/campaigns?" + urlencode(
            {"id": "eq." + cid, "select": "id,shop_id,status"}), headers=admin_h)
        need(st == 200 and rows == [{"id": cid, "shop_id": sid, "status": "FAILED"}],
             "REFUND_TARGET_NOT_A_FAILED_PILOT_CAMPAIGN")
        # Same audited, idempotent path as the automatic system-failure refund.
        st, out = call(SB + "/rest/v1/rpc/retail_quota_refund_failed_job", "POST",
                       body={"p_operation": "campaign", "p_job_id": cid}, headers=admin_h)
        need(st == 200 and isinstance(out, dict) and out.get("outcome") in ("REFUNDED", "NO_RESERVATION"),
             "REFUND_RPC_HTTP_%s" % st)
        return {"note": "campaign slot %s" % out["outcome"]}
    if env.get("RGAI_REFUND_CAMPAIGN_ID"):
        step("0 refund failed campaign quota slot", refund_failed_campaign)

    # 1. Brief -> campaign text
    def brief():
        payload = campaign.prepare(bearer, shop, slot, today)
        payload.update({"brief": BRIEF, "duration_days": 1})
        st, out = api("POST", "/campaigns", tok, payload)
        need(st in (200, 201, 202), "POST_CAMPAIGN_HTTP_%s %s" % (st, first(out, "error", "code")))
        cid = fixtures.canonical(first(out, "campaign_id", "id"))

        def read():
            return api("GET", "/campaigns/" + cid, tok)
        st, c = poll(read, lambda r: r[0] == 200 and isinstance(r[1], dict) and (
            r[1].get("days") or str(r[1].get("status", "")).upper() in ("FAILED", "ERROR")), 420)
        need(c.get("days"), "PLANNING_ENDED_%s" % c.get("status"))
        day = c["days"][0]
        rows = ai_spend()
        real = len(rows) > spend_before
        return {"cid": cid, "did": fixtures.canonical(day["id"]), "day": day,
                "note": "status=%s days=%d real_ai=%s usd=%s" % (
                    c.get("status"), len(c["days"]), real,
                    rows[-1].get("actual_usd") if real else "-")}
    reuse = env.get("RGAI_REUSE_CAMPAIGN_ID", "").strip()
    rerender = env.get("RGAI_RERENDER_CAMPAIGN_ID", "").strip()

    def refund_failed_render():
        # Owner-approved refund of ONE Trial render slot used by this pilot
        # campaign's latest FAILED F4 reel job. A refunded job can't restart
        # (credit lifecycle trigger), so the reel is re-run as a new plan.
        cid = fixtures.canonical(rerender)
        st, jobs = call(SB + "/rest/v1/feature4_cpu_render_jobs?" + urlencode(
            {"campaign_id": "eq." + cid, "shop_id": "eq." + sid, "status": "eq.FAILED",
             "select": "id,created_at", "order": "created_at.desc", "limit": "1"}), headers=admin_h)
        need(st == 200 and isinstance(jobs, list) and len(jobs) == 1, "RERENDER_NO_FAILED_REEL_%s" % st)
        st, out = call(SB + "/rest/v1/rpc/retail_quota_refund_failed_job", "POST",
                       body={"p_operation": "render", "p_job_id": jobs[0]["id"]}, headers=admin_h)
        need(st == 200 and isinstance(out, dict) and out.get("outcome") in ("REFUNDED", "NO_RESERVATION"),
             "RENDER_REFUND_RPC_HTTP_%s" % st)
        return {"note": "render slot %s (job %s)" % (out["outcome"], jobs[0]["id"][:8])}

    def edit_reel_text():
        # A normal retailer edit of one reel caption, so the F4 plan issued
        # next is new (a plan has exactly one render job).
        cid = fixtures.canonical(rerender)
        st, c = api("GET", "/campaigns/" + cid, tok)
        need(st == 200 and isinstance(c, dict) and c.get("days"), "RERENDER_CAMPAIGN_HTTP_%s" % st)
        day = c["days"][0]
        inst = json.loads(json.dumps(day["instagram"]))
        shot = inst["reel"]["storyboard"][1]
        options = ("Fresh styling inspiration", "New styling inspiration")
        shot["overlay_text"] = options[1] if shot["overlay_text"] == options[0] else options[0]
        st, out = api("PATCH", "/campaigns/%s/days/%s" % (cid, day["id"]), tok,
                      {"topic": day["topic"], "linkedin": day["linkedin"], "instagram": inst})
        need(st == 200, "RERENDER_DAY_SAVE_HTTP_%s %s" % (st, first(out, "error")))
        return {"cid": cid, "did": fixtures.canonical(day["id"]),
                "note": "caption 2 -> %s" % shot["overlay_text"]}

    download_job = env.get("RGAI_DOWNLOAD_JOB_ID", "").strip()
    if download_job:
        # Read-only: re-check the private download of an existing finished
        # F4 reel (no render, no quota), and that shop B is denied.
        def reel_download():
            jid = fixtures.canonical(download_job)
            st, dl = api("GET", "/feature4-render-jobs/%s/download" % jid, tok)
            need(st == 200 and first(dl, "url"), "F4_DOWNLOAD_HTTP_%s %s" % (st, first(dl, "error")))
            mp4 = fetch_bytes(dl["url"])
            need(mp4[4:8] == b"ftyp", "F4_NOT_MP4")
            st_b, _ = api("GET", "/feature4-render-jobs/%s/download" % jid, tok_b)
            need(st_b in (403, 404), "FOREIGN_SHOP_DOWNLOAD_HTTP_%s" % st_b)
            return {"note": "mp4 %d bytes; shop B got %s" % (len(mp4), st_b)}
        step("4d reel download (existing job)", reel_download)
        return write_report()

    if rerender:
        need(not reuse, "RERENDER_AND_REUSE_ARE_EXCLUSIVE")
        r0 = step("0 refund failed reel render slot", refund_failed_render)
        b = step("4a edit reel caption (new plan)", edit_reel_text, r0)
        record("1-3 brief, plan, poster", "SKIP", "re-rendering existing campaign")
    elif reuse:
        # Re-test auto-edit/review/download on an existing campaign with an
        # APPROVED video plan, without spending another Trial campaign slot.
        b = {"cid": fixtures.canonical(reuse), "did": None}
        record("1-4 brief, plan, poster, reel", "SKIP", "reusing existing campaign")
    else:
        b = step("1 brief + campaign text (real AI)", brief)

    # 2. Creative plan (F2 read)
    def plan():
        st, p = api("GET", "/campaigns/%s/days/%s/creative-plan" % (b["cid"], b["did"]), tok)
        need(st == 200 and isinstance(p, dict), "CREATIVE_PLAN_HTTP_%s %s" % (st, first(p, "error")))
        return {"note": "keys=" + ",".join(sorted(p)[:8])}
    if not (reuse or rerender):
        step("2 creative plan", plan, b)

    # 3. Poster draft -> render -> download
    def poster():
        payload = campaign.prepare(bearer, shop, slot, today)
        st, d = api("POST", "/campaigns/%s/posters" % b["cid"], tok, {
            "day_id": b["did"], "source_asset_id": payload["media_asset_ids"][0],
            "logo_asset_id": None, "template": "editorial", "format": "square",
            "business_name": shop.get("name") or "Synthetic Boutique A",
            "accent_color": "#C2410C", "background_color": "#FFF7ED", "offer_text": None})
        need(st in (200, 201), "POSTER_DRAFT_HTTP_%s %s" % (st, first(d, "error")))
        pid = fixtures.canonical(first(d, "poster_id", "id"))
        st, j = api("POST", "/poster-drafts/%s/renders" % pid, tok, {})
        need(st in (200, 201, 202), "POSTER_RENDER_HTTP_%s %s" % (st, first(j, "error")))
        jid = fixtures.canonical(first(j, "job_id", "id"))
        st, s = poll(lambda: api("GET", "/poster-jobs/" + jid, tok),
                     lambda r: r[0] == 200 and str(first(r[1], "status")).upper() in
                     ("SUCCEEDED", "FAILED", "ERROR"), 600)
        need(str(s.get("status")).upper() == "SUCCEEDED", "POSTER_JOB_%s %s" % (s.get("status"), first(s, "error_code", "error")))
        st, dl = api("GET", "/poster-jobs/%s/download" % jid, tok)
        need(st == 200 and first(dl, "url"), "POSTER_DOWNLOAD_HTTP_%s" % st)
        png = fetch_bytes(dl["url"])
        need(png[:8] == b"\x89PNG\r\n\x1a\n", "POSTER_NOT_PNG")
        return {"note": "png %d bytes" % len(png)}
    if not (reuse or rerender):
        step("3 poster render + download", poster, b)

    # 4. Reel: F4 creative plan issue -> approve -> CPU render -> download
    def reel():
        st, p = api("POST", "/campaigns/%s/feature4-plans" % b["cid"], tok, {"day_id": b["did"]})
        need(st in (200, 201, 202) and first(p, "plan_id"), "F4_PLAN_HTTP_%s %s" % (st, first(p, "error")))
        plan_id = fixtures.canonical(p["plan_id"])
        if p.get("status") != "APPROVED":
            st, r = rpc("feature4_review_cpu_plan", tok, {
                "p_plan_id": plan_id, "p_expected_source_sha256": p["proposal_sha256"]})
            need(st == 200 and first(r, "status") == "APPROVED", "F4_REVIEW_HTTP_%s %s" % (st, str(r)[:120]))
        st, rows = rest("feature4_creative_plans?" + urlencode(
            {"id": "eq." + plan_id, "select": "review_sha256,state"}), tok)
        need(st == 200 and rows and rows[0].get("review_sha256"), "F4_REVIEW_HASH_MISSING")
        st, j = api("POST", "/campaigns/%s/feature4-renders" % b["cid"], tok, {
            "plan_id": plan_id, "expected_review_hash": rows[0]["review_sha256"]})
        need(st in (200, 202), "F4_RENDER_HTTP_%s %s" % (st, first(j, "error")))
        jid = fixtures.canonical(first(j, "job_id", "id"))
        st, s = poll(lambda: api("GET", "/feature4-render-jobs/" + jid, tok),
                     lambda r: r[0] == 200 and str(first(r[1], "status")).upper() in
                     ("SUCCEEDED", "FAILED", "ERROR"), 1500, every=30)
        need(str(s.get("status")).upper() == "SUCCEEDED", "F4_JOB_%s %s" % (s.get("status"), first(s, "error_code")))
        st, dl = api("GET", "/feature4-render-jobs/%s/download" % jid, tok)
        need(st == 200 and first(dl, "url"), "F4_DOWNLOAD_HTTP_%s" % st)
        mp4 = fetch_bytes(dl["url"])
        need(mp4[4:8] == b"ftyp", "F4_NOT_MP4")
        return {"plan_id": plan_id, "note": "mp4 %d bytes" % len(mp4)}
    if not reuse:
        step("4 reel (F4 CPU render) + download", reel, b)

    # 5. Auto-edit this video: upload spoken MP4, request auto-edit
    def auto_edit():
        mp4 = spoken_mp4(os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "spoken.mp4"))
        path = sid + "/uploads/" + str(uuid.uuid4()) + ".mp4"
        st, _ = call(SB + "/storage/v1/object/retailgrowth-media/" + path, "POST", tok, mp4,
                     headers={"Content-Type": "video/mp4", "x-upsert": "false"}, timeout=120)
        need(st in (200, 201), "UPLOAD_HTTP_%s" % st)
        # Same call the website makes when the retailer ticks "I own this video".
        st, out = rpc("feature7_request_owned_auto_edit", tok, {"p_shop": sid, "p_campaign": b["cid"],
                                                               "p_path": path, "p_owner_confirmed": True})
        need(st == 200 and isinstance(out, dict) and not out.get("error"),
             "AUTO_EDIT_REQUEST_%s %s" % (st, first(out, "error", "message")))
        req_id = first(out, "request_id", "id")

        def mine():
            st, rows = rpc("feature7_my_auto_edits", tok, {"p_shop": sid})
            rows = rows if st == 200 and isinstance(rows, list) else []
            return [x for x in rows if x.get("request_id") == req_id] or [{}]
        row = poll(mine, lambda r: r[0].get("state") in ("STAGED", "FAILED"), 1500, every=30)[0]
        need(row.get("state") == "STAGED" and row.get("review_id"),
             "AUTO_EDIT_%s %s" % (row.get("state"), row.get("failure")))
        return {"review_id": row["review_id"], "note": "spoken mp4 %d bytes -> STAGED" % len(mp4)}
    if rerender:
        a = None
        record("5-7 auto-edit, review, final", "SKIP", "reel re-render only")
    else:
        a = step("5 Auto-edit this video (spoken MP4)", auto_edit, b)

    # 6. Review: open private sources, approve
    def review():
        rid = a["review_id"]
        st, rows = rest("feature7_private_reviews?" + urlencode({
            "id": "eq." + rid, "select": "id,canonical_draft_sha256,candidate_sha256,proposal_sha256,source_ids,state,revision"}), tok)
        need(st == 200 and rows, "REVIEW_READ_HTTP_%s" % st)
        row = rows[0]
        for asset in row.get("source_ids") or []:
            # Same 5-argument call the website's review panel makes.
            st, _ = rpc("feature7_review_source", tok, {
                "p_id": rid, "p_asset": asset, "p_revision": 0,
                "p_draft": row["canonical_draft_sha256"], "p_candidate": row["candidate_sha256"]})
            need(st == 200, "REVIEW_SOURCE_HTTP_%s" % st)
        st, d = rpc("feature7_decide_private_review", tok, {
            "p_id": rid, "p_revision": 0, "p_candidate": row["candidate_sha256"],
            "p_proposal": row["proposal_sha256"], "p_action": "APPROVE", "p_confirmed": True})
        need(st == 200 and first(d, "state") == "APPROVED", "REVIEW_DECIDE_HTTP_%s %s" % (st, str(d)[:120]))
        return {"note": "approved"}
    rv = step("6 review + approve", review, a) if a is not None or not rerender else None

    # 7. Final edit render + download
    def final():
        rid = a["review_id"]
        st, j = rpc("feature7_request_edit_render", tok, {"p_review": rid})
        need(st == 200 and first(j, "job_id"), "EDIT_RENDER_HTTP_%s %s" % (st, str(j)[:120]))
        st, out = poll(lambda: rpc("feature7_my_final_output", tok, {"p_review": rid}),
                       lambda x: x[0] == 200 and isinstance(x[1], dict), 1500, every=30)
        st, signed = call(SB + "/functions/v1/private-media?" + urlencode(
            {"shop_id": out["shop_id"], "asset_id": out["output_asset_id"], "mode": "sign"}), token=tok)
        need(st == 200 and first(signed, "url"), "SIGN_HTTP_%s" % st)
        url = signed["url"] if signed["url"].startswith("http") else SB + "/storage/v1" + signed["url"]
        mp4 = fetch_bytes(url)
        need(mp4[4:8] == b"ftyp" and len(mp4) == out.get("output_bytes"), "FINAL_MP4_MISMATCH")
        # Shop B must not see shop A's finished edit.
        st_b, out_b = rpc("feature7_my_final_output", tok_b, {"p_review": rid})
        need(out_b is None or st_b in (400, 401, 403, 404), "FOREIGN_SHOP_SAW_FINAL_OUTPUT")
        return {"note": "final mp4 %d bytes; shop B denied" % len(mp4)}
    if not rerender:
        step("7 final edit render + download", final, rv)

    # 8. Two-shop isolation on the new campaign
    def isolation():
        st, _ = api("GET", "/campaigns/" + b["cid"], tok_b)
        need(st in (403, 404), "FOREIGN_CAMPAIGN_HTTP_%s" % st)
        return {"note": "shop B got %s" % st}
    step("8 shop B cannot read shop A campaign", isolation, b)

    return write_report()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except StepFailed as exc:
        print("WALKTHROUGH_SETUP_FAILED " + str(exc))
        sys.exit(2)
