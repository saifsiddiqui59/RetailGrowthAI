"""Backgrounds, props and effects for the 10-minute story."""
import cairo, math, random
from catlib import *
import oldscenes as old

W, H = 1080, 1920
GROUND = 1800


def night_tint(ctx, a=0.38):
    ctx.set_source_rgba(0.08, 0.1, 0.3, a)
    ctx.paint()


def sky(ctx, top, bot, y0=0, y1=H):
    g = cairo.LinearGradient(0, y0, 0, y1)
    g.add_color_stop_rgb(0, *hx(top)[:3])
    g.add_color_stop_rgb(1, *hx(bot)[:3])
    ctx.set_source(g)
    ctx.rectangle(-200, y0, W + 400, y1 - y0)
    ctx.fill()


def stars(ctx, t, n=40, ymax=900, seed=5):
    r = random.Random(seed)
    for k in range(n):
        x, y = r.uniform(0, W), r.uniform(20, ymax)
        sparkle(ctx, x, y, 6 + 5 * (0.5 + 0.5 * math.sin(t * 2.5 + k)), 0.85)


def moon(ctx, x, y, r=70):
    g = cairo.RadialGradient(x, y, r * 0.5, x, y, r * 3)
    g.add_color_stop_rgba(0, 1, 1, 0.85, 0.35)
    g.add_color_stop_rgba(1, 1, 1, 0.85, 0)
    ctx.set_source(g)
    ctx.arc(x, y, r * 3, 0, 2 * PI)
    ctx.fill()
    ellipse(ctx, x, y, r, r)
    ctx.set_source_rgb(1, 0.97, 0.82)
    ctx.fill()
    for dx, dy, rr in ((-20, -10, 12), (18, 20, 9), (10, -28, 7)):
        ellipse(ctx, x + dx, y + dy, rr, rr)
        ctx.set_source_rgba(0.85, 0.82, 0.65, 0.6)
        ctx.fill()


def skyline(ctx, t, y_base, col=(0.12, 0.12, 0.28), lit=True, seed=2):
    r = random.Random(seed)
    x = -40
    while x < W + 40:
        bw, bh = r.uniform(80, 160), r.uniform(150, 420)
        ctx.rectangle(x, y_base - bh, bw, bh)
        ctx.set_source_rgb(*col)
        ctx.fill()
        if lit:
            for wy in range(int(y_base - bh + 20), int(y_base) - 15, 38):
                for wx in range(int(x + 12), int(x + bw - 14), 28):
                    if r.random() < 0.45:
                        ctx.rectangle(wx, wy, 12, 18)
                        ctx.set_source_rgba(1, 0.86, 0.45, 0.85)
                        ctx.fill()
        x += bw + r.uniform(4, 20)


def ground(ctx, col='9AA0B4', y=1500):
    ctx.rectangle(-200, y, W + 400, H - y + 200)
    fill_stroke(ctx, hx(col), 6)


# ---------------------------------------------------------------- sets
def set_classroom(ctx, t, o, layer):
    if layer != 'bg':
        return
    sky(ctx, 'D6EAF0', 'F6E7C8')
    ground(ctx, 'B9AAA0', 1250)
    rrect(ctx, 115, 250, 850, 520, 18)
    fill_stroke(ctx, hx('34594B'), 10)
    ctx.set_source_rgb(0.83, 0.9, 0.85)
    ctx.set_line_width(5)
    for y in (400, 470, 540):
        ctx.move_to(220, y); ctx.line_to(660, y); ctx.stroke()
    # Back-row desks leave the foreground free for a teacher and students.
    for x in (80, 435, 790):
        rrect(ctx, x, 1000, 210, 72, 12)
        fill_stroke(ctx, hx('A77A4F'), 6)
        for dx in (15, 175):
            rrect(ctx, x + dx, 1072, 19, 150, 5)
            fill_stroke(ctx, hx('655349'), 3)


def set_village(ctx, t, o, layer):
    if layer != 'bg':
        return
    sky(ctx, '9CD5E9', 'FBE8C0')
    ground(ctx, 'C9B17E', 1250)
    for x in (90, 650):
        ctx.rectangle(x, 780, 340, 450)
        fill_stroke(ctx, hx('E0B98A'), 7)
        ctx.move_to(x - 30, 800); ctx.line_to(x + 170, 570)
        ctx.line_to(x + 370, 800); ctx.close_path()
        fill_stroke(ctx, hx('AD6B4C'), 7)
        rrect(ctx, x + 120, 1000, 100, 230, 8)
        fill_stroke(ctx, hx('6F5142'), 5)
    for x in (30, 520, 1040):
        thick_line(ctx, [(x, 1200), (x, 740)], 30, hx('826344'), 6)
        ellipse(ctx, x, 670, 100, 150); fill_stroke(ctx, hx('719C5D'), 6)

def set_room(ctx, t, o, layer):
    if layer == 'bg':
        old.room_bg(ctx, t, o.get('win', 1.0), o.get('curtain', 0.0), o.get('rays', 0.0), night=o.get('night', False))
        if o.get('night'):
            night_tint(ctx, 0.3)
            g = cairo.RadialGradient(720, 1000, 50, 720, 1000, 700)
            g.add_color_stop_rgba(0, 1, 0.85, 0.5, 0.25)
            g.add_color_stop_rgba(1, 1, 0.85, 0.5, 0)
            ctx.set_source(g)
            ctx.paint()
        if o.get('whiteboard') is not None:
            whiteboard(ctx, o['whiteboard'])
    elif layer == 'mid':
        old.desk(ctx, t, steam=not o.get('night'))
        if o.get('laptop', True):
            old.laptop(ctx, t, o.get('glow', 1.0))


def whiteboard(ctx, n):
    rrect(ctx, 740, 260, 320, 420, 14)
    fill_stroke(ctx, hx('FFFFFF'), 8)
    lines = ['PLAN A: गाना', 'PLAN B: गिफ़्ट', 'PLAN C: ???']
    for i in range(min(n, 3)):
        hindi_text(ctx, lines[i], 900, 360 + i * 110, 50, col=(0.15, 0.25, 0.7) if i < 2 else (0.85, 0.15, 0.2))


def set_lane(ctx, t, o, layer):
    if layer == 'bg':
        old.lane_bg(ctx, t)
        if o.get('night'):
            night_tint(ctx, 0.45)
    elif layer == 'mid':
        old.cushions(ctx, t, o.get('squash', 0.0))


def set_mwindow(ctx, t, o, layer):
    """Night facade: Mishti's window (2nd floor) and aunty's window (top right)."""
    if layer == 'bg':
        sky(ctx, '0E1433', '2E3570', 0, 700)
        stars(ctx, t, 30, 500)
        moon(ctx, 170, 180, 60)
        ctx.rectangle(60, 140, 960, 1400)
        fill_stroke(ctx, hx('C9B6E4'), 6)
        ctx.set_source_rgba(0.55, 0.45, 0.7, 0.35)
        ctx.set_line_width(4)
        for y in range(200, 1500, 70):
            ctx.move_to(60, y); ctx.line_to(1020, y); ctx.stroke()
        for (x0, y0, w, h, lit) in ((300, 520, 380, 360, True), (700, 180, 260, 240, o.get('aunty_lit', False)),
                                    (130, 180, 220, 240, False)):
            ctx.rectangle(x0, y0, w, h)
            ctx.set_source_rgb(*(hx('FFD98A')[:3] if lit else hx('2A2D55')[:3]))
            ctx.fill()
            if lit:
                g = cairo.RadialGradient(x0 + w / 2, y0 + h / 2, 10, x0 + w / 2, y0 + h / 2, w)
                g.add_color_stop_rgba(0, 1, 0.95, 0.7, 0.8)
                g.add_color_stop_rgba(1, 1, 0.8, 0.4, 0)
                ctx.set_source(g)
                ctx.rectangle(x0, y0, w, h)
                ctx.fill()
            ctx.rectangle(x0, y0, w, h)
            ctx.set_source_rgb(*hx('6B4A8A')[:3]); ctx.set_line_width(20); ctx.stroke()
        ground(ctx, '5D6280', 1500)
        night_tint(ctx, 0.12)
    elif layer == 'fg':
        for (x0, y0, w) in ((280, 880, 420), (685, 420, 290)):
            ctx.rectangle(x0, y0, w, 30)
            fill_stroke(ctx, hx('8C6BB0'), 6)
        # flower box under Mishti's window
        rrect(ctx, 320, 905, 340, 60, 10)
        fill_stroke(ctx, hx('B5714A'), 5)
        for k in range(7):
            ellipse(ctx, 345 + k * 48, 900, 16, 16)
            fill_stroke(ctx, hx(['FF7FAF', 'FFD34D', 'FF9E6B'][k % 3]), 3)


def set_door(ctx, t, o, layer):
    if layer == 'bg':
        sky(ctx, 'FFD9A8', 'FFC48A', 0, 400)
        ctx.rectangle(-50, 120, W + 100, 1400)
        fill_stroke(ctx, hx('FBE3C0'), 6)
        # door frame and open door
        rrect(ctx, 320, 640, 440, 880, 30)
        fill_stroke(ctx, hx('A2643D'), 8)
        ctx.rectangle(350, 680, 380, 840)
        ctx.set_source_rgb(*hx('6B3A28')[:3])
        ctx.fill()
        g = cairo.RadialGradient(540, 900, 20, 540, 900, 380)
        g.add_color_stop_rgba(0, 1, 0.85, 0.55, 0.7)
        g.add_color_stop_rgba(1, 1, 0.85, 0.55, 0)
        ctx.set_source(g)
        ctx.rectangle(350, 680, 380, 840)
        ctx.fill()
        # lamps and plants
        for x in (230, 850):
            rrect(ctx, x - 30, 700, 60, 90, 14)
            fill_stroke(ctx, hx('FFE38A'), 5)
        ground(ctx, 'D9B38C', 1500)
        rrect(ctx, 380, 1525, 320, 70, 14)
        fill_stroke(ctx, hx('C0504D'), 5)
        text(ctx, 'WELCOME', 540, 1574, 40, col=(1, 0.95, 0.85), lw=0)
        for x in (150, 930):
            rrect(ctx, x - 60, 1350, 120, 150, 16)
            fill_stroke(ctx, hx('5E8FD0'), 5)
            for k in range(6):
                ctx.save(); ctx.translate(x, 1350); ctx.rotate(-1.2 + k * 0.48)
                ellipse(ctx, 0, -70, 22, 60)
                fill_stroke(ctx, hx('5DBB63'), 4)
                ctx.restore()
    elif layer == 'mid':
            op = o.get('door', 1.0)  # 1 open, 0 closed
            dw = lerp(380, 60, op)
            ctx.rectangle(350, 680, dw, 840)
            fill_stroke(ctx, hx('FF7FA8'), 6)
            if dw > 200:
                heart(ctx, 350 + dw / 2, 880, 90, hx('FFFFFF'), 4)
                ellipse(ctx, 350 + dw - 40, 1120, 14, 14)
                fill_stroke(ctx, hx('FFD34D'), 4)


def set_stage(ctx, t, o, layer):
    if layer == 'bg':
        sky(ctx, '2A1640', '4A2468')
        for side in (-1, 1):
            x0 = 0 if side < 0 else W - 170
            ctx.rectangle(x0, 0, 170, 1500)
            ctx.set_source_rgb(*hx('8E1F3A')[:3])
            ctx.fill()
            ctx.set_source_rgba(0.5, 0.05, 0.15, 0.7)
            ctx.set_line_width(6)
            for k in range(5):
                ctx.move_to(x0 + 20 + k * 32, 0); ctx.line_to(x0 + 20 + k * 32, 1500); ctx.stroke()
        rrect(ctx, 190, 180, 700, 170, 24)
        fill_stroke(ctx, hx('FFD34D'), 8)
        text(ctx, 'HACKATHON 2026', 540, 290, 92, col=hx('5A1E6E')[:3], lw=0)
        # lights
        for k in range(6):
            ellipse(ctx, 150 + k * 156, 60, 26, 26)
            ctx.set_source_rgba(1, 0.95, 0.6, 0.6 + 0.4 * math.sin(t * 4 + k))
            ctx.fill()
        # stage floor
        ctx.rectangle(-100, 1500, W + 200, 500)
        fill_stroke(ctx, hx('5B3A29'), 6)
        ctx.set_source_rgba(1, 1, 1, 0.08)
        for k in range(8):
            ctx.rectangle(-100, 1520 + k * 50, W + 200, 4)
            ctx.fill()
        if o.get('spot'):
            sx = o['spot']
            ctx.move_to(sx - 60, 0); ctx.line_to(sx + 60, 0); ctx.line_to(sx + 330, 1820); ctx.line_to(sx - 330, 1820)
            ctx.close_path()
            ctx.set_source_rgba(1, 0.97, 0.75, 0.22)
            ctx.fill()
    elif layer == 'mid':
        if o.get('podium', True):
            ctx.move_to(800, 1380); ctx.line_to(1010, 1380); ctx.line_to(980, 1800); ctx.line_to(830, 1800)
            ctx.close_path()
            fill_stroke(ctx, hx('3C6FD1'), 6)
            text(ctx, '★', 905, 1560, 90, col=(1, 0.85, 0.3), lw=0)
            ctx.move_to(905, 1380); ctx.line_to(870, 1250)
            ctx.set_source_rgb(0.2, 0.2, 0.2); ctx.set_line_width(8); ctx.stroke()
            ellipse(ctx, 868, 1240, 16, 22); fill_stroke(ctx, (0.3, 0.3, 0.35, 1), 4)
    elif layer == 'fg':
        # audience heads silhouettes
        r = random.Random(4)
        for k in range(12):
            x = 40 + k * 92 + r.uniform(-10, 10)
            y = 1890 + 10 * math.sin(t * 6 + k) * o.get('cheer', 0)
            ellipse(ctx, x, y, 52, 46)
            ctx.set_source_rgb(0.1, 0.06, 0.14)
            ctx.fill()
            for s in (-1, 1):
                ctx.move_to(x + s * 40, y - 20); ctx.line_to(x + s * 30, y - 72); ctx.line_to(x + s * 10, y - 40)
                ctx.close_path(); ctx.fill()


def fairy_lights(ctx, t):
    for (y0, sag) in ((300, 140), (420, 110)):
        pts = []
        for i in range(31):
            x = -20 + i * 37.5
            y = y0 + sag * math.sin(PI * i / 30)
            pts.append((x, y))
        ctx.move_to(*pts[0])
        for p in pts[1:]:
            ctx.line_to(*p)
        ctx.set_source_rgb(0.15, 0.15, 0.15); ctx.set_line_width(3); ctx.stroke()
        for i, (x, y) in enumerate(pts):
            c = [(1, 0.85, 0.3), (1, 0.45, 0.6), (0.5, 0.85, 1), (0.6, 1, 0.6)][i % 4]
            a = 0.65 + 0.35 * math.sin(t * 3 + i)
            g = cairo.RadialGradient(x, y + 14, 2, x, y + 14, 34)
            g.add_color_stop_rgba(0, *c, 0.7 * a)
            g.add_color_stop_rgba(1, *c, 0)
            ctx.set_source(g)
            ctx.arc(x, y + 14, 34, 0, 2 * PI); ctx.fill()
            ellipse(ctx, x, y + 14, 8, 11)
            ctx.set_source_rgba(*c, 1); ctx.fill()


def set_roof(ctx, t, o, layer):
    if layer == 'bg':
        sky(ctx, '0B1030', '3B2F6B', 0, 1500)
        stars(ctx, t, 60, 1000, 9)
        moon(ctx, 840, 260, 75)
        skyline(ctx, t, 1460, (0.1, 0.09, 0.24), True, 3)
        # water tank
        rrect(ctx, 40, 1080, 190, 260, 30)
        fill_stroke(ctx, hx('3C4A7A'), 6)
        ctx.rectangle(70, 1330, 20, 140); ctx.rectangle(180, 1330, 20, 140)
        ctx.set_source_rgb(*hx('2A3358')[:3]); ctx.fill()
        # terrace floor + parapet
        ctx.rectangle(-100, 1450, W + 200, 600)
        fill_stroke(ctx, hx('6E6A8F'), 6)
        ctx.set_source_rgba(1, 1, 1, 0.07)
        for k in range(10):
            ctx.move_to(-100 + k * 140, 1460); ctx.line_to(-300 + k * 180, 1920)
            ctx.set_line_width(4); ctx.stroke()
        ctx.rectangle(-100, 1420, W + 200, 50)
        fill_stroke(ctx, hx('8E89B3'), 6)
        if o.get('party'):
            fairy_lights(ctx, t)
            scr = o.get('screen')
            if scr:
                projector_screen(ctx, t, scr, o.get('screen_t', 0.0))
    elif layer == 'mid':
        if o.get('party'):
            for (x, col) in ((200, 'FF8FB1'), (880, '7FC8F8')):
                rrect(ctx, x - 120, 1700, 240, 110, 40)
                fill_stroke(ctx, hx(col), 6)
            # golgappa plate
            ellipse(ctx, 540, 1840, 150, 40)
            fill_stroke(ctx, hx('FFFFFF'), 5)
            for k in range(6):
                ellipse(ctx, 440 + k * 40, 1820 - (k % 2) * 16, 24, 20)
                fill_stroke(ctx, hx('E8B05C'), 4)
        if o.get('lanterns'):
            for k, x in enumerate((140, 940)):
                rrect(ctx, x - 30, 1360, 60, 70, 12)
                fill_stroke(ctx, hx('FF9E3D'), 5)


MEMORIES = ['पहली मुलाक़ात', 'बारिश में आइसक्रीम', 'पहली सेल्फ़ी']


def projector_screen(ctx, t, mode, st):
    x0, y0, w, h = 260, 520, 560, 560
    rrect(ctx, x0 - 10, y0 - 10, w + 20, h + 20, 10)
    fill_stroke(ctx, hx('EDEDF5'), 6)
    ctx.save()
    ctx.rectangle(x0, y0, w, h)
    ctx.clip()
    if mode == 'title':
        sky(ctx, 'FFB3CF', 'FFD9E8', y0, y0 + h)
        heart(ctx, x0 + w / 2, y0 + h / 2 - 30, 260 * (1 + 0.05 * math.sin(t * 5)), hx('FF4F87'), 6)
        hindi_text(ctx, 'मिष्टी मोड', x0 + w / 2, y0 + h - 70, 70, col=(1, 1, 1))
    elif mode == 'memories':
        k = int(st / 3.2) % 3
        sky(ctx, ['BFE3FF', '9AB6D9', 'FFE0B5'][k], 'FFFFFF', y0, y0 + h)
        if k == 0:  # first meeting at library
            for i in range(5):
                ctx.rectangle(x0 + 20 + i * 108, y0 + 40, 90, 140)
                fill_stroke(ctx, hx(['E57373', '64B5F6', '81C784', 'FFD54F', 'BA68C8'][i]), 4)
        if k == 1:  # rain + umbrella
            ctx.set_source_rgba(0.3, 0.4, 0.8, 0.6); ctx.set_line_width(4)
            for i in range(40):
                xx = x0 + (i * 53) % w
                yy = y0 + ((i * 97 + t * 400) % h)
                ctx.move_to(xx, yy); ctx.line_to(xx - 8, yy + 30); ctx.stroke()
            ctx.arc(x0 + w / 2, y0 + 210, 200, PI, 2 * PI); ctx.close_path()
            fill_stroke(ctx, hx('FF5FA8'), 5)
        cat(ctx, 'sheru', x0 + 175, y0 + 330, 0.55, dict(eyes='happy', mouth='smile', blush=True,
                                                          arms=[(-40, 330), (110, 60)] if k == 1 else None), t)
        cat(ctx, 'mishti', x0 + 385, y0 + 330, 0.55, dict(eyes='happy', mouth='giggle', blush=True,
                                                           arms=[(-110, 60), (40, 330)] if k == 1 else None), t)
        if k == 1:
            ellipse(ctx, x0 + 280, y0 + 300, 26, 26); fill_stroke(ctx, hx('FFC1D9'), 4)
        if k == 2:
            rrect(ctx, x0 + 400, y0 + 100, 70, 130, 12); fill_stroke(ctx, hx('333344'), 4)
        rrect(ctx, x0 + 40, y0 + h - 110, w - 80, 80, 20)
        ctx.set_source_rgba(0, 0, 0, 0.45); ctx.fill()
        hindi_text(ctx, MEMORIES[k], x0 + w / 2, y0 + h - 70, 52, col=(1, 1, 1))
    ctx.restore()


# ---------------------------------------------------------------- Hindi text via PIL (cached)
_TXT = {}


def hindi_surface(s, size, col=(1, 1, 1), stroke=(0.27, 0.1, 0.05), sw=0):
    key = (s, size, col, stroke, sw)
    if key in _TXT:
        return _TXT[key]
    from PIL import Image, ImageDraw, ImageFont
    import io
    f = ImageFont.truetype(__import__('os').environ.get('RGAI_STORY_FONT', '/usr/share/fonts/truetype/baloo2/Baloo2.ttf'), size, layout_engine=ImageFont.Layout.RAQM)
    f.set_variation_by_name('ExtraBold')
    d = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    bb = d.textbbox((0, 0), s, font=f, stroke_width=sw)
    w, h = bb[2] - bb[0] + 20, bb[3] - bb[1] + 20
    im = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = tuple(int(v * 255) for v in col)
    sc = tuple(int(v * 255) for v in stroke)
    d.text((10 - bb[0], 10 - bb[1]), s, font=f, fill=c, stroke_width=sw, stroke_fill=sc)
    buf = io.BytesIO()
    im.save(buf, 'PNG')
    buf.seek(0)
    surf = cairo.ImageSurface.create_from_png(buf)
    _TXT[key] = surf
    return surf


def hindi_text(ctx, s, x, y, size, col=(1, 1, 1), stroke=(0.27, 0.1, 0.05), sw=0, a=1.0, maxw=None):
    surf = hindi_surface(s, size, col, stroke, sw)
    sc = 1.0
    if maxw and surf.get_width() > maxw:
        sc = maxw / surf.get_width()
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(sc, sc)
    ctx.set_source_surface(surf, -surf.get_width() / 2, -surf.get_height() / 2)
    ctx.paint_with_alpha(a)
    ctx.restore()


# ---------------------------------------------------------------- props (drawn in cat-local coords)
def prop(ctx, kind, t):
    if kind == 'guitar':
        ctx.save(); ctx.translate(0, 220); ctx.rotate(-0.6)
        ellipse(ctx, -20, 40, 95, 80); fill_stroke(ctx, hx('C8742E'), 6)
        ellipse(ctx, 40, -20, 70, 60); fill_stroke(ctx, hx('C8742E'), 6)
        ellipse(ctx, 0, 10, 24, 24); ctx.set_source_rgb(0.2, 0.1, 0.05); ctx.fill()
        ctx.rectangle(60, -40, 230, 30); fill_stroke(ctx, hx('6B3A1E'), 5)
        rrect(ctx, 280, -55, 60, 60, 10); fill_stroke(ctx, hx('6B3A1E'), 5)
        ctx.set_source_rgba(1, 1, 1, 0.8); ctx.set_line_width(2)
        for k in range(4):
            ctx.move_to(-60, -6 + k * 7); ctx.line_to(290, -34 + k * 7); ctx.stroke()
        ctx.restore()
    elif kind == 'bouquet':
        ctx.save(); ctx.translate(0, 120)
        ctx.move_to(-60, 0); ctx.line_to(60, 0); ctx.line_to(10, 170); ctx.line_to(-10, 170); ctx.close_path()
        fill_stroke(ctx, hx('FFB6D5'), 5)
        for k, a in enumerate((-0.6, -0.2, 0.2, 0.6)):
            ctx.save(); ctx.translate(0, 10); ctx.rotate(a)
            ctx.move_to(-20, -40); ctx.curve_to(0, -110, 20, -110, 30, -40); ctx.curve_to(15, -20, -10, -20, -20, -40)
            ctx.move_to(-18, -30); ctx.line_to(-30, -10); ctx.line_to(-6, -14); ctx.close_path()
            fill_stroke(ctx, hx(['8FC3E8', 'A6D7F2', '7FB3DD', '9CCDEB'][k]), 4)
            ellipse(ctx, 12, -88, 5, 5); ctx.set_source_rgb(*OUT); ctx.fill()
            ctx.restore()
        ctx.restore()
    elif kind == 'cheque':
        ctx.save(); ctx.translate(0, 60); ctx.rotate(-0.05)
        rrect(ctx, -230, -70, 460, 150, 12); fill_stroke(ctx, hx('FFFDEB'), 6)
        text(ctx, '₹ 50,000', 0, 10, 72, col=hx('1B5E20')[:3], lw=0)
        text(ctx, 'HACKATHON PRIZE', 0, 58, 30, col=hx('7A5A00')[:3], lw=0)
        ctx.restore()
    elif kind == 'chips':
        ctx.save(); ctx.translate(70, 200); ctx.rotate(0.2)
        rrect(ctx, -50, -80, 100, 150, 14); fill_stroke(ctx, hx('FFC93C'), 5)
        text(ctx, 'CHIPS', 0, 10, 30, col=(0.8, 0.1, 0.1), lw=0)
        ctx.restore()
    elif kind == 'marker':
        ctx.save(); ctx.translate(120, 50); ctx.rotate(-0.8)
        rrect(ctx, -12, -60, 24, 120, 8); fill_stroke(ctx, hx('3C6FD1'), 4)
        ctx.restore()
    elif kind == 'mug':
        rrect(ctx, 80, -40, 80, 90, 12); fill_stroke(ctx, hx('FFFFFF'), 5)
    elif kind == 'laptop_small':
        ctx.save(); ctx.translate(0, 230)
        rrect(ctx, -150, -120, 300, 180, 14); fill_stroke(ctx, hx('C9D2DC'), 6)
        ellipse(ctx, 0, -30, 26, 20); fill_stroke(ctx, hx('FF9A3D'), 4)
        ctx.restore()
    elif kind == 'phone':
        rrect(ctx, 95, 20, 50, 90, 10); fill_stroke(ctx, hx('222233'), 4)


# ---------------------------------------------------------------- fx
def fireworks(ctx, t, tl, seed=0):
    r = random.Random(seed)
    for k in range(7):
        t0 = k * 0.7 + r.uniform(0, 0.3)
        ph = (tl - t0) % 4.9
        if ph < 0 or ph > 2.2:
            continue
        cx, cy = r.uniform(150, 930), r.uniform(150, 700)
        col = [(1, 0.4, 0.6), (1, 0.85, 0.3), (0.5, 0.85, 1), (0.6, 1, 0.5), (0.9, 0.5, 1)][k % 5]
        if ph < 0.5:
            y = lerp(1450, cy, ph / 0.5)
            ellipse(ctx, cx, y, 6, 14)
            ctx.set_source_rgba(*col, 1); ctx.fill()
        else:
            p = (ph - 0.5) / 1.7
            rad = 40 + 220 * ease_out(p)
            for i in range(24):
                a = 2 * PI * i / 24
                x, y = cx + rad * math.cos(a), cy + rad * math.sin(a) + 60 * p * p
                ellipse(ctx, x, y, 7 * (1 - p) + 2, 7 * (1 - p) + 2)
                ctx.set_source_rgba(*col, 1 - p); ctx.fill()


def confetti(ctx, tl, n=80, seed=3):
    r = random.Random(seed)
    for k in range(n):
        x0, sp, ph = r.uniform(0, W), r.uniform(200, 420), r.uniform(0, 6)
        y = -50 + ((tl * sp + k * 97) % (H + 100))
        x = x0 + 40 * math.sin(tl * 3 + ph)
        ctx.save(); ctx.translate(x, y); ctx.rotate(tl * 4 + ph)
        ctx.rectangle(-10, -5, 20, 10)
        ctx.set_source_rgb(*[(1, 0.4, 0.6), (1, 0.85, 0.3), (0.5, 0.85, 1), (0.6, 1, 0.5)][k % 4])
        ctx.fill(); ctx.restore()


def water_splash(ctx, tl, x0, y0, x1, y1, dur=0.6):
    p = clamp(tl / dur)
    if p < 1:
        x, y = lerp(x0, x1, p), lerp(y0, y1, p * p)
        ctx.save(); ctx.translate(x, y)
        ctx.move_to(-60, -40); ctx.curve_to(-80, 40, 80, 40, 60, -40); ctx.curve_to(30, -90, -30, -90, -60, -40)
        ctx.set_source_rgba(0.45, 0.75, 1, 0.85); ctx.fill()
        ctx.restore()
    else:
        q = clamp((tl - dur) / 0.7)
        r = random.Random(1)
        for k in range(16):
            a = r.uniform(-PI, 0)
            d = 60 + 200 * q
            ellipse(ctx, x1 + d * math.cos(a), y1 + d * math.sin(a) + 300 * q * q, 12, 16)
            ctx.set_source_rgba(0.45, 0.75, 1, 1 - q); ctx.fill()


def drips(ctx, t, x, y, s):
    for k in range(6):
        ph = (t * 1.3 + k / 6) % 1.0
        ellipse(ctx, x + (k - 2.5) * 50 * s, y + ph * 240 * s, 9 * s, 13 * s)
        ctx.set_source_rgba(0.45, 0.75, 1, 0.9 * (1 - ph)); ctx.fill()


def bonk_stars(ctx, t, x, y, s):
    for k in range(4):
        a = t * 5 + k * PI / 2
        sparkle(ctx, x + 120 * s * math.cos(a), y + 40 * s * math.sin(a), 26 * s, 1.0, (1, 0.9, 0.2))


def sweat(ctx, x, y, s):
    ctx.save(); ctx.translate(x, y); ctx.scale(s, s)
    ctx.move_to(0, -30); ctx.curve_to(20, 0, 20, 25, 0, 25); ctx.curve_to(-20, 25, -20, 0, 0, -30)
    fill_stroke(ctx, (0.6, 0.85, 1, 1), 4)
    ctx.restore()
