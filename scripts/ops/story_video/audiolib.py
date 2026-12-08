"""Synthesised music + SFX for the cats short. Writes /tmp/catvid/mix.wav (60 s, 44.1 kHz stereo)."""
import numpy as np
from scipy.signal import butter, sosfilt, fftconvolve
import wave

SR = 44100
DUR = 1.0
N = int(SR * DUR)
rng = np.random.default_rng(7)
music = np.zeros((N, 2))
sfx = np.zeros((N, 2))


def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def tt(d):
    return np.arange(int(d * SR)) / SR


def lp(x, f, o=2):
    return sosfilt(butter(o, f, 'low', fs=SR, output='sos'), x)


def hp(x, f, o=2):
    return sosfilt(butter(o, f, 'high', fs=SR, output='sos'), x)


def bp(x, f1, f2, o=2):
    return sosfilt(butter(o, [f1, f2], 'band', fs=SR, output='sos'), x)


def add(buf, sig, t0, gain=1.0, pan=0.0):
    i = int(t0 * SR)
    if i >= N or i + len(sig) <= 0:
        return
    s = sig[: max(0, N - i)]
    l, r = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
    buf[i:i + len(s), 0] += s * gain * l * 1.414
    buf[i:i + len(s), 1] += s * gain * r * 1.414


def env(n, a=0.005, r=0.05):
    e = np.ones(n)
    na, nr = min(int(a * SR), n // 2), min(int(r * SR), n // 2)
    if na:
        e[:na] = np.linspace(0, 1, na)
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


# ---------------------------------------------------------------- instruments
def pizz(m, d=0.35, bright=1.0):
    f = mtof(m)
    t = tt(d)
    y = np.zeros_like(t)
    for k in range(1, 7):
        if f * k > 12000:
            break
        y += (1 / k ** 1.4) * np.sin(2 * np.pi * f * k * t) * np.exp(-t * (9 + 4 * k / bright))
    return y * env(len(t), 0.002, 0.03)


def bassoon(m, d=0.3):
    f = mtof(m)
    t = tt(d)
    ph = 2 * np.pi * f * t + 0.15 * np.sin(2 * np.pi * 5.5 * t)
    y = sum((1 / k) * np.sin(k * ph) for k in range(1, 14) if f * k < 8000)
    y = lp(y, 900)
    return y * env(len(t), 0.02, 0.08) * 0.6


def saw_chord(ms, d, trem=0.0, cutoff=2500):
    t = tt(d)
    y = np.zeros_like(t)
    for m in ms:
        f = mtof(m)
        for det in (-0.004, 0.004):
            ph = 2 * np.pi * f * (1 + det) * t
            y += sum((1 / k) * np.sin(k * ph) for k in range(1, 10) if f * k < 9000)
    y = lp(y, cutoff)
    if trem:
        y *= 0.6 + 0.4 * np.abs(np.sin(2 * np.pi * trem * t))
    return y / len(ms) * env(len(t), 0.35, 0.6)


def bell(f, d=1.2):
    t = tt(d)
    y = sum(a * np.sin(2 * np.pi * f * r * t) * np.exp(-t * dd) for r, a, dd in
            ((1, 1, 3), (2.76, 0.5, 5), (5.4, 0.25, 8), (8.9, 0.12, 12)))
    return y * env(len(t), 0.001, 0.05)


def noise(d):
    return rng.standard_normal(int(d * SR))


def kick(d=0.35):
    t = tt(d)
    f = 45 + 110 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)


def k808(m, d=0.7):
    t = tt(d)
    f0 = mtof(m)
    f = f0 * (1 + 1.5 * np.exp(-t * 40))
    y = np.tanh(1.8 * np.sin(2 * np.pi * np.cumsum(f) / SR)) * np.exp(-t * 3)
    return y * env(len(t), 0.001, 0.05)


def hat(d=0.05, open_=False):
    n = hp(noise(d if not open_ else 0.25), 7000)
    t = tt(len(n) / SR)
    return n * np.exp(-t * (60 if not open_ else 14)) * 0.5


def clap():
    n = bp(noise(0.25), 900, 3000)
    t = tt(0.25)
    e = np.exp(-t * 18)
    for off in (0.0, 0.012, 0.024):
        e += np.where(t >= off, np.exp(-(t - off) * 120), 0) * 0.6
    return n * e * 0.5


def square_stab(ms, d=0.25):
    t = tt(d)
    y = np.zeros_like(t)
    for m in ms:
        f = mtof(m)
        y += np.sign(np.sin(2 * np.pi * f * t)) * 0.3
    y = lp(y, 1800)
    return y / len(ms) * np.exp(-t * 6) * env(len(t), 0.003, 0.04)


# ---------------------------------------------------------------- sfx
def clicks(t0, t1, rate=14, gain=0.25, seed=0):
    r = np.random.default_rng(seed)
    t = t0
    while t < t1:
        n = noise(0.025)
        n = bp(n, 1800 + r.uniform(-400, 900), 6000) * np.exp(-tt(0.025) * 220)
        add(sfx, n, t, gain * r.uniform(0.6, 1.0), r.uniform(-0.3, 0.3))
        t += r.exponential(1 / rate) + 0.02


def swish(d=0.4, f0=500, f1=4000):
    n = noise(d)
    out = np.zeros_like(n)
    steps = 16
    L = len(n) // steps
    for i in range(steps):
        fc = f0 * (f1 / f0) ** (i / steps)
        seg = bp(n[i * L:(i + 1) * L], fc * 0.7, min(fc * 1.4, 18000))
        out[i * L:(i + 1) * L] = seg
    return out * np.sin(np.pi * np.linspace(0, 1, len(out))) ** 2


def slide(f0, f1, d, shape='sin', curve=1.0):
    t = tt(d)
    f = f0 + (f1 - f0) * (t / d) ** curve
    ph = 2 * np.pi * np.cumsum(f) / SR
    return np.sin(ph) * env(len(t), 0.01, 0.05)


def wolf_whistle():
    a = slide(1200, 2600, 0.32, curve=0.7) * 0.8
    gap = np.zeros(int(0.12 * SR))
    t = tt(0.65)
    f = 2700 - 1700 * (t / 0.65) ** 1.4 + 25 * np.sin(2 * np.pi * 6 * t)
    b = np.sin(2 * np.pi * np.cumsum(f) / SR) * env(len(t), 0.02, 0.12) * 0.8
    return np.concatenate([a, gap, b])


def meow(f0=600, d=0.6, up=1.4, end=0.8):
    t = tt(d)
    x = t / d
    pitch = f0 * np.interp(x, [0, 0.35, 1], [0.85, up, end])
    ph = 2 * np.pi * np.cumsum(pitch) / SR
    F1 = np.interp(x, [0, 0.3, 0.7, 1], [400, 900, 800, 450])
    F2 = np.interp(x, [0, 0.3, 0.7, 1], [1200, 2300, 1400, 900])
    y = np.zeros_like(t)
    for k in range(1, 18):
        fk = pitch * k
        amp = np.exp(-((fk - F1) / 250) ** 2) + 0.6 * np.exp(-((fk - F2) / 400) ** 2) + 0.05
        y += amp * np.sin(k * ph) * (fk < 10000)
    return y * env(len(t), 0.04, 0.15) * np.sin(np.pi * x) ** 0.5 * 0.4


def boing(d=0.6):
    t = tt(d)
    f = 180 + 120 * np.sin(2 * np.pi * 9 * t) * np.exp(-t * 4) + 200 * (t / d)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 4) * env(len(t), 0.003, 0.05)


def thump(d=0.3, f=90):
    t = tt(d)
    return (np.sin(2 * np.pi * np.cumsum(f * (1 + np.exp(-t * 25))) / SR) * np.exp(-t * 14)
            + lp(noise(d), 1500) * np.exp(-t * 30) * 0.6)


def boom():
    t = tt(3.0)
    f = 30 + 60 * np.exp(-t * 3)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 1.3)
    y += lp(noise(3.0), 250) * np.exp(-t * 2) * 0.8
    return y * env(len(t), 0.002, 0.3)


def tick():
    t = tt(0.06)
    return (bp(noise(0.06), 2500, 6000) * np.exp(-t * 150) + np.sin(2 * np.pi * 1800 * t) * np.exp(-t * 90) * 0.3)


def scratch():
    t = tt(0.45)
    f = 300 + 900 * np.abs(np.sin(2 * np.pi * 3.5 * t))
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR)
    return (tone * 0.5 + bp(noise(0.45), 800, 3000) * 0.6) * env(len(t), 0.005, 0.08)


def huff():
    t = tt(0.5)
    return bp(noise(0.5), 300, 1800) * np.exp(-t * 7) * env(len(t), 0.02, 0.05)


def ding():
    return bell(1568, 1.2) * 0.5 + bell(2093, 1.2) * 0.3


def kaching():
    t = tt(0.15)
    mech = bp(noise(0.15), 1500, 6000) * np.exp(-t * 40)
    return np.concatenate([mech, np.zeros(int(0.05 * SR))]), bell(2637, 1.4) * 0.6 + bell(3520, 1.4) * 0.4


def coin(seed):
    r = np.random.default_rng(seed)
    f = r.uniform(3000, 5200)
    return bell(f, 0.4) * 0.4


def riser(d):
    n = noise(d)
    out = np.zeros_like(n)
    steps = 40
    L = len(n) // steps
    for i in range(steps):
        fc = 300 * (6000 / 300) ** (i / steps)
        out[i * L:(i + 1) * L] = bp(n[i * L:(i + 1) * L], fc * 0.8, min(fc * 1.25, 18000))
    return out * np.linspace(0, 1, len(out)) ** 2


def giggle():
    out = np.zeros(int(0.9 * SR))
    for i in range(5):
        m = meow(900 + i * 40, 0.12, 1.2, 1.0)
        i0 = int(i * 0.16 * SR)
        out[i0:i0 + len(m)] += m
    return out


