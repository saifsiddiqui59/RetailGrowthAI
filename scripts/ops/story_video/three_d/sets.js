// The 3D places. Every set key the story writer may use (creative_director_story.SETS)
// has an entry in SETS below; outdoor library places are recipes for one builder.
import * as THREE from "three";
import { mat } from "./people.js";

const FONT = "Baloo, sans-serif";
/** Seeded random, so every worker process builds the same place. */
function rng(seed) { let s = seed; return () => { s = (s * 1664525 + 1013904223) % 4294967296; return s / 4294967296; }; }
function box(g, w, h, d, m, x, y, z, ry = 0) {
  const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), typeof m === "string" ? mat(m, .85) : m); b.position.set(x, y, z); b.rotation.y = ry; b.castShadow = b.receiveShadow = true; g.add(b); return b;
}
function ball(g, r, m, x, y, z, sx = 1, sy = 1, sz = 1) {
  const b = new THREE.Mesh(new THREE.SphereGeometry(r, 22, 16), typeof m === "string" ? mat(m, .85) : m); b.position.set(x, y, z); b.scale.set(sx, sy, sz); b.castShadow = b.receiveShadow = true; g.add(b); return b;
}
function cyl(g, r1, r2, h, m, x, y, z, n = 20) {
  const b = new THREE.Mesh(new THREE.CylinderGeometry(r1, r2, h, n), typeof m === "string" ? mat(m, .85) : m); b.position.set(x, y, z); b.castShadow = b.receiveShadow = true; g.add(b); return b;
}
function texture(w, h, draw) {
  const c = document.createElement("canvas"); c.width = Math.round(w); c.height = Math.round(h); draw(c.getContext("2d"), c.width, c.height);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4; return t;
}
function pic(g, w, h, draw, x, y, z, basic) {
  const map = texture(w * 200, h * 200, draw);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), basic ? new THREE.MeshBasicMaterial({ map, toneMapped: false }) : new THREE.MeshStandardMaterial({ map, roughness: .9 }));
  m.position.set(x, y, z); m.receiveShadow = !basic; g.add(m); return m;
}
const write = (x, s, cx, cy, size, color) => { x.font = `800 ${size}px ${FONT}`; x.fillStyle = color; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(s, cx, cy); };
function tiles(g, a, b, repeat, size) {
  const t = texture(256, 256, (x, w, h) => { for (let i = 0; i < 2; i++) for (let j = 0; j < 2; j++) { x.fillStyle = (i + j) % 2 ? a : b; x.fillRect(i * w / 2, j * h / 2, w / 2, h / 2); } });
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(repeat, repeat);
  const f = new THREE.Mesh(new THREE.PlaneGeometry(size, size), new THREE.MeshStandardMaterial({ map: t, roughness: .6 })); f.rotation.x = -Math.PI / 2; f.receiveShadow = true; g.add(f);
}
function ground(g, color) { const f = new THREE.Mesh(new THREE.PlaneGeometry(160, 160), mat(color, .95)); f.rotation.x = -Math.PI / 2; f.receiveShadow = true; g.add(f); }
function strip(g, color, w, d, x, z, y = .02) { const f = new THREE.Mesh(new THREE.PlaneGeometry(w, d), mat(color, .9)); f.rotation.x = -Math.PI / 2; f.position.set(x, y, z); f.receiveShadow = true; g.add(f); return f; }
function plant(g, x, z, s = 1) {
  cyl(g, .3 * s, .22 * s, .45 * s, "#B5562F", x, .22 * s, z); const leaf = mat("#3E8E41");
  for (let i = 0; i < 9; i++) { const a = i * 2.4, l = ball(g, .24 * s, leaf, x + Math.cos(a) * .24 * s, (.75 + .13 * (i % 4)) * s, z + Math.sin(a) * .24 * s, .45, 1.5, 1); l.rotation.z = -Math.cos(a) * .7; l.rotation.x = Math.sin(a) * .7; }
}
function skyWindow(g, x, y, z, w, h, night) {
  box(g, w + .3, h + .3, .14, "#FDFBF3", x, y, z);
  pic(g, w, h, (c, W, H) => {
    const s = c.createLinearGradient(0, 0, 0, H); s.addColorStop(0, night ? "#121a3d" : "#6CC3F2"); s.addColorStop(1, night ? "#33406f" : "#D8F3FF"); c.fillStyle = s; c.fillRect(0, 0, W, H);
    c.fillStyle = night ? "#FFF3C4" : "#fff"; if (night) { c.beginPath(); c.arc(W * .7, H * .25, W * .1, 0, 7); c.fill(); for (let i = 0; i < 18; i++) c.fillRect((i * 83) % W, (i * 47) % (H * .7), 4, 4); }
    else for (const [a, b, r] of [[.27, .27, .1], [.4, .23, .13], [.54, .28, .09]]) { c.beginPath(); c.arc(W * a, H * b, W * r, 0, 7); c.fill(); }
    c.fillStyle = night ? "#1c2747" : "#5DB05B"; for (let i = 0; i < 6; i++) { c.beginPath(); c.arc(i * W * .22, H * .98, W * .2, 0, 7); c.fill(); }
  }, x, y, z + .08, true);
  box(g, .07, h, .05, "#FDFBF3", x, y, z + .12); box(g, w, .07, .05, "#FDFBF3", x, y, z + .12);
}

function classroom() {
  const g = new THREE.Group(); tiles(g, "#E9CFA6", "#DDBE8F", 21, 90);
  box(g, 20, 9, .3, "#F7E3B5", 0, 4.5, -4.15); box(g, 20, 1.7, .34, "#4FA3A5", 0, .85, -4.15); box(g, 20, .12, .4, "#F4F1E6", 0, 1.72, -4.12);
  for (const s of [-1, 1]) box(g, .3, 9, 14, "#EFD9A6", s * 7.5, 4.5, 2);
  box(g, 5.6, 2.7, .12, "#8A5A33", 0, 3.55, -3.95);
  pic(g, 5.3, 2.4, (x, w, h) => { x.fillStyle = "#24563F"; x.fillRect(0, 0, w, h); write(x, "आज का पाठ", w / 2, h * .22, 84, "#FDF7E3"); x.fillStyle = "#FFD86B"; x.fillRect(w * .3, h * .37, w * .4, 6);
    write(x, "अ  आ  इ  ई", w / 2, h * .58, 92, "#fff"); write(x, "2 + 2 = 4", w * .22, h * .85, 54, "#9ED9F5"); write(x, "क  ख  ग", w * .8, h * .85, 58, "#F7B2C4"); }, 0, 3.55, -3.88);
  box(g, 5.6, .08, .25, "#6E4526", 0, 2.18, -3.85);
  for (const x of [-5, 5]) skyWindow(g, x, 3.6, -3.98, 2, 2.2);
  const clock = cyl(g, .4, .4, .1, "#C8323E", 0, 5.65, -3.94, 32); clock.rotation.x = Math.PI / 2;
  pic(g, .66, .66, (x, w) => { x.fillStyle = "#C8323E"; x.fillRect(0, 0, w, w); x.fillStyle = "#fff"; x.beginPath(); x.arc(w / 2, w / 2, w * .47, 0, 7); x.fill(); x.strokeStyle = "#222"; x.lineWidth = 7; x.beginPath(); x.moveTo(w / 2, w * .2); x.lineTo(w / 2, w / 2); x.lineTo(w * .72, w * .58); x.stroke(); }, 0, 5.65, -3.87);
  [["सेब", "#E5364B", -1.9], ["आम", "#F2A33A", 1.9]].forEach(([word, c, px]) => pic(g, 1, 1.3, (x, w, h) => { x.fillStyle = "#FFF6DD"; x.fillRect(0, 0, w, h); x.strokeStyle = "#E08A1E"; x.lineWidth = 14; x.strokeRect(0, 0, w, h); x.fillStyle = c; x.beginPath(); x.arc(w / 2, h * .38, 44, 0, 7); x.fill(); write(x, word, w / 2, h * .76, 60, "#3B1822"); }, px, 6, -3.93));
  const books = ["#D9534F", "#3D7FC1", "#4FA35A", "#E3A42B"];
  [[-4.6, -2.3], [-1.6, -2.5], [1.6, -2.5], [4.6, -2.3], [-5.3, .1], [5.3, .1]].forEach(([x, z], i) => {
    box(g, 1.7, .1, .8, "#C98A4B", x, 1.02, z); box(g, 1.55, .5, .06, "#A96C34", x, .72, z + .32); for (const a of [-.75, .75]) box(g, .09, 1, .7, "#5B3A20", x + a, .5, z);
    box(g, .5, .09, .36, books[i % 4], x - .35, 1.12, z, .2); box(g, .45, .07, .33, books[(i + 1) % 4], x - .33, 1.2, z, -.15);
  });
  return { g, sky: "#F7E3B5", light: "indoor" };
}

function room(night) {
  const g = new THREE.Group(); tiles(g, "#C9935D", "#BF8750", 27, 90);
  const wall = night ? "#7E86B8" : "#F6CFA8";
  box(g, 20, 9, .3, wall, 0, 4.5, -3.6); for (const s of [-1, 1]) box(g, .3, 9, 14, wall, s * 6.5, 4.5, 2); box(g, 20, .3, .36, "#FFF7EA", 0, .15, -3.58);
  skyWindow(g, -2.5, 3.9, -3.44, 2.2, 2.6, night); const cloth = mat(night ? "#5B3F8C" : "#E4715A");
  for (const s of [-1, 1]) for (let i = 0; i < 4; i++) cyl(g, .13, .16, 3.5, cloth, -2.5 + s * (1.15 + i * .2), 3.75, -3.2, 12); const rod = cyl(g, .05, .05, 4.4, "#8A5A33", -2.5, 5.55, -3.15, 10); rod.rotation.z = Math.PI / 2;
  // sofa with cushions
  const sofa = mat("#2F8F8B"); box(g, 3.4, .55, 1.2, sofa, 2.1, .45, -2.5); box(g, 3.4, 1.1, .4, sofa, 2.1, 1.1, -3.05); for (const s of [-1, 1]) box(g, .38, .95, 1.25, sofa, 2.1 + s * 1.7, .62, -2.5);
  ball(g, .42, "#F2B632", 1.1, 1, -2.55, 1, 1, .45); ball(g, .42, "#E5735A", 3.1, 1, -2.55, 1, 1, .45);
  pic(g, 1.7, 1.2, (x, w, h) => { x.fillStyle = "#fff"; x.fillRect(0, 0, w, h); const s = x.createLinearGradient(0, 0, 0, h); s.addColorStop(0, "#F7A65A"); s.addColorStop(1, "#F9E0A6"); x.fillStyle = s; x.fillRect(16, 16, w - 32, h - 32); x.fillStyle = "#D9534F"; x.beginPath(); x.arc(w * .62, h * .45, 34, 0, 7); x.fill(); x.fillStyle = "#3E7C6B"; x.beginPath(); x.moveTo(16, h - 16); x.lineTo(w * .35, h * .4); x.lineTo(w * .7, h - 16); x.fill(); }, 2.1, 3.7, -3.42);
  box(g, 2.4, .1, .4, "#8A5A33", 2.1, 5.2, -3.3); const bk = ["#D9534F", "#3D7FC1", "#4FA35A", "#E3A42B", "#8A55C7"]; for (let i = 0; i < 9; i++) box(g, .16, .5 + (i % 3) * .1, .3, bk[i % 5], 1.2 + i * .19, 5.5 + (i % 3) * .05, -3.28);
  box(g, 1.7, .1, .8, "#A96C34", -4.4, 1.15, -2.7); for (const a of [-.75, .75]) box(g, .1, 1.1, .7, "#7A4A28", -4.4 + a, .55, -2.7);
  cyl(g, .04, .04, .7, "#5a4a3a", -4.9, 1.5, -2.8); cyl(g, .16, .32, .36, mat("#FFE3A0", .8, { emissive: "#FFC860", emissiveIntensity: night ? 1.6 : .25 }), -4.9, 2, -2.8);
  const rug = new THREE.Mesh(new THREE.CircleGeometry(2.6, 48), mat("#D9665B", .95)); rug.rotation.x = -Math.PI / 2; rug.scale.x = 1.35; rug.position.set(0, .02, .6); rug.receiveShadow = true; g.add(rug);
  const ring = new THREE.Mesh(new THREE.RingGeometry(1.9, 2.1, 48), mat("#F7DFA8", .95)); ring.rotation.x = -Math.PI / 2; ring.scale.x = 1.35; ring.position.set(0, .03, .6); ring.receiveShadow = true; g.add(ring);
  plant(g, 5, -2.4, 1.35);
  let lamp = null; if (night) { lamp = new THREE.PointLight("#FFB45A", 30, 14, 1.7); lamp.position.set(-4.2, 2.6, -1.6); g.add(lamp); }
  return { g, sky: wall, light: night ? "lamp" : "indoor" };
}

function tree(g, kind, x, z, s, r) {
  if (kind === "pine" || kind === "snowpine") {
    cyl(g, .14 * s, .2 * s, 1 * s, "#6B4426", x, .5 * s, z, 10); const leaf = mat(kind === "pine" ? "#2E7D4F" : "#4F8F78");
    for (let i = 0; i < 3; i++) { const c = new THREE.Mesh(new THREE.ConeGeometry((1.15 - i * .28) * s, 1.4 * s, 14), leaf); c.position.set(x, (1.5 + i * .85) * s, z); c.castShadow = true; g.add(c); if (kind === "snowpine") { const n = new THREE.Mesh(new THREE.ConeGeometry((.72 - i * .18) * s, .75 * s, 14), mat("#F7FBFF")); n.position.set(x, (1.86 + i * .85) * s, z + .01); g.add(n); } }
  } else if (kind === "palm") {
    for (let i = 0; i < 6; i++) cyl(g, .13 * s, .17 * s, .74 * s, "#A9773F", x + i * i * .025 * s, (.3 + i * .55) * s, z, 10);
    const leaf = mat("#3F9A46"); for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4, l = ball(g, .95 * s, leaf, x + (.9 + Math.cos(a) * .85) * s, 3.25 * s, z + Math.sin(a) * .85 * s, 1, .1, .24); l.rotation.set(0, -a, -.35, "YXZ"); }
  } else if (kind === "cactus") {
    const m = mat("#4C9A57"); cyl(g, .26 * s, .28 * s, 2 * s, m, x, 1 * s, z); ball(g, .26 * s, m, x, 2 * s, z); for (const k of [-1, 1]) { const a = cyl(g, .15 * s, .15 * s, .6 * s, m, x + k * .4 * s, 1.1 * s, z); a.rotation.z = Math.PI / 2; cyl(g, .15 * s, .15 * s, .7 * s, m, x + k * .66 * s, 1.42 * s, z); ball(g, .15 * s, m, x + k * .66 * s, 1.78 * s, z); }
  } else {
    const pal = kind === "autumn" ? ["#E08A2B", "#D9622B", "#EDB03A"] : kind === "dark" ? ["#2f6353", "#3a7460", "#295748"] : ["#3F9A46", "#57B24F", "#2F8340"];
    cyl(g, .2 * s, .32 * s, 2.4 * s, kind === "dark" ? "#3d3140" : "#7D5230", x, 1.2 * s, z, 14);
    [[0, 3, 0, 1.15], [.8, 2.6, .2, .85], [-.8, 2.7, .1, .9], [.2, 3.7, -.1, .85], [-.1, 2.6, .75, .8]].forEach(([a, b, c, q], i) => ball(g, q * s, pal[(i + Math.floor(r() * 3)) % 3], x + a * s, b * s, z + c * s, 1, .9, 1));
  }
}
function hut(g, x, z, s, wall, roof, ry = 0) {
  const h = new THREE.Group(); box(h, 3, 2.3, 2.6, wall, 0, 1.15, 0); const r = new THREE.Mesh(new THREE.ConeGeometry(2.7, 1.7, 4), mat(roof, .95)); r.rotation.y = Math.PI / 4; r.position.y = 3.1; r.castShadow = true; h.add(r);
  box(h, .85, 1.6, .1, "#7A4A28", 0, .8, 1.31); for (const k of [-1, 1]) { box(h, .6, .6, .1, "#fff", k * 1, 1.4, 1.31); box(h, .46, .46, .12, "#5a86a0", k * 1, 1.4, 1.32); } box(h, 3.06, .3, 2.66, "#B8473E", 0, .15, 0);
  h.position.set(x, 0, z); h.rotation.y = ry; h.scale.setScalar(s); g.add(h);
}
function fence(g, z, gap = 2.4) { for (let x = -9; x <= 9; x += .7) if (Math.abs(x) > gap) box(g, .16, 1.1, .1, "#A9743F", x, .55, z); for (const s of [-1, 1]) for (const y of [.35, .8]) box(g, 9 - gap, .1, .08, "#8F5F31", s * (9 + gap) / 2, y, z - .06); }
function castle(g) {
  const stone = mat("#E7DCCB"), red = mat("#C2473B"); box(g, 7, 5, 2, stone, 0, 2.5, -15); box(g, 1.8, 3, .3, "#6b4426", 0, 1.5, -13.95);
  for (const [x, h] of [[-3.8, 6.5], [3.8, 6.5], [-1.5, 8], [1.6, 9]]) { cyl(g, .95, 1.05, h, stone, x, h / 2, -15); const c = new THREE.Mesh(new THREE.ConeGeometry(1.3, 2.2, 22), red); c.position.set(x, h + 1.1, -15); c.castShadow = true; g.add(c); box(g, .35, .7, .2, "#4a6b8a", x, h - 1.3, -14); }
}

/** One builder for all open-air places; a recipe says what stands there. */
function nature(o) {
  const g = new THREE.Group(), r = rng(o.seed || 7), night = !!o.night; ground(g, o.ground); if (o.path) strip(g, o.path, 3.4, 40, 0, 6);
  const hill = mat(o.hill, .95); for (const [x, z, s] of [[-13, -24, 9], [1, -29, 11], [15, -25, 10]]) ball(g, s, hill, x, -s * .45, z, 1.5, 1, 1);
  if (o.mountains) for (const [x, h, w] of [[-13, 15, 9], [-3, 19, 11], [9, 16, 10], [18, 13, 9]]) { const m = new THREE.Mesh(new THREE.ConeGeometry(w, h, 5), mat("#7C9BC0", .95)); m.position.set(x, h / 2 - 2, -38); m.rotation.y = x; g.add(m); const c = new THREE.Mesh(new THREE.ConeGeometry(w * .33, h * .33, 5), mat("#F4F9FF", .95)); c.position.set(x, h * .835 - 1.98, -38); c.rotation.y = x; g.add(c); }
  if (o.water) { const w = strip(g, "#4FB3E0", 60, 5, 0, -7.5, .04); w.material.roughness = .25; }
  if (o.castle) castle(g);
  for (const [x, z, s] of [[-5.2, -4, 1.1], [5.4, -4.6, 1.2], [-8, -9, 1.5], [8.5, -9.5, 1.45], [-3.2, -13, 1.4], [3.8, -14, 1.5], [-10, 1, 1.4], [10, 1, 1.4]].slice(0, o.trees ?? 8)) tree(g, o.kinds[Math.floor(r() * o.kinds.length)], x, z, s, r);
  if (o.huts) { hut(g, -4.4, -8.5, 1.15, "#F2D6A6", "#B9793C", .3); hut(g, 4.6, -9, 1.2, "#EFC08E", "#9C5A33", -.3); hut(g, .2, -13.5, 1.2, "#F6E3BD", "#C2673B"); }
  if (o.well) { cyl(g, .8, .85, .8, "#B9A48C", 3.4, .4, -3, 24); cyl(g, .62, .62, .1, "#3a6f8a", 3.4, .78, -3, 24); for (const s of [-1, 1]) cyl(g, .06, .06, 1.9, "#7A4A28", 3.4 + s * .7, 1.2, -3, 8); const c = new THREE.Mesh(new THREE.ConeGeometry(1.15, .6, 4), mat("#B8473E")); c.position.set(3.4, 2.4, -3); c.rotation.y = Math.PI / 4; c.castShadow = true; g.add(c); }
  if (o.fence) fence(g, -4.4);
  if (o.flowers) { const cols = o.flowers.map(c => mat(c)); for (let i = 0; i < 60; i++) { const s = i % 2 ? 1 : -1; ball(g, .09, cols[i % cols.length], s * (1.9 + r() * 6), .12, -6 + r() * 11); } }
  for (let i = 0; i < 9; i++) { const s = i % 2 ? 1 : -1, x = s * (2.6 + r() * 5), z = -5 + r() * 5; if (o.bush) ball(g, .5 + r() * .35, o.bush, x, .25, z, 1.3, .8, 1); }
  return { g, sky: night ? "#1B2550" : o.sky || "#8FD4F7", light: night ? "night" : "day", tick: sky(g, r, night, o.snow) };
}
/** Clouds by day, moon and stars by night, snow when asked. */
function sky(g, r, night, snow) {
  const white = new THREE.MeshBasicMaterial({ color: "#ffffff", fog: false }); let clouds = [], flakes = null;
  if (night) {
    const m = new THREE.Mesh(new THREE.CircleGeometry(1.7, 40), new THREE.MeshBasicMaterial({ color: "#FFF3C4", fog: false })); m.position.set(2.2, 13.5, -30); g.add(m);
    const pts = []; for (let i = 0; i < 160; i++) pts.push((r() - .5) * 50, 5 + r() * 26, -34); const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3)); g.add(new THREE.Points(geo, new THREE.PointsMaterial({ color: "#ffffff", size: .16, fog: false })));
  } else clouds = [[-6, 12.5, -30], [5, 15.5, -32], [11, 11, -30], [-13, 17, -33]].map(([x, y, z]) => { const c = new THREE.Group(); [[0, 0, 1.6], [1.6, -.2, 1.2], [-1.6, -.25, 1.25], [.7, .7, 1.1]].forEach(([a, b, s]) => { const m = new THREE.Mesh(new THREE.SphereGeometry(s, 18, 12), white); m.position.set(a, b, 0); m.scale.y = .75; c.add(m); }); c.position.set(x, y, z); c.userData.x = x; g.add(c); return c; });
  if (snow) { const pts = []; for (let i = 0; i < 260; i++) pts.push((r() - .5) * 16, r() * 10, -6 + r() * 11); const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3)); flakes = new THREE.Points(geo, new THREE.PointsMaterial({ color: "#ffffff", size: .09 })); flakes.userData.y = pts.filter((_, i) => i % 3 === 1); g.add(flakes); }
  return t => { clouds.forEach(c => { c.position.x = c.userData.x + t * .12 % 6; }); if (flakes) { const p = flakes.geometry.attributes.position; flakes.userData.y.forEach((y, i) => p.setY(i, (y - t * .9 % 10 + 10) % 10)); p.needsUpdate = true; } };
}

function house(g, x, z, w, h, wall, night, r) {
  box(g, w, h, 3, wall, x, h / 2, z); box(g, w + .3, .3, 3.3, "#A9473B", x, h + .1, z); box(g, w + .05, .7, 3.05, "#8d5b47", x, .35, z);
  for (let y = 2.9; y < h - .8; y += 2.1) for (let i = 0; i < Math.floor(w / 1.5); i++) {
    const wx = x - w / 2 + 1 + i * 1.5, lit = night && r() > .45; box(g, .95, 1.25, .1, "#FFF7EA", wx, y, z + 1.52); box(g, .75, 1.05, .12, mat(lit ? "#FFD873" : night ? "#2b3560" : "#8FD3F0", .3, lit ? { emissive: "#FFB53A", emissiveIntensity: 1 } : {}), wx, y, z + 1.53);
  }
}
function lamp(g, x, z, night) { cyl(g, .06, .09, 3.8, "#3a3f4e", x, 1.9, z, 12); ball(g, .24, mat("#FFF0C0", .4, { emissive: "#FFC860", emissiveIntensity: night ? 2 : .1 }), x, 3.95, z); if (night) { const l = new THREE.PointLight("#FFC070", 22, 12, 1.7); l.position.set(x, 3.8, z + .5); g.add(l); } }

function street(kind, night) {
  const g = new THREE.Group(), r = rng(11); ground(g, night ? "#5b5f78" : "#B9B3A8"); strip(g, night ? "#7b7f98" : "#D9D0C0", 40, 2.2, 0, -2.6, .03);
  if (kind === "lane") {
    house(g, -5.2, -6, 4.6, 7.4, "#F2C879", night, r); house(g, -.2, -6.6, 5, 9, "#E99B7D", night, r); house(g, 5.2, -6, 4.8, 6.6, "#9CCFC0", night, r);
    box(g, 1.4, 2.4, .12, "#7A4A28", -.2, 1.2, -5.05); for (const [x, c] of [[-3.2, "#F2B632"], [-2.4, "#5BA8D9"], [-2.8, "#E5735A"]]) ball(g, .5, c, x, c === "#E5735A" ? .95 : .4, -2.6, 1.15, .6, 1); plant(g, 3.4, -3, 1.2); lamp(g, 4.6, -1.6, night);
  } else if (kind === "door") {
    box(g, 14, 10, 1, "#F3C58B", 0, 5, -3.2); box(g, 14, 1, 1.1, "#B8473E", 0, .5, -3.2); box(g, 2.5, 3.7, .2, "#FFF7EA", 0, 1.95, -2.68); box(g, 2.05, 3.4, .16, "#2F7F9E", 0, 1.8, -2.56);
    for (const [x, y] of [[-.48, 2.55], [.48, 2.55], [-.48, .95], [.48, .95]]) box(g, .7, 1.2, .06, "#256780", x, y, -2.46); ball(g, .09, mat("#F2C14E", .3), .82, 1.75, -2.4); box(g, 3.2, .22, 1.3, "#CFC4B4", 0, .1, -2); box(g, 3.4, .2, 1.4, "#B8473E", 0, 4.05, -2.3);
    pic(g, 1.5, .5, (x, w, h) => { x.fillStyle = "#7A4A28"; x.fillRect(0, 0, w, h); write(x, "स्वागतम्", w / 2, h * .56, 62, "#FFE9A8"); }, 0, 4.6, -2.68); for (let i = -7; i <= 7; i++) ball(g, .1, i % 2 ? "#F28C28" : "#F7C331", i * .18, 3.95 - .12 * Math.cos(i * .8), -2.25);
    for (const s of [-1, 1]) { skyWindow(g, s * 3.2, 3, -2.72, 1.5, 1.7, night); plant(g, s * 2.1, -1.9, 1.25); }
  } else { // mwindow: a lit window the heroine stands in, a neighbour's window above
    box(g, 14, 14, 1, "#A7789A", 0, 7, -4.4); box(g, 14, 1.1, 1.1, "#6B4E74", 0, .55, -4.4); const glow = mat("#FFD98A", .6, { emissive: "#FFB84D", emissiveIntensity: .55 });
    for (const [x, y, w, h] of [[-.5, 4.1, 2.6, 2.6], [2.6, 7.4, 2.1, 2.2]]) { box(g, w + .4, h + .4, .2, "#FFF7EA", x, y + .2, -3.9); box(g, w, h, .22, glow, x, y + .2, -3.88); box(g, w + .7, .16, 1.5, "#FFF7EA", x, y - h / 2, -3.2); for (let i = 0; i <= 8; i++) box(g, .06, .62, .06, "#5B4560", x - w / 2 - .25 + i * (w + .5) / 8, y - h / 2 + .38, -2.5); box(g, w + .7, .07, .09, "#5B4560", x, y - h / 2 + .7, -2.5); }
    lamp(g, -4, -1.8, true); plant(g, 3.4, -2.6, 1.2);
  }
  return { g, sky: night ? "#1B2550" : "#8FD4F7", light: night ? "night" : "day", tick: sky(g, r, night) };
}

function stage() {
  const g = new THREE.Group(); tiles(g, "#8A4F2C", "#96592F", 30, 90); const red = mat("#B3263A", .8), dark = mat("#7E1728", .85);
  for (let i = -14; i <= 14; i++) cyl(g, .32, .34, 11, i % 2 ? red : dark, i * .55, 5.5, -4.2, 12); for (const s of [-1, 1]) for (let i = 0; i < 4; i++) cyl(g, .3, .42, 11, i % 2 ? red : dark, s * (4.1 + i * .5), 5.5, -1.6 + i * .3, 12);
  box(g, 14, 1.1, .5, "#F2B632", 0, 8.4, -2); for (let i = -9; i <= 9; i++) ball(g, .5, red, i * .72, 7.9, -1.9, 1, 1, .4);
  pic(g, 4.6, 1.1, (x, w, h) => { x.fillStyle = "#2C1A44"; x.fillRect(0, 0, w, h); x.strokeStyle = "#F2B632"; x.lineWidth = 14; x.strokeRect(0, 0, w, h); write(x, "वार्षिक उत्सव", w / 2, h * .56, 110, "#FFE08A"); }, 0, 6.2, -3.7, true);
  box(g, 1, 1.5, .7, "#6B4426", 3.5, .75, -1.6); box(g, 1.2, .1, .9, "#8A5A33", 3.5, 1.52, -1.6);
  const beam = new THREE.MeshBasicMaterial({ color: "#FFF3C0", transparent: true, opacity: .1, depthWrite: false, side: THREE.DoubleSide });
  const beams = [-2, 2].map(x => { const c = new THREE.Mesh(new THREE.ConeGeometry(1.9, 9, 28, 1, true), beam); c.position.set(x * .6, 4.5, -2.6); g.add(c); return c; });
  const spot = new THREE.SpotLight("#FFF0C8", 260, 24, .5, .6, 1.6); spot.position.set(0, 10, 5); spot.target.position.set(0, 0, .5); g.add(spot, spot.target);
  return { g, sky: "#2A1020", light: "stage", tick: t => beams.forEach((b, i) => { b.rotation.z = .1 * Math.sin(t * .8 + i * 2); }) };
}

function roof(party) {
  const g = new THREE.Group(), r = rng(4); tiles(g, "#A56A55", "#99604D", 27, 90); box(g, 18, 1.2, .4, "#D9B48F", 0, .6, -4); box(g, 18, .16, .6, "#EBD0AF", 0, 1.26, -4);
  for (let i = 0; i < 13; i++) { const h = 3 + r() * 7, x = -13 + i * 2.2, m = box(g, 1.9, h, 1.5, ["#2B3566", "#333E75", "#242C57"][i % 3], x, h / 2 - 1.5, -14 - (i % 2) * 2); m.castShadow = false; for (let y = 0; y < h - 1.6; y += .7) for (const k of [-.5, 0, .5]) if (r() > .45) box(g, .26, .34, .05, new THREE.MeshBasicMaterial({ color: "#FFD873" }), x + k, y - .6, -14 - (i % 2) * 2 + .78).castShadow = false; }
  cyl(g, .95, .95, 1.6, "#2F4F6B", 4.8, 1.9, -3, 28); for (const s of [-1, 1]) box(g, .12, 1.1, .12, "#5a4a3a", 4.8 + s * .7, .55, -3); plant(g, -4.6, -3, 1.3); const bulbs = [];
  if (party) {
    const cols = ["#FFD24A", "#FF7A8A", "#7CE0C0", "#8FB8FF"]; for (const s of [-1, 1]) cyl(g, .06, .06, 5, "#6b4426", s * 5.2, 2.5, -3.5, 8);
    for (let k = 0; k < 2; k++) for (let i = 0; i <= 14; i++) bulbs.push(ball(g, .12, mat(cols[i % 4], .4, { emissive: cols[i % 4], emissiveIntensity: 1.4 }), -5.2 + i * .743, 5 - k * .8 - 1.1 * Math.sin(i / 14 * Math.PI), -3.4 + k * .5));
    box(g, 3.2, 2, .1, "#F4F1E6", 0, 2.6, -3.6); pic(g, 3, 1.8, (x, w, h) => { const q = x.createLinearGradient(0, 0, w, h); q.addColorStop(0, "#FF8FA8"); q.addColorStop(1, "#8A55C7"); x.fillStyle = q; x.fillRect(0, 0, w, h); x.fillStyle = "#fff"; x.beginPath(); x.moveTo(w / 2, h * .72); x.bezierCurveTo(w * .2, h * .42, w * .38, h * .16, w / 2, h * .36); x.bezierCurveTo(w * .62, h * .16, w * .8, h * .42, w / 2, h * .72); x.fill(); }, 0, 2.6, -3.53, true);
    for (const [x, c] of [[-3, "#E5735A"], [-2.2, "#F2B632"], [3, "#5BA8D9"]]) ball(g, .5, c, x, .3, -2.4, 1.1, .55, 1);
  }
  const glow = new THREE.PointLight("#FFB870", party ? 40 : 18, 16, 1.6); glow.position.set(0, 4.4, 1); g.add(glow); const base = sky(g, r, true);
  return { g, sky: "#1B2550", light: "night", tick: t => { base(t); bulbs.forEach((b, i) => { b.material.emissiveIntensity = 1.1 + .7 * Math.sin(t * 3 + i * 1.7); }); } };
}

const green = { ground: "#7CC05A", hill: "#5FAE57", kinds: ["round"], bush: "#4FA04A", flowers: ["#F25C78", "#FFD24A", "#ffffff", "#B07BE0"] };
export const SETS = {
  classroom, room: () => room(false), room_night: () => room(true),
  lane: () => street("lane", false), door: () => street("door", false), mwindow: () => street("mwindow", true),
  stage, roof: () => roof(false), roof_party: () => roof(true),
  village: () => nature({ ground: "#D9B27A", hill: "#7DB85F", path: "#E7C899", kinds: ["round"], huts: true, well: true, trees: 5, bush: "#5FA04A" }),
  lib_meadow_day: () => nature({ ...green }),
  lib_meadow_night: () => nature({ ...green, night: true, ground: "#5C9478", hill: "#41705F", kinds: ["dark"], bush: "#2b5648", flowers: null }),
  lib_forest_edge_day: () => nature({ ground: "#6FAE5A", hill: "#5E8FA8", mountains: true, kinds: ["pine"], bush: "#3E8E4F", path: "#C9AE7C" }),
  lib_autumn_park: () => nature({ ground: "#E2A552", hill: "#D98E43", kinds: ["autumn"], fence: true, sky: "#F9D9A8", path: "#EBCB95", bush: "#D9622B" }),
  lib_village_outskirts: () => nature({ ...green, ground: "#A8C46A", path: "#E0BE8A", huts: true, fence: true, trees: 4 }),
  lib_mountain_valley: () => nature({ ...green, mountains: true, kinds: ["pine", "round"] }),
  lib_desert_road: () => nature({ ground: "#EBC583", hill: "#DDAF66", kinds: ["palm", "cactus"], path: "#D3A561", sky: "#FBD9A0" }),
  lib_snowy_hills: () => nature({ ground: "#EEF5FB", hill: "#DCEAF5", kinds: ["snowpine"], sky: "#BFD9EC", bush: "#E4EFF7", snow: true }),
  lib_kingdom_gate: () => nature({ ...green, castle: true, path: "#EBD5A5", trees: 4 }),
  lib_riverside_fields: () => nature({ ...green, water: true, trees: 6 }),
};
