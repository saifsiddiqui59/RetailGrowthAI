# Story asset library: licences

Everything here is free for commercial use. No GPU and no paid assets were used.

## kenney_bg_redux/ and backgrounds/lib_*

- Pack: Background Elements Redux by Kenney (www.kenney.nl), 26-02-2019.
- Licence: CC0 1.0 Universal (public domain), see `kenney_bg_redux/License.txt`.
- Downloaded from the official mirror https://opengameart.org/content/background-elements-redux.
- Credit is not required. "Backgrounds: Kenney (kenney.nl)" is a courtesy.
- `backgrounds/*.png` are new images composed from these parts by
  `tools/build_library_backgrounds.py` with `recipes.json`.

## Characters

Open Peeps (CC0) and Microsoft Fluent Emoji (MIT) sprites live in
`../assets/characters/`, with their licences in `../assets/characters/LICENSES.md`.

## Owner-made art (source `owner_chatgpt`)

Characters and backgrounds the owner makes in ChatGPT (PR #1445, and the 63
pictures sent on 2027-01-01). The owner owns these outputs. Originals are in
private Blob; this repo is public, so a copy lands here only with the owner's OK.

## Adding a pack

Only CC0, MIT or owner-made art. Put the original licence file next to the
files, add a `sources` entry in `catalog.json`, and run
`python scripts/ops/story_video/story_library.py` (prints `BAD` lines if
something is missing).
