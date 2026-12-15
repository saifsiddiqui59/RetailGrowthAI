"""Raju puppet test (PR 1445): blinks, Rhubarb mouth shapes, breathing/sway, camera push. CPU, PIL.

Usage: python puppet_test.py BACKGROUND.png OUT_FRAMES_DIR RHUBARB.tsv
Voice: Kokoro hm_psi pitched up 1.2x; mouths: rhubarb -r phonetic -f tsv voice.wav
"""
import math, sys, numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage as nd
ART = __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "assets", "story_art", "characters") + "/"
BG, OUT, TSV, FPS, W, H = sys.argv[1], sys.argv[2], sys.argv[3], 25, 1080, 1920

def cutout(im, border_only=True):
    a = np.asarray(im.convert("RGB")).astype(np.int16)
    white = a.min(axis=2) > 232
    if border_only:
        lab, _ = nd.label(white)
        edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
        white = np.isin(lab, list(edge))
    alpha = np.where(white, 0, 255).astype(np.uint8)
    alpha = np.asarray(Image.fromarray(alpha).filter(ImageFilter.GaussianBlur(0.8)))
    rgba = np.dstack([a.astype(np.uint8), alpha])
    return Image.fromarray(rgba, "RGBA")

sheet = Image.open(ART + "raju_sheet.png").convert("RGB")
face = Image.open(ART + "raju_face.png").convert("RGB")
body = sheet.crop((35, 20, 530, 1000))            # front view
OX, OY = 35, 20
skin = tuple(int(v) for v in np.median(np.asarray(sheet.crop((268, 262, 298, 272))).reshape(-1, 3), axis=0))

def part(box, scale):
    p = cutout(face.crop(box), border_only=False)
    return p.resize((max(1, int(p.width * scale)), max(1, int(p.height * scale))), Image.LANCZOS)

MOUTH_BOX = {"A": (48,110,176,200), "B": (219,110,343,200), "C": (386,110,504,210), "D": (549,95,673,215),
             "E": (733,95,813,215), "F": (891,110,969,205), "G": (1031,120,1150,195), "H": (1194,110,1317,200),
             "X": (1362,130,1481,185)}
MS = 0.46
mouths = {k: part(b, MS) for k, b in MOUTH_BOX.items()}
closed = [part((470,480,550,515), 0.62), part((566,480,646,515), 0.62)]

def base(blink, mouth):
    im = body.copy().convert("RGBA")
    d = ImageDraw.Draw(im)
    mx, my = 283 - OX, 247 - OY
    d.ellipse((mx-38, my-14, mx+38, my+15), fill=skin)
    m = mouths[mouth]; im.alpha_composite(m, (mx - m.width//2, my - m.height//2))
    if blink:
        for (ex, ey), c in zip(((242-OX, 193-OY), (326-OX, 193-OY)), closed):
            d.ellipse((ex-23, ey-22, ex+23, ey+22), fill=skin)
            im.alpha_composite(c, (ex - c.width//2, ey - c.height//2 + 4))
    return im

body = cutout(body)
cues = [(float(t), s) for t, s in (l.split() for l in open(TSV) if l.strip())]
dur = cues[-1][0] + 0.6
def mouth_at(t):
    s = "X"
    for ct, cs in cues:
        if ct <= t: s = cs
    return s
blinks = [1.4, 4.1, 6.6, 9.0]
bg = Image.open(BG).convert("RGB"); bg = bg.resize((1280, 1920), Image.LANCZOS).crop((100, 0, 1180, 1920))
n = int(dur * FPS)
for i in range(n):
    t = i / FPS
    blink = any(b <= t < b + 0.13 for b in blinks)
    fig = base(blink, mouth_at(t))
    s = 1.12 * (1 + 0.008 * math.sin(2 * math.pi * t / 3.2))
    fig = fig.resize((int(fig.width * 1.12), int(fig.height * s)), Image.BICUBIC)
    fig = fig.rotate(1.2 * math.sin(2 * math.pi * t / 4.5), resample=Image.BICUBIC, center=(fig.width // 2, fig.height), expand=False)
    frame = bg.copy().convert("RGBA")
    frame.alpha_composite(fig, (W // 2 - fig.width // 2, 1840 - fig.height))
    # camera: medium shot pushing in, then a cut to a close-up at the midpoint
    if t < dur / 2:
        z = 1.0 + 0.06 * t / (dur / 2); cx, cy = W / 2, 1250
    else:
        z = 1.9 + 0.05 * (t - dur / 2) / (dur / 2); cx, cy = W / 2, 980
    cw, ch = W / z, H / z
    box = (int(cx - cw / 2), int(max(0, min(H - ch, cy - ch / 2))), int(cx + cw / 2), 0)
    box = (box[0], box[1], box[2], int(box[1] + ch))
    frame.convert("RGB").crop(box).resize((W, H), Image.LANCZOS).save(f"{OUT}/f{i:04d}.jpg", quality=90)
print("frames", n, "dur", round(dur, 2))
