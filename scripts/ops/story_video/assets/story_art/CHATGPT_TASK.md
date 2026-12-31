# Task for ChatGPT: make the story art kit

**Goal:** painted backgrounds and puppet-ready characters for our Hindi kids' moral stories (Long video tab).
The CPU renderer cuts these pictures into puppet parts and animates them: Meta Animated Drawings for
body movement, and Rhubarb Lip Sync for mouth shapes. **Only make images and commit them. Do not change any code.**

## Rules
- Make every image with ChatGPT image generation. Save it as PNG and commit it to THIS PR branch, in the folders below.
- Every name and size must match `manifest.json`. Run `python scripts/ops/story_video/check_story_art.py` before each commit. It must print no `BAD` line.
- Use one chat per character and keep it consistent: the same face, hair, clothes and colours in all of that character's files. If it drifts, re-upload the first sheet and ask for "exactly this character".
- Original characters only. Never copy or imitate any existing TV show, film or YouTube channel (for example Wow Kahani, Chhota Bheem, Motu Patlu).
- No text, labels, logos or watermarks, except the small letter labels in the face sheet.
- Work in priority order (`priority` 1 first): raju, maa, village_lane_day, jungle_clearing_day. Push after priority 1 is done, so the owner can test early.

## Files
```
characters/<id>_sheet.png    1536x1024  people and animals
characters/<id>_face.png     1536x1024  people only
characters/<id>_poses.png    1536x1024  people only
characters/<id>_walk.png     1536x1024  animals only
backgrounds/<id>.png         1024x1536  vertical 9:16
```
Sizes may differ by up to 2%. The checker allows that.

## Style block: paste first for every CHARACTER image
```
STYLE: 2D Indian children's cartoon, like a high-quality kids' animated TV series. Clean bold dark-brown outlines (about 4 px), flat cel colours with one soft shadow tone, warm saturated palette, friendly rounded shapes, big expressive eyes with white highlights. Kids have big heads (head = 1/4 of body height); adults head = 1/6 of body height. Simple hands with 4 fingers. Indian village clothing and skin tones. No gradients on the character, no text, no labels unless asked, no logo, no watermark. ORIGINAL characters: do not copy any existing TV show, film or YouTube channel.
```

## Style block: paste first for every BACKGROUND image
```
STYLE: lush hand-painted 2D cartoon background for an Indian children's story, soft painterly brushwork, rich greens and warm earth colours, clear depth (soft far hills, detailed middle, crisp foreground plants). Same art style as a kids' animated TV series. Absolutely NO people, NO animals, NO text, NO logo, NO watermark.
```

## Character prompt 1: `<id>_sheet.png`
```
Character model sheet of <NAME>: <description from manifest.json>.
Show the SAME character 3 times side by side on a pure flat white background: front view, three-quarter view facing left, three-quarter view facing right.
Full body, head to toe, nothing cut off. Standing in a relaxed A-pose: arms held slightly away from the body, hands open and not touching the body, legs slightly apart, no overlapping limbs.
Neutral calm face, eyes open, mouth closed. No ground shadow, no background, no props, no text.
Landscape image 1536x1024.
```
Animals: replace the views with "front view and side view facing right, standing on four legs, legs apart, nothing overlapping".

## Character prompt 2 (people): `<id>_face.png`
```
Same character <NAME>, exactly as in the previous image (same face, skin, colours, outline).
A face parts sheet on a pure flat white background, front view, all parts at the same scale, each in its own equal box with a small black letter label under it.
Row 1, nine MOUTHS only (no face around them):
A lips closed (M, B, P) | B slightly open, teeth together (S, T, K) | C open (E) | D wide open (AA) | E rounded open (O) | F small pucker (OO, W) | G upper teeth on lower lip (F, V) | H open, tongue tip up (L) | X relaxed closed rest.
Row 2, EYES only (both eyes together): open | half closed | closed blink | happy curved | angry | sad | surprised wide.
Row 3, EYEBROWS only: neutral | raised | angry | worried.
Plus one HEAD with NO eyes, NO eyebrows and NO mouth (blank face, keep nose and ears), front view.
Landscape image 1536x1024.
```
The mouth letters are Rhubarb Lip Sync's shapes A-H and X. Keep this exact order.

## Character prompt 3 (people): `<id>_poses.png`
```
Same character <NAME>, exactly as before. Four full-body poses side by side on a pure flat white background, same size, no overlap between them:
1 pointing to the right while talking, 2 both hands raised and shouting, 3 both hands on cheeks, scared, 4 walking, side view facing right.
Full body head to toe, no background, no shadows, no text.
Landscape image 1536x1024.
```

## Animal walk: `<id>_walk.png`
```
Same animal <NAME>, exactly as before. Three full-body side views facing right on a pure flat white background, showing a walk cycle: legs together, mid-stride, full stride. Same size, no overlap, no background, no text.
Landscape image 1536x1024.
```

## Background prompt: `backgrounds/<id>.png`
```
Vertical 9:16 background, 1024x1536, eye-level camera. Scene: <scene from manifest.json>.
Keep the bottom 35% of the picture as clear, flat ground or floor, so cartoon characters can stand there and be seen from head to toe. Put the detail and depth in the upper and side areas.
No people, no animals, no text.
```
For `*_night` scenes, upload the matching day picture and say "same place, at night".

## Done when
`check_story_art.py` prints `ALL OK` for priority 1, or for everything if you finish. Then add a comment on the PR listing what is done.
