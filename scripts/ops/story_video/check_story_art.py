"""Check the ChatGPT-made story art kit against manifest.json (stdlib only).

Usage: python scripts/ops/story_video/check_story_art.py [--priority N]
Prints OK/MISSING/BAD per file and exits 1 if any BAD (MISSING is allowed while work is in progress,
unless --strict).
"""
import argparse, json, os, struct, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "story_art")
TOL = 0.02


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def close(got, want):
    return all(abs(g - w) <= w * TOL for g, w in zip(got, want))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--priority", type=int, default=3, help="check items up to this priority")
    ap.add_argument("--strict", action="store_true", help="treat MISSING as failure")
    a = ap.parse_args()
    m = json.load(open(os.path.join(ROOT, "manifest.json"), encoding="utf-8"))
    want = []
    for c in m["characters"]:
        if c["priority"] > a.priority:
            continue
        parts = m["character_files"] if c["kind"] == "person" else m["animal_files"]
        want += [(f"characters/{c['id']}_{p}.png", tuple(m["sizes"]["character"])) for p in parts]
    for b in m["backgrounds"]:
        if b["priority"] <= a.priority:
            want.append((f"backgrounds/{b['id']}.png", tuple(m["sizes"]["background"])))
    known = {w for w, _ in want}
    bad = missing = 0
    for rel, size in want:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            print(f"MISSING {rel}"); missing += 1; continue
        got = png_size(p)
        if got is None:
            print(f"BAD     {rel}: not a PNG file"); bad += 1
        elif not close(got, size):
            print(f"BAD     {rel}: {got[0]}x{got[1]}, want {size[0]}x{size[1]}"); bad += 1
        else:
            print(f"OK      {rel}")
    for d in ("characters", "backgrounds"):
        for n in sorted(os.listdir(os.path.join(ROOT, d))):
            if n != ".gitkeep" and f"{d}/{n}" not in known and a.priority >= 3:
                print(f"BAD     {d}/{n}: name not in manifest.json"); bad += 1
    if bad == 0 and (missing == 0 or not a.strict):
        print("ALL OK" if missing == 0 else f"OK so far ({missing} still missing)")
    sys.exit(1 if bad or (a.strict and missing) else 0)


if __name__ == "__main__":
    main()
