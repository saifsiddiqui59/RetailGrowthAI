#!/usr/bin/env python3
"""Build the library backgrounds from layer recipes (CPU, Pillow, run once).

    python scripts/ops/story_video/tools/build_library_backgrounds.py [--only id] [--check]

Reads library/recipes.json and the Kenney Background Elements Redux PNGs
(CC0) in library/kenney_bg_redux/, writes library/backgrounds/<id>.png.
The output is committed, so the worker never runs this. --check rebuilds in
memory and fails if a committed PNG is missing or differs in size.
"""
import argparse
import json
import sys
from pathlib import Path

from PIL import Image

LIB = Path(__file__).resolve().parents[1] / "library"
KEN = LIB / "kenney_bg_redux"


def hx(s):
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def element(name):
    for sub in ("elements", "objects"):
        p = KEN / sub / f"{name}.png"
        if p.is_file():
            return Image.open(p).convert("RGBA")
    raise SystemExit(f"unknown element {name}")


def tinted(im, colour):
    """Recolour, keeping a little of the art's own shading."""
    r, g, b = hx(colour)
    lum = im.convert("L")
    out = Image.new("RGBA", im.size)
    px_l = lum.load()
    px_a = im.getchannel("A").load()
    o = out.load()
    for y in range(im.size[1]):
        for x in range(im.size[0]):
            k = 0.8 + 0.2 * px_l[x, y] / 255
            o[x, y] = (int(r * k), int(g * k), int(b * k), px_a[x, y])
    return out


def faded(im, a):
    if a >= 1:
        return im
    alpha = im.getchannel("A").point(lambda v: int(v * a))
    im = im.copy()
    im.putalpha(alpha)
    return im


def gradient(w, h, top, bot):
    t, b = hx(top), hx(bot)
    col = Image.new("RGB", (1, h))
    for y in range(h):
        k = y / max(1, h - 1)
        col.putpixel((0, y), tuple(int(t[i] + (b[i] - t[i]) * k) for i in range(3)))
    return col.resize((w, h))


def place(canvas, im, cx, bottom, s, tint=None, a=1.0):
    if s != 1:
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    if tint:
        im = tinted(im, tint)
    im = faded(im, a)
    canvas.alpha_composite(im, (int(cx - im.width / 2), int(bottom - im.height)))


def build(recipe, canvas_size, horizon):
    w, h = canvas_size
    c = Image.new("RGBA", (w, h))
    c.paste(gradient(w, horizon + 40, *recipe["sky"]), (0, 0))
    c.paste(gradient(w, h - horizon, *recipe["ground"]), (0, horizon))
    for L in recipe["layers"]:
        a, tint = L.get("a", 1.0), L.get("tint")
        if "band" in L:
            y0, y1 = L["y0"], L["y1"]
            c.paste(Image.new("RGBA", (w, y1 - y0), hx(L["band"]) + (255,)), (0, y0))
            c.paste(Image.new("RGBA", (w, 6), (255, 255, 255, 150)), (0, y0))
        elif "row" in L:
            for name, x in zip(L["row"], L["xs"]):
                place(c, element(name), x, L["y"], L.get("s", 1.0), tint, a)
        elif "x" in L:
            place(c, element(L["el"]), L["x"], L["y"], L.get("s", 1.0), tint, a)
        else:  # full-width layer (clouds, hills, mountains)
            im = element(L["el"])
            place(c, im, w / 2, L["y"], w / im.width, tint, a)
    return c.convert("RGB")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    rec = json.loads((LIB / "recipes.json").read_text())
    out_dir = LIB / "backgrounds"
    out_dir.mkdir(exist_ok=True)
    bad = 0
    for sid, r in rec["scenes"].items():
        if args.only and sid != args.only:
            continue
        p = out_dir / f"{sid}.png"
        if args.check:
            ok = p.is_file() and Image.open(p).size == tuple(rec["canvas"])
            print(("OK  " if ok else "BAD ") + sid)
            bad += not ok
            continue
        build(r, rec["canvas"], rec["horizon"]).save(p, optimize=True)
        print(f"wrote {p.relative_to(LIB)} {p.stat().st_size // 1024} KB")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
