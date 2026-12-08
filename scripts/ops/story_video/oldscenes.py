"""Shot-by-shot animation of the cats short. frame(t) -> cairo surface (1080x1920)."""
import cairo, math, os, random, sys
_ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

from catlib import *

W, H = 1080, 1920
SH = (720, 900)          # Sheru seated head pos (room world)
SH_STAND = (600, 740)
MI_DESK = (380, 1016)    # Mishti on desk
MI_SILL = (270, 788)
MI_S = 0.85
SILL_S = 0.62

TXT_HI = cairo.ImageSurface.create_from_png(_ASSETS + '/txt_hi.png')
TXT_EN = cairo.ImageSurface.create_from_png(_ASSETS + '/txt_en.png')



def blink(t, seed=0.0, period=3.3):
    p = (t + seed) % (period + seed * 0.3)
    return 1.0 if p < 0.11 else 0.0


def cam(ctx, cx, cy, z, rot=0.0, shake=0.0, t=0.0):
    z = max(z, 1.0)
    hw, hh = 540 / z, 960 / z
    cx = clamp(cx, hw, W - hw)
    cy = clamp(cy, hh, H - hh)
    if shake:
        cx += shake * math.sin(t * 91) * 14 / z
        cy += shake * math.cos(t * 77) * 14 / z
    ctx.translate(540, 960)
    ctx.scale(z, z)
    ctx.rotate(rot)
    ctx.translate(-cx, -cy)


# ------------------------------------------------------------------ room set
def room_bg(ctx, t, win_open=1.0, curtain=0.0, rays=0.0, ray_c=(720, 900), night=False):
    g = cairo.LinearGradient(0, 0, 0, H)
    g.add_color_stop_rgb(0, *hx('FFE1BE')[:3])
    g.add_color_stop_rgb(1, *hx('F9C394')[:3])
    ctx.set_source(g)
    ctx.paint()
    ctx.set_source_rgba(1, 1, 1, 0.25)
    for i in range(0, 12):
        for j in range(0, 16):
            ellipse(ctx, 45 + i * 90 + (j % 2) * 45, 40 + j * 90, 9, 9)
            ctx.fill()
    if rays > 0:
        ctx.save()
        ctx.translate(*ray_c)
        ctx.rotate(t * 0.35)
        for k in range(16):
            ctx.move_to(0, 0)
            ctx.arc(0, 0, 2000, k * 2 * PI / 16, k * 2 * PI / 16 + PI / 16)
            ctx.close_path()
            ctx.set_source_rgba(1, 0.85, 0.25, 0.55 * rays)
            ctx.fill()
        ctx.restore()
    # shelf + plant + frame (right wall)
    rrect(ctx, 840, 300, 170, 140, 10)
    fill_stroke(ctx, hx('FFF6E6'), 6)
    ctx.save(); ctx.translate(925, 370); ctx.scale(1.3, 1.3)
    ctx.move_to(-40, 0); ctx.curve_to(-10, -30, 20, -30, 35, 0); ctx.curve_to(20, 30, -10, 30, -40, 0)
    ctx.move_to(35, 0); ctx.line_to(55, -18); ctx.line_to(55, 18); ctx.close_path()
    fill_stroke(ctx, hx('6FB7E8'), 4)
    ctx.restore()
    ctx.rectangle(820, 610, 220, 22)
    fill_stroke(ctx, hx('B9774A'), 5)
    rrect(ctx, 870, 530, 70, 80, 10)
    fill_stroke(ctx, hx('E0734E'), 5)
    for k in range(5):
        ctx.save(); ctx.translate(905, 530); ctx.rotate(-1.0 + k * 0.5)
        ellipse(ctx, 0, -50, 16, 42)
        fill_stroke(ctx, hx('5DBB63'), 4)
        ctx.restore()
    # window
    x0, y0, x1, y1 = 60, 400, 480, 1000
    sky = cairo.LinearGradient(0, y0, 0, y1)
    if night:
        sky.add_color_stop_rgb(0, *hx('141B3D')[:3])
        sky.add_color_stop_rgb(1, *hx('3A3F7A')[:3])
    else:
        sky.add_color_stop_rgb(0, *hx('FF9E6B')[:3])
        sky.add_color_stop_rgb(0.6, *hx('FFD58A')[:3])
        sky.add_color_stop_rgb(1, *hx('FFE7B5')[:3])
    ctx.rectangle(x0, y0, x1 - x0, y1 - y0)
    ctx.set_source(sky)
    ctx.fill()
    ctx.save()
    ctx.rectangle(x0, y0, x1 - x0, y1 - y0)
    ctx.clip()
    ellipse(ctx, 380, 640 if not night else 520, 70 if not night else 50, 70 if not night else 50)
    ctx.set_source_rgba(1, 0.97, 0.75, 1)
    ctx.fill()
    if night:
        for k in range(14):
            sparkle(ctx, 80 + (k * 137) % 400, 420 + (k * 89) % 300, 8 + 4 * math.sin(t * 3 + k), 0.9)
    for bx, bw, bh in ((40, 120, 260), (150, 90, 330), (230, 130, 220), (350, 110, 300), (440, 90, 250)):
        ctx.rectangle(bx, y1 - bh, bw, bh)
        ctx.set_source_rgba(*((0.16, 0.14, 0.3, 1) if night else (0.62, 0.42, 0.6, 0.85)))
        ctx.fill()
        for wy in range(int(y1 - bh + 25), y1 - 20, 45):
            for wx in range(bx + 15, bx + bw - 15, 30):
                ctx.rectangle(wx, wy, 12, 18)
                ctx.set_source_rgba(1, 0.9, 0.55, 0.8)
                ctx.fill()
    ctx.restore()
    # panes
    half = (x1 - x0) / 2
    pw = lerp(18, half, 1 - win_open)
    for side in (0, 1):
        if side == 0:
            px = x0
        else:
            px = x1 - pw
        ctx.rectangle(px, y0, pw, y1 - y0)
        ctx.set_source_rgba(0.75, 0.9, 1, 0.35)
        ctx.fill_preserve()
        ctx.set_source_rgb(*hx('A86B3C')[:3])
        ctx.set_line_width(14)
        ctx.stroke()
        if pw > 60:
            ctx.set_source_rgba(1, 1, 1, 0.55)
            ctx.set_line_width(10)
            ctx.move_to(px + pw * 0.25, y0 + 80); ctx.line_to(px + pw * 0.6, y0 + 30); ctx.stroke()
            ctx.move_to(px + pw * 0.2, y0 + 170); ctx.line_to(px + pw * 0.75, y0 + 60); ctx.stroke()
    ctx.rectangle(x0, y0, x1 - x0, y1 - y0)
    ctx.set_source_rgb(*hx('A86B3C')[:3])
    ctx.set_line_width(26)
    ctx.stroke()
    ctx.rectangle(x0 - 25, y1 - 6, x1 - x0 + 50, 34)
    fill_stroke(ctx, hx('C98B5A'), 6)
    # curtains
    ctx.rectangle(20, 360, 500, 16)
    fill_stroke(ctx, hx('7A4A2A'), 4)
    cw = lerp(80, 245, curtain)
    for side in (-1, 1):
        if side < 0:
            xa, xb = 10, 10 + cw
        else:
            xa, xb = 530 - cw, 530
        ctx.move_to(xa, 370); ctx.line_to(xb, 370)
        ctx.curve_to(xb + side * 0 - 10 * side, 700, xb + 10 * side, 900, xb, 1040)
        ctx.line_to(xa, 1040)
        ctx.close_path()
        fill_stroke(ctx, hx('E8708C'), 6)
        ctx.set_source_rgba(0.75, 0.3, 0.42, 0.6)
        ctx.set_line_width(5)
        n = 4
        for k in range(1, n):
            fx = lerp(xa, xb, k / n)
            ctx.move_to(fx, 380); ctx.line_to(fx, 1030); ctx.stroke()


def desk(ctx, t, steam=True):
    ctx.rectangle(-600, 1290, 2300, 56)
    fill_stroke(ctx, hx('C2834F'), 6)
    ctx.rectangle(-600, 1346, 2300, 700)
    fill_stroke(ctx, hx('93593A'), 6)
    rrect(ctx, 120, 1420, 380, 170, 14)
    fill_stroke(ctx, hx('A8693F'), 5)
    rrect(ctx, 600, 1420, 380, 170, 14)
    fill_stroke(ctx, hx('A8693F'), 5)
    for x in (310, 790):
        rrect(ctx, x - 40, 1495, 80, 18, 9)
        fill_stroke(ctx, hx('F2C14E'), 4)
    # mug
    rrect(ctx, 930, 1190, 90, 105, 14)
    fill_stroke(ctx, hx('FFFFFF'), 6)
    ctx.arc(1022, 1240, 24, -PI / 2, PI / 2)
    ctx.set_line_width(12); ctx.set_source_rgb(*OUT); ctx.stroke()
    heart(ctx, 975, 1245, 40)
    if steam:
        ctx.set_line_width(6)
        for k in range(3):
            ph = t * 2 + k
            ctx.move_to(950 + k * 25, 1175)
            ctx.curve_to(940 + k * 25 + 15 * math.sin(ph), 1140, 965 + k * 25 - 15 * math.sin(ph), 1110,
                         950 + k * 25, 1080)
            ctx.set_source_rgba(1, 1, 1, 0.6)
            ctx.stroke()
    # paper stack
    for k in range(4):
        ctx.save(); ctx.translate(130, 1270 - k * 9); ctx.rotate(0.02 * (k % 2 * 2 - 1))
        ctx.rectangle(0, 0, 150, 12)
        fill_stroke(ctx, hx('FFFFFF'), 4)
        ctx.restore()


def laptop(ctx, t, glow=1.0):
    if glow > 0:
        gr = cairo.RadialGradient(720, 1100, 40, 720, 1000, 330)
        gr.add_color_stop_rgba(0, 0.6, 0.8, 1, 0.28 * glow)
        gr.add_color_stop_rgba(1, 0.6, 0.8, 1, 0)
        ctx.set_source(gr)
        ctx.arc(720, 1050, 330, 0, 2 * PI)
        ctx.fill()
    rrect(ctx, 560, 1065, 320, 228, 18)
    fill_stroke(ctx, hx('C9D2DC'), 7)
    ctx.save(); ctx.translate(720, 1175); ctx.scale(1.1, 1.1)
    ctx.move_to(-45, 0); ctx.curve_to(-15, -32, 20, -32, 38, 0); ctx.curve_to(20, 32, -15, 32, -45, 0)
    ctx.move_to(38, 0); ctx.line_to(62, -22); ctx.line_to(62, 22); ctx.close_path()
    fill_stroke(ctx, hx('FF9A3D'), 5)
    ellipse(ctx, -18, -6, 6, 6); ctx.set_source_rgb(*OUT); ctx.fill()
    ctx.restore()
    rrect(ctx, 535, 1282, 370, 22, 10)
    fill_stroke(ctx, hx('9AA4B0'), 6)


def typing_arms(t, speed=1.0):
    return [(-62 + 9 * math.sin(t * 31 * speed), 205 + 6 * math.sin(t * 43 * speed)),
            (62 + 9 * math.sin(t * 37 * speed + 1), 205 + 6 * math.cos(t * 41 * speed))]


def sheru_state(t, **kw):
    st = dict(eyes='open', mouth='flat', brows='flat', look=(0, 0.5), glow=1.0,
              blink=blink(t, 0.4), tail=1.2, tail_len=10)
    st.update(kw)
    return st


def mishti_state(t, **kw):
    st = dict(eyes='open', mouth='smile', brows='none', look=(0.6, 0), blink=blink(t, 1.7, 2.7),
              tail=0.9 + 0.15 * math.sin(t * 3), tail_len=200)
    st.update(kw)
    return st


def to_local(world, head, scale=1.0):
    return ((world[0] - head[0]) / scale, (world[1] - head[1]) / scale)


# ------------------------------------------------------------------ lane set
LANE_CATS = [  # name, x, scale, from_side, arrive_time, y_off
    ('tux', 95, 0.72, -1, 28.3, 0),
    ('fluffy', 285, 0.92, -1, 28.9, 0),
    ('ginger', 690, 0.62, 1, 29.3, 60),
    ('grey', 830, 0.75, 1, 28.0, 0),
    ('black', 990, 0.72, 1, 28.6, 0),
]


def lane_bg(ctx, t):
    g = cairo.LinearGradient(0, 0, 0, 300)
    g.add_color_stop_rgb(0, *hx('FF9E6B')[:3])
    g.add_color_stop_rgb(1, *hx('FFD58A')[:3])
    ctx.set_source(g)
    ctx.paint()
    ctx.rectangle(-100, 140, W + 200, 1400)
    fill_stroke(ctx, hx('F3D7A4'), 6)
    ctx.set_source_rgba(0.75, 0.55, 0.35, 0.35)
    ctx.set_line_width(4)
    for j, y in enumerate(range(180, 1500, 60)):
        ctx.move_to(-100, y); ctx.line_to(W + 100, y); ctx.stroke()
        off = 60 if j % 2 else 0
        for x in range(-100 + off, W + 100, 120):
            ctx.move_to(x, y); ctx.line_to(x, y + 60); ctx.stroke()
    # window with warm interior
    ctx.rectangle(370, 360, 340, 410)
    ctx.set_source_rgb(*hx('7C4B33')[:3])
    ctx.fill()
    gr = cairo.RadialGradient(540, 480, 10, 540, 520, 260)
    gr.add_color_stop_rgba(0, 1, 0.85, 0.5, 0.8)
    gr.add_color_stop_rgba(1, 1, 0.85, 0.5, 0)
    ctx.set_source(gr)
    ctx.rectangle(370, 360, 340, 410)
    ctx.fill()
    ctx.rectangle(370, 360, 340, 410)
    ctx.set_source_rgb(*hx('A86B3C')[:3]); ctx.set_line_width(24); ctx.stroke()
    # lamp post
    ctx.rectangle(1000, 600, 22, 1000)
    fill_stroke(ctx, hx('3E4A5C'), 5)
    rrect(ctx, 975, 540, 72, 80, 12)
    fill_stroke(ctx, hx('FFE38A'), 5)
    # ground
    ctx.rectangle(-100, 1500, W + 200, 600)
    fill_stroke(ctx, hx('9AA0B4'), 6)
    rnd = random.Random(3)
    for k in range(70):
        x, y = rnd.uniform(0, W), rnd.uniform(1540, 1920)
        ellipse(ctx, x, y, rnd.uniform(25, 45), rnd.uniform(10, 16))
        ctx.set_source_rgba(0.5, 0.52, 0.62, 0.35)
        ctx.fill()
    ctx.rectangle(-100, 1490, W + 200, 22)
    fill_stroke(ctx, hx('C7CBD8'), 5)
    # plants
    for x in (40, 1050):
        rrect(ctx, x - 45, 1400, 90, 100, 12)
        fill_stroke(ctx, hx('E0734E'), 5)
        for k in range(5):
            ctx.save(); ctx.translate(x, 1400); ctx.rotate(-1.0 + k * 0.5 + 0.05 * math.sin(t * 2 + k))
            ellipse(ctx, 0, -55, 18, 48)
            fill_stroke(ctx, hx('5DBB63'), 4)
            ctx.restore()


def lane_window_front(ctx):
    ctx.rectangle(345, 760, 390, 34)
    fill_stroke(ctx, hx('C98B5A'), 6)
    ctx.rectangle(345, 760, 390, 80)
    ctx.set_source_rgba(0, 0, 0, 0)


def cushions(ctx, t, squash=0.0):
    ctx.save()
    ctx.translate(520, 1800)
    ctx.scale(1 + 0.08 * squash, 1 - 0.12 * squash)
    # basket
    rrect(ctx, -170, -150, 340, 150, 30)
    fill_stroke(ctx, hx('D9A066'), 6)
    ctx.set_source_rgba(0.6, 0.38, 0.2, 0.6); ctx.set_line_width(5)
    for k in range(-150, 170, 30):
        ctx.move_to(k, -140); ctx.line_to(k + 15, -10); ctx.stroke()
    for (cx, cy, rx, ry, col, rot) in ((-90, -170, 120, 60, 'FF8FB1', -0.15), (90, -175, 120, 60, '7FC8F8', 0.12),
                                       (0, -230, 130, 62, 'FFD25E', 0.03)):
        ctx.save(); ctx.translate(cx, cy); ctx.rotate(rot)
        rrect(ctx, -rx, -ry, 2 * rx, 2 * ry, 45)
        fill_stroke(ctx, hx(col), 6)
        ctx.set_source_rgba(1, 1, 1, 0.4); ctx.set_line_width(5)
        ctx.move_to(-rx + 30, -ry + 25); ctx.line_to(-rx + 70, -ry + 18); ctx.stroke()
        ctx.restore()
    ctx.restore()


def lane_cat_pos(name, x, s, side, arr, yoff, t):
    run_start = arr - 1.2
    if t < run_start:
        return None
    p = seg(t, run_start, arr, lambda u: 1 - (1 - u) ** 2)
    sx = x - side * 1400 if True else x
    sx = x + side * 900
    cx = lerp(sx, x, p)
    bob = -abs(math.sin(t * 22)) * 30 * (1 - seg(t, arr - 0.1, arr))
    lean = -side * 0.18 * seg(t, arr - 0.25, arr) * (1 - seg(t, arr + 0.15, arr + 0.5))
    return cx, 1800 + yoff - 342 * s + bob, lean


def street_cats(ctx, t, mode='stare'):
    for (name, x, s, side, arr, yoff) in LANE_CATS:
        pos = lane_cat_pos(name, x, s, side, arr, yoff, t)
        if pos is None:
            continue
        cx, cy, lean = pos
        arrived = t >= arr + 0.3
        st = dict(look=(0, -1), tail=0.9 + 0.3 * math.sin(t * 6 + x), tail_len=170)
        if mode == 'stare':
            st.update(eyes='heart' if arrived else 'wide', mouth='open' if arrived else 'o',
                      blush=True)
            if arrived:
                cy += 6 * math.sin(t * 5 + x)
        elif mode == 'cheer':
            st.update(eyes='heart', mouth='open', blush=True,
                      arms=[(-110, -40 + 25 * math.sin(t * 14 + x)), (110, -40 + 25 * math.cos(t * 14 + x))])
            cy -= abs(math.sin(t * 7 + x)) * 25
        if name == 'fluffy' and mode == 'cheer':
            st.update(eyes='happy', mouth='giggle')
        cat(ctx, name, cx, cy, s, st, t, flip=(side > 0), rot=lean)
        if not arrived and t > arr - 0.15:
            a = 1 - seg(t, arr, arr + 0.5)
            puff(ctx, cx + side * 90, 1800 + yoff - 10, 45 * s + 30 * seg(t, arr - 0.15, arr + 0.5), 0.8 * a)


# ------------------------------------------------------------------ money
def make_note():
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 220, 110)
    c = cairo.Context(s)
    rrect(c, 4, 4, 212, 102, 10)
    fill_stroke(c, hx('8FD694'), 5, hx('2E7D32')[:3])
    rrect(c, 16, 16, 188, 78, 6)
    c.set_source_rgba(*hx('2E7D32', 0.6)); c.set_line_width(3); c.stroke()
    ellipse(c, 110, 55, 30, 30)
    fill_stroke(c, hx('C8EFC9'), 3, hx('2E7D32')[:3])
    text(c, '₹', 110, 74, 50, col=hx('1B5E20')[:3], lw=0)
    for x in (38, 182):
        sparkle(c, x, 55, 14, 0.9, (0.18, 0.49, 0.2))
    return s


NOTE = make_note()
_rnd = random.Random(11)
NOTES = [dict(x=_rnd.uniform(-60, W + 60), delay=_rnd.uniform(0, 5.5), spd=_rnd.uniform(260, 420),
              sw=_rnd.uniform(30, 90), ph=_rnd.uniform(0, 6.3), rot=_rnd.uniform(-1, 1),
              sc=_rnd.uniform(0.8, 1.35), flip=_rnd.uniform(2, 5), coin=_rnd.random() < 0.18)
         for _ in range(55)]


def money_rain(ctx, tl):
    for n in NOTES:
        tt = tl - n['delay']
        if tt < 0:
            continue
        y = -120 + tt * n['spd']
        if y > H + 150:
            continue
        x = n['x'] + n['sw'] * math.sin(tt * 2.2 + n['ph'])
        ctx.save()
        ctx.translate(x, y)
        if n['coin']:
            ctx.scale(abs(math.cos(tt * n['flip'])) * 0.9 + 0.1, 1)
            ellipse(ctx, 0, 0, 38, 38)
            fill_stroke(ctx, hx('FFC93C'), 5, hx('A86E00')[:3])
            text(ctx, '₹', 0, 18, 46, col=hx('A86E00')[:3], lw=0)
        else:
            ctx.rotate(n['rot'] + 0.5 * math.sin(tt * 2 + n['ph']))
            ctx.scale(n['sc'] * (0.35 + 0.65 * abs(math.cos(tt * n['flip'] * 0.5))), n['sc'])
            ctx.set_source_surface(NOTE, -110, -55)
            ctx.paint()
        ctx.restore()


def img_center(ctx, surf, x, y, scale, a=1.0):
    if abs(scale) < 0.01:
        return
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(scale, scale)
    ctx.set_source_surface(surf, -surf.get_width() / 2, -surf.get_height() / 2)
    ctx.paint_with_alpha(a)
    ctx.restore()


# ------------------------------------------------------------------ shots
def shot_room(ctx, t, camv, sheru_pos, sheru_st, mishti=None, win=1.0, curtain=0.0, glow=1.0,
              sheru_front=False, mishti_behind_laptop=False, rays=0.0, extra=None, shake=0.0):
    ctx.save()
    cam(ctx, *camv, shake=shake, t=t)
    room_bg(ctx, t, win, curtain, rays, sheru_pos)
    if mishti and mishti.get('behind'):
        cat(ctx, 'mishti', *mishti['pos'], mishti.get('s', MI_S), mishti['st'], t,
            flip=mishti.get('flip', False), rot=mishti.get('rot', 0))
    cat(ctx, 'sheru', *sheru_pos, 1.0, sheru_st, t)
    desk(ctx, t)
    laptop(ctx, t, glow)
    if mishti and not mishti.get('behind'):
        cat(ctx, 'mishti', *mishti['pos'], mishti.get('s', MI_S), mishti['st'], t,
            flip=mishti.get('flip', False), rot=mishti.get('rot', 0))
    if sheru_front:
        cat(ctx, 'sheru', *sheru_pos, 1.0, dict(sheru_st, only_arms=True), t)
    if extra:
        extra(ctx)
    ctx.restore()


def frame(t):
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    post = []

    # ---- 1. wide, push in, typing (0-4)
    if t < 4:
        p = seg(t, 0, 4)
        st = sheru_state(t, arms=typing_arms(t), head_off=(0, 3 * math.sin(t * 25)))
        shot_room(ctx, t, (lerp(540, 640, p), lerp(960, 1000, p), lerp(1.0, 1.18, p)), SH, st)
    # ---- 2. close-up typing (4-7)
    elif t < 7:
        tl = t - 4
        st = sheru_state(t, arms=typing_arms(t, 1.3), head_off=(0, 3 * math.sin(t * 25)), brows='angry',
                         eyes='open', look=(0.1 * math.sin(t * 3), 0.7))
        if 1.0 < tl < 1.6:
            st.update(eyes='wide', brows='raised', look=(0, 0.6))
        shot_room(ctx, t, (720, 960 - 20 * tl, 2.3 + 0.05 * tl), SH, st, glow=1.4)
        if 1.0 < tl < 1.8:
            def ex(c):
                pass
    # ---- 3. Mishti hops in, tail swish (7-11)
    elif t < 11:
        tl = t - 7
        hop = seg(tl, 0.2, 1.1, lambda u: u)
        mx = lerp(-200, MI_DESK[0], hop)
        my = lerp(1250, MI_DESK[1], hop) - math.sin(PI * hop) * 380
        land = seg(tl, 1.1, 1.25) * (1 - seg(tl, 1.25, 1.5))
        sw = math.sin((tl - 1.4) * 5.5) if tl > 1.4 else 0
        mst = mishti_state(t, eyes='open' if tl < 1.6 else 'half', mouth='smile', lid_tilt=0.0,
                           look=(1, 0.2), tail=0.25 + 0.35 * sw, tail_len=330 if tl > 1.3 else 200,
                           tail_wave=sw, squash=1 - 0.15 * land, blush=True)
        if tl > 1.6:
            mst['eyes'] = 'open'
            mst['brows'] = 'raised'
        st = sheru_state(t, arms=typing_arms(t), head_off=(0, 3 * math.sin(t * 25)))
        shot_room(ctx, t, (560, 1050, 1.35), SH, st, dict(pos=(mx, my), st=mst, rot=-0.5 * (1 - hop) if hop < 1 else 0))
        if tl > 1.6:
            post.append(('hearts_world', (560, 1050, 1.35), [(MI_DESK[0] + 60, MI_DESK[1] - 170, tl - 1.6)]))
    # ---- 4. Sheru pushes tail away (11-14)
    elif t < 14:
        tl = t - 11
        push = seg(tl, 0.7, 1.0) * (1 - seg(tl, 1.3, 1.7))
        tail_a = lerp(0.35 + 0.25 * math.sin(tl * 5), -0.6, seg(tl, 0.85, 1.05))
        mst = mishti_state(t, look=(1, 0.2), tail=tail_a, tail_len=330, tail_wave=0.3 * math.sin(tl * 5),
                           blush=True, mouth='smile')
        if tl > 1.1:
            mst.update(eyes='wide', mouth='o', brows='raised', blush=False)
        if tl > 2.0:
            mst.update(eyes='half', mouth='frown', brows='angry', look=(1, 0))
        arms = typing_arms(t)
        if push > 0:
            tgt = to_local((lerp(760, 620, seg(tl, 0.85, 1.1)), 1080), SH)
            arms = [arms[0], (lerp(arms[1][0], tgt[0], push), lerp(arms[1][1], tgt[1], push))]
        st = sheru_state(t, arms=arms, head_off=(0, 3 * math.sin(t * 25)), look=(0, 0.6))
        shot_room(ctx, t, (600, 1030, 1.5), SH, st, dict(pos=MI_DESK, st=mst), sheru_front=push > 0)
        if 1.1 < tl < 2.0:
            post.append(('mark_world', (600, 1030, 1.5), [(MI_DESK[0] + 90, MI_DESK[1] - 190, '!', tl - 1.1)]))
    # ---- 5. laptop screen insert, keyboard mash (14-18)
    elif t < 18:
        screen_insert(ctx, t, t - 14)
    # ---- 6. Sheru lifts her off, annoyed (18-21)
    elif t < 21:
        tl = t - 18
        lift = seg(tl, 0.5, 1.1)
        move = seg(tl, 1.1, 1.8)
        down = seg(tl, 1.8, 2.1)
        mx = lerp(720, MI_DESK[0], move)
        my = MI_DESK[1] - 120 * lift * (1 - down) - 40 * math.sin(PI * move)
        mst = mishti_state(t, eyes='happy' if tl < 0.5 else 'wide', mouth='grin' if tl < 0.5 else 'o',
                           brows='none' if tl < 0.5 else 'raised', look=(1, 0), tail=0.8, tail_len=200,
                           arms=[(-40, 330), (40, 330)] if lift == 0 else [(-60, 270), (60, 270)])
        if tl > 2.1:
            mst.update(eyes='wide', mouth='pout', brows='sad', look=(1, 0))
        body = (mx, my + 215 * MI_S)
        st = sheru_state(t, brows='angry', eyes='half', mouth='frown', look=(-0.6, 0.2),
                         arms=typing_arms(t) if tl < 0.35 else None, ear_flick=0.3 * seg(tl, 2.0, 2.15) *
                         (1 - seg(tl, 2.3, 2.5)))
        if tl >= 0.35:
            grab = seg(tl, 0.35, 0.5)
            if tl < 2.15:
                pl = to_local((body[0] - 95, body[1]), SH)
                pr = to_local((body[0] + 95, body[1]), SH)
                ta = typing_arms(t)
                st['arms'] = [(lerp(ta[0][0], pl[0], grab), lerp(ta[0][1], pl[1], grab)),
                              (lerp(ta[1][0], pr[0], grab), lerp(ta[1][1], pr[1], grab))]
            else:
                st['arms'] = [(-90, 140), (90, 140)] if tl < 2.6 else typing_arms(t)
        if tl < 1.1:
            st.update(eyes='open', brows='flat', mouth='flat')
        shot_room(ctx, t, (630, 1000, 1.45), SH, st, dict(pos=(mx, my), st=mst), sheru_front=True)
        if 2.1 < tl < 2.9:
            post.append(('huff', (630, 1000, 1.45), [(SH[0] + 20, SH[1] + 40, tl - 2.1)]))
        if tl > 1.2:
            post.append(('anger', (630, 1000, 1.45), [(SH[0] + 95, SH[1] - 120, tl - 1.2)]))
    # ---- 7. Mishti pouts, then gets an idea (21-24)
    elif t < 24:
        tl = t - 21
        idea = tl > 1.5
        mst = mishti_state(t, eyes='half' if not idea else 'smug', mouth='pout' if not idea else 'smug',
                           brows='sad' if not idea else 'angry', look=(1, 0) if not idea else (-0.6, -0.2),
                           arms=[(45, 200), (-45, 195)], tail=0.7 + 0.4 * math.sin(t * 4), tail_len=200,
                           lid_tilt=0.0)
        if 1.5 < tl < 1.75:
            mst.update(eyes='wide', mouth='o', brows='raised')
        st = sheru_state(t, arms=typing_arms(t), head_off=(0, 3 * math.sin(t * 25)))
        shot_room(ctx, t, (420, 990, 2.3), SH, st, dict(pos=MI_DESK, st=mst))
        if idea:
            post.append(('bulb', (420, 990, 2.3), [(MI_DESK[0] + 10, MI_DESK[1] - 215, tl - 1.5)]))
    # ---- 8. whistle at window (24-27)
    elif t < 27:
        tl = t - 24
        whistle = 0.5 < tl < 2.2
        mst = mishti_state(t, eyes='closed' if whistle else 'smug', mouth='o' if whistle else 'smug',
                           brows='raised' if whistle else 'angry', look=(-1, 0), tail=0.4, tail_len=180,
                           arms=[(-12, 55), (40, 330)] if whistle else None)
        shot_room(ctx, t, (300, 830, 1.75), SH, sheru_state(t, arms=typing_arms(t)),
                  dict(pos=MI_SILL, st=mst, s=SILL_S, behind=False))
        if whistle:
            post.append(('notes', (300, 830, 1.75), [(MI_SILL[0] - 30, MI_SILL[1] + 10, tl - 0.5)]))
    # ---- 9. lane: cats arrive and stare (27-32)
    elif t < 32:
        tl = t - 27
        p = seg(tl, 0.3, 1.5)
        camv = (540, lerp(620, 1050, p), lerp(1.6, 1.12, p))
        ctx.save()
        cam(ctx, *camv)
        lane_bg(ctx, t)
        wave = 0.6 * math.sin(t * 9)
        cat(ctx, 'mishti', 540, 610, 0.55, mishti_state(t, eyes='open' if tl > 0.8 else 'closed',
                                                        mouth='smile' if tl > 0.8 else 'o', look=(0, 1),
                                                        arms=[(-150, -60 + 40 * wave), (40, 330)], tail_len=10,
                                                        blush=True), t)
        lane_window_front(ctx)
        cushions(ctx, t)
        street_cats(ctx, t, 'stare')
        if tl > 2.6:
            for i, (name, x, s, side, arr, yoff) in enumerate(LANE_CATS):
                k = (tl - 2.6 + i * 0.37) % 1.6
                heart(ctx, x + 20 * math.sin(k * 5 + i), 1800 + yoff - 342 * s - 150 - k * 160, 40 + 12 * k,
                      hx('FF3B6B', 1 - k / 1.6), 3)
        ctx.restore()
    # ---- 10. Sheru freezes, turns (32-35)
    elif t < 35:
        tl = t - 32
        turn = seg(tl, 0.9, 1.6)
        st = sheru_state(t, arms=[(-62, 205), (62, 205)], head_off=(-14 * turn, 0), tilt=-0.08 * turn,
                         look=(lerp(0, -1, turn), lerp(0.5, 0, turn)), eyes='open', blink=0,
                         brows='flat')
        if tl > 2.2:
            st.update(eyes='narrow', brows='angry')
        mst = mishti_state(t, eyes='closed', mouth='o', arms=[(-12, 55), (40, 330)], tail_len=180)
        shot_room(ctx, t, (700, 960, 1.55), SH, st, dict(pos=MI_SILL, st=mst, s=SILL_S), glow=0.5)
    # ---- 11. extreme close-up, dead serious (35-38)
    elif t < 38:
        tl = t - 35
        st = sheru_state(t, eyes='narrow', brows='angry', mouth='flat', look=(-1, 0), head_off=(-14, 0),
                         tilt=-0.08, blink=0, glint=seg(tl, 1.0, 1.7, lambda u: u) if 1.0 <= tl <= 1.7 else None,
                         arms=[(-62, 205), (62, 205)])
        shot_room(ctx, t, (706, 885, 3.0 + 0.25 * tl), SH, st, glow=0.3, shake=0.25 * (1 - seg(tl, 0, 0.4)))
        post.append(('drama', None, [tl]))
    # ---- 12a. stands, scoops, tosses (38-40.5)
    elif t < 40.5:
        tl = t - 38
        rise = seg(tl, 0.0, 0.4)
        shp = (lerp(SH[0], SH_STAND[0], rise), lerp(SH[1], SH_STAND[1], rise))
        fly = seg(tl, 1.15, 2.3, lambda u: u)
        wind = seg(tl, 0.75, 1.15)
        if tl < 1.15:
            mpos = (lerp(MI_SILL[0], MI_SILL[0] + 70, wind), lerp(MI_SILL[1], MI_SILL[1] - 60, wind))
            mrot = 0.3 * wind
        else:
            mpos = (lerp(MI_SILL[0] + 70, -330, fly), MI_SILL[1] - 60 - math.sin(PI * min(1, fly * 0.8)) * 380 + fly * 150)
            mrot = 0.3 - fly * 4 * PI
        mst = mishti_state(t, eyes='wide' if tl > 0.6 else 'closed', mouth='open' if tl > 1.1 else ('o' if tl < 0.6 else 'o'),
                           brows='raised', look=(1, -0.5), arms=[(-120, 60), (120, 60)] if tl > 1.1 else None,
                           tail_len=200)
        st = sheru_state(t, eyes='narrow', brows='angry', mouth='flat', look=(-1, 0), blink=0, glow=0)
        body = (mpos[0], mpos[1] + 215 * SILL_S)
        if 0.45 < tl < 1.2:
            g = seg(tl, 0.45, 0.75)
            pl = to_local((body[0] - 70, body[1]), shp)
            pr = to_local((body[0] + 70, body[1]), shp)
            st['arms'] = [(lerp(-62, pl[0], g), lerp(205, pl[1], g)), (lerp(62, pr[0], g), lerp(205, pr[1], g))]
        elif tl >= 1.2:
            r = 1 - seg(tl, 1.6, 2.1)
            st['arms'] = [(lerp(-40, -260, r), lerp(330, 60, r)), (lerp(40, -200, r), lerp(330, 20, r))]
        shot_room(ctx, t, (520, 900, 1.25), shp, st, dict(pos=mpos, st=mst, s=SILL_S, rot=mrot), glow=0,
                  sheru_front=False)
        if tl > 1.15:
            post.append(('whoosh', (520, 900, 1.25), [mpos, tl - 1.15]))
    # ---- 12b. lane: floats down, soft landing, cheers (40.5-43)
    elif t < 43:
        tl = t - 40.5
        ctx.save()
        cam(ctx, 540, 1010, 1.06)
        lane_bg(ctx, t)
        land_t = 1.45
        land = seg(tl, land_t, land_t + 0.12) * (1 - seg(tl, land_t + 0.12, land_t + 0.45))
        cushions(ctx, t, land)
        street_cats(ctx, 50.0, 'cheer' if tl > land_t + 0.15 else 'stare')
        if tl < land_t:
            f = tl / land_t
            fx = 540 + 70 * math.sin(f * 3 * PI) * (1 - f)
            fy = lerp(300, 1424, ease_in(f) * 0.4 + f * 0.6)
            mst = mishti_state(t, eyes='wide', mouth='open', brows='raised', arms=[(-130, 40), (130, 40)],
                               tail=1.8, tail_len=200)
            cat(ctx, 'mishti', fx, fy, 0.75, mst, t, rot=0.6 * math.sin(f * 6) * (1 - f))
            # little motion streaks
            ctx.set_source_rgba(1, 1, 1, 0.7); ctx.set_line_width(6)
            for k in (-60, 0, 60):
                ctx.move_to(fx + k, fy - 150); ctx.line_to(fx + k, fy - 260); ctx.stroke()
        else:
            mst = mishti_state(t, eyes='happy', mouth='giggle', blush=True, brows='none',
                               arms=[(-60, 150 + 15 * math.sin(t * 18)), (60, 150 + 15 * math.cos(t * 18))],
                               squash=1 - 0.2 * land, tail=1.3, tail_len=170)
            cat(ctx, 'mishti', 520, 1424 + 40 * land, 0.75, mst, t)
            k = tl - land_t
            text(ctx, 'BOING!', 540 + 0, 1180 - 40 * ease_out(k * 2), 110 * back_out(min(1, k * 3)),
                 col=hx('FFD93B')[:3], lw=14, a=1 - seg(k, 0.8, 1.1))
            for i in range(6):
                kk = (k + i * 0.25) % 1.4
                heart(ctx, 420 + i * 45, 1330 - kk * 220, 38, hx('FF3B6B', 1 - kk / 1.4), 3)
        ctx.restore()
    # ---- 13. slam window, curtain, back to work (43-46)
    elif t < 46:
        tl = t - 43
        close = seg(tl, 0.25, 0.37, lambda u: u * u)
        curt = seg(tl, 0.8, 1.2)
        back = seg(tl, 1.2, 1.6)
        shp = (lerp(SH_STAND[0], SH[0], back), lerp(SH_STAND[1], SH[1], back))
        st = sheru_state(t, eyes='narrow', brows='flat', mouth='flat', look=(-1, 0) if tl < 1.2 else (0, 0.5),
                         blink=0, glow=back)
        if tl < 0.45:
            r = seg(tl, 0.0, 0.25)
            tgt = to_local((lerp(560, 380, close), 700), shp)
            st['arms'] = [(lerp(-62, tgt[0], r), lerp(205, tgt[1], r)), (62, 205)]
        elif tl < 1.6:
            st['arms'] = [(-62, 205), (62, 205)]
        elif tl < 2.0:
            st['arms'] = [(-25, 115 + 10 * math.sin(tl * 40)), (25, 115 + 10 * math.cos(tl * 40))]
            st.update(eyes='closed')
        else:
            st['arms'] = typing_arms(t)
            st['head_off'] = (0, 3 * math.sin(t * 25))
            st['look'] = (0, 0.5)
            st['eyes'] = 'open'
        sh = 0.8 * seg(tl, 0.37, 0.4) * (1 - seg(tl, 0.45, 0.8))
        shot_room(ctx, t, (560, 920, 1.25), shp, st, None, win=1 - close, curtain=curt, glow=back,
                  sheru_front=tl < 0.45, shake=sh)
        if 0.37 < tl < 0.9:
            post.append(('slam', (560, 920, 1.25), [tl - 0.37]))
        if 1.6 < tl < 2.0:
            post.append(('crack', (560, 920, 1.25), [shp, tl - 1.6]))
    # ---- 14. slow push, serious -> smug (46-52)
    elif t < 52:
        tl = t - 46
        p = seg(tl, 0, 6, lambda u: u)
        smug = tl > 4.0
        st = sheru_state(t, arms=typing_arms(t, 0.8) if tl < 3.8 else [(-62, 205), (62, 205)],
                         head_off=(0, 3 * math.sin(t * 25)) if tl < 3.8 else (0, 0),
                         eyes='narrow' if not smug else 'smug', brows='flat' if not smug else 'one_up',
                         mouth='flat' if not smug else 'smug', look=(0, 0.5) if not smug else (0.3, 0.1),
                         blink=0 if tl > 3.0 else blink(t, 0.4),
                         glint=seg(tl, 4.4, 5.1, lambda u: u) if 4.4 <= tl <= 5.1 else None,
                         tilt=0.06 * seg(tl, 4.0, 4.5))
        shot_room(ctx, t, (720, lerp(940, 900, p), lerp(1.6, 2.8, p)), SH, st, curtain=1, win=0, glow=1.0)
    # ---- 15. money rain + text (52-60)
    else:
        tl = t - 52
        adjust = 3.5 < tl < 4.4
        st = sheru_state(t, eyes='smug', brows='one_up', mouth='smug' if tl < 5.5 else 'grin', look=(0.3, 0.1),
                         tilt=0.06 + 0.03 * math.sin(t * 2), blink=blink(t, 0.4, 2.6),
                         glint=seg(tl, 4.0, 4.6, lambda u: u) if 4.0 <= tl <= 4.6 else None,
                         arms=[(-62, 205), (10, -10)] if adjust else [(-62, 205), (62, 205)])
        bump = 0.04 * math.exp(-((tl % 0.5) * 10))
        shot_room(ctx, t, (720, 900, 2.75 + bump), SH, st, curtain=1, win=0, glow=0.6,
                  rays=seg(tl, 0, 0.4), sheru_front=adjust)
        money_rain(ctx, tl)
        if tl > 0.5:
            sc = 0.92 * back_out(seg(tl, 0.5, 1.0, lambda u: u))
            img_center(ctx, TXT_HI, 540, 330 + 8 * math.sin(t * 3), sc)
        if tl > 1.2:
            sc = 0.88 * back_out(seg(tl, 1.2, 1.6, lambda u: u))
            img_center(ctx, TXT_EN, 540, 520 + 6 * math.sin(t * 3 + 1), sc)
        if tl < 0.25:
            ctx.set_source_rgba(1, 1, 1, 1 - tl / 0.25)
            ctx.paint()
        if tl > 7.6:
            ctx.set_source_rgba(0, 0, 0, seg(tl, 7.6, 8.0))
            ctx.paint()

    # ---------------- overlay effects in world coords of the shot
    for kind, camv, args in post:
        ctx.save()
        if camv:
            cam(ctx, *camv)
        if kind == 'hearts_world':
            x, y, k = args[0]
            for i in range(3):
                kk = (k + i * 0.45) % 1.3
                heart(ctx, x + i * 30 + 15 * math.sin(kk * 6), y - kk * 150, 34, hx('FF3B6B', 1 - kk / 1.3), 3)
        elif kind == 'mark_world':
            x, y, s, k = args[0]
            text(ctx, s, x, y, 120 * back_out(min(1, k * 5)), col=hx('FF3B3B')[:3], lw=10)
        elif kind == 'huff':
            x, y, k = args[0]
            for sgn in (-1, 1):
                puff(ctx, x + sgn * 50 + sgn * 120 * k, y + 20 * k, 22 + 40 * k, 0.9 * (1 - k / 0.8))
        elif kind == 'anger':
            x, y, k = args[0]
            anger_mark(ctx, x, y, 1.4 * back_out(min(1, k * 4)) * (1 + 0.08 * math.sin(k * 20)))
        elif kind == 'bulb':
            x, y, k = args[0]
            lightbulb(ctx, x, y - 20 * ease_out(k * 3), 0.75 * back_out(min(1, k * 4)), 1.0,
                      0.7 + 0.3 * math.sin(k * 12))
        elif kind == 'notes':
            x, y, k = args[0]
            for i in range(5):
                kk = (k + i * 0.33) % 1.6
                music_note(ctx, x - 40 - kk * 260, y - 20 - kk * 120 + 30 * math.sin(kk * 8 + i), 1.3,
                           1 - kk / 1.6)
            ctx.set_source_rgba(1, 1, 1, 0.9); ctx.set_line_width(6)
            for r in (60, 100, 140):
                rr = r + (k * 160) % 60
                ctx.arc(x - 20, y, rr, PI * 0.8, PI * 1.2)
                ctx.stroke()
        elif kind == 'drama':
            k = args[0]
            ctx.identity_matrix()
            speed_lines(ctx, 540, 900, k, n=60, r0=560, r1=1500, col=(0.1, 0.0, 0.0), a=0.5)
            vignette(ctx, 0.85, (0.35, 0.0, 0.02))
            if k < 0.18:
                ctx.set_source_rgba(1, 1, 1, 1 - k / 0.18)
                ctx.paint()
        elif kind == 'whoosh':
            (mx, my), k = args
            ctx.set_line_width(10)
            for i in range(5):
                ctx.move_to(mx + 60 + i * 15, my - 60 + i * 35)
                ctx.curve_to(mx + 180, my - 30 + i * 30, mx + 260, my + 20 + i * 20, mx + 380, my + 90 + i * 15)
                ctx.set_source_rgba(1, 1, 1, 0.75 * (1 - seg(k, 0.8, 1.2)))
                ctx.stroke()
            text(ctx, 'WHOOSH!', 760, 600, 90 * back_out(min(1, k * 4)), col=hx('7FD3FF')[:3], lw=12,
                 a=1 - seg(k, 0.9, 1.2))
        elif kind == 'slam':
            k = args[0]
            for i in range(10):
                ang = i * 2 * PI / 10
                r0, r1 = 330 + 80 * k, 400 + 140 * k
                ctx.move_to(270 + r0 * math.cos(ang), 700 + r0 * math.sin(ang))
                ctx.line_to(270 + r1 * math.cos(ang), 700 + r1 * math.sin(ang))
                ctx.set_source_rgba(*OUT, 1 - k / 0.53) if False else ctx.set_source_rgba(OUT[0], OUT[1], OUT[2], 1 - k / 0.53)
                ctx.set_line_width(10); ctx.stroke()
            text(ctx, 'SLAM!', 270, 560, 120 * back_out(min(1, k * 6)), col=hx('FF5A3B')[:3], lw=14,
                 a=1 - seg(k, 0.35, 0.53))
        elif kind == 'crack':
            (sx, sy), k = args
            for i in range(3):
                sparkle(ctx, sx - 60 + i * 60, sy + 70 - 60 * k - i * 10, 30 * math.sin(PI * min(1, k / 0.4)),
                        1.0, (1, 0.95, 0.5))
        ctx.restore()
    return surf


def screen_insert(ctx, t, tl):
    ctx.set_source_rgb(*hx('5B3A29')[:3])
    ctx.paint()
    # screen
    rrect(ctx, 40, 220, 1000, 860, 36)
    fill_stroke(ctx, hx('2B2F38'), 8)
    rrect(ctx, 80, 260, 920, 780, 12)
    ctx.set_source_rgb(0.97, 0.98, 1)
    ctx.fill()
    ctx.rectangle(80, 260, 920, 80)
    ctx.set_source_rgb(*hx('3F72E0')[:3])
    ctx.fill()
    text(ctx, 'Q4 REPORT - URGENT', 120, 318, 44, col=(1, 1, 1), lw=0, align='l')
    mash = 0.8
    typed = min(1.0, tl / mash)
    ctx.set_source_rgb(0.72, 0.75, 0.82)
    for i in range(4):
        wfrac = clamp(typed * 4 - i)
        if wfrac > 0:
            rrect(ctx, 120, 390 + i * 50, 760 * wfrac * (0.9 if i % 2 else 1), 24, 12)
            ctx.fill()
    if tl > mash:
        n = int((tl - mash) * 70)
        line = 'j' * 26
        rows = n // 26
        ctx.save()
        ctx.rectangle(80, 260, 920, 780)
        ctx.clip()
        for r in range(rows + 1):
            s = line if r < rows else 'j' * (n % 26)
            text(ctx, s, 120, 640 + r * 52, 52, col=(0.15, 0.15, 0.2), lw=0, align='l', font='DejaVu Sans Mono')
        ctx.restore()
    # keyboard
    rrect(ctx, 40, 1120, 1000, 560, 30)
    fill_stroke(ctx, hx('C9D2DC'), 8)
    for r in range(5):
        for c in range(12):
            rrect(ctx, 80 + c * 78, 1160 + r * 92, 66, 76, 10)
            fill_stroke(ctx, hx('3A3F4A'), 3)
    # paws stamping
    if tl > mash - 0.15:
        for i, px in enumerate((380, 700)):
            ph = (tl * 9 + i * 0.5) % 1.0
            py = 1330 - 90 * abs(math.sin(ph * PI))
            ctx.save()
            ctx.translate(px, py)
            thick_line(ctx, [(0, 0), (0, 700)], 120, hx('FCFCFD'), 6)
            ellipse(ctx, 0, 0, 80, 66)
            fill_stroke(ctx, hx('FCFCFD'), 6)
            ellipse(ctx, 0, 15, 30, 24)
            ctx.set_source_rgba(*hx('FFAFC5')); ctx.fill()
            for dx in (-42, -14, 14, 42):
                ellipse(ctx, dx, -32, 12, 12)
                ctx.fill()
            ctx.restore()
        # cheeky face peeking from bottom
        rise = seg(tl, 1.4, 2.0)
        cat(ctx, 'mishti', 540, lerp(2300, 1840, rise), 1.5,
            mishti_state(t, eyes='happy' if tl > 2.8 else 'wide', mouth='grin', blush=True, look=(0, -1),
                         arms=[(-40, 600), (40, 600)]), t)
    sh = 1.0 if mash < tl < mash + 0.4 else 0
    if sh:
        pass
