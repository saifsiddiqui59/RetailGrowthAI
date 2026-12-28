#!/usr/bin/env python3
"""fal.ai runs for the "Mera kona" chair ad (stdlib only).

  sheet              actress character sheet: turnaround + expressions (Nano Banana Pro)
  shot --refs U,..   talking test: scene still (Nano Banana Pro edit) + Hindi voice
                     (ElevenLabs multilingual v2) + lip-sync (Kling AI Avatar v2 standard)
Refuses before any call if the worst-case cost (fal list price) is above --cap-inr.
Writes files + manifest.json to --out. Env: FAL_KEY. Never prints the key.
"""
from __future__ import annotations
import argparse, json, os, sys, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

INR_PER_USD = 95
IMG, AVATAR_S, TTS_1K = 0.15, 0.0562, 0.10  # USD, fal list prices 2026-12
MAX_LINE_S = 10  # worst case for one short line
SPEC = json.loads((Path(__file__).parent / "spec.json").read_text())


def worst_case_inr(mode):
    usd = len(SPEC["sheet"]) * IMG if mode == "sheet" else IMG + TTS_1K + MAX_LINE_S * AVATAR_S
    return round(usd * INR_PER_USD, 2)


def fill(t):
    return t.format(actress=SPEC["actress"], look=SPEC["look"])


def _req(method, url, key, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = Request(url, data=data, method=method, headers={"Authorization": f"Key {key}", "Content-Type": "application/json"})
    try:
        with urlopen(r, timeout=60) as f:
            return json.loads(f.read())
    except HTTPError as e:  # body has no secrets; validation errors are not billed
        raise SystemExit(f"fal {method} {url.split('?')[0]} -> {e.code}: {e.read()[:800].decode(errors='replace')}")


def run(endpoint, payload, key, wait=1200):
    sub = _req("POST", f"https://queue.fal.run/{endpoint}", key, payload)
    t0 = time.time()
    while time.time() - t0 < wait:
        if _req("GET", sub["status_url"], key).get("status") == "COMPLETED":
            return _req("GET", sub["response_url"], key)
        time.sleep(5)
    raise SystemExit(f"timeout waiting for {endpoint}")


def fetch(url, path):
    with urlopen(url, timeout=180) as f:
        path.write_bytes(f.read())


def sheet(key, out):
    made = {}
    for it in SPEC["sheet"]:
        body = {"prompt": fill(it["prompt"]), "aspect_ratio": it["aspect_ratio"], "resolution": "2K"}
        if "ref" in it:
            res = run("fal-ai/nano-banana-pro/edit", {**body, "image_urls": [made[it["ref"]]]}, key)
        else:
            res = run("fal-ai/nano-banana-pro", body, key)
        made[it["id"]] = res["images"][0]["url"]
        fetch(made[it["id"]], out / f"{it['id']}.png")
        print(f"made {it['id']}", flush=True)
    return {"kind": "sheet", "urls": made}


def shot(key, out, refs):
    s = SPEC["shot_test"]
    still = run("fal-ai/nano-banana-pro/edit", {"prompt": fill(s["scene_prompt"]), "image_urls": refs,
                "aspect_ratio": "9:16", "resolution": "2K"}, key)["images"][0]["url"]
    fetch(still, out / "scene.png")
    audio = run("fal-ai/elevenlabs/tts/multilingual-v2", {"text": s["line"], "voice": s["voice"],
                "language_code": "hi", "stability": 0.45, "style": 0.3}, key)["audio"]["url"]
    fetch(audio, out / "line.mp3")
    vid = run("fal-ai/kling-video/ai-avatar/v2/standard", {"image_url": still, "audio_url": audio,
              "prompt": s["avatar_prompt"]}, key, wait=1800)
    fetch(vid["video"]["url"], out / "talk_test.mp4")
    return {"kind": "shot", "scene": still, "audio": audio, "video": vid["video"]["url"], "seconds": vid.get("duration")}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["sheet", "shot"])
    p.add_argument("--refs", default="")
    p.add_argument("--cap-inr", type=float, required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    refs = [u.strip() for u in a.refs.split(",") if u.strip()]
    est = worst_case_inr(a.mode)
    print(f"WORST_CASE_INR={est} CAP_INR={a.cap_inr}")
    if est > a.cap_inr:
        raise SystemExit("REFUSED: worst-case cost above cap")
    if a.mode == "shot" and not (1 <= len(refs) <= 6 and all(u.startswith("https://") for u in refs)):
        raise SystemExit("REFUSED: shot needs 1-6 https reference image URLs")
    if a.dry_run:
        return 0
    key = os.environ.get("FAL_KEY") or sys.exit("FAL_KEY missing")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    man = sheet(key, out) if a.mode == "sheet" else shot(key, out, refs)
    man["worst_case_inr"] = est
    (out / "manifest.json").write_text(json.dumps(man, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
