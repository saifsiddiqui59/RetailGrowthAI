"""Data-driven cartoon engine: story -> timeline -> frames."""
import sys, json, os, math, hashlib, bisect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cairo
import numpy as np
from catlib import *
import sets as S
import oldscenes as old

W, H, FPS = 1080, 1920, 30
VO = os.environ.get('RGAI_STORY_WORK', '/tmp/rgai-story') + '/vo'
NAMES_HI = {'sheru': 'शेरू', 'mishti': 'मिष्टी', 'chiku': 'चीकू', 'grey': 'टाइगर', 'black': 'कालू',
            'tux': 'डॉन', 'fluffy': 'भालू', 'aunty': 'आंटी', 'host': 'होस्ट', 'all': 'सब'}
STYLE_OF = {'chiku': 'ginger'}
SET_FN = {'classroom': S.set_classroom, 'village': S.set_village, 'room': S.set_room, 'lane': S.set_lane, 'mwindow': S.set_mwindow, 'door': S.set_door,
          'stage': S.set_stage, 'roof': S.set_roof}
import story_library  # noqa: E402  (library backgrounds: lib_* image sets)
SET_FN.update(story_library.set_functions())


def line_id(spk, text):
    return spk + '_' + hashlib.md5((spk + text).encode()).hexdigest()[:8]


class B:
    def __init__(self, say=None, dur=0.0, cam='wide', move=None, pose=None, opts=None, fx=None, sfx=None,
                 chorus=None, gap=0.35, push=0.0, mt=0.7, hop=(), sing=False, music=None, enter=None):
        self.say, self.dur, self.cam, self.move = say, dur, cam, move or {}
        self.pose, self.opts, self.fx, self.sfx = pose or {}, opts or {}, fx or [], sfx or []
        self.chorus, self.gap, self.push, self.mt, self.hop = chorus or [], gap, push, mt, set(hop)
        self.sing, self.music = sing, music


class Scene:
    def __init__(self, title, set_, opts, cast, beats, music='theme'):
        self.title, self.set, self.opts, self.cast, self.beats, self.music = title, set_, opts, cast, beats, music


def all_lines(story):
    out = []
    for sc in story:
        for b in sc.beats:
            if b.say:
                out.append((b.say[0], b.say[1], b.sing))
            for c in b.chorus:
                out.append((c[0], c[1], False))
    return out


# ------------------------------------------------------------------ timeline
class Timeline:
    def __init__(self, story):
        self.durs = json.load(open(f'{VO}/durations.json')) if os.path.exists(f'{VO}/durations.json') else {}
        self.env = {}
        self.beats = []   # flat list of dicts
        self.scenes = []
        t = 0.0
        for si, sc in enumerate(story):
            pos = {n: (a['x'], a['y'], a.get('s', 1.0)) for n, a in sc.cast.items()}
            pose = {n: dict(a.get('st', {})) for n, a in sc.cast.items()}
            layer = {n: a.get('layer', 1) for n, a in sc.cast.items()}
            opts = dict(sc.opts)
            sc_start = t
            for bi, b in enumerate(sc.beats):
                lines = []
                d = b.dur
                if b.say:
                    lid = line_id(b.say[0], b.say[1])
                    ld = self.durs.get(lid, 2.0)
                    lines.append(dict(spk=b.say[0], text=b.say[1], id=lid, t0=t + 0.15, dur=ld))
                    d = max(d, ld + 0.15 + b.gap)
                for c in b.chorus:
                    lid = line_id(c[0], c[1])
                    ld = self.durs.get(lid, 1.0)
                    lines.append(dict(spk=c[0], text=c[1], id=lid, t0=t + c[2], dur=ld))
                    d = max(d, c[2] + ld + 0.2)
                frm = dict(pos)
                for n, v in b.move.items():
                    if n not in pos:
                        pos[n] = v if len(v) == 3 else (v[0], v[1], 1.0)
                    pos[n] = (v[0], v[1], v[2] if len(v) > 2 else pos[n][2])
                for n, p in b.pose.items():
                    if n.startswith('layer:'):
                        layer[n[6:]] = p
                        continue
                    pose.setdefault(n, {})
                    for k, v in p.items():
                        if v is None:
                            pose[n].pop(k, None)
                        else:
                            pose[n][k] = v
                opts.update(b.opts)
                self.beats.append(dict(t0=t, dur=d, scene=si, bi=bi, b=b, frm=frm, to=dict(pos),
                                       pose={k: dict(v) for k, v in pose.items()}, layer=dict(layer),
                                       opts=dict(opts), lines=lines, set=sc.set))
                for v in pose.values():
                    v.pop('act', None); v.pop('_lean', None)
                t += d
            self.scenes.append(dict(t0=sc_start, t1=t, title=sc.title, music=sc.music, set=sc.set))
        self.total = t
        self.starts = [b['t0'] for b in self.beats]

    def envelope(self, lid):
        if lid not in self.env:
            p = f'{VO}/{lid}.env.npy'
            self.env[lid] = np.load(p) if os.path.exists(p) else np.zeros(1)
        return self.env[lid]

    def beat_at(self, t):
        i = max(0, bisect.bisect_right(self.starts, t) - 1)
        return self.beats[i]

    def export(self, path):
        out = dict(total=self.total, scenes=self.scenes,
                   lines=[l for b in self.beats for l in b['lines']],
                   sfx=[], beats=[])
        for b in self.beats:
            for name, off in b['b'].sfx:
                out['sfx'].append((name, b['t0'] + off))
            out['beats'].append(dict(t0=b['t0'], dur=b['dur'], music=b['b'].music, sing=b['b'].sing))
        json.dump(out, open(path, 'w'), ensure_ascii=False, indent=0)


# ------------------------------------------------------------------ helpers
def actor_pos(bt, n, tl):
    to = bt['to'][n]
    fr = bt['frm'].get(n, to)
    mt = bt['b'].mt
    p = seg(tl, 0, mt)
    x, y, s = lerp(fr[0], to[0], p), lerp(fr[1], to[1], p), lerp(fr[2], to[2], p)
    moving = fr[:2] != to[:2] and tl < mt
    if moving:
        if n in bt['b'].hop:
            y -= math.sin(PI * p) * 260 * s
        else:
            y -= abs(math.sin(tl * 16)) * 22 * s
    return x, y, s, moving


def cam_for(bt, t, tl):
    spec = bt['b'].cam
    pos = bt['to']
    if isinstance(spec, tuple):
        cx, cy, z = spec
    else:
        kind, _, arg = spec.partition(':')
        names = [a for a in arg.split(',') if a]
        if kind == 'wide':
            cx, cy, z = 540, 960, 1.0
        elif kind in ('cu', 'mcu'):
            x, y, s = pos[names[0]]
            if kind == 'cu':
                cx, cy, z = x, y + 40 * s, 2.3 / s
            else:
                cx, cy, z = x, y + 130 * s, 1.45 / s
        else:  # two / group
            xs = [pos[n][0] for n in names]
            ys = [pos[n][1] for n in names]
            ss = [pos[n][2] for n in names]
            span = max(xs) - min(xs) + 330 * max(ss)
            vspan = max(ys) - min(ys) + 520 * max(ss)
            z = min(1080 * 0.95 / span, 1920 * 0.8 / vspan, 2.2)
            cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2 + 120 * max(ss)
    z *= 1 + bt['b'].push * clamp(tl / max(bt['dur'], 0.1))
    return cx, cy, z


def apply_cam(ctx, cx, cy, z):
    z = max(z, 1.0)
    hw, hh = 540 / z, 960 / z
    cx = clamp(cx, hw, W - hw)
    cy = clamp(cy, hh, H - hh)
    ctx.translate(540, 960)
    ctx.scale(z, z)
    ctx.translate(-cx, -cy)


def talk_amp(TL, bt, n, t):
    best = 0.0
    for l in bt['lines']:
        if l['spk'] == n or (l['spk'] == 'all' and n != 'sheru' and n != 'mishti'):
            k = int((t - l['t0']) * FPS)
            env = TL.envelope(l['id'])
            if 0 <= k < len(env):
                best = max(best, float(env[k]))
    return best


def speaker_x(bt, t):
    for l in bt['lines']:
        if l['t0'] - 0.1 <= t <= l['t0'] + l['dur'] and l['spk'] in bt['to']:
            return l['spk'], bt['to'][l['spk']][0]
    return None, None


PRO = os.environ.get('PRO_LOOK', '1') == '1'
GESTURES = [None, [(-125, 150), (40, 330)], [(-40, 330), (125, 145)], [(-112, 195), (112, 195)],
            [(-50, 270), (135, 85)]]


def _mix(a, b, k):
    return [(lerp(p[0], q[0], k), lerp(p[1], q[1], k)) for p, q in zip(a, b)]


def act(st, n, t, seed, speaking):
    """Secondary acting: talking gestures, head nods, idle sway, ear flicks."""
    amp = st.get('talk', 0.0)
    rest = [(-40, 330), (40, 330)]
    if speaking and 'arms' not in st:
        ph = (t + seed * 3) / 1.3
        i0, k = int(ph), ph - int(ph)
        g0 = GESTURES[int((i0 * 7 + seed * 10)) % len(GESTURES)] or rest
        g1 = GESTURES[int(((i0 + 1) * 7 + seed * 10)) % len(GESTURES)] or rest
        st['arms'] = _mix(g0, g1, ease(clamp((k - 0.75) / 0.25)))
    hx_, hy_ = st.get('head_off', (0, 0))
    if speaking:
        hy_ += 9 * amp * math.sin(t * 8.5 + seed)
        st['tilt'] = st.get('tilt', 0.0) + 0.07 * math.sin(t * 1.9 + seed) + 0.04 * amp
    else:
        st['tilt'] = st.get('tilt', 0.0) + 0.035 * math.sin(t * 0.8 + seed * 2)
    st['head_off'] = (hx_ + 4 * math.sin(t * 0.6 + seed), hy_)
    if 'ear_flick' not in st and ((t * 0.37 + seed) % 2.9) < 0.18:
        st['ear_flick'] = math.sin(((t * 0.37 + seed) % 2.9) / 0.18 * PI)
    if 'tail_wave' not in st:
        st['tail_wave'] = 0.5 * math.sin(t * 1.7 + seed)


def perform(st, a, tl, dur, x, y, s, seed):
    """Physical moves the Creative Director can ask for (one per shot)."""
    k = clamp(tl / max(min(dur, 1.6), 0.3))
    rot = 0.0
    if a == 'jump':
        y -= math.sin(PI * clamp(tl / 0.8)) * 260 * s
        st.update(arms=[(-130, 40), (130, 40)], eyes='wide', mouth='open')
        st['squash'] = 0.85 if tl < 0.12 or 0.8 < tl < 0.95 else 1.08
    elif a == 'spin':
        rot = 2 * PI * ease(clamp(tl / 0.9)); y -= math.sin(PI * clamp(tl / 0.9)) * 80 * s
    elif a in ('fall', 'slip'):
        rot = (1.25 if a == 'fall' else -1.1) * back_out(clamp(tl / 0.45), 1.2)
        y += 90 * s * ease(clamp(tl / 0.45)); st.update(eyes='closed' if a == 'fall' else 'wide', mouth='o')
    elif a == 'run_across':
        x = lerp(-500, 1580, ease(clamp(tl / max(dur, 0.5)))); y -= abs(math.sin(tl * 18)) * 30 * s; rot = 0.12
    elif a in ('enter_left', 'enter_right'):
        sgn = -1 if a == 'enter_left' else 1
        x += sgn * 900 * (1 - ease(clamp(tl / 0.9))); y -= abs(math.sin(tl * 16)) * 22 * s * (tl < 0.9)
    elif a in ('exit_left', 'exit_right'):
        sgn = -1 if a == 'exit_left' else 1
        x += sgn * 1000 * ease(clamp((tl - max(dur - 1.0, 0)) / 0.9)); y -= abs(math.sin(tl * 16)) * 22 * s
    elif a == 'shiver':
        x += 6 * math.sin(tl * 60); st.update(eyes='wide', brows='sad')
    elif a == 'sneeze':
        if tl < 0.6:
            st.update(eyes='closed', mouth='o', head_off=(0, -20 * ease(tl / 0.6)))
        else:
            st.update(eyes='closed', mouth='open', head_off=(0, 30 * math.exp(-(tl - 0.6) * 6)))
            x += 8 * math.sin(tl * 50) * math.exp(-(tl - 0.6) * 5)
    elif a == 'shrug':
        up = math.sin(PI * clamp(tl / 0.8))
        st.update(arms=[(-150, 120 - 60 * up), (150, 120 - 60 * up)], brows='raised', mouth='flat')
        st['head_off'] = (0, 15 * up)
    elif a == 'facepalm':
        st.update(arms=[(-10, -10 + 20 * (1 - ease(k))), (40, 330)], eyes='closed', brows='sad', mouth='flat')
        st['tilt'] = st.get('tilt', 0) + 0.12
    elif a == 'point':
        st.update(arms=[(-40, 330), (230, 60)])
    elif a == 'wave':
        st['arms'] = [(-150, -60 + 40 * math.sin(tl * 9)), (40, 330)]
    elif a == 'dance':
        ph = tl * 2 * PI + seed
        st['arms'] = [(-120, -20 + 60 * math.sin(ph)), (120, -20 - 60 * math.sin(ph))]
        x += 25 * math.sin(ph) * s; y -= abs(math.sin(ph)) * 30 * s; rot = 0.12 * math.sin(ph)
    elif a == 'high_five':
        st.update(arms=[(-40, 330), (160, -90 + 40 * (1 - ease(k)))], eyes='happy', mouth='open')
    elif a == 'kneel':
        y += 70 * s * ease(k); st.update(arms=[(-130, 120), (130, 120)], eyes='happy', blush=True)
    elif a == 'hide':
        y += 420 * s * ease(k)
    elif a == 'peek':
        y += 420 * s * (1 - ease(k)) * 0.7
        st['look'] = (0.7 * math.sin(tl * 2), 0)
    elif a in ('hug', 'nuzzle'):
        st.update(arms=[(-150, 170), (150, 170)] if a == 'hug' else st.get('arms'), eyes='happy', blush=True,
                  mouth='smile')
        rot = (0.10 if a == 'hug' else 0.16) * ease(k) * st.pop('_lean', 1)
    return x, y, rot


def contact_shadow(ctx):
    g = cairo.RadialGradient(0, 352, 10, 0, 352, 170)
    g.add_color_stop_rgba(0, 0, 0, 0.08, 0.32)
    g.add_color_stop_rgba(1, 0, 0, 0.08, 0)
    ctx.save()
    ctx.translate(0, 352); ctx.scale(1, 0.17); ctx.translate(0, -352)
    ctx.arc(0, 352, 170, 0, 2 * PI)
    ctx.set_source(g); ctx.fill()
    ctx.restore()


def blur_surface(surf, r):
    from PIL import Image, ImageFilter
    buf = np.ndarray((H, surf.get_stride() // 4, 4), np.uint8, buffer=surf.get_data())[:, :W]
    # Blur at half size and scale back: looks the same on a soft background, much cheaper on CPU.
    im = Image.fromarray(np.ascontiguousarray(buf[:, :, :3]))
    im = im.resize((W // 2, H // 2), Image.BILINEAR).filter(ImageFilter.GaussianBlur(r / 2)).resize((W, H), Image.BILINEAR)
    buf[:, :, :3] = np.asarray(im)
    surf.mark_dirty()


def grade(ctx, night):
    ctx.save()
    ctx.set_operator(cairo.OPERATOR_SOFT_LIGHT)
    g = cairo.LinearGradient(0, 0, W * 0.4, H)
    if night:
        g.add_color_stop_rgba(0, 0.75, 0.8, 1.0, 0.45); g.add_color_stop_rgba(1, 0.2, 0.22, 0.45, 0.55)
    else:
        g.add_color_stop_rgba(0, 1.0, 0.93, 0.78, 0.5); g.add_color_stop_rgba(1, 0.45, 0.4, 0.55, 0.45)
    ctx.set_source(g); ctx.paint()
    ctx.restore()
    vignette(ctx, 0.32)


SEEDS = {'sheru': 0.4, 'mishti': 1.7, 'chiku': 2.3, 'grey': 0.9, 'black': 2.9, 'tux': 1.3, 'fluffy': 0.2,
         'aunty': 1.1, 'host': 2.0}


def draw_actor(ctx, TL, bt, n, t, tl):
    x, y, s, moving = actor_pos(bt, n, tl)
    st = dict(bt['pose'].get(n, {}))
    seed = SEEDS.get(n, 0.5)
    st.setdefault('blink', 0.0 if st.get('eyes') in ('happy', 'closed', 'heart') else
                  (1.0 if ((t + seed) % (3.1 + seed * 0.4)) < 0.11 else 0.0))
    st.setdefault('tail', 0.7 + 0.25 * math.sin(t * 2.2 + seed * 3))
    st.setdefault('tail_len', 190)
    spk, sx = speaker_x(bt, t)
    if 'look' not in st:
        if spk and spk != n and sx is not None:
            st['look'] = (0.85 if sx > x else -0.85, 0.0)
        elif spk == n:
            others = [v[0] for k, v in bt['to'].items() if k != n]
            if others:
                nearest = min(others, key=lambda ox: abs(ox - x))
                st['look'] = (0.6 if nearest > x else -0.6, 0.1)
        else:
            st['look'] = (0.0, 0.1)
    st['talk'] = talk_amp(TL, bt, n, t)
    if PRO:
        act(st, n, t, seed, spk == n)
    if st.pop('typing', False):
        st['arms'] = old.typing_arms(t)
        st['head_off'] = (0, 3 * math.sin(t * 25))
    if st.pop('cheer', False):
        st['arms'] = [(-110, -40 + 25 * math.sin(t * 14 + seed)), (110, -40 + 25 * math.cos(t * 14 + seed))]
        y -= abs(math.sin(t * 7 + seed)) * 25 * s
    if st.pop('dance', False):
        ph = t * 2 * PI * 1.0 + seed
        st['arms'] = [(-120, -20 + 60 * math.sin(ph)), (120, -20 - 60 * math.sin(ph))]
        x += 25 * math.sin(ph) * s
        y -= abs(math.sin(ph)) * 30 * s
        st['tilt'] = 0.12 * math.sin(ph)
    if st.pop('wave', False):
        st['arms'] = [(-150, -60 + 40 * math.sin(t * 9)), (40, 330)]
    if st.pop('sing', False):
        st['arms'] = [(-20, 200 + 15 * math.sin(t * 12)), (120, 140)]
    if st.pop('cry', False):
        st['tear'] = True
    a_ = st.pop('act', None)
    if a_:
        x, y, rot_a = perform(st, a_, tl, bt['dur'], x, y, s, seed)
        st['_rot'] = rot_a
    bob = st.pop('bob', 0.0)
    y += bob * math.sin(t * 6 + seed) * 10
    sq = 1 + 0.012 * math.sin(t * 2.5 + seed)
    st.setdefault('squash', sq)
    pr = st.pop('prop', None)
    flip = st.pop('flip', False)
    rot = st.pop('rot', 0.0) + st.pop('_rot', 0.0)
    style = STYLE_OF.get(n, n)
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(rot)
    ctx.scale(-s if flip else s, s)
    if PRO and not st.get('only_arms'):
        contact_shadow(ctx)
    if pr == 'laptop_small':
        S.prop(ctx, pr, t)
    draw_cat(ctx, style, st, t)
    if pr and pr != 'laptop_small':
        S.prop(ctx, pr, t)
    ctx.restore()
    return x, y, s


# ------------------------------------------------------------------ fx dispatch
def do_fx(ctx, TL, bt, fx, t, tl, apos):
    kind, _, arg = fx.partition(':')
    names = arg.split(',') if arg else []
    def head(n):
        return apos.get(n, (540, 900, 1.0))
    if kind == 'bulb':
        x, y, s = head(names[0])
        lightbulb(ctx, x, y - 230 * s - 20 * ease_out(tl * 3), 0.8 * s * back_out(min(1, tl * 4)), 1, 0.8)
    elif kind == 'hearts':
        for n in names:
            x, y, s = head(n)
            for i in range(3):
                kk = (tl + i * 0.45) % 1.4
                heart(ctx, x + (i - 1) * 50 * s + 15 * math.sin(kk * 6), y - 150 * s - kk * 170 * s, 44 * s,
                      hx('FF3B6B', 1 - kk / 1.4), 3)
    elif kind == 'bigheart':
        x1, y1, s1 = head(names[0]); x2, y2, s2 = head(names[1])
        sc = back_out(min(1, tl * 2.5)) * (1 + 0.06 * math.sin(tl * 8))
        heart(ctx, (x1 + x2) / 2, min(y1, y2) - 220, 220 * sc, hx('FF4F87', 0.95), 6)
    elif kind == 'notes':
        x, y, s = head(names[0])
        for i in range(5):
            kk = (tl + i * 0.33) % 1.6
            music_note(ctx, x + 60 * s + kk * 200, y - 40 * s - kk * 160 + 30 * math.sin(kk * 8 + i), 1.3 * s,
                       1 - kk / 1.6)
    elif kind == 'notesL':
        x, y, s = head(names[0])
        for i in range(5):
            kk = (tl + i * 0.33) % 1.6
            music_note(ctx, x - 60 * s - kk * 220, y + 20 * s - kk * 140 + 30 * math.sin(kk * 8 + i), 1.3 * s,
                       1 - kk / 1.6)
    elif kind == 'anger':
        x, y, s = head(names[0])
        anger_mark(ctx, x + 100 * s, y - 110 * s, 1.4 * s * back_out(min(1, tl * 4)))
    elif kind == 'sweat':
        x, y, s = head(names[0])
        S.sweat(ctx, x - 110 * s, y - 60 * s + 30 * (tl % 1), 1.6 * s)
    elif kind == 'stars':
        x, y, s = head(names[0])
        S.bonk_stars(ctx, t, x, y - 120 * s, s)
    elif kind == 'drips':
        x, y, s = head(names[0])
        S.drips(ctx, t, x, y - 60 * s, s)
    elif kind == 'sparkle':
        x, y, s = head(names[0])
        sparkle(ctx, x + 80 * s, y - 50 * s, 50 * s * math.sin(PI * clamp(tl / 0.6)))
    elif kind == 'splash':
        x, y, s = head(names[0])
        S.water_splash(ctx, tl, 830, 420, x, y - 60 * s)
    elif kind == 'money':
        ctx.save(); ctx.identity_matrix(); old.money_rain(ctx, tl); ctx.restore()
    elif kind == 'onenote':
        x, y, s = head(names[0])
        p = clamp(tl / 2.5)
        ctx.save(); ctx.translate(x + 120 * math.sin(tl * 2) * (1 - p), lerp(-100, y - 130 * s, p))
        ctx.rotate(0.5 * math.sin(tl * 3)); ctx.set_source_surface(old.NOTE, -110, -55); ctx.paint(); ctx.restore()
    elif kind == 'fireworks':
        S.fireworks(ctx, t, tl)
    elif kind == 'confetti':
        ctx.save(); ctx.identity_matrix(); S.confetti(ctx, tl); ctx.restore()
    elif kind == 'speed':
        ctx.save(); ctx.identity_matrix(); speed_lines(ctx, 540, 900, tl, 50, 520, 1500, (1, 1, 1), 0.5)
        ctx.restore()
    elif kind == 'drama':
        ctx.save(); ctx.identity_matrix(); speed_lines(ctx, 540, 900, tl, 50, 560, 1500, (0.1, 0, 0), 0.45)
        vignette(ctx, 0.8, (0.3, 0, 0.05)); ctx.restore()
    elif kind == 'flash':
        if tl < 0.25:
            ctx.save(); ctx.identity_matrix(); ctx.set_source_rgba(1, 1, 1, 1 - tl / 0.25); ctx.paint()
            ctx.restore()
    elif kind == 'text':
        msg = arg
        S.hindi_text(ctx, msg, 540, 420 - 20 * ease_out(tl * 2), int(110), col=hx('FFD93B')[:3], sw=10,
                     a=1.0, maxw=1000)
    elif kind == 'comic':
        x, y, s = head(names[0]) if len(names) > 1 else (540, 600, 1)
        word = names[-1]
        text(ctx, word, x, y - 260 * s, 100 * back_out(min(1, tl * 5)), col=hx('FFD93B')[:3], lw=12,
             a=1 - seg(tl, 0.9, 1.3))
    elif kind == 'jjj':
        pass


# ------------------------------------------------------------------ overlays
def subtitle(ctx, bt, t):
    for l in bt['lines']:
        if l['t0'] - 0.05 <= t <= l['t0'] + l['dur'] + 0.25:
            if l['spk'] == 'narrator':
                # The storyteller: no name, warm yellow, so it reads as narration.
                S.hindi_text(ctx, l['text'], 540, 1730, 54, col=(1, 0.93, 0.6), stroke=(0.1, 0.05, 0.05),
                             sw=7, maxw=1020)
                break
            name = bt['pose'].get(l['spk'], {}).get('character_name') or NAMES_HI.get(l['spk'], l['spk'])
            # "Name — line": a colon read like a doubled label when the line
            # starts with a name ("आरव: रोहन, ...").
            S.hindi_text(ctx, f'{name} — {l["text"]}', 540, 1730, 54, col=(1, 1, 1), stroke=(0.1, 0.05, 0.05),
                         sw=7, maxw=1020)
            break


# Chapter cards ("4. मैम की नज़र") are off: they slow a short story down.
CHAPTER_CARDS = os.environ.get('RGAI_STORY_CHAPTERS', '0') == '1'


def title_banner(ctx, TL, t):
    if not CHAPTER_CARDS:
        return
    for sc in TL.scenes:
        if sc['title'] and sc['t0'] <= t < sc['t0'] + 2.6:
            k = t - sc['t0']
            a = seg(k, 0, 0.3) * (1 - seg(k, 2.2, 2.6))
            y = 150 - 40 * (1 - ease_out(k * 3))
            rrect(ctx, 140, y - 70, 800, 130, 65)
            ctx.set_source_rgba(1, 0.3, 0.55, 0.92 * a)
            ctx.fill()
            S.hindi_text(ctx, sc['title'], 540, y - 4, 66, col=(1, 1, 1), a=a, maxw=760)


def overlay(ctx, TL, bt, t):
    """Subtitle, chapter card and scene fades: the same on the 2D and the 3D look."""
    subtitle(ctx, bt, t)
    title_banner(ctx, TL, t)
    # scene dip-to-black
    for s_ in TL.scenes:
        d = abs(t - s_['t0'])
        if d < 0.25 and s_['t0'] > 0 and s_['title']:
            ctx.set_source_rgba(0, 0, 0, 1 - d / 0.25)
            ctx.paint()
            break
    if t < 0.4:
        ctx.set_source_rgba(0, 0, 0, 1 - t / 0.4); ctx.paint()


def frame(TL, story, t):
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    bt = TL.beat_at(t)
    tl = t - bt['t0']
    sc = story[bt['scene']]
    setfn = SET_FN[bt['set']]
    o = dict(bt['opts'])
    special = o.pop('special', None)
    if special:
        special(ctx, TL, bt, t, tl)
        return surf
    cx, cy, z = cam_for(bt, t, tl)
    if PRO and z > 1.05:
        cx += 5 * math.sin(t * 0.7); cy += 4 * math.sin(t * 0.53 + 1)
    ctx.save()
    if PRO and z > 1.2:
        bs = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
        bc = cairo.Context(bs); bc.set_line_join(cairo.LINE_JOIN_ROUND)
        apply_cam(bc, cx, cy, z)
        setfn(bc, t, o, 'bg')
        blur_surface(bs, min(9.0, (z - 1.0) * 7))
        ctx.set_source_surface(bs, 0, 0); ctx.paint()
        apply_cam(ctx, cx, cy, z)
    else:
        apply_cam(ctx, cx, cy, z)
        setfn(ctx, t, o, 'bg')
    apos = {}
    names = list(bt['to'].keys())
    for n in names:
        if bt['layer'].get(n, 1) == 0:
            apos[n] = draw_actor(ctx, TL, bt, n, t, tl)
    setfn(ctx, t, o, 'mid')
    for n in names:
        if bt['layer'].get(n, 1) == 1:
            apos[n] = draw_actor(ctx, TL, bt, n, t, tl)
    setfn(ctx, t, o, 'fg')
    for n in names:
        if bt['layer'].get(n, 1) == 2:
            apos[n] = draw_actor(ctx, TL, bt, n, t, tl)
    for fx in bt['b'].fx:
        do_fx(ctx, TL, bt, fx, t, tl, apos)
    ctx.restore()
    if PRO:
        grade(ctx, bool(o.get('night')) or bt['set'] in ('roof', 'stage'))
    overlay(ctx, TL, bt, t)
    return surf
