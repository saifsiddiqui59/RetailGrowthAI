"""Free character packs for cartoon stories (CPU only).

Faces come from pre-drawn sprites instead of being drawn stroke by stroke:

  people  Open Peeps by Pablo Stanley, CC0 1.0: a head layer per hair x skin
          and a transparent face layer per expression; talking swaps faces.
  cats    Microsoft Fluent Emoji cat faces, MIT: each expression also comes
          without its mouth, so the mouth is drawn per frame from the voice
          envelope (lip-sync) and the fur is recoloured per character.

Bodies, arms, tails and props stay the vector rig in catlib.py. Sprites are
loaded once per worker process and cached.

RGAI_STORY_CHARACTERS picks the look:
  people  (default) Open Peeps heads for people, the hand-drawn vector cats
          stay (side by side they looked better than the emoji cats)
  all     Open Peeps people and Fluent Emoji cats
  vector  the old all-vector look
Licences: assets/characters/LICENSES.md.
Assets are rebuilt with tools/build_character_assets.mjs.
"""
from __future__ import annotations

import colorsys
import os
from pathlib import Path

import cairo
import numpy as np

ASSETS = Path(__file__).resolve().parent / "assets" / "characters"
_SURF: dict = {}

# Cat sprite (512 px for 32 emoji units) -> rig units: head ~300 wide, centred
# on the rig's head origin. The emoji nose sits ~18 units below the vector nose.
CAT_PX = 512
CAT_K = 300 / CAT_PX
CAT_ANCHOR = (256, 272)
CAT_MOUTH = (0, 18, 0.85)  # translate x, y and scale for catlib.draw_mouth
# Open Peeps crop (580 x 600 of the 704 canvas). The face centre lands on the
# rig head origin a little high, so the chin sits on the collar.
PEEP_K = 0.68
PEEP_ANCHOR = (430, 370)
PEEP_Y = -25
HAIRS = ("short", "long", "bun", "curly", "bald")
SKINS = ("light", "medium", "deep")
OPEN_FACES = {"rage", "concerned", "awe", "smileBig", "smileLOL"}


def mode():
    m = os.environ.get("RGAI_STORY_CHARACTERS", "people").strip().lower()
    return m if m in ("people", "all", "vector") else "people"


def people_enabled():
    return mode() != "vector" and (ASSETS / "people" / "face_smile.png").is_file()


def cats_enabled():
    return mode() == "all" and (ASSETS / "cats" / "cat_face_nomouth.png").is_file()


def _png(rel):
    s = _SURF.get(rel)
    if s is None:
        path = ASSETS / rel
        s = cairo.ImageSurface.create_from_png(str(path)) if path.is_file() else False
        _SURF[rel] = s
    return s or None


def _rgb(c):
    return tuple(float(v) for v in c[:3])


def _tinted(rel, fur):
    """The Fluent cat is yellow-orange; recolour its fur to this character's
    fur (keeps the shading). Dark cats get light eye lines so they still read."""
    key = (rel, fur)
    if key in _SURF:
        return _SURF[key]
    src = _png(rel)
    if src is None:
        return None
    w, h, stride = src.get_width(), src.get_height(), src.get_stride()
    a8 = np.frombuffer(bytes(src.get_data()), np.uint8).reshape(h, stride // 4, 4)[:, :w].astype(np.float32)
    alpha = a8[..., 3:4] / 255.0
    rgb = np.where(alpha > 0, a8[..., 2::-1] / 255.0 / np.maximum(alpha, 1e-6), 0.0)  # BGRA premultiplied
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    hue = np.zeros_like(mx)
    m = d > 1e-6
    rr = m & (mx == r)
    gg = m & (mx == g) & ~rr
    bb = m & ~rr & ~gg
    hue[rr] = ((g - b)[rr] / d[rr]) % 6
    hue[gg] = (b - r)[gg] / d[gg] + 2
    hue[bb] = (r - g)[bb] / d[bb] + 4
    hue = hue / 6.0
    sat = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0)
    val = mx
    fur_mask = (hue > 0.055) & (hue < 0.17) & (sat > 0.3) & (alpha[..., 0] > 0)
    # The emoji's pink chin glow reads as a collar on other fur colours: the
    # lower-middle band of pink/red joins the fur (whiskers sit further out).
    yy, xx = np.mgrid[0:h, 0:w]
    band = ((yy > 0.72 * h) & (xx > 0.2 * w) & (xx < 0.8 * w)) | ((yy > 0.84 * h) & (xx > 0.05 * w) & (xx < 0.95 * w))
    chin = band & ((hue < 0.055) | (hue > 0.9)) & (sat > 0.2) & (val > 0.6)
    fur_mask |= chin & (alpha[..., 0] > 0)
    th, ts, tv = colorsys.rgb_to_hsv(*fur)
    tv_eff = max(tv, 0.34)
    nh = np.full_like(hue, th)
    ns = np.clip(sat * (ts / 0.75), 0, 1)
    nv = np.clip(val * (tv_eff / 0.97), 0, 1)
    out_h = np.where(fur_mask, nh, hue)
    out_s = np.where(fur_mask, ns, sat)
    out_v = np.where(fur_mask, nv, val)
    if tv < 0.45:  # dark fur: light lines for eyes/brows
        lines = ~fur_mask & (val < 0.45) & (alpha[..., 0] > 0.5)
        out_s = np.where(lines, 0.05, out_s)
        out_v = np.where(lines, 0.93, out_v)
    # HSV -> RGB (vectorised)
    i = np.floor(out_h * 6).astype(int) % 6
    f = out_h * 6 - np.floor(out_h * 6)
    p = out_v * (1 - out_s)
    q = out_v * (1 - f * out_s)
    t_ = out_v * (1 - (1 - f) * out_s)
    choices = [(out_v, t_, p), (q, out_v, p), (p, out_v, t_), (p, q, out_v), (t_, p, out_v), (out_v, p, q)]
    R = np.select([i == k for k in range(6)], [c[0] for c in choices])
    G = np.select([i == k for k in range(6)], [c[1] for c in choices])
    B = np.select([i == k for k in range(6)], [c[2] for c in choices])
    out = np.empty((h, w, 4), np.uint8)
    a = alpha[..., 0]
    out[..., 0] = np.clip(B * a * 255 + 0.5, 0, 255)
    out[..., 1] = np.clip(G * a * 255 + 0.5, 0, 255)
    out[..., 2] = np.clip(R * a * 255 + 0.5, 0, 255)
    out[..., 3] = a8[..., 3]
    dst = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    buf = np.ndarray((h, dst.get_stride() // 4, 4), np.uint8, buffer=dst.get_data())
    buf[:, :w] = out
    dst.mark_dirty()
    _SURF[key] = dst
    return dst


def _paint(ctx, surf, k, anchor, dy=0.0):
    ctx.save()
    ctx.translate(0, dy)
    ctx.scale(k, k)
    ctx.translate(-anchor[0], -anchor[1])
    ctx.set_source_surface(surf, 0, 0)
    ctx.get_source().set_filter(cairo.FILTER_GOOD)
    ctx.paint()
    ctx.restore()


# ------------------------------------------------------------------ cats
def cat_expression(st):
    """Which Fluent cat face fits the pose dict, and whether its own mouth
    is used (True) or the lip-sync mouth is drawn on top (False)."""
    talking = st.get("talk", 0.0) > 0.06
    eyes, brows, mouth = st.get("eyes", "open"), st.get("brows"), st.get("mouth", "neutral")
    if not talking and eyes == "wide" and mouth == "o":
        return "shocked", True
    if not talking and eyes == "happy" and mouth == "giggle":
        return "laughing", True
    if st.get("tear") or st.get("cry"):
        return "crying", not talking and mouth == "frown"
    if eyes == "heart" or (eyes == "happy" and st.get("blush")):
        return "love", False
    if eyes in ("happy", "closed") or st.get("blink", 0) > 0.8:
        return "happy", False
    if brows == "angry":
        return "angry", not talking and mouth == "frown"
    if brows == "sad" or eyes == "half":
        return "crying" if brows == "sad" else "happy", False
    if eyes in ("smug", "narrow"):
        return "smug", False
    return "cat_face", False


def draw_cat_head(ctx, sty, st, t, draw_mouth):
    """Draws a Fluent cat head at the rig's head origin. False if the sprites
    are missing, so the caller falls back to the vector head."""
    kind, own_mouth = cat_expression(st)
    rel = f"cats/{kind}.png" if own_mouth else f"cats/{kind}_nomouth.png"
    fur = _rgb(sty["fur"])
    surf = _tinted(rel, fur)
    if surf is None:
        return False
    _paint(ctx, surf, CAT_K, CAT_ANCHOR)
    if not own_mouth:
        amp = st.get("talk", 0.0)
        ctx.save()
        ctx.translate(CAT_MOUTH[0], CAT_MOUTH[1])
        ctx.scale(CAT_MOUTH[2], CAT_MOUTH[2])
        draw_mouth(ctx, "talk" if amp > 0.06 else st.get("mouth", "neutral"), sty, t, amp)
        ctx.restore()
    return True


# ------------------------------------------------------------------ people
def human_face(st):
    eyes, brows, mouth = st.get("eyes", "open"), st.get("brows"), st.get("mouth", "neutral")
    if st.get("cry") or st.get("tear"):
        base = "solemn"
    elif eyes == "happy" and mouth == "giggle":
        base = "smileLOL"
    elif eyes == "happy" and mouth == "open":
        base = "smileBig"
    elif eyes in ("happy", "heart"):
        base = "cute"
    elif eyes == "closed":
        base = "calm"
    elif brows == "angry":
        base = "rage"
    elif brows == "sad":
        base = "concerned" if eyes == "wide" else "solemn"
    elif eyes == "wide":
        base = "awe"
    elif eyes in ("smug", "narrow"):
        base = "suspicious"
    elif eyes == "half":
        base = "eyesClosed"
    else:
        base = "smile"
    amp = st.get("talk", 0.0)
    if base in OPEN_FACES:
        return base
    if amp > 0.35:
        return "explaining"
    if amp > 0.1:
        return "cheeky"
    if st.get("blink", 0) > 0.8 and base in ("smile", "suspicious"):
        return "eyesClosed"
    return base


def _head_layer(a):
    hair = a.get("hair") if a.get("hair") in HAIRS else "short"
    colour = "grey" if a.get("hair_color") == "grey" or a.get("age") == "older" else "black"
    skin = a.get("skin") if a.get("skin") in SKINS else "medium"
    return hair, _png(f"people/head_{hair}_{colour}_{skin}.png") or _png(f"people/head_short_black_{skin}.png")


def draw_human_hair_back(ctx, a, st):
    """Long hair falls behind the shoulders: the head layer is drawn once
    before the torso, and again in front only above the collar."""
    hair, head = _head_layer(a)
    if hair != "long" or head is None:
        return False
    ctx.save()
    ctx.translate(*st.get("head_off", (0, 0)))
    ctx.rotate(st.get("tilt", 0.0))
    _paint(ctx, head, PEEP_K, PEEP_ANCHOR, PEEP_Y)
    ctx.restore()
    return True


def draw_human_head(ctx, a, st, clip_below=None):
    hair = a.get("hair") if a.get("hair") in HAIRS else "short"
    colour = "grey" if a.get("hair_color") == "grey" or a.get("age") == "older" else "black"
    skin = a.get("skin") if a.get("skin") in SKINS else "medium"
    head = _png(f"people/head_{hair}_{colour}_{skin}.png") or _png(f"people/head_short_black_{skin}.png")
    face = _png(f"people/face_{human_face(st)}.png")
    if head is None or face is None:
        return False
    if clip_below is not None and hair == "long":
        ctx.save()
        ctx.rectangle(-1000, -1000, 2000, 1000 + clip_below)
        ctx.clip()
        _paint(ctx, head, PEEP_K, PEEP_ANCHOR, PEEP_Y)
        ctx.restore()
    else:
        _paint(ctx, head, PEEP_K, PEEP_ANCHOR, PEEP_Y)
    _paint(ctx, face, PEEP_K, PEEP_ANCHOR, PEEP_Y)
    if a.get("accessory") == "glasses":
        g = _png("people/acc_glasses.png")
        if g is not None:
            _paint(ctx, g, PEEP_K, PEEP_ANCHOR, PEEP_Y)
    return True
