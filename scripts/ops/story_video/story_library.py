"""Permanent story asset library: characters, backgrounds and layers.

library/catalog.json is the single list of what exists, with tags (location,
time, mood, staging), source and licence, and a status:
  ready     - file in the repo, the renderer can use it
              (owner characters: art in private Blob, not drawn yet)
  candidate - made (e.g. owner's ChatGPT art), waiting for the owner's OK
  planned   - still to be made
The story writer only sees ready backgrounds, so it never asks for a place
that has no art. CPU only; images are pre-built (tools/build_library_backgrounds.py).
"""
import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
CATALOG = HERE / "library" / "catalog.json"
STATUSES = ("ready", "candidate", "planned")
FRAME_W = 1080
MARGIN = 200  # library images are 1480 wide: the frame plus room for camera moves


@lru_cache(maxsize=1)
def catalog():
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def backgrounds(status="ready"):
    return [b for b in catalog()["backgrounds"] if status is None or b["status"] == status]


def characters(status=None):
    return [c for c in catalog()["characters"] if status is None or c["status"] == status]


def find(kind="background", status="ready", **tags):
    """find(location="village", time="night") -> matching entries.
    A list tag matches when it contains the value."""
    items = backgrounds(status) if kind == "background" else characters(status)
    out = []
    for it in items:
        t = it.get("tags", {})
        ok = True
        for k, v in tags.items():
            have = t.get(k, it.get(k))
            ok = ok and (v in have if isinstance(have, list) else have == v)
        if ok:
            out.append(it)
    return out


def library_sets():
    """Ready image backgrounds the renderer can draw: set key -> entry."""
    return {b["set"]: b for b in backgrounds("ready") if b.get("file")}


def stored_art():
    """Owner originals kept in private Blob: {blob, sha256, bytes, ...}."""
    cat = catalog()
    return [a for c in cat["characters"] for a in c.get("art", [])] + [
        b["original"] for b in cat["backgrounds"] if "original" in b]


def writer_sets():
    """Set key -> description, for the story writer's list of places."""
    return {k: b["writer"] for k, b in library_sets().items()}


def set_map():
    """director.SET_MAP entries for library sets."""
    return {k: (k, {"night": True} if b["tags"].get("time") == "night" else {}) for k, b in library_sets().items()}


def set_functions():
    """engine.SET_FN entries: draw the library image on the 'bg' layer."""
    import cairo

    cache = {}

    def make(key, rel):
        def draw(ctx, t, o, layer):
            if layer != "bg":
                return
            surf = cache.get(key)
            if surf is None:
                surf = cache[key] = cairo.ImageSurface.create_from_png(str(HERE / rel))
            ctx.set_source_surface(surf, -MARGIN, 0)
            ctx.paint()
        return draw

    return {k: make(k, b["file"]) for k, b in library_sets().items()}


def validate():
    """Problems in the catalog, as a list of strings (empty = fine)."""
    cat = catalog()
    errs, seen = [], set()
    voc = cat["vocabulary"]
    for group in ("characters", "backgrounds"):
        for it in cat[group]:
            i = it.get("id")
            if not i or i in seen:
                errs.append(f"{group}: missing or duplicate id {i!r}")
            seen.add(i)
            if it.get("status") not in STATUSES:
                errs.append(f"{i}: bad status {it.get('status')!r}")
            src = cat["sources"].get(it.get("source"))
            if not src or not src.get("licence"):
                errs.append(f"{i}: unknown source or no licence")
            elif src.get("licence_file") and not (HERE / src["licence_file"]).is_file():
                errs.append(f"{i}: licence file missing {src['licence_file']}")
            if group == "backgrounds":
                t = it.get("tags", {})
                for loc in t.get("location", []):
                    if loc not in voc["location"]:
                        errs.append(f"{i}: location {loc!r} not in vocabulary")
                if t.get("time") not in voc["time"]:
                    errs.append(f"{i}: bad time {t.get('time')!r}")
                if it.get("staging") not in voc["staging"]:
                    errs.append(f"{i}: bad staging {it.get('staging')!r}")
                if it["status"] == "ready" and it.get("file") and not (HERE / it["file"]).is_file():
                    errs.append(f"{i}: ready but file missing {it['file']}")
                if it["status"] == "ready" and not it.get("set"):
                    errs.append(f"{i}: ready background without a set key")
    art = stored_art()
    for a in art:
        if not a["blob"].startswith(cat["art_store"]["prefix"]) or len(a["sha256"]) != 64:
            errs.append(f"bad stored art {a['blob']}")
    if len({a["blob"] for a in art}) != len(art) or len({a["sha256"] for a in art}) != len(art):
        errs.append("stored art: duplicate blob name or picture")
    for c in cat["characters"]:
        if c["source"] == "owner_chatgpt" and c["status"] == "ready":
            missing = {"sheet", "face", "expressions", "poses", "outfit"} - {a["kind"] for a in c.get("art", [])}
            if missing:
                errs.append(f"{c['id']}: ready but no {sorted(missing)} picture")
    return errs


if __name__ == "__main__":
    import sys
    problems = validate()
    for p in problems:
        print("BAD", p)
    cat = catalog()
    for group in ("characters", "backgrounds"):
        counts = {s: sum(1 for x in cat[group] if x["status"] == s) for s in STATUSES}
        print(group, counts)
    sys.exit(1 if problems else 0)
