# Story asset library (characters and backgrounds)

Owner request 2026-12-16: there should always be a library of characters and
surroundings, so a new story does not need new art. Owner's pick: **ChatGPT
art for the main cast and hero places + free CC0 packs as fill**. CPU only,
no GPU, no paid tools.

## Where it lives

`scripts/ops/story_video/library/`

| File | What |
|------|------|
| `catalog.json` | The list of every character and background, with tags, source, licence and status |
| `backgrounds/*.png` | Ready image backgrounds, 1480x1920 (the 1080x1920 frame + 200 px each side for camera moves) |
| `kenney_bg_redux/` | 90 CC0 parts (clouds, hills, mountains, trees, houses, castle, fence, sun, moon) + `License.txt` |
| `recipes.json` | Layer recipes that turn the parts into backgrounds |
| `LICENSES.md` | Licences and the rule for adding packs |

Code: `story_library.py` (load, `find(location=..., time=...)`, `validate()`),
`tools/build_library_backgrounds.py` (Pillow, run once, output committed).

## Status

- `ready`: file in the repo, the renderer can use it, the story writer is offered it.
- `candidate`: made (e.g. Raju, village lane and jungle clearing from PR #1445), waiting for the owner's OK.
- `planned`: still to be made (the rest of the PR #1445 list).

Owner characters (`art_*`) marked `ready` mean: pictures received, sorted and
stored. **The renderer does not draw them yet**; stories still use the current
characters until the cutting and outfit-by-scene step is built.

## Owner's cast (2027-01-01)

Raju, Meera, Arjun, Pooja and Rohit (60 pictures, ready, `role: main`) and a
village lane. Maa is next in the main cast. Kabir (2 kits, candidate: more
realistic style, no loose arms) is a guest or extra, `role: guest`. Each
character has an `art` list: `kind` (sheet, face, expressions, poses, outfit),
`outfit`, `blob`, `sha256`, `alt: true` for a second version, and `note` for
what to fix or watch. The full-size PNGs are only in the private DEV Blob
container `retailgrowth-assets`, under `story-art/owner-2027-01/`. This repo is
public, so do not commit them here without the owner's OK.

## Tags

Backgrounds: `location` (village, city, jungle, forest, school, home, market,
river, fields, hills, meadow, mountains, desert, snow, kingdom, ...), `time`
(day, dusk, night), `mood`, `region` (india, generic), `season`, `style`,
and `staging` (indoor/outdoor: where actors stand).
Characters: `species`, `variants` (hair, skin, faces...), `lip_sync`, and for
owner art `rig` (sheet, mouths A-X, poses).

## How it is used

- `creative_director_story.SETS` adds every ready image background, so
  every story writer (Narrative V2, narrator writer, Story Room) can pick it
  by key, e.g. `lib_village_outskirts`.
- `engine.SET_FN` draws it on the background layer; `director.SET_MAP` marks
  night sets so the grade darkens them; outdoor sets stage actors like
  `village`.
- The 10 built-in cairo sets stay as they were and are catalogued too.

## Add art

1. CC0 pack: put the parts and the licence file under `library/`, add a
   `sources` entry, add recipes, run the build tool, add catalog entries.
2. Owner's ChatGPT art: after the owner approves a candidate, copy it to
   `library/backgrounds/` at 1480x1920 (extend the sides), set `status` to
   `ready` and give it a `set` key.
3. Run `python scripts/ops/story_video/story_library.py`: it prints `BAD`
   lines and exits 1 if anything is missing.

## Links

- PR #1445: ChatGPT art kit (characters + backgrounds, draft).
- PR #1449: 100 character profiles and availability check (names, looks,
  voices). Profiles can point at catalog ids once their art exists.
- Next step after this: 3D sets from Quaternius CC0 kits rendered once in
  Blender on CPU (more angles of the same place), only if the owner wants.
