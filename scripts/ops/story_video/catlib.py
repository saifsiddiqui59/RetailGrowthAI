"""Flat 2D cartoon cat puppets and props, drawn with cairo."""
import cairo, math, random

import charpacks

PI = math.pi
OUT = (0.23, 0.14, 0.10)


def hx(h, a=1.0):
    h = h.lstrip('#')
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def lerp(a, b, t):
    return a + (b - a) * t


def ease(t):
    t = clamp(t)
    return t * t * (3 - 2 * t)


def ease_out(t):
    t = clamp(t)
    return 1 - (1 - t) ** 3


def ease_in(t):
    t = clamp(t)
    return t ** 3


def seg(t, a, b, f=ease):
    if b <= a:
        return 1.0 if t >= b else 0.0
    return f(clamp((t - a) / (b - a)))


def back_out(t, s=1.9):
    t = clamp(t) - 1
    return t * t * ((s + 1) * t + s) + 1


def fill_stroke(ctx, fill, lw=6, stroke=OUT):
    ctx.set_source_rgba(*fill)
    ctx.fill_preserve()
    ctx.set_source_rgb(*stroke)
    ctx.set_line_width(lw)
    ctx.stroke()


def ellipse(ctx, x, y, rx, ry):
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(rx, ry)
    ctx.new_sub_path()
    ctx.arc(0, 0, 1, 0, 2 * PI)
    ctx.restore()


def fluffy(ctx, x, y, rx, ry, bumps=14, amp=0.07, rot=0.0):
    n = 120
    for i in range(n + 1):
        th = 2 * PI * i / n
        r = 1 + amp * abs(math.sin(bumps * th / 2 + rot))
        px, py = x + rx * r * math.cos(th), y + ry * r * math.sin(th)
        if i == 0:
            ctx.move_to(px, py)
        else:
            ctx.line_to(px, py)
    ctx.close_path()


def rrect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -PI / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, PI / 2)
    ctx.arc(x + r, y + h - r, r, PI / 2, PI)
    ctx.arc(x + r, y + r, r, PI, 1.5 * PI)
    ctx.close_path()


def thick_line(ctx, pts, width, color, lw=6, curve=False):
    """Outlined rounded stroke (limbs, tails)."""
    def path():
        ctx.move_to(*pts[0])
        if curve and len(pts) == 4:
            ctx.curve_to(*pts[1], *pts[2], *pts[3])
        else:
            for p in pts[1:]:
                ctx.line_to(*p)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    path()
    ctx.set_source_rgb(*OUT)
    ctx.set_line_width(width + 2 * lw)
    ctx.stroke()
    path()
    ctx.set_source_rgba(*color)
    ctx.set_line_width(width)
    ctx.stroke()


# ---------------------------------------------------------------- styles
STYLES = {
    'sheru': dict(fur=hx('F29A4A'), dark=hx('D4732A'), belly=hx('FFE9CC'), ear=hx('F7B3A8'),
                  iris=hx('5DBB63'), stripes=True, glasses=True, hoodie=hx('2E3F75')),
    'mishti': dict(fur=hx('FCFCFD'), dark=hx('DADFEA'), belly=hx('FFFFFF'), ear=hx('FFC2D6'),
                   iris=hx('3E9BFF'), long=True, lashes=True, bow=hx('FF5FA8'), pearls=True, blush=True),
    'grey': dict(fur=hx('8F9BA8'), dark=hx('6E7884'), belly=hx('C9D0D8'), ear=hx('E8A9A0'),
                 iris=hx('E8C547'), notch=True, bandana=hx('D93A3A'), stripes=True),
    'black': dict(fur=hx('2C2C36'), dark=hx('1C1C24'), belly=hx('3C3C48'), ear=hx('7A5560'),
                  iris=hx('F2D03B'), chain=True),
    'tux': dict(fur=hx('25252E'), dark=hx('15151B'), belly=hx('F4F4F4'), ear=hx('E8A9B0'),
                iris=hx('7CCB7A'), muzzle=hx('F4F4F4'), sunglasses=True),
    'ginger': dict(fur=hx('F7AE63'), dark=hx('E08A3C'), belly=hx('FFE2C2'), ear=hx('F7B3A8'),
                   iris=hx('6FA8DC'), cap=hx('E53935'), stripes=True),
    'aunty': dict(fur=hx('B9A7D9'), dark=hx('9C88C2'), belly=hx('E7DDF5'), ear=hx('F2B5C8'),
                  iris=hx('6A4FB0'), curlers=True, readglasses=True),
    'host': dict(fur=hx('E9D3B0'), dark=hx('CDB38C'), belly=hx('FFF3DF'), ear=hx('F2B5A8'),
                 iris=hx('3E7BD9'), bowtie=hx('D62E4C')),
    'fluffy': dict(fur=hx('8C5A3C'), dark=hx('6B4129'), belly=hx('D9B08C'), ear=hx('E3A08F'),
                   iris=hx('C9A227'), long=True),
}


def heart(ctx, x, y, s, color=hx('FF3B6B'), lw=4):
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(s, s)
    ctx.move_to(0, 0.35)
    ctx.curve_to(-0.1, 0.25, -0.55, -0.05, -0.5, -0.32)
    ctx.curve_to(-0.45, -0.6, -0.08, -0.62, 0, -0.32)
    ctx.curve_to(0.08, -0.62, 0.45, -0.6, 0.5, -0.32)
    ctx.curve_to(0.55, -0.05, 0.1, 0.25, 0, 0.35)
    ctx.close_path()
    ctx.restore()
    fill_stroke(ctx, color, lw)


def sparkle(ctx, x, y, r, a=1.0, color=(1, 1, 1)):
    if r < 0.5:
        return
    ctx.save()
    ctx.translate(x, y)
    ctx.move_to(0, -r)
    for i in range(4):
        ang = -PI / 2 + i * PI / 2
        ctx.line_to(math.cos(ang + PI / 4) * r * 0.22, math.sin(ang + PI / 4) * r * 0.22)
        ctx.line_to(math.cos(ang + PI / 2) * r, math.sin(ang + PI / 2) * r)
    ctx.close_path()
    ctx.set_source_rgba(*color, a)
    ctx.fill()
    ctx.restore()


def draw_eye(ctx, ex, ey, st, sty, side):
    kind = st.get('eyes', 'open')
    lx, ly = st.get('look', (0, 0))
    sc = 1.25 if kind == 'wide' else 1.0
    if kind == 'heart':
        heart(ctx, ex, ey + 4, 70, hx('FF3B6B'), 4)
        return
    if kind in ('happy', 'closed'):
        ctx.set_source_rgb(*OUT)
        ctx.set_line_width(8)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        if kind == 'happy':
            ctx.arc(ex, ey + 10, 20, PI * 1.1, PI * 1.9)
        else:
            ctx.arc(ex, ey - 8, 20, PI * 0.1, PI * 0.9)
        ctx.stroke()
        return
    rx, ry = 27 * sc, 31 * sc
    ellipse(ctx, ex, ey, rx, ry)
    fill_stroke(ctx, (1, 1, 1, 1), 5)
    ctx.save()
    ellipse(ctx, ex, ey, rx, ry)
    ctx.clip()
    ix, iy = ex + lx * 10, ey + ly * 10
    ir = 20 if kind != 'wide' else 15
    ellipse(ctx, ix, iy, ir, ir)
    ctx.set_source_rgba(*sty['iris'])
    ctx.fill()
    ellipse(ctx, ix, iy, ir * 0.42, ir * 0.85)
    ctx.set_source_rgb(0.08, 0.06, 0.06)
    ctx.fill()
    ellipse(ctx, ix - 7, iy - 9, 6.5, 6.5)
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill()
    ellipse(ctx, ix + 7, iy + 8, 3, 3)
    ctx.fill()
    # lids
    lid_top = {'half': 0.5, 'narrow': 0.5, 'smug': 0.45, 'sleepy': 0.6}.get(kind, 0.0)
    lid_bot = {'narrow': 0.22, 'smug': 0.15}.get(kind, 0.0)
    blink = st.get('blink', 0.0)
    lid_top = max(lid_top, blink)
    if lid_top > 0:
        y1 = ey - ry + 2 * ry * lid_top
        ang = st.get('lid_tilt', 0.0) * (1 if side < 0 else -1)
        ctx.save()
        ctx.translate(ex, y1)
        ctx.rotate(ang)
        ctx.rectangle(-60, -100, 120, 100)
        ctx.set_source_rgba(*sty['fur'])
        ctx.fill()
        ctx.move_to(-40, 0)
        ctx.line_to(40, 0)
        ctx.set_source_rgb(*OUT)
        ctx.set_line_width(7)
        ctx.stroke()
        ctx.restore()
    if lid_bot > 0:
        y2 = ey + ry - 2 * ry * lid_bot
        ctx.rectangle(ex - 60, y2, 120, 100)
        ctx.set_source_rgba(*sty['fur'])
        ctx.fill()
        ctx.move_to(ex - 40, y2)
        ctx.line_to(ex + 40, y2)
        ctx.set_source_rgb(*OUT)
        ctx.set_line_width(5)
        ctx.stroke()
    ctx.restore()
    ellipse(ctx, ex, ey, rx, ry)
    ctx.set_source_rgb(*OUT)
    ctx.set_line_width(5)
    ctx.stroke()
    if sty.get('lashes') and blink < 0.9:
        ctx.set_source_rgb(*OUT)
        ctx.set_line_width(5)
        top = ey - ry + 2 * ry * max(lid_top, 0)
        for k in range(3):
            a = -0.5 - k * 0.35
            bx = ex + side * (rx * 0.75 - k * 6)
            by = top + k * 3
            ctx.move_to(bx, by)
            ctx.line_to(bx + side * 16 * math.cos(a + 0.4), by - 14 + k * 2)
            ctx.stroke()


def draw_mouth(ctx, kind, sty, t=0.0, amp=0.0):
    ctx.set_source_rgb(*OUT)
    if kind == 'talk':
        ctx.set_line_width(6)
        ctx.move_to(0, 27); ctx.line_to(0, 33); ctx.stroke()
        rx, ry = 16 + 10 * amp, 5 + 24 * amp
        ellipse(ctx, 0, 36 + ry, rx, ry)
        fill_stroke(ctx, hx('7A2533'), 5)
        if ry > 12:
            ellipse(ctx, 0, 36 + ry * 1.5, rx * 0.55, ry * 0.4)
            ctx.set_source_rgba(*hx('FF7F95')); ctx.fill()
        return
    ctx.set_line_width(6)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    y0 = 33
    if kind == 'neutral':
        ctx.move_to(0, y0 - 6); ctx.line_to(0, y0 + 2); ctx.stroke()
        ctx.arc(-13, y0, 13, 0.1 * PI, 0.9 * PI); ctx.stroke()
        ctx.arc(13, y0, 13, 0.1 * PI, 0.9 * PI); ctx.stroke()
    elif kind == 'flat':
        ctx.move_to(0, y0 - 6); ctx.line_to(0, y0 + 6); ctx.stroke()
        ctx.move_to(-24, y0 + 10); ctx.line_to(24, y0 + 10); ctx.stroke()
    elif kind == 'frown':
        ctx.move_to(0, y0 - 6); ctx.line_to(0, y0 + 4); ctx.stroke()
        ctx.arc(0, y0 + 28, 22, 1.2 * PI, 1.8 * PI); ctx.stroke()
    elif kind == 'pout':
        ctx.move_to(0, y0 - 6); ctx.line_to(0, y0 + 2); ctx.stroke()
        ctx.arc(0, y0 + 20, 12, 1.15 * PI, 1.85 * PI); ctx.stroke()
        ellipse(ctx, -46, 30, 14, 10); ctx.set_source_rgba(1, 0.5, 0.6, 0.45); ctx.fill()
        ellipse(ctx, 46, 30, 14, 10); ctx.fill()
    elif kind in ('smile', 'smug'):
        ctx.move_to(0, y0 - 6); ctx.line_to(0, y0 + 2); ctx.stroke()
        if kind == 'smile':
            ctx.arc(0, y0 - 6, 30, 0.2 * PI, 0.8 * PI); ctx.stroke()
        else:
            ctx.move_to(-22, y0 + 10)
            ctx.curve_to(-5, y0 + 18, 22, y0 + 16, 36, y0 - 6)
            ctx.stroke()
    elif kind in ('grin', 'open', 'o', 'giggle'):
        ctx.move_to(0, y0 - 6); ctx.line_to(0, y0 + 2); ctx.stroke()
        if kind == 'o':
            ellipse(ctx, 0, y0 + 16, 10, 12)
        elif kind == 'open':
            ellipse(ctx, 0, y0 + 22, 22, 22 + 4 * math.sin(t * 20))
        else:
            ctx.move_to(-32, y0 + 4)
            ctx.curve_to(-25, y0 + 46, 25, y0 + 46, 32, y0 + 4)
            ctx.close_path()
        fill_stroke(ctx, hx('7A2533'), 5)
        if kind in ('open', 'giggle'):
            ellipse(ctx, 0, y0 + 32, 12, 8)
            ctx.set_source_rgba(*hx('FF7F95'))
            ctx.fill()
        if kind == 'grin':
            ctx.rectangle(-24, y0 + 5, 48, 9)
            ctx.set_source_rgb(1, 1, 1)
            ctx.fill()


def draw_brows(ctx, kind):
    if kind in (None, 'none'):
        return
    ctx.set_source_rgb(*OUT)
    ctx.set_line_width(9)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    for s in (-1, 1):
        if kind == 'angry':
            ctx.move_to(s * 72, -70); ctx.line_to(s * 22, -50)
        elif kind == 'raised':
            ctx.arc(s * 46, -48, 30, 1.2 * PI, 1.8 * PI)
        elif kind == 'sad':
            ctx.move_to(s * 72, -55); ctx.line_to(s * 24, -72)
        elif kind == 'flat':
            ctx.move_to(s * 72, -58); ctx.line_to(s * 22, -56)
        elif kind == 'one_up':
            if s < 0:
                ctx.move_to(-72, -58); ctx.line_to(-22, -54)
            else:
                ctx.arc(46, -52, 30, 1.2 * PI, 1.8 * PI)
        ctx.stroke()


def draw_ear(ctx, side, sty, flick=0.0):
    ctx.save()
    ctx.translate(side * 62, -68)
    ctx.rotate(side * (0.15 + flick))
    pts = [(-side * 40, 20), (side * 5, -92), (side * 45, 10)]
    if sty.get('notch') and side > 0:
        ctx.move_to(*pts[0]); ctx.line_to(*pts[1]); ctx.line_to(14, -58)
        ctx.line_to(26, -52); ctx.line_to(24, -36); ctx.line_to(*pts[2])
    else:
        ctx.move_to(*pts[0]); ctx.line_to(*pts[1]); ctx.line_to(*pts[2])
    ctx.close_path()
    fill_stroke(ctx, sty['fur'], 6)
    ctx.move_to(-side * 22, 10); ctx.line_to(side * 5, -62); ctx.line_to(side * 28, 6)
    ctx.close_path()
    ctx.set_source_rgba(*sty['ear'])
    ctx.fill()
    ctx.restore()


WARDROBE = {k: hx(v) for k, v in {"blue": "4169AD", "red": "C24B50", "green": "4C865B",
    "purple": "8265A9", "gold": "D8A34B", "teal": "278B89"}.items()}
HUMAN_SKIN = {k: hx(v) for k, v in {"light": "F6CFAB", "medium": "C98B61", "deep": "895537"}.items()}
HUMAN_HAIR = {k: hx(v) for k, v in {"black": "29232A", "brown": "67432F", "grey": "88818C"}.items()}


def draw_human(ctx, st, t=0.0):
    """CPU vector puppet with story-specific wardrobe, hair and expression."""
    a = st.get("appearance") or {}
    skin = HUMAN_SKIN.get(a.get("skin"), HUMAN_SKIN["medium"])
    hair = HUMAN_HAIR.get(a.get("hair_color"), HUMAN_HAIR["black"])
    clothes = WARDROBE.get(a.get("color"), WARDROBE["blue"])
    trousers = hx("343B4D")
    shoes = hx("332A31")
    outfit = a.get("outfit", "casual")
    hairstyle = a.get("hair", "short")
    ctx.save()
    sq = st.get("squash", 1.0)
    ctx.scale(1 / math.sqrt(sq), sq)
    arms = st.get("arms") or [(-75, 240), (75, 240)]
    packs = charpacks.people_enabled() and not st.get("only_arms")
    if packs:
        charpacks.draw_human_hair_back(ctx, a, st)
    if not st.get("only_arms"):
        # Feet are kept at the same baseline as the cat rig.
        for side in (-1, 1):
            thick_line(ctx, [(side * 37, 220), (side * 45, 320)], 42, trousers, 5)
            ellipse(ctx, side * 48, 337, 32, 13)
            fill_stroke(ctx, shoes, 5)
        rrect(ctx, -80, 79, 160, 167 if outfit == "traditional" else 141, 24)
        fill_stroke(ctx, clothes, 6)
        rrect(ctx, -24, 61, 48, 43, 12)
        fill_stroke(ctx, skin, 4)
        if outfit == "formal":
            ctx.move_to(-40, 87); ctx.line_to(0, 137); ctx.line_to(40, 87)
            ctx.close_path(); fill_stroke(ctx, hx("F5EEE2"), 3)
            ctx.move_to(0, 116); ctx.line_to(-10, 135); ctx.line_to(0, 191)
            ctx.line_to(10, 135); ctx.close_path(); fill_stroke(ctx, hx("7B3049"), 3)
        elif outfit == "school_uniform":
            ctx.move_to(-32, 88); ctx.line_to(0, 117); ctx.line_to(32, 88)
            ctx.close_path(); fill_stroke(ctx, hx("F3F5F7"), 3)
            thick_line(ctx, [(0, 118), (0, 172)], 11, hx("253B72"), 2)
            rrect(ctx, 23, 126, 30, 22, 4); fill_stroke(ctx, hx("F3F5F7"), 3)
        elif outfit == "traditional":
            thick_line(ctx, [(-54, 96), (54, 220)], 22, hx("EBC978"), 3)
        else:
            rrect(ctx, 19, 122, 37, 27, 5)
            fill_stroke(ctx, clothes, 3)
    for i, (px, py) in enumerate(arms):
        side = -1 if i == 0 else 1
        thick_line(ctx, [(side * 66, 108), (px, py)], 32, clothes, 5)
        ellipse(ctx, px, py, 19, 19)
        fill_stroke(ctx, skin, 4)
    if st.get("only_arms"):
        ctx.restore()
        return
    ctx.save()
    ctx.translate(*st.get("head_off", (0, 0)))
    ctx.rotate(st.get("tilt", 0.0))
    if packs and charpacks.draw_human_head(ctx, a, st, clip_below=79):
        ctx.restore()
        ctx.restore()
        return
    if hairstyle in ("long", "bun"):
        ellipse(ctx, 0, 9, 102, 119 if hairstyle == "long" else 94)
        fill_stroke(ctx, hair, 5)
    if hairstyle == "bun":
        ellipse(ctx, 66, -89, 36, 34); fill_stroke(ctx, hair, 5)
    for side in (-1, 1):
        ellipse(ctx, side * 89, 9, 17, 25); fill_stroke(ctx, skin, 4)
    ellipse(ctx, 0, 0, 88, 99); fill_stroke(ctx, skin, 6)
    if hairstyle == "curly":
        for i in range(7):
            x = -72 + i * 24
            ellipse(ctx, x, -75 - 17 * (1 - abs(x) / 90), 24, 25)
            fill_stroke(ctx, hair, 4)
    elif hairstyle != "bald":
        ctx.move_to(-86, -13)
        ctx.curve_to(-111, -121, 68, -134, 90, -44)
        ctx.line_to(82, -16)
        ctx.curve_to(51, -61, 20, -53, 2, -70)
        ctx.curve_to(-18, -37, -49, -48, -86, -13)
        ctx.close_path(); fill_stroke(ctx, hair, 5)
    eyes = st.get("eyes", "open")
    lx, ly = st.get("look", (0, 0))
    for side in (-1, 1):
        ex = side * 35
        if eyes in ("closed", "happy") or st.get("blink", 0) > .8:
            ctx.set_source_rgb(*OUT); ctx.set_line_width(5)
            ctx.arc(ex, -8, 13, PI, 2 * PI); ctx.stroke()
        else:
            ellipse(ctx, ex, -10, 17, 21 if eyes == "wide" else 14)
            fill_stroke(ctx, hx("FFFFFF"), 3)
            ellipse(ctx, ex + 5 * lx, -10 + 4 * ly, 8, 10)
            fill_stroke(ctx, hx("362D34"), 2)
        if a.get("accessory") == "glasses":
            rrect(ctx, ex - 25, -34, 50, 45, 10)
            ctx.set_source_rgb(*OUT); ctx.set_line_width(4); ctx.stroke()
    if a.get("accessory") == "glasses":
        ctx.move_to(-10, -12); ctx.line_to(10, -12)
        ctx.set_source_rgb(*OUT); ctx.set_line_width(4); ctx.stroke()
    ctx.move_to(0, 0); ctx.line_to(-7, 20); ctx.line_to(5, 22)
    ctx.set_source_rgb(*OUT); ctx.set_line_width(3); ctx.stroke()
    amp = max(0.0, min(1.0, st.get("talk", 0.0)))
    mouth = st.get("mouth", "neutral")
    if amp > .05 or mouth in ("open", "o", "giggle"):
        ellipse(ctx, 0, 43, 17 + 7 * amp, 6 + 14 * amp)
        fill_stroke(ctx, hx("7A2533"), 4)
    else:
        ctx.move_to(-18, 42)
        ctx.curve_to(-8, 53 if mouth != "frown" else 32,
                     8, 53 if mouth != "frown" else 32, 18, 42)
        ctx.set_source_rgb(*OUT); ctx.set_line_width(5); ctx.stroke()
    ctx.restore()
    ctx.restore()


def draw_cat(ctx, name, st, t=0.0):
    """Origin = head centre. Head is ~230 wide. st: pose/expression dict."""
    a = st.get("appearance") or {}
    if a.get("species") == "human":
        draw_human(ctx, st, t)
        return
    sty = STYLES[name]
    if a.get("species") == "cat":
        sty = dict(sty)
        if a.get("color") in WARDROBE:
            sty["hoodie"] = WARDROBE[a["color"]]
        if a.get("accessory") == "glasses":
            sty["glasses"] = True
    ctx.save()
    sq = st.get('squash', 1.0)
    ctx.scale(1 / math.sqrt(sq), sq)
    long_ = sty.get('long')
    if st.get('only_arms'):
        _arms(ctx, sty, st)
        ctx.restore()
        return
    # ---- tail
    ta = st.get('tail', 0.6)
    tl = st.get('tail_len', 190)
    tw = st.get('tail_wave', 0.0)
    bx, by = 75, 300
    tip = (bx + tl * math.cos(ta), by - tl * math.sin(ta))
    c1 = (bx + 80, by + 30)
    c2 = (tip[0] - 30 * math.sin(ta) + tw * 40, tip[1] + 60 * math.cos(ta) - tw * 30)
    thick_line(ctx, [(bx - 20, by + 10), c1, c2, tip], 38 if long_ else 30, sty['fur'], 6, curve=True)
    if sty.get('stripes'):
        ellipse(ctx, tip[0], tip[1], 14, 14)
        ctx.set_source_rgba(*sty['dark'])
        ctx.fill()
    # ---- body
    body_col = sty['fur']
    if long_:
        fluffy(ctx, 0, 215, 112, 138, bumps=16, amp=0.06)
    else:
        ellipse(ctx, 0, 215, 104, 134)
    fill_stroke(ctx, body_col, 6)
    if sty.get('hoodie'):
        ctx.save()
        ellipse(ctx, 0, 215, 101, 131)
        ctx.clip()
        ctx.rectangle(-130, 95, 260, 300)
        ctx.set_source_rgba(*sty['hoodie'])
        ctx.fill()
        rrect(ctx, -50, 250, 100, 55, 14)
        ctx.set_source_rgba(0.12, 0.17, 0.33, 1)
        ctx.fill()
        ctx.restore()
        ctx.set_source_rgb(1, 1, 1)
        ctx.set_line_width(5)
        ctx.move_to(-18, 105); ctx.line_to(-22, 165); ctx.stroke()
        ctx.move_to(18, 105); ctx.line_to(22, 165); ctx.stroke()
    else:
        ellipse(ctx, 0, 230, 58, 88)
        ctx.set_source_rgba(*sty['belly'])
        ctx.fill()
    if sty.get('stripes') and not sty.get('hoodie'):
        ctx.set_source_rgba(*sty['dark'])
        ctx.set_line_width(10)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        for s in (-1, 1):
            for k in range(3):
                ctx.arc(s * 60, 170 + k * 45, 40, (0.85 if s < 0 else 0.0) * PI + (0 if s < 0 else -0.15),
                        (1.15 if s < 0 else 0.15) * PI)
                ctx.stroke()
    # haunches + feet
    for s in (-1, 1):
        ellipse(ctx, s * 82, 300, 44, 46)
        fill_stroke(ctx, sty['fur'], 6)
    for s in (-1, 1):
        ellipse(ctx, s * 95, 342, 30, 14)
        fill_stroke(ctx, sty['fur'], 5)
    # ---- head
    ctx.save()
    hdx, hdy = st.get('head_off', (0, 0))
    ctx.translate(hdx, hdy)
    ctx.rotate(st.get('tilt', 0.0))
    if charpacks.cats_enabled() and charpacks.draw_cat_head(ctx, sty, st, t, draw_mouth):
        _head_accessories(ctx, sty, st)
        ctx.restore()  # head
        _neck_accessories(ctx, sty, st)
        ctx.restore()
        return
    for s in (-1, 1):
        draw_ear(ctx, s, sty, st.get('ear_flick', 0.0) if s > 0 else 0.0)
    if long_:
        fluffy(ctx, 0, 0, 126, 106, bumps=18, amp=0.07)
    else:
        ellipse(ctx, 0, 0, 116, 100)
    fill_stroke(ctx, sty['fur'], 6)
    if long_:
        for s in (-1, 1):
            ctx.move_to(s * 118, 20); ctx.line_to(s * 140, 30); ctx.line_to(s * 120, 40)
            ctx.line_to(s * 138, 55); ctx.line_to(s * 108, 60)
            ctx.close_path()
            ctx.set_source_rgba(*sty['fur']); ctx.fill_preserve()
            ctx.set_source_rgb(*OUT); ctx.set_line_width(5); ctx.stroke()
    if sty.get('stripes'):
        ctx.set_source_rgba(*sty['dark'])
        ctx.set_line_width(11)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        for dx in (-30, 0, 30):
            ctx.move_to(dx * 1.0, -96); ctx.line_to(dx * 0.75, -70); ctx.stroke()
        for s in (-1, 1):
            ctx.move_to(s * 112, 0); ctx.line_to(s * 90, 4); ctx.stroke()
            ctx.move_to(s * 108, 22); ctx.line_to(s * 88, 22); ctx.stroke()
    muz = sty.get('muzzle', sty['belly'])
    for s in (-1, 1):
        ellipse(ctx, s * 24, 36, 34, 26)
        ctx.set_source_rgba(*muz)
        ctx.fill()
    if sty.get('muzzle'):
        ctx.move_to(0, -40); ctx.line_to(-30, 30); ctx.line_to(30, 30); ctx.close_path()
        ctx.set_source_rgba(*muz); ctx.fill()
    if sty.get('blush') or st.get('blush'):
        for s in (-1, 1):
            ellipse(ctx, s * 72, 32, 20, 12)
            ctx.set_source_rgba(1, 0.45, 0.6, 0.45)
            ctx.fill()
    for s in (-1, 1):
        draw_eye(ctx, s * 46, -14, st, sty, s)
    # nose
    ctx.move_to(-12, 14); ctx.line_to(12, 14); ctx.line_to(0, 27); ctx.close_path()
    fill_stroke(ctx, hx('FF8FA3'), 4)
    amp = st.get('talk', 0.0)
    draw_mouth(ctx, 'talk' if amp > 0.06 else st.get('mouth', 'neutral'), sty, t, amp)
    if st.get('tear'):
        for s_ in (-1, 1):
            for k in range(3):
                ph = (t * 1.6 + k / 3) % 1.0
                ellipse(ctx, s_ * (62 + 10 * ph), 20 + ph * 160, 9, 13)
                ctx.set_source_rgba(0.45, 0.75, 1, 0.9 * (1 - ph)); ctx.fill()
    if st.get('scarf'):
        rrect(ctx, -135, -50, 270, 66, 22)
        fill_stroke(ctx, hx('B05CFF'), 5)
    # whiskers
    ctx.set_source_rgba(*OUT, 0.8) if False else ctx.set_source_rgba(OUT[0], OUT[1], OUT[2], 0.75)
    ctx.set_line_width(3)
    for s in (-1, 1):
        for k in (-1, 0, 1):
            ctx.move_to(s * 58, 36 + k * 9)
            ctx.line_to(s * 140, 30 + k * 20)
            ctx.stroke()
    draw_brows(ctx, st.get('brows'))
    _head_accessories(ctx, sty, st)
    ctx.restore()  # head
    _neck_accessories(ctx, sty, st)
    ctx.restore()


def _head_accessories(ctx, sty, st):
    """Glasses, caps, bows... drawn in head space (vector or sprite head)."""
    if sty.get('glasses'):
        for s in (-1, 1):
            ellipse(ctx, s * 46, -14, 40, 40)
            ctx.set_source_rgba(0.75, 0.88, 1, 0.18 + st.get('glow', 0) * 0.25)
            ctx.fill_preserve()
            ctx.set_source_rgb(0.08, 0.08, 0.1)
            ctx.set_line_width(8)
            ctx.stroke()
        ctx.move_to(-8, -18); ctx.curve_to(-4, -26, 4, -26, 8, -18); ctx.stroke()
        ctx.move_to(-86, -18); ctx.line_to(-112, -26); ctx.stroke()
        ctx.move_to(86, -18); ctx.line_to(112, -26); ctx.stroke()
        g = st.get('glint', None)
        if g is not None and 0 <= g <= 1:
            for s in (-1, 1):
                ctx.save()
                ellipse(ctx, s * 46, -14, 36, 36)
                ctx.clip()
                gx = s * 46 - 60 + 120 * g
                ctx.move_to(gx - 10, -60); ctx.line_to(gx + 12, -60)
                ctx.line_to(gx - 8, 40); ctx.line_to(gx - 30, 40); ctx.close_path()
                ctx.set_source_rgba(1, 1, 1, 0.85)
                ctx.fill()
                ctx.restore()
            sparkle(ctx, 46 + 30, -44, 34 * math.sin(PI * g) + 1)
    if sty.get('readglasses'):
        for s_ in (-1, 1):
            rrect(ctx, s_ * 46 - 34, -36, 68, 44, 12)
            ctx.set_source_rgb(0.5, 0.2, 0.5); ctx.set_line_width(6); ctx.stroke()
    if sty.get('curlers'):
        for cx_, cy_ in ((-60, -95), (-20, -108), (20, -108), (60, -95)):
            rrect(ctx, cx_ - 16, cy_ - 22, 32, 30, 10)
            fill_stroke(ctx, hx('FF8FB8'), 4)
    if sty.get('sunglasses') and not st.get('no_sunglasses'):
        for s in (-1, 1):
            rrect(ctx, s * 46 - 38, -40, 76, 50, 18)
            fill_stroke(ctx, (0.05, 0.05, 0.07, 1), 5)
            ctx.move_to(s * 46 - 20, -30); ctx.line_to(s * 46 - 5, -30)
            ctx.set_source_rgba(1, 1, 1, 0.6); ctx.set_line_width(5); ctx.stroke()
        ctx.move_to(-8, -20); ctx.line_to(8, -20)
        ctx.set_source_rgb(0.05, 0.05, 0.07); ctx.set_line_width(7); ctx.stroke()
    if sty.get('bow'):
        ctx.save()
        ctx.translate(-78, -88)
        ctx.rotate(-0.4)
        for s in (-1, 1):
            ctx.move_to(0, 0); ctx.line_to(s * 42, -26); ctx.line_to(s * 42, 26); ctx.close_path()
            fill_stroke(ctx, sty['bow'], 5)
        ellipse(ctx, 0, 0, 13, 13)
        fill_stroke(ctx, sty['bow'], 5)
        ctx.restore()
    if sty.get('cap'):
        ctx.save()
        ctx.translate(0, -62)
        ctx.rotate(-0.15)
        ctx.arc(0, 10, 105, PI, 2 * PI)
        ctx.close_path()
        fill_stroke(ctx, sty['cap'], 6)
        ctx.move_to(60, 8); ctx.curve_to(120, 0, 175, 10, 190, 30); ctx.line_to(60, 30); ctx.close_path()
        fill_stroke(ctx, sty['cap'], 6)
        ellipse(ctx, 0, -92, 12, 10)
        fill_stroke(ctx, (1, 1, 1, 1), 4)
        ctx.restore()


def _neck_accessories(ctx, sty, st):
    """Pearls, bandana, bow tie, chain and the arms."""
    if sty.get('pearls'):
        for k in range(9):
            a = PI * (0.2 + 0.6 * k / 8)
            ellipse(ctx, 70 * math.cos(a), 70 + 26 * math.sin(a), 9, 9)
            fill_stroke(ctx, (1, 0.98, 0.92, 1), 3)
    if sty.get('bandana'):
        ctx.move_to(-75, 80); ctx.line_to(75, 80); ctx.line_to(0, 160); ctx.close_path()
        fill_stroke(ctx, sty['bandana'], 5)
        for k in range(3):
            ellipse(ctx, -20 + k * 20, 100 + (k % 2) * 12, 5, 5)
            ctx.set_source_rgb(1, 1, 1); ctx.fill()
    if sty.get('bowtie'):
        for s_ in (-1, 1):
            ctx.move_to(0, 100); ctx.line_to(s_ * 45, 78); ctx.line_to(s_ * 45, 122); ctx.close_path()
            fill_stroke(ctx, sty['bowtie'], 5)
        ellipse(ctx, 0, 100, 11, 11); fill_stroke(ctx, sty['bowtie'], 4)
    if sty.get('chain'):
        ctx.arc(0, 50, 75, 0.2 * PI, 0.8 * PI)
        ctx.set_source_rgb(0.97, 0.78, 0.2); ctx.set_line_width(9); ctx.stroke()
        ellipse(ctx, 0, 132, 15, 15)
        fill_stroke(ctx, (0.97, 0.78, 0.2, 1), 4)
    _arms(ctx, sty, st)


def _arms(ctx, sty, st):
    arms = st.get('arms')
    if arms is None:
        arms = [(-40, 330), (40, 330)]
    sleeve = sty.get('hoodie', sty['fur'])
    for i, (px, py) in enumerate(arms):
        s = -1 if i == 0 else 1
        sh = (s * 55, 150)
        thick_line(ctx, [sh, (px, py)], 40, sleeve, 6)
        ellipse(ctx, px, py, 26, 22)
        fill_stroke(ctx, sty['fur'], 5)


def cat(ctx, name, x, y, scale, st, t=0.0, flip=False, rot=0.0):
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(rot)
    ctx.scale(-scale if flip else scale, scale)
    draw_cat(ctx, name, st, t)
    ctx.restore()


# ---------------------------------------------------------------- effects
def music_note(ctx, x, y, s, a=1.0):
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(s, s)
    ellipse(ctx, 0, 0, 12, 9)
    ctx.set_source_rgba(*OUT, a) if False else ctx.set_source_rgba(OUT[0], OUT[1], OUT[2], a)
    ctx.fill()
    ctx.rectangle(9, -45, 5, 45)
    ctx.fill()
    ctx.move_to(14, -45); ctx.curve_to(30, -38, 30, -25, 22, -16)
    ctx.set_line_width(5); ctx.stroke()
    ctx.restore()


def puff(ctx, x, y, r, a=1.0, col=(1, 1, 1)):
    for dx, dy, rr in ((0, 0, 1), (-0.7, 0.2, 0.7), (0.7, 0.25, 0.75), (0.2, -0.5, 0.6)):
        ellipse(ctx, x + dx * r, y + dy * r, rr * r, rr * r)
        ctx.set_source_rgba(*col, a)
        ctx.fill()


def anger_mark(ctx, x, y, s, a=1.0):
    if s < 0.01:
        return
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(s, s)
    ctx.set_source_rgba(0.9, 0.1, 0.15, a)
    ctx.set_line_width(9)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    for ang in (0, PI / 2, PI, 1.5 * PI):
        ctx.save()
        ctx.rotate(ang)
        ctx.move_to(10, -28); ctx.curve_to(10, -10, 10, -10, 28, -10)
        ctx.stroke()
        ctx.restore()
    ctx.restore()


def lightbulb(ctx, x, y, s, a=1.0, glow=1.0):
    if s < 0.01:
        return
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(s, s)
    g = cairo.RadialGradient(0, -10, 5, 0, -10, 110)
    g.add_color_stop_rgba(0, 1, 0.95, 0.5, 0.7 * glow * a)
    g.add_color_stop_rgba(1, 1, 0.95, 0.5, 0)
    ctx.set_source(g)
    ctx.arc(0, -10, 110, 0, 2 * PI)
    ctx.fill()
    ctx.arc(0, -20, 40, 0.75 * PI, 0.25 * PI)
    ctx.line_to(15, 30); ctx.line_to(-15, 30); ctx.close_path()
    ctx.set_source_rgba(1, 0.92, 0.3, a); ctx.fill_preserve()
    ctx.set_source_rgba(OUT[0], OUT[1], OUT[2], a); ctx.set_line_width(6); ctx.stroke()
    rrect(ctx, -17, 30, 34, 22, 5)
    ctx.set_source_rgba(0.6, 0.6, 0.65, a); ctx.fill_preserve()
    ctx.set_source_rgba(OUT[0], OUT[1], OUT[2], a); ctx.stroke()
    ctx.set_line_width(6)
    for k in range(7):
        ang = PI + k * PI / 6
        ctx.move_to(60 * math.cos(ang), -20 + 60 * math.sin(ang))
        ctx.line_to(85 * math.cos(ang), -20 + 85 * math.sin(ang))
        ctx.set_source_rgba(1, 0.8, 0.1, a); ctx.stroke()
    ctx.restore()


def speed_lines(ctx, cx, cy, t, n=40, r0=420, r1=1400, col=(1, 1, 1), a=0.6, seed=1):
    rnd = random.Random(seed + int(t * 12))
    for i in range(n):
        ang = rnd.random() * 2 * PI
        w = rnd.uniform(0.004, 0.012)
        rs = r0 + rnd.random() * 120
        ctx.move_to(cx + rs * math.cos(ang), cy + rs * math.sin(ang))
        ctx.line_to(cx + r1 * math.cos(ang - w), cy + r1 * math.sin(ang - w))
        ctx.line_to(cx + r1 * math.cos(ang + w), cy + r1 * math.sin(ang + w))
        ctx.close_path()
        ctx.set_source_rgba(*col, a)
        ctx.fill()


def vignette(ctx, a=0.5, col=(0, 0, 0), W=1080, H=1920):
    g = cairo.RadialGradient(W / 2, H / 2, H * 0.25, W / 2, H / 2, H * 0.75)
    g.add_color_stop_rgba(0, *col, 0)
    g.add_color_stop_rgba(1, *col, a)
    ctx.set_source(g)
    ctx.paint()


def text(ctx, s, x, y, size, col=(1, 1, 1), stroke=OUT, lw=10, font='Baloo 2', align='c', a=1.0):
    if size < 1 or a <= 0:
        return
    ctx.select_font_face(font, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size)
    xb, yb, w, h, xa, ya = ctx.text_extents(s)
    if align == 'c':
        x -= w / 2 + xb
    ctx.move_to(x, y)
    ctx.text_path(s)
    if lw:
        ctx.set_source_rgba(*stroke, a)
        ctx.set_line_width(lw)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.stroke_preserve()
    ctx.set_source_rgba(*col, a)
    ctx.fill()
