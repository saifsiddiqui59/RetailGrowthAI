"""3D cartoon look for the story video: the same script, voices, timeline,
music and subtitles as the 2D look, drawn with Three.js in headless Chromium.

CPU only (Chromium's software WebGL) and offline: the page is served from this
folder through Playwright's request routing and every other request is refused.
Env: RGAI_STORY_THREE (three.module.min.js, MIT), RGAI_STORY_FONT, and
RGAI_STORY_CHROMIUM (optional browser path). Chromium's sandbox is on unless
RGAI_STORY_CHROMIUM_SANDBOX=0 (the worker container cannot provide it).
"""
import base64
import io
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent / "three_d"
W, H, FPS = 1080, 1920, 30
SW, SH = 720, 1280  # shortcut: drawn at 720p and scaled up, to halve CPU cost; use W, H if it looks soft
# Fixed places (3D units): x, height. Everyone else stands where the director put them.
SPOTS = {("mwindow", "mishti"): (-0.5, 2.95), ("mwindow", "aunty"): (2.6, 6.45), ("stage", "host"): (2.5, 0.0)}
GAP, HUG_GAP = 1.3, 0.95
PAGE = """<!doctype html><meta charset="utf-8"><style>@font-face{font-family:Baloo;src:url(/font.ttf);font-weight:400 800}</style>
<script type="importmap">{"imports":{"three":"/three.js"}}</script>
<script>window.STAGE={w:%d,h:%d}</script><script type="module" src="/stage.js"></script>""" % (SW, SH)
_page = _tl = _story = None
_keep = []


def files():
    """URL path -> (content type, file) of everything the page may load."""
    js = {f"/{p.name}": ("text/javascript", p) for p in HERE.glob("*.js")}
    return {**js, "/three.js": ("text/javascript", Path(os.environ.get("RGAI_STORY_THREE", "/opt/three/three.module.min.js"))),
            "/font.ttf": ("font/ttf", Path(os.environ.get("RGAI_STORY_FONT", "/usr/share/fonts/truetype/baloo2/Baloo2.ttf")))}


def open_page():
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(executable_path=os.environ.get("RGAI_STORY_CHROMIUM") or None,
                                 chromium_sandbox=os.environ.get("RGAI_STORY_CHROMIUM_SANDBOX", "1") != "0",
                                 args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    page = browser.new_page(viewport={"width": 320, "height": 240})
    allowed = files()

    def serve(route):
        path = route.request.url.removeprefix("http://story.invalid")
        if path == "/":
            route.fulfill(body=PAGE, content_type="text/html")
        elif path in allowed:
            route.fulfill(body=allowed[path][1].read_bytes(), content_type=allowed[path][0])
        else:
            route.abort()
    page.route("**/*", serve)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("http://story.invalid/")
    try:
        page.wait_for_function("window.ready === true", timeout=60_000)
    except Exception:
        raise RuntimeError("THREE_D_PAGE_FAILED " + "; ".join(errors)[:300]) from None
    _keep.extend([pw, browser])  # closed with the worker process
    return page


def places(bt, pos):
    """name -> x in 3D units. The big 3D heads need room, so nobody stands
    closer than GAP to the next one (a hug or nuzzle may come closer)."""
    out = {}
    last = None
    hug = {n for n in pos if bt["pose"].get(n, {}).get("act") in ("hug", "nuzzle")}
    for n in sorted(pos, key=lambda m: pos[m][0]):
        spot = SPOTS.get((bt["set"], n))
        out[n] = spot[0] if spot else (pos[n][0] - 540) / bt["unit"]
        if spot or not -300 < pos[n][0] < 1380:
            continue
        if last and (gap := out[n] - out[last]) < (need := HUG_GAP if hug & {n, last} else GAP):
            out[n] += need - gap
        last = n
    return out


def state(TL, t):
    """What the 3D stage draws at time t, read from the shared timeline."""
    import engine
    bt = TL.beat_at(t)
    tl = t - bt["t0"]
    i = TL.beats.index(bt)
    before = TL.beats[i - 1]["pose"] if i and TL.beats[i - 1]["scene"] == bt["scene"] else {}
    speaker, _ = engine.speaker_x(bt, t)
    frm, to = places(bt, {**bt["to"], **bt["frm"]}), places(bt, bt["to"])
    plain = lambda st: {a: b for a, b in st.items() if isinstance(b, (str, int, float, bool))}
    actors = []
    for k, n in enumerate(bt["to"]):
        moving = abs(to[n] - frm[n]) > 0.02 and tl < bt["b"].mt
        x = engine.lerp(frm[n], to[n], engine.seg(tl, 0, bt["b"].mt))
        st = plain(bt["pose"].get(n, {}))
        act, lean = st.pop("act", None), st.pop("_lean", 0)
        others = {m: v for m, v in to.items() if m != n and abs(v) < 3.3}
        mate = min(others, key=lambda m: abs(others[m] - x)) if others else None
        if act in ("hug", "nuzzle") and mate and not lean:
            # The 2D look keeps this actor in place (they sit); in 3D they walk over.
            lean = 1 if others[mate] > x else -1
            x = engine.lerp(x, others[mate] - lean * HUG_GAP, engine.seg(tl, 0, 0.7))
        spot = SPOTS.get((bt["set"], n))
        towards = others.get(speaker if speaker and speaker != n else mate)
        actors.append(dict(
            n=n, look=bt["pose"].get(n, {}).get("appearance"), x=x, shot=to[n] if abs(to[n]) < 3.3 else frm[n],
            z=0.35 if k % 2 else -0.25, up=spot[1] if spot else 0,
            back=bt["layer"].get(n, 1) == 0 and bt["set"] not in ("mwindow", "room"),
            moving=moving, vx=to[n] - frm[n], lookat=towards, speaking=speaker == n,
            talk=engine.talk_amp(TL, bt, n, t), act=act, lean=lean, st=st, st0=plain(before.get(n, {})),
            seed=engine.SEEDS.get(n, 0.5)))
    kind, _, names = bt["b"].cam.partition(":")
    return dict(set=bt["set_key"], scene=bt["scene"], bi=bt["bi"], t=t, tl=tl, dur=bt["dur"],
                cam=dict(kind=kind, names=[n for n in names.split(",") if n]), actors=actors)


def init(path):
    global _tl, _story
    import director
    import engine
    _story, data = director.build(path)
    _tl = engine.Timeline(_story)
    for bt in _tl.beats:
        key = data["scenes"][bt["scene"]]["set"]
        bt["set_key"] = key if director.SET_MAP[key][0] == bt["set"] else bt["set"]  # aunty moves a door scene to her window
        # 2D stage pixels per 3D unit: neighbours stand 1.5 to 1.9 units apart, whatever the 2D row width.
        xs = sorted(a["x"] for a in _story[bt["scene"]].cast.values() if 0 < a["x"] < 1080)
        bt["unit"] = max(180, min((b - a for a, b in zip(xs, xs[1:])), default=0) / 1.9)


def frame(i):
    """Frame i as raw BGRX bytes, like story_render._frame."""
    import cairo
    import numpy as np
    from PIL import Image
    import engine
    global _page
    if _page is None:  # not in init: a Pool restarts a failing initializer for ever
        _page = open_page()
    t = i / FPS
    s = state(_tl, t)
    heads, jpg = _page.evaluate("s => { const h = window.draw(s); return [h, window.grab(.93)]; }", s)
    im = Image.open(io.BytesIO(base64.b64decode(jpg))).convert("RGB").resize((W, H), Image.LANCZOS)
    buf = np.full((H, W, 4), 255, np.uint8)
    buf[:, :, :3] = np.asarray(im)[:, :, ::-1]
    surf = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    bt = _tl.beat_at(t)
    ctx.save()
    for fx in bt["b"].fx:
        engine.do_fx(ctx, _tl, bt, fx, t, s["tl"], {n: tuple(v) for n, v in heads.items()})
    ctx.restore()
    engine.overlay(ctx, _tl, bt, t)
    surf.flush()
    return buf.tobytes()
