# Story art prompts (for ChatGPT)

The owner asked on 2026-12-29 for one permanent art library for story videos and ads: 11 people, a dog, a cat and 30 Indian places. ChatGPT makes the pictures from the prompts below. Images only: no code changes, no paid API, no GPU.

## ChatGPT: how to work from this file

1. Read this whole file first. Block A is the style for every character picture. Block B is for places only, so do not mix them.
2. The owner names a character or a place, for example "do Raju" or "do place 1". Use that block, make one picture at a time and wait for "next".
3. Style reference for every character: [raju_sheet.png](https://raw.githubusercontent.com/saifsiddiqui59/RetailGrowthAI/54e43d4aa97fe6eb61b86d98b80b478e6cadc854/scripts/ops/story_video/assets/story_art/characters/raju_sheet.png). Open it before you draw. If you cannot open it, ask the owner to attach it.
4. **First batch: Raju (7 pictures) and `village_lane_day` (cartoon only). Then stop** until the owner says the test passed.
5. Save to branch `chatgpt/story-art`, created from `main`. Never commit to `main`. Commit after each finished character or place, with the original full-size PNG, never a preview or thumbnail.
6. Cartoon first. Make the photo-real places only when the owner asks for them.
7. If you cannot commit PNG files, say so. The owner will save the pictures and send them to Claude.

Folders, all under `scripts/ops/story_video/assets/story_art/`:

| Folder | Files | Size |
| --- | --- | --- |
| `characters/` | `<id>_sheet.png`, `<id>_face.png`, `<id>_poses.png`, `<id>_expressions.png`, `<id>_walk.png` | 1536x1024 |
| `outfits/` | `<id>_outfit_<name>.png` | 1536x1024 |
| `backgrounds/` | `<place>.png` | 1024x1536 |
| `backgrounds_real/` | `<place>_real.png` | 1024x1536 |

The app's library format is in [STORY_LIBRARY.md](STORY_LIBRARY.md). Claude checks each picture, adds it to the catalog and marks it ready after the owner's OK.

## Block A: house style (every character picture)

```
You make art for one permanent cartoon cast. The pictures are cut into parts and animated by software, so layout matters as much as beauty.

HOUSE STYLE (never change it)
- 2D Indian family cartoon, like a high-quality animated TV series.
- Clean bold dark-brown outline, same thickness everywhere, fully closed around every shape, also around white clothes and white hair.
- Flat colours with one soft shadow tone. No gradients, no texture, no glow.
- Warm saturated colours, rounded friendly shapes, big expressive eyes with a white highlight.
- Children: head is 1/4 of body height. Teens: 1/5. Adults: 1/6.
- Simple hands, 4 fingers. Natural Indian skin tones.
- Light always from the upper left.
- The attached Raju picture is the style reference. Copy its line, colour and shading style, not his face or clothes.
- Original characters only. Do not imitate any TV show, film, YouTube channel or real person.

RULES FOR EVERY CHARACTER PICTURE
- Landscape, 1536 x 1024, PNG.
- Real transparent background. If you cannot do that, use pure flat white #FFFFFF. Never draw a grey checkerboard.
- No scenery, no floor, no shadow on the ground, no logo, no watermark, no text. Only the FACE picture has small letters.
- Leave clear empty space between all items. Nothing overlaps, nothing is cut off at the edge.
- Same face, hair, skin colour, body shape and size as picture 1 of this chat, every time.
- In full-body pictures the top of the hair is near the top edge and the feet stand on one line near the bottom edge. All figures in one picture have the same scale.

PICTURE TYPES

SHEET
The same character 3 times, side by side, full body, EVERYDAY outfit: front view | three-quarter view facing left | three-quarter view facing right. Relaxed A-pose, arms away from the body, open hands, legs slightly apart, calm face, mouth closed, nothing in the hands.

FACE
Face parts only, front view, all at the same scale, each with empty space around it.
Row 1: nine MOUTHS in this exact order, a small black letter under each:
A lips closed (M, B, P)
B slightly open, teeth together (S, T, K)
C open (E)
D wide open (AA)
E rounded open (O)
F small tight round pucker (OO, W)
G upper teeth on lower lip (F, V)
H open, tongue tip up (L)
X relaxed, closed
Draw only lips, teeth and tongue. No skin colour patch around or under any mouth.
Row 2: seven pairs of EYES, without eyebrows: open, half closed, blink closed, happy curved, angry, sad, surprised wide.
Row 3: four pairs of EYEBROWS: neutral, raised, angry, worried. Then one large HEAD, front view, with hair, ears and nose but no eyes, no eyebrows, no mouth, no glasses. If the character wears glasses, draw them separately beside the head.

POSES
Four full-body poses side by side, EVERYDAY outfit: 1 pointing to the right while talking | 2 both hands raised, shouting | 3 both hands on cheeks, scared | 4 walking, side view facing right.

EXPRESSIONS
Eight large heads of the same character with the neck, front view, in a grid of 4 across and 2 down. Same head size, same angle, same hair in all eight. Exaggerate the feeling so it reads on a small phone screen.
Row 1: happy, big smile | laughing, eyes closed | sad, mouth turned down | crying, tears on the cheeks
Row 2: angry, eyebrows down, teeth together | scared, wide eyes, open mouth | surprised, raised eyebrows, round mouth | shy, blushing cheeks, small smile
No letters and no names under the heads.

OUTFIT (one picture for each outfit)
A paper-puppet kit of the character in that outfit. Five separate items side by side:
1 body with head, front view, WITHOUT arms
2 body with head, three-quarter view facing right, WITHOUT arms
3 body with head, true side view facing right, WITHOUT arms
4 the left arm alone
5 the right arm alone
It is a flat paper toy: at the shoulder the body simply ends in clean closed cloth. Each arm hangs straight down, has the sleeve of this outfit, a rounded shoulder end and an open relaxed hand. Arms have the same scale as the bodies.

HOW WE WORK
- When I paste a character block, make picture 1 only, then stop.
- When I write "next", make the next picture in the list. One picture each time.
- Before each picture write one line with its file name.
- When I write "redo", make the same picture again and fix what I say.
- After the last picture write DONE.
```

## Characters: one new chat for each

Every person gets 4 outfits: everyday, school or work, festive, and night. The app can then pick clothes to suit the scene.

### 1. Raju, the boy (first batch)

His first picture already exists, so attach it and this block makes the other 7.

```
CHARACTER: Raju, id raju. The attached picture is Raju himself: keep exactly this face, hair and body. It counts as picture 1 and is already done.
10-year-old village boy, short messy black hair, light-brown skin, cheeky grin.
OUTFITS
everyday: pale-blue half-sleeve kurta, white dhoti, barefoot
school: white half-sleeve shirt, navy shorts, navy striped tie, white socks, black shoes
festive: orange silk kurta with gold border, cream churidar, brown mojari shoes
night: light-green cotton night shirt and pyjama with small white stars, barefoot
PICTURES IN ORDER
1 raju_face.png = FACE
2 raju_poses.png = POSES
3 raju_outfit_everyday.png = OUTFIT everyday
4 raju_outfit_school.png = OUTFIT school
5 raju_outfit_festive.png = OUTFIT festive
6 raju_outfit_night.png = OUTFIT night
7 raju_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 2. Meera, the girl

```
CHARACTER: Meera, id meera. Attached picture = style reference only.
9-year-old village girl, two black braids with red ribbons, light-brown skin, bright curious eyes.
OUTFITS
everyday: mustard-yellow frock with small white flowers, brown sandals
school: white shirt, navy pinafore dress, navy tie, white socks, black shoes
festive: pink lehenga choli with gold border, green dupatta pinned at the shoulder, small jhumka earrings, gold sandals
night: lavender cotton night suit with small moons, barefoot
PICTURES IN ORDER
1 meera_sheet.png = SHEET
2 meera_face.png = FACE
3 meera_poses.png = POSES
4 meera_outfit_everyday.png = OUTFIT everyday
5 meera_outfit_school.png = OUTFIT school
6 meera_outfit_festive.png = OUTFIT festive
7 meera_outfit_night.png = OUTFIT night
8 meera_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 3. Arjun, the teenager

```
CHARACTER: Arjun, id arjun. Attached picture = style reference only.
16-year-old boy, slim and tall, short neat black hair, medium-brown skin, faint first moustache, confident smile.
OUTFITS
everyday: plain maroon sports jersey, dark-blue jeans, white trainers
school: white full-sleeve shirt, grey trousers, maroon tie, black shoes
festive: royal-blue kurta with silver buttons, white churidar, brown mojari shoes
night: grey round-neck T-shirt, black track pants, blue slippers
PICTURES IN ORDER
1 arjun_sheet.png = SHEET
2 arjun_face.png = FACE
3 arjun_poses.png = POSES
4 arjun_outfit_everyday.png = OUTFIT everyday
5 arjun_outfit_school.png = OUTFIT school
6 arjun_outfit_festive.png = OUTFIT festive
7 arjun_outfit_night.png = OUTFIT night
8 arjun_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 4. Pooja, the young woman

```
CHARACTER: Pooja, id pooja. Attached picture = style reference only.
25-year-old city woman, long black hair in a high ponytail, medium-brown skin, small black bindi, smart and cheerful.
OUTFITS
everyday: coral-pink short kurti, blue jeans, tan sandals
work: navy formal shirt, beige trousers, black flat shoes
festive: emerald-green silk saree with gold border, gold blouse, jhumka earrings, bangles
night: peach cotton night suit with white piping, pink slippers
PICTURES IN ORDER
1 pooja_sheet.png = SHEET
2 pooja_face.png = FACE
3 pooja_poses.png = POSES
4 pooja_outfit_everyday.png = OUTFIT everyday
5 pooja_outfit_work.png = OUTFIT work
6 pooja_outfit_festive.png = OUTFIT festive
7 pooja_outfit_night.png = OUTFIT night
8 pooja_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 5. Rohit, the young man

```
CHARACTER: Rohit, id rohit. Attached picture = style reference only.
26-year-old city man, curly black hair, light trimmed beard, medium-brown skin, friendly easy smile.
OUTFITS
everyday: teal casual shirt with rolled sleeves, dark jeans, white sneakers
work: light-blue formal shirt, charcoal trousers, black belt, black shoes
festive: maroon kurta with gold embroidery at the collar, cream churidar, brown mojari shoes
night: navy T-shirt, grey checked pyjama, black slippers
PICTURES IN ORDER
1 rohit_sheet.png = SHEET
2 rohit_face.png = FACE
3 rohit_poses.png = POSES
4 rohit_outfit_everyday.png = OUTFIT everyday
5 rohit_outfit_work.png = OUTFIT work
6 rohit_outfit_festive.png = OUTFIT festive
7 rohit_outfit_night.png = OUTFIT night
8 rohit_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 6. Maa, the mother

```
CHARACTER: Maa, id maa. Attached picture = style reference only.
Raju's mother, about 35, kind face, black hair in a bun, red bindi, light-brown skin, glass bangles.
OUTFITS
everyday: green cotton saree with orange border, orange blouse, simple sandals
work: plain blue cotton salwar kameez with white dupatta, brown sandals
festive: deep-red silk saree with wide gold border, gold necklace and earrings, flowers in the bun
night: loose light-blue cotton nightgown with small flowers, slippers
PICTURES IN ORDER
1 maa_sheet.png = SHEET
2 maa_face.png = FACE
3 maa_poses.png = POSES
4 maa_outfit_everyday.png = OUTFIT everyday
5 maa_outfit_work.png = OUTFIT work
6 maa_outfit_festive.png = OUTFIT festive
7 maa_outfit_night.png = OUTFIT night
8 maa_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 7. Baba, the father

```
CHARACTER: Baba, id baba. Attached picture = style reference only.
Raju's father, about 40, thick black moustache, short black hair, sun-tanned skin, strong build, honest face.
OUTFITS
everyday: white vest, brown lungi, orange gamchha on the shoulder, brown sandals
work: light-brown half-sleeve shirt, dark-brown trousers, black shoes
festive: cream silk kurta, white dhoti, maroon Nehru jacket, brown mojari shoes
night: white cotton kurta, blue striped pyjama, slippers
PICTURES IN ORDER
1 baba_sheet.png = SHEET
2 baba_face.png = FACE
3 baba_poses.png = POSES
4 baba_outfit_everyday.png = OUTFIT everyday
5 baba_outfit_work.png = OUTFIT work
6 baba_outfit_festive.png = OUTFIT festive
7 baba_outfit_night.png = OUTFIT night
8 baba_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 8. Dada, the old man

```
CHARACTER: Dada, id dada. Attached picture = style reference only.
Grandfather, about 72, thin grey hair, big grey moustache, wrinkled kind eyes, medium-brown skin, slightly bent back.
OUTFITS
everyday: white kurta, white pyjama, brown sandals
work: beige half-sleeve shirt, brown trousers, sleeveless olive sweater, black shoes
festive: golden-yellow silk kurta, white dhoti, maroon shawl on one shoulder, mojari shoes
night: light-grey cotton kurta, white pyjama, brown shawl, slippers
PICTURES IN ORDER
1 dada_sheet.png = SHEET
2 dada_face.png = FACE
3 dada_poses.png = POSES
4 dada_outfit_everyday.png = OUTFIT everyday
5 dada_outfit_work.png = OUTFIT work
6 dada_outfit_festive.png = OUTFIT festive
7 dada_outfit_night.png = OUTFIT night
8 dada_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 9. Dadi, the grandmother

```
CHARACTER: Dadi, id dadi. Attached picture = style reference only.
Grandmother, about 70, grey hair in a bun, round glasses, gentle smile, light-brown wrinkled skin, slightly bent back.
OUTFITS
everyday: white saree with thin blue border, blue blouse, simple sandals
work: light-brown cotton saree with green border, green blouse, sandals
festive: purple silk saree with gold border, gold blouse, pearl necklace, sandals
night: cream cotton nightgown, brown shawl, slippers
PICTURES IN ORDER
1 dadi_sheet.png = SHEET
2 dadi_face.png = FACE
3 dadi_poses.png = POSES
4 dadi_outfit_everyday.png = OUTFIT everyday
5 dadi_outfit_work.png = OUTFIT work
6 dadi_outfit_festive.png = OUTFIT festive
7 dadi_outfit_night.png = OUTFIT night
8 dadi_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 10. Sunita, the teacher

```
CHARACTER: Teacher Sunita, id teacher_sunita. Attached picture = style reference only.
School teacher, about 30, black hair in a neat long plait, small spectacles, medium-brown skin, calm and caring.
OUTFITS
everyday: yellow cotton kurti, white leggings, tan sandals
work: purple salwar kameez with light-purple dupatta, black flat shoes
festive: orange silk saree with pink border, pink blouse, gold earrings
night: mint-green cotton night suit, slippers
PICTURES IN ORDER (for this character, SHEET and POSES use the WORK outfit)
1 teacher_sunita_sheet.png = SHEET
2 teacher_sunita_face.png = FACE
3 teacher_sunita_poses.png = POSES
4 teacher_sunita_outfit_everyday.png = OUTFIT everyday
5 teacher_sunita_outfit_work.png = OUTFIT work
6 teacher_sunita_outfit_festive.png = OUTFIT festive
7 teacher_sunita_outfit_night.png = OUTFIT night
8 teacher_sunita_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 11. Lalu, the shopkeeper

```
CHARACTER: Lalu, id lalu. Attached picture = style reference only.
Shopkeeper, about 45, round belly, bald on top with black side hair, red tilak, medium-brown skin, very cheerful.
OUTFITS
everyday: yellow kurta, white pyjama, brown sandals
work: yellow kurta, white pyjama, green shop apron, pen behind the ear, brown sandals
festive: red silk kurta with gold border, white dhoti, gold chain, mojari shoes
night: white vest, green checked lungi, slippers
PICTURES IN ORDER
1 lalu_sheet.png = SHEET
2 lalu_face.png = FACE
3 lalu_poses.png = POSES
4 lalu_outfit_everyday.png = OUTFIT everyday
5 lalu_outfit_work.png = OUTFIT work
6 lalu_outfit_festive.png = OUTFIT festive
7 lalu_outfit_night.png = OUTFIT night
8 lalu_expressions.png = EXPRESSIONS
Make picture 1 now.
```

### 12. Moti, the dog

```
CHARACTER: Moti, id dog. An animal on four legs, no clothes. Attached picture = style reference only.
Brown-and-white desi street dog, floppy ears, red collar, loyal happy face.
PICTURES IN ORDER
1 dog_sheet.png = the same dog twice: front view | side view facing right. Standing on four legs, legs apart, nothing overlapping.
2 dog_walk.png = the same dog three times, side view facing right, a walk cycle: legs together | mid-stride | full stride. Same size.
3 dog_face.png = the FACE picture for this dog, with dog mouths and the blank dog head.
4 dog_expressions.png = the EXPRESSIONS picture for this dog.
Make picture 1 now.
```

### 13. Mishti, the cat

```
CHARACTER: Mishti, id mishti_cat. An animal on four legs, no clothes. Attached picture = style reference only.
Fluffy white cat with a closed dark-brown outline, pink bow, pearl collar, big green eyes, gentle and a little proud.
PICTURES IN ORDER
1 mishti_cat_sheet.png = the same cat twice: front view | side view facing right. Standing on four legs, legs apart, tail up, nothing overlapping.
2 mishti_cat_walk.png = the same cat three times, side view facing right, a walk cycle: legs together | mid-stride | full stride. Same size.
3 mishti_cat_face.png = the FACE picture for this cat, with cat mouths and the blank cat head.
4 mishti_cat_expressions.png = the EXPRESSIONS picture for this cat.
Make picture 1 now.
```

## Block B: 30 places, cartoon and real

Start a new chat **outside** the Story art project, so the character rules do not mix in, and paste this block. Type `next` for the next cartoon place and `real` for a photo-real version of the last one. After about 10 places, open a fresh chat, paste the block again and type `start at 11`.

```
You make empty background pictures for Indian story videos and shop ads. Cartoon or real people are added later by software, so the camera must be the same in every picture.

CAMERA AND LAYOUT (same for all, cartoon and real)
- Portrait, 1024 x 1536, PNG, sharp in every part, no blur.
- Straight-on view at adult eye level, normal lens, no tilt, no fish-eye. Horizon a little above the middle.
- The bottom 35% is clear flat floor or ground, seen from head-on, where people can stand full height. No furniture, plants or objects there.
- Keep important things in the middle three quarters of the width, and away from the very top and bottom. The edges get trimmed.
- Doors, tables and chairs have correct size for a standing adult who is about half the picture height.
- Main light from the upper left, soft shadows.
- No people, no animals, no text, no letters, no numbers, no logos, no watermark. Shop boards, posters and books are blank or have simple pictures only.

CARTOON STYLE
Hand-painted 2D cartoon background for a high-quality Indian family animation. Soft clean brushwork, rich greens and warm earth colours, clear depth, slightly softer and lighter than the characters so they stand out. Do not imitate any existing show.

REAL STYLE
A real photograph of the same place with the same layout and the same camera. Natural light, true colours, real materials with small signs of use, everything in focus. Not a drawing, not a 3D render, not glossy.

PLACES
1 village_lane_day: dusty lane, mud-walled houses with tiled roofs, neem tree, cot outside a house, morning light
2 jungle_clearing_day: grassy clearing at the edge of a lush jungle, huge old tree with a low thick branch on the left, small flowers
3 home_inside: clean village mud house, clay stove, brass pots on shelves, rolled mats, small window
4 courtyard: village house courtyard, tulsi plant in a pot, washing line, steel buckets, wooden door
5 classroom: school classroom, big blank green blackboard, wooden benches at the sides, picture charts, open window
6 school_ground: school building with verandah, playground, flagpole, trees
7 market_street: small market street, sweet shop, vegetable stall, colourful awnings
8 fields_day: green farm fields in rows, small hut, well at the side, distant blue hills
9 banyan_chaupal: village square under a giant banyan tree with a round stone platform, small bell on a post
10 riverbank: calm river, stone ghat steps, reeds, small boat tied up
11 pasture_hill: gentle grassy hill, scattered rocks, a few trees, wide sky
12 village_lane_night: place 1 again at night, moonlight, warm lantern light in the windows
13 jungle_night: place 2 again at night, blue moonlight, fireflies, dark bushes
14 living_room: middle-class Indian flat, sofa against the back wall, TV unit, framed blank art, ceiling fan, balcony door
15 kitchen: modern small Indian kitchen, steel containers, gas stove, spice jars, window above the sink
16 bedroom_day: tidy bedroom, bed against the back wall, wooden cupboard, curtains, morning sun
17 bedroom_night: place 16 again at night, bedside lamp on, curtains closed, moonlight at the edges
18 city_street_day: busy-looking but empty Indian city street, shops with blank boards, parked scooter, trees, electric poles
19 city_street_night: place 18 again at night, street lamps, lit shop windows, wet road reflections
20 colony_gate: entrance of an apartment society, gate, guard cabin, potted plants, building behind
21 kirana_shop: inside a neighbourhood grocery shop, wooden counter at the back, full shelves, jars, sacks at the sides
22 clothes_shop: inside a saree and clothes shop, folded colourful fabrics on shelves, mirror, two hanging racks at the sides
23 furniture_showroom: bright furniture showroom, sofas and chairs along the sides and back, warm spotlights, open floor in the centre
24 office: small modern Indian office, desks with computers at the back, glass cabin, plants
25 temple: temple courtyard, carved stone pillars, steps, brass bell, marigold garlands, diyas
26 wedding_hall: decorated wedding hall, flower mandap at the back, marigold strings, fairy lights, red carpet
27 city_park: city park with walking path, benches at the sides, flower beds, big trees
28 hospital_room: clean hospital room, bed at the back, curtain, monitor with a blank screen, window
29 railway_station: Indian railway platform, blue train on the left, benches, tea stall, blank signboards
30 terrace_night: house rooftop at night, string lights, water tank, low wall, city lights and stars

HOW WE WORK
- Make the CARTOON picture of place 1 now, then stop.
- "next" = the cartoon picture of the next place.
- "real" = the REAL STYLE picture of the place you just made.
- "redo" = the same picture again, fixing what I say.
- "start at N" = the cartoon picture of place N.
- Before each picture write its file name: <place>.png for cartoon, <place>_real.png for real.
- One picture at a time.
```

For places 12, 13, 17 and 19 in a fresh chat, attach the day picture first.

## Quick check before you commit

- The face, hair and colours match picture 1.
- Nothing is cut off, and nothing touches its neighbour.
- In outfit pictures, the bodies have no arms and the two arms lie separately.
- The face picture has 9 mouths in the order A B C D E F G H X, with no skin patch around them.
- Places have an empty floor at the bottom, and no people or writing.
