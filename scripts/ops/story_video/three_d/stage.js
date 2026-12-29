// One frame of the 3D cartoon. three_render.py sends the frame's state (who is
// where, feeling and saying what, from the same timeline the 2D look uses);
// this turns it into acting, light and a camera shot. Same state, same picture.
import * as THREE from "three";
import { person, POSE, mix } from "./people.js";
import { SETS } from "./sets.js";

const W = window.STAGE.w, H = window.STAGE.h;
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v)), lerp = (a, b, k) => a + (b - a) * k;
const ease = k => { k = clamp(k); return k * k * (3 - 2 * k); }, pop = k => k <= 0 ? 0 : 1 - Math.exp(-6 * k) * Math.cos(9 * k);

const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setSize(W, H, false); renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(30, W / H, .1, 200);
const hemi = new THREE.HemisphereLight("#fff6e8", "#c79a78", 1.4), key = new THREE.DirectionalLight("#fff0d6", 2.7), fill = new THREE.PointLight("#ffffff", 6, 40), rim = new THREE.PointLight("#ffd9b0", 10, 40);
key.castShadow = true; key.shadow.mapSize.set(1536, 1536); Object.assign(key.shadow.camera, { left: -9, right: 9, top: 11, bottom: -6, near: 1, far: 40 }); key.shadow.radius = 4; key.shadow.bias = -.0005; key.shadow.normalBias = .03;
fill.position.set(4, 3, 7); rim.position.set(-5, 5, -1); scene.add(hemi, key, key.target, fill, rim);
const LIGHT = { // hemisphere, key, key colour, fill, rim, exposure
  day: [1.55, 3, "#fff0d6", 6, 10, 1.02], indoor: [1.7, 2.3, "#ffeccd", 8, 8, 1], lamp: [.95, 1.1, "#a9b4ff", 16, 8, 1.02], night: [1.7, 1.9, "#a9baff", 26, 12, 1.15], stage: [.75, .9, "#ffe6c0", 14, 14, 1.05] };

const sets = new Map(); let place = null, cast = new Map(), sceneIndex = -1;
function setScene(s) {
  if (s.scene === sceneIndex) return; sceneIndex = s.scene;
  if (!sets.has(s.set)) { const built = (SETS[s.set] || SETS.lib_meadow_day)(); sets.set(s.set, built); scene.add(built.g); }
  for (const v of sets.values()) v.g.visible = false; place = sets.get(s.set); place.g.visible = true;
  const [h, k, kc, f, r, ex] = LIGHT[place.light]; hemi.intensity = h; key.intensity = k; key.color.set(kc); fill.intensity = f; rim.intensity = r; renderer.toneMappingExposure = ex;
  scene.background = new THREE.Color(place.sky); scene.fog = ["day", "night"].includes(place.light) ? new THREE.Fog(place.sky, 24, 62) : null;
  for (const p of cast.values()) p.root.visible = false;
}
function actor(a) {
  const id = a.n + JSON.stringify(a.look || null); let p = cast.get(id);
  if (!p) { p = person(a.n, a.look); cast.set(id, p); scene.add(p.root); } return p;
}

/** Feeling (the 2D puppet's state words) -> face. */
function faceOf(st) {
  const f = {}, eyes = st.eyes, m = st.mouth, b = st.brows;
  if (eyes === "happy" || eyes === "heart") f.joy = 1; if (eyes === "closed") f.blink = 1; if (eyes === "wide") f.big = 1.2; if (eyes === "half" || eyes === "narrow") f.lid = .3; if (eyes === "smug") { f.lid = .32; f.smirk = 1; }
  if (m === "smile" || m === "smug") f.smile = .9; if (m === "giggle") { f.smile = 1; f.open = .45; f.wide = .8; } if (m === "open") { f.smile = .8; f.open = .5; f.wide = .7; } if (m === "o") { f.open = .45; f.wide = 0; } if (m === "frown") f.smile = -.8; if (m === "flat") f.wide = .3; if (!m || m === "neutral") f.smile = .35;
  if (b === "angry") f.brow = -1; if (b === "sad") { f.brow = .95; f.browY = .3; } if (b === "raised") f.browY = 1.1; if (b === "one_up") f.browY = .4;
  f.blush = st.blush; return f;
}
/** Feeling -> how the arms rest. */
function armsOf(st) {
  if (st.typing) return POSE.type; if (st.sing) return POSE.mic; if (st.brows === "angry") return POSE.hips; if (st.cry) return POSE.fear;
  if (st.eyes === "wide") return st.brows === "raised" ? POSE.cup : POSE.fear; if (st.mouth === "giggle") return POSE.belly; if (st.blush) return POSE.heart; if (st.brows === "sad") return POSE.down; if (st.mouth === "smug" || st.brows === "flat") return POSE.hips; return POSE.idle;
}
const GESTURES = [POSE.tell, POSE.open, POSE.tellL, POSE.idle, POSE.think, POSE.point];
function walk(p, t, speed, reach) { const a = Math.sin(t * speed); p.legs[0].rotation.x = a * reach; p.legs[1].rotation.x = -a * reach; p.hips.position.y = .62 + .07 * reach * Math.abs(Math.cos(t * speed)); return a; }

/** Acting for one actor; returns what the camera needs to know. */
function act(a, s) {
  const p = actor(a), { t, tl, dur } = s, st = a.st, sd = a.seed; p.reset(); p.root.visible = true; p.wag(t + sd);
  let x = a.x, z = a.back ? -1.7 : a.z, y = a.up || 0, ry = 0, rz = 0, running = a.moving ? Math.sign(a.vx) : 0;
  const look = a.lookat === null ? 0 : clamp((a.lookat - a.x) / 1.4, -1, 1); ry = look * (a.speaking ? .24 : .4);
  // body: breathe, sway, rest pose blended from the last beat, talking gestures
  p.hips.position.y = .62 + .009 * Math.sin(t * 2.4 + sd * 3); p.head.rotation.set(0, look * .14, .035 * Math.sin(t * 1.1 + sd * 2));
  let arms = mix(armsOf(a.st0), armsOf(st), ease(tl / .4));
  if (a.speaking && !st.typing && !st.sing) {
    const ph = (t + sd * 3) / 1.25, i = Math.floor(ph), g = k => GESTURES[Math.floor(k * 7 + sd * 10) % GESTURES.length], own = armsOf(st);
    const gesture = mix(g(i), g(i + 1), ease((ph - i - .7) / .3)); arms = mix(arms, own === POSE.idle || own === POSE.down ? gesture : mix(own, gesture, .45), ease(tl / .4)); arms = arms.map((v, k) => v + .07 * Math.sin(t * 5 + k * 1.3) * (.3 + a.talk));
    p.head.rotation.x = .07 * a.talk * Math.sin(t * 8.5 + sd); p.head.rotation.z += .05 * Math.sin(t * 1.9 + sd);
  }
  const f = { ...faceOf(st), lookx: look * .7, looky: .05 }, bl = (t + sd * 2) % (3 + sd * .4); if (!f.joy && f.blink !== 1) f.blink = bl < .13 ? Math.sin(bl / .13 * Math.PI) : 0;
  if (a.talk > .06) { f.open = Math.max(.12, a.talk * .95); f.wide = .35 + .3 * Math.sin(t * 11 + sd * 5); f.smile = clamp(f.smile ?? 0, -.6, .6); }
  if (st.brows === "sad" || st.cry) p.head.rotation.x += .16; if (st.eyes === "half" && !st.brows) p.head.rotation.x += .1 + .05 * Math.sin(t * 1.5); if (st.mouth === "giggle") { p.hips.position.y += .035 * Math.abs(Math.sin(t * 11)); p.hips.rotation.x = -.06; }
  if (st.cry) { f.tears = (t * .7 + sd) % 1 || .01; p.hips.rotation.x = .1 + .03 * Math.sin(t * 9); } if (st.brows === "sad" && st.eyes === "wide") f.sweat = 1;
  if (st.typing) { p.laptop.visible = true; arms = arms.map((v, i) => v + (i % 3 === 2 ? .09 * Math.sin(t * 22 + i * 2) : 0)); f.looky = .7; p.head.rotation.x = .2; }
  if (st.sing) { p.mic.visible = true; p.hips.rotation.z = .06 * Math.sin(t * 2.6); } 
  const dance = st.dance || a.act === "dance";
  if (dance) { const q = t * 6.2 + sd * 5, u = Math.sin(q); x += .16 * u; p.hips.position.y += .12 * Math.abs(u); rz = .12 * u; arms = mix(POSE.up, POSE.hips, .5 + .5 * u); p.legs[0].rotation.x = .3 * u; p.legs[1].rotation.x = -.3 * u; }
  if (st.cheer) { y += .22 * Math.abs(Math.sin(t * 7 + sd)); arms = POSE.up.map((v, i) => v + .2 * Math.sin(t * 14 + sd + i)); }
  // one physical move per shot (creative_director_story.MOVES)
  const k = ease(tl / Math.max(.3, Math.min(dur, 1.2))), side = a.act?.endsWith("_left") ? -1 : 1;
  switch (a.act) {
    case "jump": { const q = clamp(tl / .8); y += 1.1 * Math.sin(Math.PI * q); arms = mix(arms, POSE.up, Math.sin(Math.PI * q)); f.big = 1.2; p.legs.forEach((l, i) => { l.rotation.x = (i ? -.5 : .4) * Math.sin(Math.PI * q); }); break; }
    case "spin": ry += 2 * Math.PI * ease(tl / .9); y += .3 * Math.sin(Math.PI * clamp(tl / .9)); arms = mix(arms, POSE.up, Math.sin(Math.PI * clamp(tl / .9)) * .7); break;
    case "fall": case "slip": { const q = pop(tl / .7), d = a.act === "fall" ? 1 : -1; p.root.rotation.x = 0; rz = -d * 1.35 * q; y += .3 * q; arms = mix(arms, POSE.up, clamp(q)); Object.assign(f, a.act === "fall" ? { blink: 1, joy: 0, open: .4 } : { big: 1.22, open: .5, wide: 0 }); break; }
    case "run_across": x = lerp(-4.6, 4.6, clamp(tl / Math.max(dur, .5))); running = 1; break;
    case "enter_left": case "enter_right": x += side * 4.6 * (1 - ease(tl / .9)); if (tl < .85) running = -side; break;
    case "exit_left": case "exit_right": { const from = Math.max(dur - 1, 0); x += side * 5 * ease((tl - from) / .9); if (tl > from) running = side; break; }
    case "shiver": x += .025 * Math.sin(tl * 60); arms = POSE.fear; f.big = 1.2; f.sweat = 1; break;
    case "sneeze": if (tl < .6) { p.head.rotation.x = -.35 * ease(tl / .6); f.open = .4; } else { p.head.rotation.x = .5 * Math.exp(-(tl - .6) * 5); p.hips.rotation.x = .3 * Math.exp(-(tl - .6) * 5); } f.blink = 1; arms = mix(arms, POSE.cup, ease((tl - .3) / .3)); break;
    case "shrug": arms = mix(arms, POSE.shrug, k); f.browY = 1; break;
    case "facepalm": arms = mix(arms, POSE.palm, k); f.blink = 1; p.head.rotation.x = .2 * k; break;
    case "point": arms = mix(arms, POSE.point, k); break;
    case "wave": arms = [0, .18, -.15, 0, 2.5 + .3 * Math.sin(tl * 9), -.35]; break;
    case "high_five": arms = mix(arms, [0, .18, -.15, -.5, 2.3, -.2], pop(tl)); f.joy = 1; break;
    case "kneel": p.hips.position.y -= .26 * k; p.legs[0].rotation.x = -1.45 * k; p.legs[1].rotation.x = .9 * k; arms = mix(arms, POSE.open, k); break;
    case "hide": p.hips.position.y -= .3 * k; p.hips.rotation.x = .35 * k; arms = mix(arms, POSE.fear, k); f.big = 1.2; p.legs.forEach(l => { l.rotation.x = -.9 * k; }); break;
    case "peek": rz = .22 * Math.sin(tl * 2); p.head.rotation.y = .5 * Math.sin(tl * 2); f.lookx = Math.sin(tl * 2); f.big = 1.15; break;
    case "hug": case "nuzzle": { const d = a.lean || 1; ry = d * 1.05; rz = -d * .07 * k; arms = mix(arms, POSE.hug, k); f.joy = 1; f.smile = 1; f.blush = 1; p.head.rotation.z = -d * .16 * k; x += d * .12 * k; break; }
  }
  if (running) { const sw = walk(p, t + sd, 13, .95); ry = running * 1.05; p.hips.rotation.x = .14; arms = [-.9 * sw, .25, -1, .9 * sw, .25, -1]; }
  p.pose(arms); p.face(f); p.root.position.set(x, y, z); p.root.rotation.set(0, ry, rz);
  return { p, x: a.shot, y: a.up || 0, z, on: Math.abs(a.shot) < 3.3 }; // the camera frames where they stand, not each hop
}

/** Frame the shot: named actors, distance by shot size, a slow push and a small
 *  change of side from beat to beat so the depth of the set shows. */
function shoot(s, who) {
  const named = s.cam.names.map(n => who.get(n)).filter(Boolean), kind = named.length ? s.cam.kind : "wide", all = [...who.values()], seen = all.filter(a => a.on);
  const group = kind === "wide" ? (seen.length ? seen : all) : named, half = a => .62 * a.p.root.scale.x; if (!group.length) { camera.position.set(0, 2, 12); camera.lookAt(0, 1.6, 0); return; }
  let x0 = Math.min(...group.map(a => a.x - half(a))), x1 = Math.max(...group.map(a => a.x + half(a))), top = Math.max(...group.map(a => a.y + a.p.top)), low = Math.min(...group.map(a => a.y));
  if (kind === "cu") { low = Math.min(...group.map(a => a.y + a.p.eye - .95 * a.p.root.scale.x)); x0 -= .12; x1 += .12; }
  if (kind === "mcu") { low = Math.min(...group.map(a => a.y + a.p.waist * .75)); x0 -= .32; x1 += .32; }
  if (kind === "two" || kind === "group") { low += .35; x0 -= .15; x1 += .15; }
  if (kind === "wide") { x0 -= .55; x1 += .55; top += .9; }
  const z = group.reduce((m, a) => m + a.z, 0) / group.length, vf = Math.tan(camera.fov / 2 * Math.PI / 180), hf = vf * camera.aspect;
  const q = ease(s.tl / Math.max(s.dur, .1)), push = kind === "wide" ? 1.06 - .06 * q : 1.03 - .05 * q;
  const d = Math.max((x1 - x0) / 2 / hf, (top - low) / 2 / vf * 1.45, kind === "cu" ? 4.2 : 5) * push, side = (s.bi % 2 ? -1 : 1) * (kind === "wide" ? .1 : .16) * (1 - .35 * q);
  const cx = (x0 + x1) / 2, cy = (top + low) / 2 + (kind === "wide" ? .16 : -.04) * d * vf, lift = kind === "wide" ? .11 : .045; // subtitles need the lower fifth
  camera.position.set(cx + d * Math.sin(side), cy + d * lift, z + d * Math.cos(side)); camera.lookAt(cx, cy, z);
  key.position.set(cx * .4 + 4, 9, 8); key.target.position.set(cx * .4, 1, -1); fill.position.set(cx + 3, cy + 1, z + Math.min(d, 7));
}

/** state -> {heads: {name: [x, y, size]}} in 1080x1920 pixels; the picture stays on the canvas. */
window.draw = s => {
  setScene(s); place.tick?.(s.t); for (const p of cast.values()) p.root.visible = false;
  const who = new Map(s.actors.map(a => [a.n, act(a, s)])); shoot(s, who); renderer.render(scene, camera);
  const heads = {}, v = new THREE.Vector3(); camera.updateMatrixWorld();
  for (const [n, a] of who) { a.p.head.getWorldPosition(v); v.y += .5 * a.p.root.scale.x; const d = v.distanceTo(camera.position); v.project(camera); heads[n] = [(v.x + 1) * 540, (1 - v.y) * 960, a.p.root.scale.x * 960 / (d * Math.tan(camera.fov / 2 * Math.PI / 180)) / 230]; }
  return heads;
};
window.grab = q => renderer.domElement.toDataURL("image/jpeg", q).slice(23);
await document.fonts.load("800 40px Baloo", "अ"); window.ready = true;
