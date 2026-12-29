// The 3D cast: clay-style people and cats built from the script's own
// appearance fields. Bodies are 3D; faces are drawn on a curved patch each frame.
import * as THREE from "three";

export const mat = (color, roughness = .75, extra) => new THREE.MeshStandardMaterial({ color, roughness, ...extra });
const group = (x = 0, y = 0, z = 0) => { const g = new THREE.Group(); g.position.set(x, y, z); return g; };
const ball = (r, m, x = 0, y = 0, z = 0, sx = 1, sy = 1, sz = 1) => {
  const o = new THREE.Mesh(new THREE.SphereGeometry(r, 24, 18), m); o.position.set(x, y, z); o.scale.set(sx, sy, sz); return o;
};
const limb = (r, l, m) => { const g = new THREE.CapsuleGeometry(r, l, 6, 14); g.translate(0, -l / 2, 0); return new THREE.Mesh(g, m); };
const tube = (top, bottom, h, m, y = 0, sz = .82) => {
  const o = new THREE.Mesh(new THREE.CylinderGeometry(top, bottom, h, 30), m); o.position.y = y; o.scale.z = sz; return o;
};
const cone = (r, h, m, x, y, z, rz = 0) => {
  const o = new THREE.Mesh(new THREE.ConeGeometry(r, h, 16), m); o.position.set(x, y, z); o.rotation.z = rz; return o;
};

const SKIN = { light: "#E2AD82", medium: "#C68657", deep: "#8A5636" };
const HAIR = { black: "#221713", brown: "#5B3620", grey: "#BDB8B2" };
const COLOR = { blue: "#3B74C9", red: "#D64545", green: "#3F9A5B", purple: "#8A55C7", gold: "#E9A92B", teal: "#1F9C9A" };
const DARK = { blue: "#27468A", red: "#8E2430", green: "#22603A", purple: "#54308A", gold: "#8A5A16", teal: "#125E66" };
const FUR = { sheru: ["#F29A4A", "#FFE9CC"], mishti: ["#F6F4F2", "#FFFFFF"], chiku: ["#F7AE63", "#FFE2C2"], grey: ["#9AA1AD", "#E6E9EE"],
  black: ["#3A3A46", "#8C8C98"], tux: ["#2F2F3A", "#F4F4F4"], fluffy: ["#8C5A3C", "#D9B08C"], aunty: ["#B9A7D9", "#E7DDF5"], host: ["#E9D3B0", "#FFF3DF"] };
const SIZE = { child: 1, teen: 1.2, adult: 1.4, older: 1.32 };

/** Turn the script's appearance (creative_director_story.APPEARANCE_VALUES) into a wardrobe. */
export function wardrobe(slot, a) {
  if (!a || a.species === "cat") {
    const [fur, belly] = FUR[slot] || FUR.sheru;
    return { cat: true, skin: fur, belly, hairColor: "#3a2a22", shirt: a ? COLOR[a.color] || fur : fur, collar: a ? COLOR[a.color] : "#E5364B",
      size: { child: .85, teen: 1 }[a?.age] || 1.15, glasses: a?.accessory === "glasses" || slot === "sheru", female: ["mishti", "aunty"].includes(slot), adult: false };
  }
  const female = a.voice === "female", adult = a.age === "adult" || a.age === "older", school = a.outfit === "school_uniform", color = COLOR[a.color];
  let kind = "pants", shirt = color, low = "#3B4358", tie = null, bag = null;
  if (school) { kind = female ? "skirt" : (a.age === "child" ? "shorts" : "pants"); shirt = "#F7FAFF"; low = DARK[a.color]; tie = DARK[a.color] === "#27468A" ? "#C62F3B" : DARK[a.color]; bag = color; }
  else if (a.outfit === "traditional") {
    if (female && adult) { kind = "saree"; low = color; shirt = DARK[a.color]; }
    else { kind = "kurta"; low = "#F3EBDC"; }
  } else if (a.outfit === "formal") { shirt = female ? color : "#F2F5FA"; low = "#2C3040"; tie = female ? null : color; kind = female ? "skirt" : "pants"; }
  else if (female && a.age === "child") { kind = "skirt"; low = color; }
  return { skin: SKIN[a.skin], hairColor: HAIR[a.hair_color], hair: a.hair, female, adult, older: a.age === "older", kind, shirt, low, tie, bag, bindi: female && adult,
    moustache: !female && adult, glasses: a.accessory === "glasses", size: SIZE[a.age] * (female && a.age !== "child" ? .96 : 1) };
}

function addHair(H, w, hair) {
  if (w.hair === "bald") {
    if (w.older) for (const s of [-1, 1]) H.add(ball(.2, hair, s * .5, .02, -.14, .55, 1.1, 1));
    return;
  }
  const cap = new THREE.Mesh(new THREE.SphereGeometry(.622, 40, 20, 0, Math.PI * 2, 0, 1.5), hair);
  cap.rotation.x = -.5; cap.scale.set(1, 1, .98); H.add(cap);
  const fringe = () => H.add(ball(.24, hair, -.2, .41, .29, 1.3, .6, 1), ball(.24, hair, .22, .41, .29, 1.3, .6, 1));
  if (w.hair === "short") {
    for (const [a, r, l] of [[-.55, .13, .9], [-.25, .16, 1.05], [.08, .17, 1.15], [.4, .15, 1], [.66, .11, .85]])
      H.add(ball(r, hair, Math.sin(a) * .5, .4 + .05 * l, .3 * Math.cos(a) + .05, 1, .75, 1.25));
    if (w.female) for (const s of [-1, 1]) H.add(ball(.2, hair, s * .53, -.12, -.04, .6, 1.5, 1));
  }
  if (w.hair === "curly") for (let i = 0; i < 46; i++) {
    const y = 1 - i / 46 * 1.25, r = Math.sqrt(Math.max(0, 1 - y * y)), a = i * 2.4, z = Math.sin(a) * r;
    if (y < .42 && z > .1) continue;
    H.add(ball(.15, hair, Math.cos(a) * r * .56, y * .55 + .04, z * .54));
  }
  if (w.hair === "bun") { fringe(); H.add(ball(.25, hair, 0, .22, -.62)); }
  if (w.hair === "long" && w.kind === "skirt" && w.tie) { // school plaits with ribbons
    fringe(); const red = mat("#E5364B");
    for (const s of [-1, 1]) {
      for (let i = 0; i < 5; i++) H.add(ball(.115 - .008 * i, hair, s * (.56 + .035 * i), -.2 - .14 * i, -.12 + .03 * i));
      H.add(ball(.08, red, s * .7, -.86, 0), ball(.09, red, s * .79, -.84, 0, 1, .6, .5), ball(.09, red, s * .61, -.84, 0, 1, .6, .5));
    }
  } else if (w.hair === "long") {
    if (w.female) fringe();
    const back = new THREE.Mesh(new THREE.CapsuleGeometry(.4, w.female ? .62 : .2, 8, 24), hair); back.position.set(0, -.3, -.3); back.scale.set(1.28, 1, .62); H.add(back);
    for (const s of [-1, 1]) H.add(ball(.17, hair, s * .55, -.2, -.02, .7, 2.1, 1));
  }
}

function catHead(H, w, fur) {
  const inner = mat("#F7B3A8"), belly = mat(w.belly);
  for (const s of [-1, 1]) H.add(cone(.2, .42, fur, s * .36, .6, -.02, -s * .35), cone(.12, .28, inner, s * .355, .57, .07, -s * .35));
  H.add(ball(.17, belly, -.1, -.17, .47, 1, .8, .8), ball(.17, belly, .1, -.17, .47, 1, .8, .8), ball(.05, mat("#E77F8E"), 0, -.08, .6, 1.2, .8, .8));
  const line = mat("#efe6dc");
  for (const s of [-1, 1]) for (const y of [-.1, -.18, -.26]) {
    const k = new THREE.Mesh(new THREE.CylinderGeometry(.006, .006, .42, 6), line); k.position.set(s * .5, y, .4); k.rotation.z = Math.PI / 2 + s * (y + .18) * 1.6; k.rotation.y = s * .4; H.add(k);
  }
  if (w.female) for (const s of [-1, 1]) H.add(ball(.13, mat("#FF5FA8"), .3 + s * .12, .55, .2, 1, .8, .5));
}

/** Arm poses: [left shoulder x, left shoulder z, left elbow x, right shoulder x, right shoulder z, right elbow x]. */
export const POSE = { idle: [0, .18, -.15, 0, .18, -.15], cup: [-2, -.25, -1.25, -2, -.25, -1.25], fear: [-1.75, -.05, -1.75, -1.75, -.05, -1.75],
  up: [0, 2.45, -.3, 0, 2.45, -.3], hips: [.35, .75, -1.5, .35, .75, -1.5], belly: [-.75, .1, -1.35, -.2, 2.2, -.7], point: [0, .2, -.2, -1.5, .15, -.05],
  shrug: [-.5, .55, -1.35, -.5, .55, -1.35], think: [-.5, .05, -1.2, -1.35, -.1, -1.95], palm: [0, .18, -.15, -1.75, -.32, -1.75], hug: [-1.45, .5, -.35, -1.45, .5, -.35],
  type: [-.75, -.05, -.85, -.75, -.05, -.85], mic: [0, .3, -.3, -1.05, -.2, -1.9], heart: [-.95, -.3, -1.75, -.95, -.3, -1.75], open: [-.7, .5, -.5, -.7, .5, -.5],
  tell: [0, .2, -.2, -.95, .45, -.85], tellL: [-.95, .45, -.85, 0, .2, -.2], down: [.05, .1, -.05, .05, .1, -.05] };
export const mix = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);

export function person(slot, appearance) {
  const w = wardrobe(slot, appearance), skin = mat(w.skin, .6), shirt = mat(w.shirt), low = mat(w.low || w.skin), hair = mat(w.hairColor, .55), shoe = mat(w.cat ? w.belly : "#2a2326", .45);
  const root = group(), hips = group(0, .62, 0); root.add(hips);
  const profile = [[0, 0], [.27, 0], [.3, .08], [.29, .3], [.24, .5], [.14, .6], [0, .62]].map(p => new THREE.Vector2(...p));
  const torso = new THREE.Mesh(new THREE.LatheGeometry(profile, 32), w.cat && !appearance ? skin : shirt); torso.scale.z = .8; hips.add(torso);
  if (w.cat) {
    hips.add(ball(.29, skin, 0, -.02, 0, 1, .62, .85));
    if (!appearance) hips.add(ball(.21, mat(w.belly), 0, .27, .13, 1, 1.25, .6));
    const collar = new THREE.Mesh(new THREE.TorusGeometry(.17, .035, 8, 28), mat(w.collar)); collar.rotation.x = Math.PI / 2; collar.position.y = .57; hips.add(collar, ball(.05, mat("#F2C14E", .3), 0, .53, .18));
  } else if (w.kind === "saree") {
    const gold = mat("#F2B632"), skirt = tube(.27, .42, .68, low, -.27), hem = new THREE.Mesh(new THREE.TorusGeometry(.415, .022, 8, 36), gold);
    hem.rotation.x = Math.PI / 2; hem.position.y = -.6; hem.scale.y = .82;
    const pallu = new THREE.Mesh(new THREE.TorusGeometry(.33, .085, 12, 36, Math.PI * 1.05), low); pallu.scale.set(1, 1.05, 1.05); pallu.position.set(-.02, .27, 0); pallu.rotation.set(0, -.35, .62);
    hips.add(skirt, hem, pallu);
  } else if (w.kind === "kurta") {
    hips.add(tube(.295, .36, .42, shirt, -.1)); for (const y of [.5, .4, .3]) hips.add(ball(.022, mat("#F2C14E", .3), 0, y, .235 + (.5 - y) * .05));
  } else {
    hips.add(tube(.3, .3, .07, mat("#3a2a22"), .05), w.kind === "skirt" ? tube(.29, .42, .34, low, -.13) : ball(.29, low, 0, -.02, 0, 1, .62, .85));
    for (const s of [-1, 1]) { const c = ball(.09, w.tie ? shirt : mat("#ffffff"), s * .08, .565, .12, 1.1, .4, .8); c.rotation.z = -s * .5; hips.add(c); }
  }
  if (w.tie) { const t = new THREE.Mesh(new THREE.ConeGeometry(.06, .34, 4), mat(w.tie)); t.position.set(0, .36, .235); t.rotation.x = Math.PI - .12; t.scale.z = .4; hips.add(t, ball(.05, mat(w.tie), 0, .53, .17)); }
  if (w.bag) { const b = new THREE.Mesh(new THREE.CapsuleGeometry(.2, .2, 8, 18), mat(w.bag)); b.position.set(0, .3, -.3); b.scale.set(1.2, 1, .7); hips.add(b); }
  const covered = ["pants", "kurta", "saree"].includes(w.kind);
  const legs = [-1, 1].map(s => {
    const g = group(s * .14, 0, 0); g.add(limb(covered ? .115 : .085, .42, covered ? low : skin), ball(.11, shoe, 0, -.55, .05, 1, .65, 1.45));
    if (!covered && !w.cat) g.add(ball(.092, mat("#ffffff"), 0, -.42, 0, 1, .9, 1));
    if (w.kind === "shorts") g.add(limb(.125, .16, low));
    hips.add(g); return g;
  });
  const long = w.kind === "kurta" || (w.kind === "pants" && w.tie);
  const arms = [-1, 1].map(s => {
    const sh = group(s * .27, .47, 0), el = group(0, -.25, 0), sleeve = w.cat && !appearance ? skin : shirt;
    sh.add(limb(.098, long ? .22 : .12, sleeve), limb(.07, .25, skin), el);
    el.add(limb(long ? .085 : .066, long ? .16 : .2, long ? sleeve : skin), limb(.064, .2, skin), ball(.095, skin, 0, -.28, 0, .95, 1.1, .8), ball(.04, skin, -s * .075, -.25, .03));
    hips.add(sh); return { sh, el };
  });
  const neck = limb(.09, .12, skin); neck.position.y = .68; hips.add(neck);
  const head = group(0, .62, 0), hs = w.adult ? .82 : 1, H = group(0, .5 * hs, 0); H.scale.setScalar(hs); head.add(H); hips.add(head);
  H.add(ball(.58, skin, 0, 0, 0, 1, .96, .96));
  let tail = null;
  if (w.cat) { catHead(H, w, skin); tail = group(0, .02, -.26); let at = tail; for (let i = 0; i < 6; i++) { const n = group(0, i ? .15 : 0, 0); n.add(ball(.075, i > 4 ? mat(w.belly) : skin, 0, .07, 0, 1, 1.5, 1)); at.add(n); at = n; } hips.add(tail); }
  else { H.add(ball(.11, skin, -.57, -.04, 0, .6, 1, .9), ball(.11, skin, .57, -.04, 0, .6, 1, .9), ball(.052, skin, 0, -.07, .575)); addHair(H, w, hair); }
  if (w.moustache) for (const s of [-1, 1]) { const m = ball(.085, hair, s * .075, -.155, .55, 1.25, .42, .5); m.rotation.z = -s * .22; H.add(m); }
  if (w.glasses) for (const s of [-1, 1]) { const g = new THREE.Mesh(new THREE.TorusGeometry(.17, .012, 8, 36), mat("#4a2b1e", .3)); g.position.set(s * .2, .02, .59); g.rotation.y = s * .3; H.add(g); }
  if (w.female && !w.cat) for (const s of [-1, 1]) H.add(ball(.035, mat("#F2C14E", .3), s * .58, -.17, .02));
  const mic = group(0, -.33, .04); mic.add(tube(.028, .02, .24, mat("#30303a", .4), .02, 1), ball(.065, mat("#8b8f9c", .35), 0, .17, 0)); mic.visible = false; arms[1].el.add(mic);
  const laptop = group(0, .3, .56); const screen = new THREE.Mesh(new THREE.BoxGeometry(.62, .4, .025), mat("#5a6072", .4)); screen.position.set(0, .2, .2); screen.rotation.x = .25;
  const keys = new THREE.Mesh(new THREE.BoxGeometry(.62, .025, .4), mat("#3a3f4e", .5)); laptop.add(screen, keys); laptop.visible = false; hips.add(laptop);

  const cv = document.createElement("canvas"); cv.width = cv.height = 512; const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4;
  const patch = new THREE.Mesh(new THREE.SphereGeometry(w.cat ? .594 : .586, 40, 32, Math.PI / 2 - 1, 2, Math.PI / 2 - .85, 1.7), new THREE.MeshStandardMaterial({ map: tex, transparent: true, roughness: .6 }));
  patch.scale.set(1, .96, .96); H.add(patch);
  root.traverse(m => { if (m.isMesh && m !== patch) { m.castShadow = true; m.receiveShadow = true; } });
  root.scale.setScalar(w.size);
  const x = cv.getContext("2d"); x.scale(.8, .8);
  const ellipse = (cx, cy, rx, ry, fill) => { x.beginPath(); x.ellipse(cx, cy, rx, ry, 0, 0, 7); x.fillStyle = fill; x.fill(); };

  /** f: open, wide, smile, smirk, brow (-1 angry .. 1 sad), browY, lookx, looky, blink, lid, big, joy, blush, tears, sweat */
  function face(f) {
    x.clearRect(0, 0, 640, 640); x.lineCap = "round"; const big = f.big || 1, ew = 54 * big, eh = 70 * big * (1 - (f.blink || 0)), ink = "#2b1a16";
    for (const s of [-1, 1]) ellipse(320 + s * 185, 390, 48, 30, `rgba(235,90,80,${f.blush ? .6 : .26})`);
    for (const s of [-1, 1]) {
      const cx = 320 + s * 122, cy = 305;
      if (f.joy || eh < 14) {
        x.strokeStyle = ink; x.lineWidth = 13; x.beginPath();
        if (f.joy) x.arc(cx, cy + 22, 42, Math.PI * 1.12, Math.PI * 1.88); else { x.moveTo(cx - 44, cy + 8); x.quadraticCurveTo(cx, cy + 24, cx + 44, cy + 8); }
        x.stroke();
      } else {
        x.save(); x.beginPath(); x.ellipse(cx, cy, ew, eh, 0, 0, 7); x.fillStyle = "#fff"; x.fill(); x.lineWidth = 7; x.strokeStyle = ink; x.stroke(); x.clip();
        const px = cx + (f.lookx || 0) * 22, py = cy + (f.looky || 0) * 22, pr = big > 1.1 ? 25 : 35;
        ellipse(px, py, pr, pr, w.cat ? "#3f8f4a" : "#4a2413"); ellipse(px, py, pr * .62, pr * .62, "#120a08"); ellipse(px - pr * .35, py - pr * .4, pr * .3, pr * .3, "#fff");
        if (f.lid) { x.fillStyle = w.skin; x.fillRect(cx - 90, cy - eh - 10, 180, eh * 2 * f.lid + 10); x.fillStyle = ink; x.fillRect(cx - 90, cy - eh + eh * 2 * f.lid, 180, 8); }
        x.restore();
        if (w.female) { x.strokeStyle = ink; x.lineWidth = 8; for (const k of [.35, .75]) { x.beginPath(); x.moveTo(cx + s * ew * Math.cos(k), cy - eh * Math.sin(k)); x.lineTo(cx + s * (ew * Math.cos(k) + 20), cy - eh * Math.sin(k) - 13); x.stroke(); } }
      }
      const b = f.brow || 0, by = cy - 104 - (f.browY || 0) * 22; // brow < 0: inner ends down (angry); > 0: inner ends up (sad)
      x.strokeStyle = w.hairColor; x.lineWidth = w.female ? 14 : 20; x.beginPath(); x.moveTo(cx - s * 48, by - b * 24); x.quadraticCurveTo(cx, by - 16, cx + s * 50, by + b * 20); x.stroke();
      if (f.tears) { const k = (f.tears + (s > 0 ? .4 : 0)) % 1; ellipse(cx + s * 12, cy + 66 + k * 110, 13, 19, "rgba(96,190,245,.95)"); }
    }
    if (w.older) { x.strokeStyle = "rgba(90,45,25,.35)"; x.lineWidth = 6; for (const s of [-1, 1]) { x.beginPath(); x.moveTo(320 + s * 88, 405); x.quadraticCurveTo(320 + s * 128, 440, 320 + s * 118, 490); x.stroke(); } }
    const op = f.open || 0, my = w.cat ? 482 : 468, mw = (34 + 38 * (f.wide ?? .5)) * (1 + .25 * Math.max(0, f.smile || 0));
    if (op > .1) {
      const h = 16 + op * 78, up = (f.smile || 0) * 14; x.beginPath(); x.moveTo(320 - mw, my - up); x.quadraticCurveTo(320, my + up * .6, 320 + mw, my - up);
      x.quadraticCurveTo(320 + mw * .85, my + h, 320, my + h); x.quadraticCurveTo(320 - mw * .85, my + h, 320 - mw, my - up); x.closePath(); x.fillStyle = "#6d1620"; x.fill();
      x.save(); x.clip(); x.fillStyle = "#fff"; x.fillRect(320 - mw, my - up - 6, mw * 2, 15 + h * .1); ellipse(320, my + h, mw * .62, h * .42, "#f0717d"); x.restore(); x.lineWidth = 7; x.strokeStyle = ink; x.stroke();
    } else {
      const s = (f.smile || 0) * 30; x.strokeStyle = ink; x.lineWidth = 11; x.beginPath(); x.moveTo(320 - mw, my - s * .5); x.quadraticCurveTo(320, my + s, 320 + mw, my - s * .5 - (f.smirk ? 18 : 0)); x.stroke();
    }
    if (w.bindi) ellipse(320, 190, 13, 13, "#C4162A");
    if (f.sweat) { x.fillStyle = "#7fd0f5"; x.beginPath(); x.moveTo(520, 150); x.quadraticCurveTo(552, 210, 520, 216); x.quadraticCurveTo(488, 210, 520, 150); x.fill(); }
    tex.needsUpdate = true;
  }
  function pose(p) { arms[0].sh.rotation.set(p[0], 0, -p[1]); arms[0].el.rotation.x = p[2]; arms[1].sh.rotation.set(p[3], 0, p[4]); arms[1].el.rotation.x = p[5]; }
  function reset() {
    hips.position.set(0, .62, 0); hips.rotation.set(0, 0, 0); head.rotation.set(0, 0, 0); legs.forEach(l => l.rotation.set(0, 0, 0)); pose(POSE.idle); root.rotation.set(0, 0, 0);
    mic.visible = laptop.visible = false;
  }
  function wag(t) { if (tail) { tail.rotation.set(-.6, 0, .25 * Math.sin(t * 2.2)); let n = tail.children[0]; while (n) { n.rotation.set(-.12, 0, .16 * Math.sin(t * 2.2 - .5)); n = n.children[1]; } } }
  // height in world units: feet at 0, eyes and crown used by the camera
  return { root, hips, head, legs, face, pose, reset, wag, mic, laptop, wardrobe: w, eye: (.62 + .62 + .5 * hs) * w.size, top: (.62 + .62 + 1.12 * hs) * w.size, waist: .72 * w.size };
}
