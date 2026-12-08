"""Music + SFX + dialogue mix for a timeline export. Usage: audio2.py timeline.json out.wav"""
import sys, json
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
import numpy as np
import soundfile as sf
import audiolib as A
from audiolib import SR, pizz, bassoon, saw_chord, bell, noise, kick, k808, hat, clap, square_stab, lp, hp, bp, tt
from audiolib import swish, slide, wolf_whistle, meow, boing, thump, boom, tick, scratch, huff, ding, kaching, coin
from audiolib import riser, giggle, env

import os
VO_DIR = os.environ.get('RGAI_STORY_WORK', '/tmp/rgai-story') + '/vo'
TLJ = json.load(open(sys.argv[1]))
TOTAL = TLJ['total'] + 0.5
N = int(SR * TOTAL)
music = np.zeros((N, 2))
sfx = np.zeros((N, 2))
dlg = np.zeros((N, 2))
rng = np.random.default_rng(3)


def add(buf, sig, t0, gain=1.0, pan=0.0):
    i = int(t0 * SR)
    if i >= N or len(sig) == 0:
        return
    s = sig[:max(0, N - i)]
    l, r = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
    buf[i:i + len(s), 0] += s * gain * l * 1.414
    buf[i:i + len(s), 1] += s * gain * r * 1.414


# ------------------------------------------------------------------ music styles (each fills [t0, t1))
PAT = [[72, None, 76, 79, 76, None, 72, None], [74, None, 71, 74, 79, None, 74, None],
       [72, 76, 81, None, 79, 76, 72, None], [77, None, 74, 77, 79, 77, 76, 74]]
ROOT = [48, 43, 45, 41]


def m_theme(buf, t0, t1, g=1.0):
    k, t = 0, t0
    while t < t1 - 0.3:
        for i, m in enumerate(PAT[k % 4]):
            if m and t + i * 0.25 < t1:
                add(buf, pizz(m, 0.3), t + i * 0.25, 0.5 * g, 0.2)
        for b in range(4):
            if t + b * 0.5 < t1:
                r = ROOT[k % 4] + (0 if b % 2 == 0 else 7)
                add(buf, pizz(r - 12, 0.4, 0.6), t + b * 0.5, 0.7 * g, -0.2)
        t += 2.0
        k += 1


def m_sneak(buf, t0, t1, g=1.0):
    seq = [45, 48, 52, 51, 52, 55, 54, 53, 52, None, 45, None]
    t, i = t0, 0
    while t < t1 - 0.3:
        m = seq[i % len(seq)]
        if m:
            add(buf, bassoon(m, 0.32), t, 0.45 * g)
            add(buf, pizz(m - 12, 0.3, 0.6), t, 0.25 * g)
        t += 0.5
        i += 1


def strum(chord, d=1.6, detune=0.0):
    out = np.zeros(int(d * SR))
    for i, m in enumerate(chord):
        s = pizz(m + detune * (i % 2), d - i * 0.025, 1.6)
        j = int(i * 0.025 * SR)
        out[j:j + len(s)] += s
    return out * 0.5


def m_guitar(buf, t0, t1, g=1.0):
    chords = [[52, 55, 59, 64], [50, 53, 57, 62], [48, 52, 55, 60], [47, 50, 55, 59]]
    t, k = t0, 0
    while t < t1 - 0.3:
        c = chords[k % 4]
        for off in (0, 0.75, 1.0, 1.5):
            if t + off < t1:
                add(buf, strum(c, 0.7, detune=0.4), t + off, 0.5 * g, 0.1)
        t += 2.0
        k += 1


def m_drop(buf, t0, t1, g=1.0):
    stabs = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]
    roots = [33, 29, 36, 31]
    t, bar = t0, 0
    while t < t1 - 0.3:
        for off in (0.0, 0.75, 1.25):
            if t + off < t1:
                add(buf, k808(roots[bar % 4], 0.7), t + off, 0.5 * g)
        add(buf, kick(), t, 0.7 * g)
        if t + 1.0 < t1:
            add(buf, clap(), t + 1.0, 0.5 * g)
        for h in range(16):
            if t + h * 0.125 < t1:
                add(buf, hat(), t + h * 0.125, (0.22 if h % 2 == 0 else 0.13) * g, 0.3)
        for off in (0.0, 0.75):
            if t + off < t1:
                add(buf, square_stab(stabs[bar % 4], 0.3), t + off, 0.3 * g)
        t += 2.0
        bar += 1


def piano(m, d=1.8):
    f = A.mtof(m)
    t = tt(d)
    y = sum((0.6 ** (k - 1)) * np.sin(2 * np.pi * f * k * t) * np.exp(-t * (1.5 + k)) for k in range(1, 6))
    return y * env(len(t), 0.003, 0.2)


def m_piano(buf, t0, t1, g=1.0):
    prog = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]
    t, k = t0, 0
    while t < t1 - 0.3:
        c = prog[k % 4]
        add(buf, saw_chord([c[0] - 12] + c, min(4.0, t1 - t), cutoff=1200), t, 0.12 * g)
        for i, m in enumerate([c[0], c[1], c[2], c[1] + 12, c[2], c[1]]):
            if t + i * 0.66 < t1:
                add(buf, piano(m + 12, 1.6), t + i * 0.66, 0.35 * g, 0.2 * ((i % 2) * 2 - 1))
        t += 4.0
        k += 1


def m_dance(buf, t0, t1, g=1.0):
    prog = [[60, 64, 67], [57, 60, 64], [53, 57, 60], [55, 59, 62]]
    mel = [79, 76, 79, 81, 79, 76, 74, 76]
    t, k = t0, 0
    while t < t1 - 0.3:
        c = prog[k % 4]
        for b in range(4):
            tb = t + b * 0.5
            if tb >= t1:
                break
            add(buf, kick(), tb, 0.7 * g)
            add(buf, hat(), tb + 0.25, 0.25 * g, 0.3)
            if b % 2:
                add(buf, clap(), tb, 0.4 * g)
            add(buf, pizz(c[0] - 24, 0.3, 0.6), tb + 0.25, 0.6 * g)
            add(buf, square_stab(c, 0.2), tb + 0.25, 0.22 * g)
        for i, m in enumerate(mel):
            if t + i * 0.25 < t1:
                add(buf, pizz(m + (k % 2) * 2, 0.25), t + i * 0.25, 0.3 * g, -0.2)
        t += 2.0
        k += 1


STYLE = {'theme': m_theme, 'sneak': m_sneak, 'guitar': m_guitar, 'drop': m_drop, 'piano': m_piano,
         'dance': m_dance}

# segments: beat music override else scene music
segs = []
scene_of = []
for b in TLJ['beats']:
    sc = next(s for s in TLJ['scenes'] if s['t0'] <= b['t0'] + 1e-6 < s['t1'] + 1e-6)
    style = b.get('music') or sc['music']
    if segs and segs[-1][2] == style:
        segs[-1][1] = b['t0'] + b['dur']
    else:
        segs.append([b['t0'], b['t0'] + b['dur'], style])
for t0, t1, style in segs:
    if style in STYLE and t1 - t0 > 0.5:
        seg = np.zeros_like(music)
        STYLE[style](seg, t0, t1)
        i0, i1 = int(t0 * SR), int(t1 * SR)
        f = int(0.3 * SR)
        w = np.zeros(N)
        w[i0:i1] = 1
        w[i0:i0 + f] = np.linspace(0, 1, f)
        w[max(i0, i1 - f):i1] = np.linspace(1, 0, i1 - max(i0, i1 - f))
        music += seg * w[:, None]


# ------------------------------------------------------------------ sfx
def clicks(t0, dur=1.2, rate=14, g=0.3):
    t = t0
    while t < t0 + dur:
        n = bp(noise(0.025), 1800 + rng.uniform(-400, 900), 6000) * np.exp(-tt(0.025) * 220)
        add(sfx, n, t, g * rng.uniform(0.6, 1.0), rng.uniform(-0.3, 0.3))
        t += rng.exponential(1 / rate) + 0.02


def crickets(t0, d=3.0):
    for k in range(int(d * 3)):
        tc = t0 + k / 3 + rng.uniform(0, 0.1)
        ch = np.sin(2 * np.pi * 4500 * tt(0.12)) * (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 30 * tt(0.12))))
        add(sfx, ch * np.exp(-tt(0.12) * 10), tc, 0.05, rng.uniform(-0.8, 0.8))


def crowd(t0, d=2.5, g=0.25):
    n = bp(noise(d), 300, 2500)
    n *= 0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 3 * tt(d)))
    add(sfx, n * env(len(n), 0.3, 0.5), t0, g)


def cheer(t0):
    crowd(t0, 2.5, 0.3)
    for i in range(6):
        add(sfx, meow(rng.uniform(420, 750), 0.6, 1.4, 1.1), t0 + i * 0.2, 0.3, rng.uniform(-0.8, 0.8))


def fail(t0):
    for i, m in enumerate((55, 54, 53, 52)):
        add(sfx, saw_chord([m], 0.45 if i < 3 else 1.2, cutoff=1400), t0 + i * 0.45, 0.35)


def drumroll(t0, d=1.6):
    t = t0
    while t < t0 + d:
        add(sfx, bp(noise(0.05), 150, 4000) * np.exp(-tt(0.05) * 60), t, 0.18 + 0.2 * (t - t0) / d)
        t += 0.045


def fireworks_s(t0):
    add(sfx, boom()[:int(1.2 * SR)], t0, 0.35)
    for i in range(14):
        add(sfx, hp(noise(0.03), 3000) * np.exp(-tt(0.03) * 120), t0 + 0.4 + rng.uniform(0, 0.8), 0.25,
            rng.uniform(-0.8, 0.8))


def chime(t0):
    for i, f in enumerate((1047, 1319, 1568, 2093)):
        add(sfx, bell(f, 1.2), t0 + i * 0.09, 0.25, 0.3)


SFX = {
    'typing': lambda t: clicks(t), 'mash': lambda t: clicks(t, 2.6, 30, 0.45),
    'hop': lambda t: add(sfx, slide(400, 900, 0.35), t, 0.15), 'land': lambda t: add(sfx, thump(0.2, 140), t, 0.35),
    'whistle': lambda t: add(sfx, wolf_whistle(), t, 0.55, -0.3),
    'run': lambda t: [add(sfx, thump(0.08, 160 + (i % 3) * 30), t + i * 0.09, 0.12, (-1) ** i * 0.6) for i in range(20)],
    'skid': lambda t: add(sfx, bp(noise(0.3), 1500, 5000) * np.exp(-tt(0.3) * 10), t, 0.25, 0.3),
    'cheer': cheer, 'giggle': lambda t: add(sfx, giggle(), t, 0.5), 'boing': lambda t: add(sfx, boing(), t, 0.5),
    'slam': lambda t: add(sfx, thump(0.4, 70), t, 0.9), 'boink': lambda t: add(sfx, boing(0.4), t, 0.5),
    'kaching': lambda t: (add(sfx, kaching()[0], t, 0.6), add(sfx, kaching()[1], t + 0.2, 0.6)),
    'strum': lambda t: add(sfx, strum([52, 55, 59, 64], 1.2, 0.6), t, 0.6),
    'splash': lambda t: add(sfx, lp(noise(0.8), 2500) * np.exp(-tt(0.8) * 5), t, 0.7),
    'drip': lambda t: add(sfx, bell(1800, 0.2), t, 0.15),
    'knock': lambda t: add(sfx, thump(0.15, 200), t, 0.6),
    'door': lambda t: add(sfx, slide(300, 500, 0.6) * 0.5, t, 0.2),
    'doorclose': lambda t: add(sfx, thump(0.3, 90), t, 0.6),
    'drumroll': drumroll, 'crowd': crowd, 'gasp': lambda t: add(sfx, swish(0.4, 600, 2500), t, 0.3),
    'crickets': crickets, 'aww': lambda t: [add(sfx, meow(f, 0.9, 1.1, 0.8), t + i * 0.1, 0.25, p)
                                            for i, (f, p) in enumerate(((500, -0.6), (650, 0.6), (420, 0)))],
    'chime': chime, 'fail': fail, 'record': lambda t: add(sfx, scratch(), t, 0.5),
    'idea': lambda t: add(sfx, bell(2093, 1.0) * 0.6 + bell(3136, 1.0) * 0.4, t, 0.45),
    'glint': lambda t: add(sfx, bell(3500, 0.6), t, 0.25, 0.3),
    'fireworks': fireworks_s, 'steps': lambda t: [add(sfx, thump(0.1, 120), t + i * 0.25, 0.15) for i in range(6)],
    'huff': lambda t: add(sfx, huff(), t, 0.6), 'lift': lambda t: add(sfx, slide(300, 700, 0.5), t, 0.2),
    'whee': lambda t: add(sfx, meow(900, 1.1, 1.6, 0.9), t, 0.4),
    'tick': lambda t: add(sfx, tick(), t, 0.5), 'flutter': lambda t: add(sfx, swish(1.2, 2000, 600), t, 0.2),
    'laptop': lambda t: add(sfx, thump(0.1, 300), t, 0.3),
    'poweroff': lambda t: add(sfx, slide(900, 200, 0.4), t, 0.15),
    'projector': lambda t: (add(sfx, thump(0.08, 400), t, 0.3), add(sfx, lp(noise(2.0), 300) * 0.3, t, 0.15)),
    'crunch': lambda t: add(sfx, bp(noise(0.25), 1000, 6000) * np.exp(-tt(0.25) * 12), t, 0.3),
    'marker': lambda t: add(sfx, slide(2500, 3200, 0.35) * 0.3, t, 0.12),
    'window': lambda t: add(sfx, slide(250, 420, 0.5) * 0.5, t, 0.2),
    'blink': lambda t: add(sfx, bell(2600, 0.15), t, 0.1),
    'drop': lambda t: add(sfx, boom()[:int(1.5 * SR)], t, 0.5),
}
for name, t in TLJ['sfx']:
    if name in SFX:
        SFX[name](t)

# ------------------------------------------------------------------ dialogue
for l in TLJ['lines']:
    y, sr = sf.read(os.path.join(VO_DIR, l["id"] + ".wav"))
    if sr != SR:
        continue
    pan = 0.0
    add(dlg, y, l['t0'], 1.0, pan)

# ducking: music down while someone speaks
act = np.abs(dlg[:, 0])
win = int(0.25 * SR)
k = np.ones(win) / win
envd = np.convolve(act, k, mode='same')
envd = np.clip(envd / (np.percentile(envd[envd > 0], 60) + 1e-9), 0, 1) if np.any(envd > 0) else envd
duck = 1 - 0.6 * envd

music = A.lp(music.T, 9000).T if False else music
mix = music * 0.45 * duck[:, None] + sfx * 0.8 + dlg * 1.0
mix = A.np.clip(mix / (np.max(np.abs(mix)) * 1.05), -1, 1)
sf.write(sys.argv[2], mix, SR)
print('audio s', round(TOTAL, 1))
