// Builds the free character sprites used by charpacks.py (dev tool, not run by the worker).
//
//   people  Open Peeps by Pablo Stanley, CC0 1.0 (https://www.openpeeps.com/), via
//           @dicebear/open-peeps 9.x: one head layer per hair x skin, one face layer per expression.
//   cats    Microsoft Fluent Emoji "Color" SVGs, MIT (https://github.com/microsoft/fluentui-emoji):
//           each cat face is also saved with its mouth removed, so the renderer can draw
//           a lip-synced mouth on CPU.
//
// Usage (needs Node 20+, network to raw.githubusercontent.com):
//   npm i --no-save @dicebear/open-peeps@9 playwright
//   node scripts/ops/story_video/tools/build_character_assets.mjs scripts/ops/story_video/assets/characters
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

const require = createRequire(import.meta.url);
const OUT = process.argv[2];
if (!OUT) throw new Error('usage: build_character_assets.mjs OUT_DIR');
const peepsLib = path.dirname(fileURLToPath(import.meta.resolve('@dicebear/open-peeps')));
const comp = async (n) => (await import(pathToFileURL(path.join(peepsLib, 'components', n + '.js')).href))[n];
const head = await comp('head'), face = await comp('face'), accessories = await comp('accessories');
const { chromium } = require('playwright');

// Must match catlib.HUMAN_SKIN so hands and neck match the face.
const SKIN = { light: '#F6CFAB', medium: '#C98B61', deep: '#895537' };
// App hair style x colour -> Open Peeps head.
const HEADS = {
  short_black: 'short2', long_black: 'long', bun_black: 'bun', curly_black: 'medium1', bald_black: 'noHair2',
  short_grey: 'grayShort', long_grey: 'grayMedium', bun_grey: 'grayBun', curly_grey: 'grayMedium', bald_grey: 'noHair2',
};
// Expression faces (transparent layer drawn over the head).
const FACES = ['calm', 'smile', 'smileBig', 'explaining', 'awe', 'concerned', 'rage', 'fear', 'eyesClosed',
  'cheeky', 'solemn', 'cute', 'smileLOL', 'suspicious'];
// Crop of the 704 x 704 Open Peeps canvas that holds every head.
const CROP = { x: 0, y: 20, w: 704, h: 684 };
const colors = (skin, hair = '#2c1b18') => ({ skin, clothing: '#8fa7df', headContrast: hair, facialHair: '#1b1b1b', mask: '#fff', accessories: '#1b1b1b' });
// Long hair runs off the bottom of the Open Peeps canvas: fade it out instead of a hard edge.
const FADE = 'style="-webkit-mask-image:linear-gradient(to bottom,#000 82%,transparent 100%);mask-image:linear-gradient(to bottom,#000 82%,transparent 100%)"';
const svg = (g, fade = false) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${CROP.x} ${CROP.y} ${CROP.w} ${CROP.h}" width="${CROP.w}" height="${CROP.h}" fill="none" ${fade ? FADE : ''}>${g}</svg>`;

const CATS = {
  cat_face: 'Cat face', happy: 'Grinning cat with smiling eyes', angry: 'Pouting cat', crying: 'Crying cat',
  love: 'Smiling cat with heart-eyes', smug: 'Cat with wry smile', shocked: 'Weary cat', laughing: 'Cat with tears of joy',
  kissing: 'Kissing cat',
};
const KEEP_MOUTH = new Set(['shocked', 'laughing']);
const CAT_PX = 512;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 800, height: 800 } });
async function shot(markup, file, w, h) {
  await page.setViewportSize({ width: w, height: h });
  await page.setContent(`<html><body style="margin:0;background:transparent">${markup}</body></html>`);
  await page.screenshot({ path: file, omitBackground: true, clip: { x: 0, y: 0, width: w, height: h } });
}
fs.mkdirSync(path.join(OUT, 'people'), { recursive: true });
fs.mkdirSync(path.join(OUT, 'cats'), { recursive: true });
for (const [key, h] of Object.entries(HEADS)) for (const [skinName, skin] of Object.entries(SKIN)) {
  const g = `<g transform="matrix(.99789 0 0 1 156 62)">${head[h]({}, colors(skin, key.endsWith('_grey') ? '#A7A4AA' : '#2c1b18'))}</g>`;
  await shot(svg(g, key.startsWith("long_")), path.join(OUT, 'people', `head_${key}_${skinName}.png`), CROP.w, CROP.h);
}
for (const f of FACES) {
  await shot(svg(`<g transform="translate(315 248)">${face[f]({}, colors(SKIN.medium))}</g>`), path.join(OUT, 'people', `face_${f}.png`), CROP.w, CROP.h);
}
await shot(svg(`<g transform="translate(203 303)">${accessories.glasses({}, colors(SKIN.medium))}</g>`), path.join(OUT, 'people', 'acc_glasses.png'), CROP.w, CROP.h);

const BASE = 'https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets';
for (const [key, name] of Object.entries(CATS)) {
  const slug = name.toLowerCase().replaceAll(' ', '_');
  const res = await fetch(`${BASE}/${encodeURIComponent(name)}/Color/${slug}_color.svg`);
  if (!res.ok) throw new Error(`${name}: HTTP ${res.status}`);
  const src = (await res.text()).replace('width="32" height="32"', `width="${CAT_PX}" height="${CAT_PX}"`);
  await shot(src, path.join(OUT, 'cats', `${key}.png`), CAT_PX, CAT_PX);
  if (KEEP_MOUTH.has(key)) continue;
  // Remove every top-level shape that sits inside the mouth box (below the nose).
  await page.evaluate(() => {
    const root = document.querySelector('svg');
    for (const el of [...root.children]) {
      if (el.tagName === 'defs') continue;
      const b = el.getBBox();
      if (b.x >= 9.5 && b.x + b.width <= 22.5 && b.y >= 22.0 && b.y + b.height <= 30.5) el.remove();
    }
  });
  await page.screenshot({ path: path.join(OUT, 'cats', `${key}_nomouth.png`), omitBackground: true, clip: { x: 0, y: 0, width: CAT_PX, height: CAT_PX } });
}
await browser.close();
console.log('ok', OUT);
