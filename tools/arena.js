// 3D-Arena für das Trainings-Dashboard (eine Instanz pro Viewer: Live und Replay) (three.js, Z zeigt nach oben wie in Blender).
// Geometrie kommt vom Server (/api/geometry, gleicher Generator wie der Blender-Blockout). Standard ist das
// Sculta-Modell der Map (r6sim/model.py): jeder Quader, der sonst in einem anderen steckte, kommt als
// beschnittenes Netz mit. Fehlt das Modell oder passt es nicht mehr zur Map, werden die Quader gezeichnet.
// Spielerpositionen aus den Replay-Frames der Featured-Runde.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const FLOOR_H = 3.5, EYE = 1.62;
const TEAM_COL = [0xff8a2a, 0x2fc6ff];
const DRONE_TIME = 3.0, SMOKE_TIME = 12.0, FLASH_DELAY = 1.0, FRAG_DELAY = 1.6;
const MOVE_COL = { sprint: 0xff5a5a, run: 0xff5a5a, walk: 0xf2f4f7, sneak: 0x7f9cff, careful: 0x7f9cff, hold: 0x6b7584, still: 0x4a5160, open: 0xffb347 };
const pairKey = (a, b) => [a, b].sort().join('|');
const hash = s => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0) / 4294967296; };
const KIND_COL = {
  wall: 0x46505f, floor: 0x262d38, soft_wall: 0x8a4b45, hatch: 0x7a5a3a, stairs: 0x5d6878,
  railing: 0x9aa4b2, path: 0x313a2f, outside: 0x1c241c, prop_low: 0x6b5c45, prop_high: 0x7d6a4c,
  step: 0x6e5236, handrail: 0x3b2c1e, ladder: 0x8a8f96, roof: 0x3a3330, terrain: 0x55524c,
};

// ------------------------------------------------------------------ Materialien (alle Texturen hier im Code
// erzeugt, keine fremden Bilddateien): Putz innen, Holzbohlen außen, Dielen, Beton, Schnee, Fels, Holz, Schindeln.
// UVs in Weltmaßen (texelgleich über alle Kästen), damit nichts gestreckt wird und Wandstücke nahtlos aneinanderpassen.
const TEX = {};
function rnd(seed) { let x = seed >>> 0 || 1; return () => ((x = Math.imul(x ^ (x >>> 15), 2246822519) + 0x9e3779b9 >>> 0) / 4294967296); }
function canvasTex(name, size, draw) {
  if (TEX[name]) return TEX[name];
  const c = document.createElement('canvas'); c.width = c.height = size;
  const g = c.getContext('2d'); draw(g, size, rnd(hash(name) * 4294967296));
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return (TEX[name] = t);
}
function speckle(g, n, r, col, a, R) {
  for (let i = 0; i < n; i++) { g.globalAlpha = a * R(); g.fillStyle = col; const w = 1 + R() * r; g.fillRect(R() * 256, R() * 256, w, w); }
  g.globalAlpha = 1;
}
const TEXDEF = {
  // Putz: fast eben, leichte Wolken
  plaster: [2.5, (g, n, R) => { g.fillStyle = '#d8d3c8'; g.fillRect(0, 0, n, n); speckle(g, 1400, 3, '#b9b2a5', 0.25, R); speckle(g, 600, 2, '#f1ede4', 0.3, R); }],
  // weiche Wand: Putz mit warmem Ton (im Überblick erkennbar)
  plaster_soft: [2.5, (g, n, R) => { g.fillStyle = '#d9b8a6'; g.fillRect(0, 0, n, n); speckle(g, 1400, 3, '#b48f7c', 0.28, R); speckle(g, 500, 2, '#f0d7c8', 0.3, R); }],
  // Außen: liegende Holzbohlen (Blockhaus-Optik), 4 Bohlen pro Meter
  logs: [1.0, (g, n, R) => { const h = n / 4;
    for (let i = 0; i < 4; i++) { const v = 0.85 + R() * 0.2; g.fillStyle = `rgb(${120 * v | 0},${78 * v | 0},${46 * v | 0})`; g.fillRect(0, i * h, n, h);
      for (let k = 0; k < 18; k++) { g.globalAlpha = 0.25; g.fillStyle = R() < 0.5 ? '#5a3a20' : '#9a6a40'; g.fillRect(0, i * h + R() * h, n, 1 + R() * 2); }
      g.globalAlpha = 0.7; g.fillStyle = '#2b1b10'; g.fillRect(0, i * h + h - 4, n, 4); g.globalAlpha = 0.35; g.fillStyle = '#c99a6a'; g.fillRect(0, i * h + 1, n, 2); g.globalAlpha = 1; } }],
  // Dielen: 5 Bretter pro Meter, versetzte Stöße
  planks: [1.2, (g, n, R) => { const w = n / 6;
    for (let i = 0; i < 6; i++) { const v = 0.8 + R() * 0.3; g.fillStyle = `rgb(${142 * v | 0},${102 * v | 0},${64 * v | 0})`; g.fillRect(i * w, 0, w, n);
      for (let k = 0; k < 14; k++) { g.globalAlpha = 0.2; g.fillStyle = '#5b3d22'; g.fillRect(i * w + R() * w, 0, 1, n); }
      g.globalAlpha = 0.8; g.fillStyle = '#3a2615'; g.fillRect(i * w, 0, 2, n); const cut = R() * n; g.fillRect(i * w, cut, w, 2); g.globalAlpha = 1; } }],
  concrete: [3, (g, n, R) => { g.fillStyle = '#8d8f8f'; g.fillRect(0, 0, n, n); speckle(g, 3000, 2, '#6b6d6e', 0.35, R); speckle(g, 1500, 2, '#adb0b0', 0.3, R);
    g.globalAlpha = 0.25; g.strokeStyle = '#555'; g.strokeRect(0.5, 0.5, n - 1, n - 1); g.globalAlpha = 1; }],
  snow: [4, (g, n, R) => { g.fillStyle = '#d4dbe4'; g.fillRect(0, 0, n, n); speckle(g, 2500, 3, '#c9d3df', 0.35, R); speckle(g, 800, 2, '#ffffff', 0.6, R); }],
  rock: [3, (g, n, R) => { g.fillStyle = '#6c665e'; g.fillRect(0, 0, n, n); speckle(g, 1600, 6, '#4f4a44', 0.4, R); speckle(g, 900, 4, '#8b847a', 0.35, R); }],
  gravel: [2, (g, n, R) => { g.fillStyle = '#7d776d'; g.fillRect(0, 0, n, n); speckle(g, 2600, 4, '#5e5850', 0.5, R); speckle(g, 1200, 3, '#a39c90', 0.45, R); }],
  wood: [1, (g, n, R) => { g.fillStyle = '#7b5634'; g.fillRect(0, 0, n, n); for (let k = 0; k < 60; k++) { g.globalAlpha = 0.25; g.fillStyle = R() < 0.5 ? '#4e331b' : '#9b7046'; g.fillRect(0, R() * n, n, 1 + R() * 2); } g.globalAlpha = 1; }],
  shingles: [1.5, (g, n, R) => { const h = n / 6, w = n / 5; for (let r = 0; r < 6; r++) for (let c = -1; c < 6; c++) {
      const v = 0.7 + R() * 0.4; g.fillStyle = `rgb(${70 * v | 0},${58 * v | 0},${52 * v | 0})`; g.fillRect(c * w + (r % 2) * w / 2, r * h, w - 2, h - 2); } }],
};
function tex(name) { const d = TEXDEF[name]; return { map: canvasTex(name, 256, d[1]), tile: d[0] }; }
// Planare Welt-UVs je Fläche: Wände laufen mit der Höhe (z), Böden mit dem Grundriss.
// Kachelgröße je Fläche aus ihrem eigenen Material (Außenholz 1 m, Putz 2,5 m ...)
function worldUV(geo, mesh, mat) {
  const pos = geo.attributes.position, nor = geo.attributes.normal, uv = geo.attributes.uv;
  mesh.updateMatrixWorld(true);
  const tiles = new Float32Array(pos.count).fill(Array.isArray(mat) ? 1 : (mat.userData.tile || 1));
  if (Array.isArray(mat)) for (const gr of geo.groups) {
    const t = mat[gr.materialIndex]?.userData.tile || 1;
    for (let k = gr.start; k < gr.start + gr.count; k++) tiles[geo.index ? geo.index.getX(k) : k] = t;
  }
  const v = new THREE.Vector3(), nn = new THREE.Vector3(), nm = new THREE.Matrix3().getNormalMatrix(mesh.matrixWorld);
  for (let i = 0; i < pos.count; i++) {
    const tile = tiles[i];
    v.fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld);
    nn.fromBufferAttribute(nor, i).applyMatrix3(nm).normalize();
    const ax = Math.abs(nn.x), ay = Math.abs(nn.y), az = Math.abs(nn.z);
    let u, w;
    if (az >= ax && az >= ay) { u = v.x; w = v.y; } else if (ax >= ay) { u = v.y; w = v.z; } else { u = v.x; w = v.z; }
    uv.setXY(i, u / tile, w / tile);
  }
  uv.needsUpdate = true;
}
// Teil aus dem Sculta-Modell: Dreiecke im eigenen System des Quaders (Mitte im Ursprung, ungedreht).
// Jedes Dreieck bekommt seine Flächennormale (harte Kanten wie beim Quader) und die Materialgruppe der
// Quaderseite, in deren Richtung es zeigt [+x, -x, +y, -y, +z, -z]. So passen Außenholz, Putz und Schnee
// weiter zu den Seiten, und Lochshader, Kanten und Welt-UVs arbeiten wie auf dem Quader.
function meshGeo(ms) {
  const P = ms.p, I = ms.i, nt = I.length / 3;
  const side = new Uint8Array(nt), nrm = new Float32Array(nt * 3), count = [0, 0, 0, 0, 0, 0];
  for (let t = 0; t < nt; t++) {
    const a = I[t * 3] * 3, b = I[t * 3 + 1] * 3, c = I[t * 3 + 2] * 3;
    const ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2];
    const vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
    let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const l = Math.hypot(nx, ny, nz) || 1; nx /= l; ny /= l; nz /= l;
    nrm[t * 3] = nx; nrm[t * 3 + 1] = ny; nrm[t * 3 + 2] = nz;
    const ax = Math.abs(nx), ay = Math.abs(ny), az = Math.abs(nz);
    side[t] = az >= ax && az >= ay ? (nz >= 0 ? 4 : 5) : ax >= ay ? (nx >= 0 ? 0 : 1) : (ny >= 0 ? 2 : 3);
    count[side[t]]++;
  }
  const start = [0, 0, 0, 0, 0, 0];
  for (let k = 1; k < 6; k++) start[k] = start[k - 1] + count[k - 1];
  const at = start.slice();
  const pos = new Float32Array(nt * 9), nor = new Float32Array(nt * 9);
  for (let t = 0; t < nt; t++) {
    const o = at[side[t]]++ * 9;
    for (let k = 0; k < 3; k++) {
      const v = I[t * 3 + k] * 3;
      pos[o + k * 3] = P[v]; pos[o + k * 3 + 1] = P[v + 1]; pos[o + k * 3 + 2] = P[v + 2];
      nor[o + k * 3] = nrm[t * 3]; nor[o + k * 3 + 1] = nrm[t * 3 + 1]; nor[o + k * 3 + 2] = nrm[t * 3 + 2];
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
  g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(nt * 6), 2));
  for (let k = 0; k < 6; k++) if (count[k]) g.addGroup(start[k] * 3, count[k] * 3, k);
  return g;
}
const MATS = {};
function surf(name, opt = {}) {
  const key = name + JSON.stringify(opt);
  if (MATS[key]) return MATS[key];
  const t = tex(name);
  const m = new THREE.MeshStandardMaterial({ map: t.map, roughness: opt.rough ?? 0.88, metalness: opt.metal ?? 0.0, color: opt.color ?? 0xffffff });
  m.userData.tile = t.tile;
  return (MATS[key] = m);
}
// Material je Kasten: Einzelmaterial oder [+x, -x, +y, -y, +z, -z] (three.js-Achsen, y gespiegelt)
function surfaceFor(b, kind, floor) {
  const pr = b.props || {};
  if (kind === 'wall' || kind === 'soft_wall') {
    const inner = surf(kind === 'soft_wall' ? 'plaster_soft' : floor < 0 ? 'concrete' : 'plaster');
    if (!pr.exterior || !pr.out) return inner;
    const out = floor < 0 && kind !== 'soft_wall' ? surf('concrete', { color: 0xc8c4bc }) : surf('logs');
    // innen Putz, alle anderen Seiten (außen, Stirnseiten an Ecken und Öffnungen, oben) Außenverkleidung
    const face = { '+x': 1, '-x': 0, '+y': 2, '-y': 3 }[pr.out];   // Innenseite; Grundriss +y zeigt in three.js nach -y
    const arr = [out, out, out, out, out, out]; arr[face] = inner;
    if (floor < 0) arr[4] = surf('snow', { color: 0xb8c0ca });   // Kellerwand endet bündig im Gelände
    return arr;
  }
  if (kind === 'floor') return surf(floor < 0 ? 'concrete' : 'planks');
  if (kind === 'roof') return floor <= 0 ? surf('snow', { color: 0xb8c0ca }) : [surf('wood'), surf('wood'), surf('wood'), surf('wood'), surf('snow', { color: 0xc4ccd6 }), surf('wood')];
  if (kind === 'outside' || kind === 'terrain') { const r = surf('rock'); return [r, r, r, r, surf('snow', { color: 0xb8c0ca }), r]; }
  if (kind === 'path') return b.props && b.props.rope ? null : surf('gravel');
  if (kind === 'step' || kind === 'stairs' || kind === 'handrail') return surf('wood', kind === 'handrail' ? { color: 0x7a5a40 } : {});
  if (kind === 'hatch') return surf('planks', { color: 0xc89a70 });
  if (kind === 'ladder') return surf('concrete', { color: 0xb8c0c8, metal: 0.6, rough: 0.4 });
  if (kind.startsWith('prop')) return surf('wood', { color: kind === 'prop_high' ? 0xb0a090 : 0xd0c0a8 });
  return null;
}

export function createArena(host, hooks = {}) {
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
host.appendChild(renderer.domElement);
renderer.domElement.tabIndex = 0;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b0f15);
scene.fog = new THREE.Fog(0x0b0f15, 90, 220);
const camera = new THREE.PerspectiveCamera(55, 1, 0.05, 600);
camera.up.set(0, 0, 1);
camera.position.set(20, -80, 60);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.49;

scene.add(new THREE.HemisphereLight(0xcfe3ff, 0x1a1f28, 1.1));
const sun = new THREE.DirectionalLight(0xfff1dd, 1.6);
sun.position.set(-40, -60, 80);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.bias = -0.0005;
scene.add(sun, sun.target);

const world = new THREE.Group();      // Map
const actors = new THREE.Group();     // Spieler
const fx = new THREE.Group();         // Tracer, Defuser
scene.add(world, actors, fx);

let mapName = null, boxes = [], center = new THREE.Vector3(), radius = 40, floors = [];
let F = null, mode = 'overview', players = {}, lastPos = {}, lastSel = null;
const ray = new THREE.Raycaster();

// ------------------------------------------------------------------ Map
function floorOf(b) { const f = b.props && b.props.floor; return f != null ? f : Math.floor((b.loc[2] - b.size[2] / 2 + 0.35) / FLOOR_H); }

// Index: zerstörbare Wände, Luken, Wandstücke pro Raumpaar, Öffnungs-Marker
let idx = { soft: {}, hatch: {}, segs: {}, open: {}, ladder: {} };
const holeMats = new Map();
function holeMat(m) { if (!holeMats.has(m)) holeMats.set(m, holeCut(m.clone())); return holeMats.get(m); }
function buildMap(data) {
  world.clear();
  boxes = [];
  idx = { soft: {}, hatch: {}, segs: {}, open: {}, ladder: {} };
  const mats = {};
  const bb = new THREE.Box3();
  for (const b of data.boxes) {
    const kind = b.kind;
    const pr = b.props || {};
    if (kind === 'opening') {   // nur Marker (Tür/Fenster), nicht zeichnen
      if (pr.link) idx.open[pairKey(...pr.link.split('|'))] = b;
      continue;
    }
    if (!mats[kind]) {
      mats[kind] = new THREE.MeshStandardMaterial({ color: KIND_COL[kind] ?? 0x555555, roughness: 0.85, metalness: 0.05 });
    }
    let mat = textured ? surfaceFor(b, kind, floorOf(b)) : null;
    if (!mat) mat = mats[kind];
    // Loch-Shader nur auf eigenen Kopien dieser Arena (nicht auf geteilten Materialien wie dem Außenholz)
    if (kind === 'soft_wall' || kind === 'floor' || kind === 'hatch') mat = Array.isArray(mat) ? mat.map(holeMat) : holeMat(mat);
    if (b.gone) {   // im Sculta-Modell ganz von anderen Teilen verdeckt (Pfosten in der Wand): nichts zu zeichnen
      if (pr.rooms) { const key = pairKey(...pr.rooms.split('|')); (idx.segs[key] = idx.segs[key] || []).push(b); }
      continue;
    }
    const g = b.mesh ? meshGeo(b.mesh)
      : new THREE.BoxGeometry(Math.max(b.size[0], 0.02), Math.max(b.size[1], 0.02), Math.max(b.size[2], 0.02));
    const m = new THREE.Mesh(g, mat);
    m.position.set(b.loc[0], -b.loc[1], b.loc[2]);
    m.rotation.set(0, b.tilt || 0, -(b.rot || 0), 'ZYX');
    if (mat !== mats[kind] && !(mats[kind] && holeMats.get(mats[kind]) === mat)) worldUV(g, m, mat);
    if (kind === 'ladder' && pr.link && !(pairKey(...pr.link.split('|')) in idx.ladder)) idx.ladder[pairKey(...pr.link.split('|'))] = b.rot || 0;
    m.castShadow = kind !== 'floor' && kind !== 'outside' && kind !== 'path' && kind !== 'terrain' && kind !== 'roof';
    m.receiveShadow = true;
    m.userData.floor = floorOf(b);
    m.userData.kind = kind;
    world.add(m);
    boxes.push(m);
    if (kind !== 'outside' && kind !== 'path' && kind !== 'terrain') bb.expandByObject(m);
    m.userData.box = b;
    if (pr.rooms) {
      const key = pairKey(...pr.rooms.split('|'));
      (idx.segs[key] = idx.segs[key] || []).push(b);
      if (kind === 'soft_wall') { (idx.soft[key] = idx.soft[key] || []).push(m); m.userData.baseMat = m.material; }
    }
    if (kind === 'hatch' && pr.link) idx.hatch[pairKey(...pr.link.split('|'))] = m;
    // Kanten für den Blockout-Look
    if ((kind === 'wall' && !textured) || kind === 'soft_wall' || kind.startsWith('prop')) {
      const e = new THREE.LineSegments(new THREE.EdgesGeometry(g),
        new THREE.LineBasicMaterial({ color: kind === 'soft_wall' ? 0xff8f7a : 0x8b9bb0, transparent: true, opacity: textured ? 0.12 : 0.22 }));
      m.add(e);
    }
  }
  bb.getCenter(center);
  radius = Math.max(bb.max.x - bb.min.x, bb.max.y - bb.min.y) / 2 + 6;
  // Boden mit Raster rund um das Gebäude (unter dem Gelände, falls die Map eins hat)
  const terrainLow = data.boxes.filter(b => b.kind === 'terrain' || b.kind === 'outside').reduce((z, b) => Math.min(z, b.loc[2] - b.size[2] / 2), 0);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(radius * 6, radius * 6),
    new THREE.MeshStandardMaterial({ color: 0x10151c, roughness: 1 }));
  ground.position.set(center.x, center.y, Math.min(-0.32, terrainLow - 0.02));
  ground.receiveShadow = true;
  ground.userData.floor = 0;
  ground.userData.kind = 'ground';
  world.add(ground); boxes.push(ground);
  const grid = new THREE.GridHelper(radius * 6, Math.round(radius * 6 / 4), 0x2a3442, 0x161d27);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(center.x, center.y, Math.min(-0.3, terrainLow));
  grid.userData.floor = 0;
  world.add(grid); boxes.push(grid);
  floors = [...new Set(data.boxes.map(floorOf))].filter(f => f >= -1 && f <= 2).sort((a, b) => a - b);
  hooks.onModel && hooks.onModel(data.model || null);
  hooks.onFloors && hooks.onFloors(floors);
  const s = sun.shadow.camera;
  s.left = s.bottom = -radius * 1.4; s.right = s.top = radius * 1.4; s.near = 1; s.far = 400;
  s.updateProjectionMatrix();
  sun.position.set(center.x - 40, center.y - 60, 90);
  sun.target.position.copy(center);
  resetOverview();
  geomReady = true;
  if (F) buildState();
}
let geomReady = false;
let textured = true;   // Texturen an (false: grauer Blockout wie früher)

// ------------------------------------------------------------------ Zerstörung, Gadgets, Drohnen
const stateG = new THREE.Group(); scene.add(stateG);
const MAT = {
  metal: new THREE.MeshStandardMaterial({ color: 0x6f7f92, roughness: 0.35, metalness: 0.75 }),
  rib: new THREE.MeshStandardMaterial({ color: 0x9aa9bb, roughness: 0.3, metalness: 0.85 }),
  plank: new THREE.MeshStandardMaterial({ color: 0x8a5a2b, roughness: 0.9 }),
  hole: new THREE.MeshBasicMaterial({ color: 0x020305 }),
  holeRim: new THREE.MeshBasicMaterial({ color: 0xff7a3d, transparent: true, opacity: 0.8 }),
  holeEdge: new THREE.MeshStandardMaterial({ color: 0xd9ccb0, roughness: 1 }),   // aufgerissene Gipskante, bleibt sichtbar
  rubble: new THREE.MeshStandardMaterial({ color: 0x5a4a44, roughness: 1 }),
  wire: new THREE.MeshBasicMaterial({ color: 0xff2a3a }),
  shield: new THREE.MeshStandardMaterial({ color: 0x40505f, roughness: 0.4, metalness: 0.6 }),
  glass: new THREE.MeshBasicMaterial({ color: 0x9fd7ff, transparent: true, opacity: 0.45 }),
  smoke: new THREE.MeshStandardMaterial({ color: 0xd4d8de, transparent: true, opacity: 0.5, roughness: 1, depthWrite: false }),
  flash: new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.9, depthWrite: false }),
  frag: new THREE.MeshBasicMaterial({ color: 0xffa040, transparent: true, opacity: 0.9, depthWrite: false }),
  scorch: new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.55, depthWrite: false }),
};
let S = null;   // Zustand der aktuellen Runde: Objekte mit Zeitfenster
// Durchsicht durch Löcher: Wände, Böden, Luken und Barrikaden verwerfen Pixel, die in einem offenen Loch
// liegen (Kasten in Weltkoordinaten mit Zeitfenster). So sieht man wirklich durch, statt auf eine schwarze Platte.
const MAXH = 128;
const HOLE_U = {
  uHMin: { value: Array.from({ length: MAXH }, () => new THREE.Vector4()) },
  uHMax: { value: Array.from({ length: MAXH }, () => new THREE.Vector4()) },
  uHN: { value: 0 }, uHT: { value: 0 },
};
function holeCut(mat) {
  if (!mat || mat.userData.holeCut) return mat;
  mat.userData.holeCut = true;
  mat.onBeforeCompile = sh => {
    Object.assign(sh.uniforms, HOLE_U);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vHoleW;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvHoleW = (modelMatrix * vec4(transformed, 1.0)).xyz;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>
varying vec3 vHoleW;
uniform vec4 uHMin[${MAXH}];
uniform vec4 uHMax[${MAXH}];
uniform int uHN;
uniform float uHT;`).replace('void main() {', `void main() {
  for (int i = 0; i < ${MAXH}; i++) {
    if (i >= uHN) break;
    vec4 a = uHMin[i]; vec4 b = uHMax[i];
    if (uHT >= a.w && uHT < b.w && all(greaterThanEqual(vHoleW, a.xyz)) && all(lessThanEqual(vHoleW, b.xyz))) discard;
  }`);
  };
  mat.customProgramCacheKey = () => 'holecut-' + mat.type;
  mat.needsUpdate = true;
  return mat;
}
for (const k of ['plank', 'holeEdge', 'holeRim']) holeCut(MAT[k]);
// Loch als Kasten (Grundriss-Koordinaten wie im Replay: y wird gespiegelt); along = Wandrichtung
function cutWall(o, from, to = Infinity, thick = 0.6) {
  const hx = o.along === 'x' ? o.w / 2 : thick / 2, hy = o.along === 'x' ? thick / 2 : o.w / 2;
  S.holes.push([o.x - hx, -o.y - hy, o.z + 0.02, from, o.x + hx, -o.y + hy, o.z + o.h, to]);
}
function cutFloor(x, y, w, d, z, from, to = Infinity) {
  S.holes.push([x - w / 2, -y - d / 2, z - 0.5, from, x + w / 2, -y + d / 2, z + 0.03, to]);
}
function uploadHoles() {
  // größte Löcher zuerst, falls es mehr als MAXH gibt (Einschüsse sind klein und zahlreich)
  const hs = S.holes.slice().sort((p, q) => (q[4] - q[0]) * (q[6] - q[2]) - (p[4] - p[0]) * (p[6] - p[2])).slice(0, MAXH);
  hs.forEach((h, i) => { HOLE_U.uHMin.value[i].set(h[0], h[1], h[2], h[3]); HOLE_U.uHMax.value[i].set(h[4], h[5], h[6], h[7] === Infinity ? 1e9 : h[7]); });
  HOLE_U.uHN.value = hs.length;
}

// ------------------------------------------------------------------ Ego-Waffe
// Eigene kleine Szene mit fester Kamera: wird nach der Welt mit frischem Tiefenpuffer
// gezeichnet, damit die Waffe nie in Wände ragt.
const vmScene = new THREE.Scene(), vmCam = new THREE.PerspectiveCamera(62, 1, 0.01, 10);
vmScene.add(new THREE.HemisphereLight(0xdfe8ff, 0x20242c, 1.4));
const vmSun = new THREE.DirectionalLight(0xffffff, 1.4); vmSun.position.set(1, 2, 1.5); vmScene.add(vmSun);
const VM = (() => {
  const metal = new THREE.MeshStandardMaterial({ color: 0x3a4048, roughness: 0.4, metalness: 0.5 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x262a31, roughness: 0.7, metalness: 0.2 });
  const glove = new THREE.MeshStandardMaterial({ color: 0x2c3138, roughness: 0.9 });
  const sleeve = new THREE.MeshStandardMaterial({ color: 0xff8a2a, roughness: 0.8 });
  const box = (w, h, d, m, x, y, z) => { const o = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m); o.position.set(x, y, z); return o; };
  const gun = new THREE.Group();
  gun.add(box(0.07, 0.09, 0.42, metal, 0, 0, 0));                 // Gehäuse
  const barrel = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 0.22, 10), metal);
  barrel.rotation.x = Math.PI / 2; barrel.position.set(0, 0.01, -0.56); gun.add(barrel);
  const stock = box(0.06, 0.08, 0.2, dark, 0, -0.01, 0.3), mag = box(0.05, 0.13, 0.06, dark, 0, -0.1, -0.08), guard = box(0.06, 0.07, 0.26, dark, 0, -0.005, -0.33);
  gun.add(guard, mag, stock);                                      // Handschutz, Magazin, Schaft
  gun.add(box(0.045, 0.11, 0.05, dark, 0, -0.08, 0.1));           // Griff
  gun.add(box(0.04, 0.05, 0.1, dark, 0, 0.07, -0.02));            // Visier
  const lens = box(0.03, 0.03, 0.005, new THREE.MeshBasicMaterial({ color: 0xff3b4f }), 0, 0.075, -0.07); gun.add(lens);
  const flash = new THREE.Mesh(new THREE.SphereGeometry(0.06, 8, 6), new THREE.MeshBasicMaterial({ color: 0xffd27a, transparent: true, opacity: 0.9 }));
  flash.position.set(0, 0.01, -0.7); flash.scale.set(1, 1, 2.2); gun.add(flash);
  // Hände/Unterarme in Teamfarbe
  const handR = box(0.08, 0.08, 0.1, glove, 0.0, -0.09, 0.12), armR = box(0.08, 0.08, 0.16, sleeve, 0.03, -0.12, 0.22);
  const handL = box(0.08, 0.06, 0.12, glove, 0.0, -0.06, -0.33), armL = box(0.07, 0.07, 0.3, sleeve, -0.1, -0.11, -0.2);
  armL.rotation.y = -0.6;
  const g = new THREE.Group(); g.add(gun, handR, armR, handL, armL);
  // Gadget in der Hand (Drohne, Granate, Ladung ...)
  const gadget = box(0.12, 0.08, 0.12, new THREE.MeshStandardMaterial({ color: 0x4a5260, roughness: 0.6 }), -0.05, -0.02, -0.3);
  const root = new THREE.Group(); root.add(g, gadget); root.scale.setScalar(0.85); root.rotation.y = 0.04; vmScene.add(root);
  return { root, g, flash, sleeve, gadget, barrel, stock, mag, guard, weapon: '', base: new THREE.Vector3(0.2, -0.2, -0.62), sway: new THREE.Vector2(), kick: 0, lower: 0, bob: 0 };
})();

function roomPos(id) {
  const r = F.replay.roomById[id];
  return r ? { x: r.x, y: r.y, z: r.floor * FLOOR_H } : null;
}
// Position und Ausrichtung einer Öffnung zwischen zwei Räumen (Tür, Fenster, Loch)
function openingOf(a, b) {
  const key = pairKey(a, b);
  const o = idx.open[key];
  if (o) {
    const along = o.size[0] >= o.size[1] ? 'x' : 'y';
    return { x: o.loc[0], y: o.loc[1], z: o.loc[2] - o.size[2] / 2, w: Math.max(o.size[0], o.size[1]), h: o.size[2], along };
  }
  const segs = idx.segs[key] || [];
  for (const along of ['x', 'y']) {
    const ss = segs.filter(s => along === 'x' ? s.size[0] > s.size[1] : s.size[1] > s.size[0]);
    const lines = {};
    for (const s of ss) { const c = Math.round((along === 'x' ? s.loc[1] : s.loc[0]) * 4) / 4; (lines[c] = lines[c] || []).push(s); }
    for (const c in lines) {
      const L = lines[c].map(s => { const i = along === 'x' ? 0 : 1; return [s.loc[i] - s.size[i] / 2, s.loc[i] + s.size[i] / 2, s]; })
        .filter(v => v[2].size[2] > 2.5).sort((p, q) => p[0] - q[0]);
      for (let i = 0; i + 1 < L.length; i++) {
        const gap = L[i + 1][0] - L[i][1];
        if (gap > 0.7 && gap < 3.5) {
          const m = (L[i][1] + L[i + 1][0]) / 2, z = L[i][2].loc[2] - L[i][2].size[2] / 2;
          return along === 'x' ? { x: m, y: +c, z, w: gap, h: 2.3, along } : { x: +c, y: m, z, w: gap, h: 2.3, along };
        }
      }
    }
  }
  const pa = roomPos(a), pb = roomPos(b); if (!pa || !pb) return null;
  return { x: (pa.x + pb.x) / 2, y: (pa.y + pb.y) / 2, z: Math.min(pa.z, pb.z), w: 1.2, h: 2.3,
           along: Math.abs(pa.x - pb.x) > Math.abs(pa.y - pb.y) ? 'y' : 'x', guess: true };
}
function panel(o, thick, mat, h = o.h, z0 = o.z) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(o.along === 'x' ? o.w : thick, o.along === 'x' ? thick : o.w, h), mat);
  m.position.set(o.x, -o.y, z0 + h / 2); m.castShadow = true; return m;
}
function add(obj, from, to = Infinity, kind = '') { obj.visible = false; stateG.add(obj); S.items.push({ obj, from, to, kind }); return obj; }

function buildState() {
  stateG.clear();
  S = { items: [], softOff: [], hatchOff: [], reinforced: new Set(), fx: [], drones: [], holes: [] };
  for (const list of Object.values(idx.soft)) for (const m of list) { m.material = m.userData.baseMat; m.visible = true; }
  const R = F.replay, ev = R.events;
  const setup = ev.find(e => e.type === 'setup') || {};
  const prep = ev.find(e => e.type === 'prep') || {};
  // Verstärkungen: Metall + Rippen auf der weichen Wand
  for (const [a, b] of setup.reinforced || []) {
    const key = pairKey(a, b); S.reinforced.add(key);
    for (const m of idx.soft[key] || []) {
      m.material = MAT.metal;
      const bx = m.userData.box, along = bx.size[0] >= bx.size[1] ? 'x' : 'y', len = Math.max(bx.size[0], bx.size[1]);
      for (let i = -1; i <= 1; i++) {
        const rib = new THREE.Mesh(new THREE.BoxGeometry(along === 'x' ? 0.12 : bx.size[0] + 0.1, along === 'x' ? bx.size[1] + 0.1 : 0.12, bx.size[2] * 0.95), MAT.rib);
        rib.position.set(bx.loc[0] + (along === 'x' ? i * len / 3 : 0), -(bx.loc[1] + (along === 'y' ? i * len / 3 : 0)), bx.loc[2]);
        add(rib, 0, Infinity, 'reinf:' + key);
      }
    }
  }
  // Zerstörte weiche Wände (Breach, Hard Breach, Sprengladung)
  const wallGone = (key, t) => {
    if (!idx.soft[key]) return false;
    S.softOff.push({ key, t });
    for (const m of idx.soft[key]) {
      const bx = m.userData.box, n = 7;
      for (let i = 0; i < n; i++) {
        const r = hash(key + i), r2 = hash(i + key);
        const rb = new THREE.Mesh(new THREE.BoxGeometry(0.2 + r * 0.4, 0.2 + r2 * 0.4, 0.12 + r * 0.25), MAT.rubble);
        rb.position.set(bx.loc[0] + (r - 0.5) * bx.size[0] * 0.9 + (r2 - 0.5) * 1.2, -(bx.loc[1] + (r2 - 0.5) * bx.size[1] * 0.9 + (r - 0.5) * 1.2),
          bx.loc[2] - bx.size[2] / 2 + 0.1);
        rb.rotation.z = r * 3; rb.castShadow = true;
        add(rb, t, Infinity, 'rubble');
      }
    }
    return true;
  };
  // Neuere Replays melden jedes Loch mit Lage und Größe (Simulator r6sim/destruction.py): dann bleibt
  // die Wand stehen und nur das Loch wird gezeigt. Ältere Replays: ganze Wand weg wie bisher.
  const geoHole = new Set(ev.filter(e => e.type === 'hole' && e.x != null && e.link).map(e => pairKey(...e.link)));
  for (const e of ev) {
    if (e.type === 'breach' && e.wall && !geoHole.has(pairKey(...e.wall))) wallGone(pairKey(...e.wall), e.t);
    if (e.type === 'gadget' && e.gadget === 'breach' && Array.isArray(e.target) && !S.reinforced.has(pairKey(...e.target)) && !geoHole.has(pairKey(...e.target))) wallGone(pairKey(...e.target), e.t + 0.5);
  }
  // Barrikaden an Türen (bis sie eingeschlagen oder gesprengt werden)
  // Eine Barrikade kann zerschossen (Löcher, man sieht durch), eingeschlagen und wieder aufgebaut werden:
  // pro Tür mehrere Zeitabschnitte.
  const barrSpans = [], barrOpen = {};
  for (const [a, b] of prep.barricades || []) barrOpen[pairKey(a, b)] = { a, b, from: 0, holes: null };
  for (const e of ev) {
    if (!Array.isArray(e.target)) continue;
    const key = pairKey(...e.target), cur = barrOpen[key];
    if ((e.type === 'barricade' || (e.type === 'gadget' && e.gadget === 'breach')) && cur) { barrSpans.push({ ...cur, to: e.t }); delete barrOpen[key]; }
    else if (e.type === 'barricade_hole' && cur && cur.holes == null) cur.holes = e.t;
    else if (e.type === 'barricade_up' && !cur) barrOpen[key] = { a: e.target[0], b: e.target[1], from: e.t, holes: null };
  }
  for (const cur of Object.values(barrOpen)) barrSpans.push({ ...cur, to: Infinity });
  for (const { a, b, from, to: end, holes } of barrSpans) {
    const o = openingOf(a, b); if (!o) continue;
    const key = pairKey(a, b) + (from ? '@' + from : '');
    const g = new THREE.Group();
    if (holes != null) for (let i = 0; i < 4; i++) {   // Einschusslöcher: durch die Bretter kann man jetzt sehen
      const hw = 0.14 + hash(key + 'h' + i) * 0.16;
      cutWall({ ...o, x: o.x + (o.along === 'x' ? (hash(key + 'hx' + i) - 0.5) * o.w * 0.7 : 0), y: o.y + (o.along === 'y' ? (hash(key + 'hx' + i) - 0.5) * o.w * 0.7 : 0), w: hw, h: hw, z: o.z + 0.7 + hash(key + 'hz' + i) * 1.0 }, holes, end, 0.2);
    }
    for (let i = 0; i < 5; i++) {
      const pl = panel({ ...o, w: o.w * 0.98 }, 0.05, MAT.plank, 0.32, o.z + 0.25 + i * 0.42);
      pl.rotation.z += (hash(key + i) - 0.5) * 0.04;
      g.add(pl);
    }
    add(g, from, end, 'barricade');
    // Splitter kurz nach dem Einschlagen
    if (end < Infinity) for (let i = 0; i < 4; i++) {
      const sp = panel({ ...o, w: o.w * 0.35 }, 0.05, MAT.plank, 0.18, o.z);
      sp.position.x += (hash(key + 'x' + i) - 0.5) * 1.4; sp.position.y += (hash(key + 'y' + i) - 0.5) * 1.4; sp.rotation.z = hash(i + key) * 3;
      add(sp, end, Infinity, 'splinter');
    }
  }
  // Fallen-Drähte (Kniehöhe) und Schilde
  for (const [a, b] of prep.wires || []) {
    const o = openingOf(a, b); if (!o) continue;
    add(panel({ ...o, w: o.w * 0.95 }, 0.03, MAT.wire, 0.03, o.z + 0.3), 0, Infinity, 'wire');
  }
  for (const [id, room] of Object.entries(prep.shields || {})) {
    const p = roomPos(room); if (!p) continue;
    const r = hash(id + room), g = new THREE.Group();
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.12, 1.1, 1.05), MAT.shield); body.position.z = 0.52; body.castShadow = true;
    const win = new THREE.Mesh(new THREE.BoxGeometry(0.13, 0.5, 0.16), MAT.glass); win.position.z = 0.82;
    g.add(body, win); g.position.set(p.x + (r - 0.5) * 3, -(p.y + (hash(room + id) - 0.5) * 3), p.z); g.rotation.z = r * 6;
    add(g, 0, Infinity, 'shield');
  }
  // Löcher (Rotation, Murder, Drohne, Vault, Luke, Boden), falls der Simulator sie meldet
  // Löcher, die Verteidiger in der Vorbereitung mit Impacts machen (prep.holes): Rotationsloch bzw. offene Luke
  const prepHoles = (prep.holes || []).filter(k => !geoHole.has(pairKey(...k))).map(k => ({ t: 0, type: 'hole', link: k, kind: idx.hatch[pairKey(...k)] ? 'hatch' : 'rotation', prep: true }));
  for (let e of ev.concat(prepHoles)) if (e.type === 'hole') {
    const key = e.link ? pairKey(...e.link) : null;
    if ((e.kind === 'hatch' || e.kind === 'floor') && key && idx.hatch[key]) { S.hatchOff.push({ key, t: e.t }); }
    if (e.kind === 'full' && key && e.x == null) { wallGone(key, e.t); continue; }
    let o;
    if (e.x != null) {
      let along;
      if (e.orient === 'h' || e.orient === 'v') along = e.orient === 'h' ? 'x' : 'y';   // Wandrichtung im Grundriss
      else if (key && idx.soft[key]) { const sz = new THREE.Box3().setFromObject(idx.soft[key][0]).getSize(new THREE.Vector3()); along = sz.x >= sz.y ? 'x' : 'y'; }
      else { const ref = key && openingOf(...e.link); along = ref ? ref.along : 'x'; }
      o = { x: e.x, y: e.y, z: e.z0 ?? 0, w: e.w ?? 0.6, h: (e.z1 ?? 1) - (e.z0 ?? 0), along };
    } else if (key && (idx.soft[key] || idx.hatch[key])) {
      // Loch mitten in der weichen Wand bzw. auf der Luke
      const bb = new THREE.Box3().setFromObject((idx.soft[key] || [idx.hatch[key]])[0]), c = bb.getCenter(new THREE.Vector3()), sz = bb.getSize(new THREE.Vector3());
      const along = sz.x >= sz.y ? 'x' : 'y', isH = !idx.soft[key];
      const hh = { drone: [0.05, 0.25, 0.3], murder: [1.2, 1.6, 0.35], rotation: [0, 1.9, 1.0], vault: [0.9, 1.9, 1.1] }[e.kind] || [0.4, 1.4, 0.6];
      o = isH ? { x: c.x, y: -c.y, z: bb.max.z - 0.17, w: Math.min(sz.x, sz.y) * 0.9, h: 0, along }
              : { x: c.x + (hash(key + e.t) - 0.5) * 0.4 * (along === 'x' ? sz.x : 0), y: -c.y + (hash(e.t + key) - 0.5) * 0.4 * (along === 'y' ? sz.y : 0), z: bb.min.z + hh[0], h: hh[1] - hh[0], w: hh[2], along };
      if (isH) e = { ...e, z0: o.z };
    } else if (key) {
      const ref = openingOf(...e.link); if (!ref) continue;
      const hh = { drone: [0.05, 0.25, 0.3], murder: [1.2, 1.6, 0.35], rotation: [0, 1.9, 1.0], vault: [0.9, 1.9, 1.1] }[e.kind] || [0.4, 1.4, 0.6];
      o = { ...ref, x: ref.x + (ref.along === 'x' ? 2 : 0), y: ref.y + (ref.along === 'y' ? 2 : 0), z: ref.z + hh[0], h: hh[1] - hh[0], w: hh[2] };
    } else continue;
    if (e.kind === 'hatch' || e.kind === 'floor') {
      cutFloor(o.x, o.y, o.w, e.d ?? o.w, e.z0 ?? o.z, e.t);
      if (e.kind === 'floor' && e.t > 0) {   // Splitter auf dem Boden darunter
        for (let i = 0; i < 3; i++) {
          const rb = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.1, 0.05), MAT.holeEdge);
          rb.position.set(o.x + (hash(e.hid + 'a' + i) - 0.5) * 1.2, -(o.y + (hash(e.hid + 'b' + i) - 0.5) * 1.2), (e.z0 ?? 0) - 3.5 + 0.05);
          add(rb, e.t, Infinity, 'rubble');
        }
      }
    } else {
      cutWall(o, e.t);
      const rim = panel({ ...o, w: o.w + 0.08 }, 0.38, MAT.holeRim, o.h + 0.08, o.z - 0.04); rim.renderOrder = -1;
      add(rim, e.t, e.t + 2.5, 'rim');
      const edge = panel({ ...o, w: o.w + 0.12 }, 0.33, MAT.holeEdge, o.h + 0.12, o.z - 0.06); edge.renderOrder = -2;
      add(edge, e.t, Infinity, 'hole');
      // aufgesplitterte Kante: Latten und Gipsbrocken ragen schräg in das Loch (wie bei weichen Wänden im Vorbild)
      if (o.w >= 0.3 && o.h >= 0.3) {
        const n = Math.min(14, 4 + Math.round((o.w + o.h) * 3));
        for (let i = 0; i < n; i++) {
          const r = hash((e.hid ?? e.t) + 's' + i), r2 = hash(i + 'p' + (e.hid ?? e.t)), side = i % 4;
          const len = 0.12 + r * 0.25;
          const sh = new THREE.Mesh(new THREE.BoxGeometry(0.04 + r2 * 0.05, 0.03, len), r < 0.45 ? MAT.plank : MAT.holeEdge);
          let u = (r2 - 0.5) * o.w, v = r * o.h;                          // Lage am Rand: unten/oben/links/rechts
          if (side === 0) v = 0.02; else if (side === 1) v = o.h - 0.02; else u = (side === 2 ? -1 : 1) * o.w / 2;
          const px = o.x + (o.along === 'x' ? u : (r - 0.5) * 0.18), py = o.y + (o.along === 'y' ? u : (r - 0.5) * 0.18);
          sh.position.set(px, -py, o.z + v);
          sh.rotation.set((r - 0.5) * 1.6, (r2 - 0.5) * 1.6, o.along === 'x' ? 0 : Math.PI / 2);
          sh.castShadow = true;
          add(sh, e.t, Infinity, 'splinter');
        }
      }
      if (e.x != null && (e.kind === 'full' || e.kind === 'blast' || e.kind === 'melee') && e.t > 0) {   // Trümmer am Fuß der Wand
        const n = e.kind === 'full' ? 6 : 3;
        for (let i = 0; i < n; i++) {
          const r = hash(e.hid + 'r' + i), r2 = hash(i + 'q' + e.hid), side = r2 < 0.5 ? -1 : 1;
          const rb = new THREE.Mesh(new THREE.BoxGeometry(0.15 + r * 0.3, 0.15 + r2 * 0.3, 0.08 + r * 0.15), MAT.rubble);
          const dx = o.along === 'x' ? (r - 0.5) * o.w : side * (0.3 + r * 0.6), dy = o.along === 'y' ? (r - 0.5) * o.w : side * (0.3 + r2 * 0.6);
          rb.position.set(o.x + dx, -(o.y + dy), (e.z0 ?? 0) - (e.kind === 'full' ? 0 : 0.2) + 0.06);
          rb.rotation.z = r * 3; add(rb, e.t, Infinity, 'rubble');
        }
      }
    }
  }
  // Rauch, Flash, Frag
  for (const e of ev) if (e.type === 'gadget') {
    const p = roomPos(e.room); if (!p) continue;
    if (e.gadget === 'smoke') {
      const g = new THREE.Group();
      for (let i = 0; i < 9; i++) {
        const sp = new THREE.Mesh(new THREE.SphereGeometry(1.1 + hash(e.t + 'r' + i) * 0.8, 12, 8), MAT.smoke);
        sp.position.set((hash(i + 'x' + e.t) - 0.5) * 3.5, (hash(i + 'y' + e.t) - 0.5) * 3.5, 0.6 + hash(i + 'z') * 1.2);
        g.add(sp);
      }
      g.position.set(p.x, -p.y, p.z); add(g, e.t, e.t + SMOKE_TIME, 'smoke');
    } else if (e.gadget === 'flash' || e.gadget === 'frag' || e.gadget === 'impact') {
      const t0 = e.t + (e.gadget === 'flash' ? FLASH_DELAY : e.gadget === 'frag' ? FRAG_DELAY : 0.6);
      const ball = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), e.gadget === 'flash' ? MAT.flash : MAT.frag);
      ball.position.set(p.x, -p.y, p.z + 1); add(ball, t0, t0 + 0.5, 'burst');
      S.fx.push({ obj: ball, t0, max: e.gadget === 'flash' ? 4 : 2.5 });
      if (e.gadget !== 'flash') {
        const sc = new THREE.Mesh(new THREE.CircleGeometry(1.1, 20), MAT.scorch); sc.position.set(p.x, -p.y, p.z + 0.02); add(sc, t0, Infinity, 'scorch');
      }
    }
  }
  // Drohnen: aus den Frames, sonst aus den Drohnen-Events abgeleitet (fährt in 3 s zum Zielraum)
  const anyDrones = R.frames.some(f => f.drones && f.drones.length);
  if (!anyDrones) {
    const byOwner = {};
    for (const e of ev) if (e.type === 'gadget' && e.gadget === 'drone') (byOwner[e.by] = byOwner[e.by] || []).push(e);
    for (const [own, list] of Object.entries(byOwner)) list.forEach((e, i) => {
      const nxt = list[i + 1];
      S.drones.push({ id: own + ':' + i, owner: +own, t0: e.t, t1: nxt ? nxt.t : e.t + 25, room: e.room, start: null });
    });
  }
  S.droneMeshes = {};
  uploadHoles();
}

function makeDrone(teamIdx) {
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.26, 0.1), new THREE.MeshStandardMaterial({ color: 0x1a1e24, roughness: 0.5, metalness: 0.4 }));
  body.position.z = 0.1; body.castShadow = true;
  const wm = new THREE.MeshStandardMaterial({ color: 0x0b0d10 });
  for (const s of [-1, 1]) { const w = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.05, 12), wm); w.position.set(0, s * 0.16, 0.11); g.add(w); }
  const led = new THREE.Mesh(new THREE.SphereGeometry(0.045, 8, 6), new THREE.MeshBasicMaterial({ color: TEAM_COL[teamIdx] }));
  led.position.set(0.18, 0, 0.14);
  const ghost = new THREE.Mesh(new THREE.SphereGeometry(0.2, 10, 8), new THREE.MeshBasicMaterial({ color: TEAM_COL[teamIdx], transparent: true, opacity: 0.45, depthTest: false }));
  ghost.position.z = 0.12; ghost.renderOrder = 5;
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.3, 0.38, 24), new THREE.MeshBasicMaterial({ color: TEAM_COL[teamIdx], transparent: true, opacity: 0.7, side: THREE.DoubleSide }));
  ring.position.z = 0.02;
  g.add(body, led, ghost, ring);
  g.userData = { led, ghost };
  return g;
}

function updateState(t, pos, xray, cut, now) {
  if (!S) return;
  HOLE_U.uHT.value = t;
  for (const it of S.items) it.obj.visible = t >= it.from && t < it.to;
  for (const it of S.items) if (it.obj.visible && cut != null && it.obj.position.z > (cut + 1) * FLOOR_H - 0.2) it.obj.visible = false;
  for (const list of Object.values(idx.soft)) for (const m of list) m.userData.gone = false;
  for (const o of S.softOff) if (t >= o.t) for (const m of idx.soft[o.key] || []) m.userData.gone = true;
  for (const m of Object.values(idx.hatch)) m.userData.gone = false;
  for (const o of S.hatchOff) if (t >= o.t && idx.hatch[o.key]) idx.hatch[o.key].userData.gone = true;
  for (const f of S.fx) if (f.obj.visible) { const k = (t - f.t0) / 0.5; f.obj.scale.setScalar(0.3 + k * f.max); f.obj.material.opacity = 0.9 * (1 - k); }
  // Drohnen
  const live = [];
  const fr = F.replay.frames, fi = frameIndex(t);
  if (fr[fi] && fr[fi].drones && fr[fi].drones.length) {
    const nx = fr[Math.min(fi + 1, fr.length - 1)], k = nx.t > fr[fi].t ? (t - fr[fi].t) / (nx.t - fr[fi].t) : 0;
    const N = Object.fromEntries((nx.drones || []).map(d => [d[0], d]));
    for (const d of fr[fi].drones) {
      const n = N[d[0]] || d;
      const dead = !d[5], kk = dead ? 0 : k;   // zerstörte Drohnen bleiben als Wrack liegen
      live.push({ id: d[0], owner: d[1], dead, x: d[2] + (n[2] - d[2]) * kk, y: d[3] + (n[3] - d[3]) * kk, z: (d[4] + (n[4] - d[4]) * kk) * FLOOR_H });
    }
  } else for (const d of S.drones) {
    if (t < d.t0 || t >= d.t1) continue;
    if (!d.start) { const f0 = fr[frameIndex(d.t0)].agents.find(a => a[0] === d.owner); d.start = f0 ? { x: f0[2], y: f0[3], z: f0[4] * FLOOR_H } : roomPos(d.room); }
    const end = roomPos(d.room); if (!end || !d.start) continue;
    const j = hash(d.id), q = Math.min(1, (t - d.t0) / DRONE_TIME);
    const ex = end.x + (j - 0.5) * 2.5 + Math.sin(t * 0.7 + j * 9) * 0.4, ey = end.y + (hash(d.id + 'y') - 0.5) * 2.5 + Math.cos(t * 0.6 + j * 7) * 0.4;
    live.push({ id: d.id, owner: d.owner, x: d.start.x + (ex - d.start.x) * q, y: d.start.y + (ey - d.start.y) * q, z: q < 0.5 ? d.start.z : end.z });
  }
  const seen = new Set();
  for (const d of live) {
    seen.add(String(d.id));
    let m = S.droneMeshes[d.id];
    if (!m) { const ti = players[d.owner] ? players[d.owner].userData.teamIdx : 0; m = S.droneMeshes[d.id] = makeDrone(ti); stateG.add(m); }
    const yaw = Math.atan2(-(d.y - (m.userData.py ?? d.y)), d.x - (m.userData.px ?? d.x));
    if (Math.hypot(d.x - (m.userData.px ?? d.x), d.y - (m.userData.py ?? d.y)) > 0.01) m.rotation.z = angLerp(m.rotation.z, yaw, 0.3);
    m.userData.px = d.x; m.userData.py = d.y;
    m.position.set(d.x, -d.y, d.z);
    m.visible = !(cut != null && d.z > (cut + 0.5) * FLOOR_H);
    m.userData.ghost.visible = xray;
    m.userData.led.visible = !d.dead && Math.floor(now / 300) % 2 === 0;
    m.rotation.x = d.dead ? 0.5 : 0;
  }
  for (const [id, m] of Object.entries(S.droneMeshes)) if (!seen.has(String(id))) m.visible = false;
  S.live = live;
}
function frameIndex(t) {
  const fr = F.replay.frames, step = fr.length > 1 ? (fr[fr.length - 1].t - fr[0].t) / (fr.length - 1) || 0.25 : 0.25;
  let i = Math.min(fr.length - 1, Math.max(0, Math.floor(t / step)));
  while (i < fr.length - 1 && fr[i + 1].t <= t) i++;
  while (i > 0 && fr[i].t > t) i--;
  return i;
}

// ------------------------------------------------------------------ Analyse-Overlays
const overlayG = new THREE.Group(); scene.add(overlayG);
const trailGeo = new THREE.BufferGeometry();
const TRAIL_MAX = 10 * 80 * 2;
trailGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(TRAIL_MAX * 3), 3));
trailGeo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(TRAIL_MAX * 3), 3));
const trails = new THREE.LineSegments(trailGeo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.9 }));
trails.frustumCulled = false; overlayG.add(trails);
const percGeo = new THREE.BufferGeometry();
percGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(200 * 6), 3));
percGeo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(200 * 6), 3));
const percLines = new THREE.LineSegments(percGeo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.85, depthTest: false }));
percLines.frustumCulled = false; percLines.renderOrder = 7; overlayG.add(percLines);
const ringPool = [];
function ringAt(i) {
  if (!ringPool[i]) {
    const m = new THREE.Mesh(new THREE.RingGeometry(0.93, 1, 48), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, side: THREE.DoubleSide, depthWrite: false }));
    m.renderOrder = 4; overlayG.add(m); ringPool[i] = m;
  }
  return ringPool[i];
}

function updateOverlays(t, pos, ov, sel, cut) {
  const fr = F.replay.frames, fi = frameIndex(t);
  // Spuren der letzten 8 s, eingefärbt nach Bewegungsart
  let n = 0;
  const P = trailGeo.attributes.position.array, C = trailGeo.attributes.color.array, col = new THREE.Color();
  if (ov.trails) {
    const step = Math.max(1, Math.round(0.5 / ((fr[1]?.t ?? 0.25) - (fr[0]?.t ?? 0) || 0.25)));
    const i0 = Math.max(0, frameIndex(t - 8));
    for (let i = i0; i + step <= fi && n < TRAIL_MAX / 2 - 12; i += step) {
      const A = fr[i].agents, Bn = fr[Math.min(i + step, fi)].agents;
      for (let j = 0; j < A.length; j++) {
        const a = A[j], b = Bn[j];
        if (!a[7] || (sel != null && ov.trailsSel && a[0] !== sel)) continue;
        if (cut != null && Math.round(a[4]) > cut) continue;
        col.set(MOVE_COL[a[13]] ?? (players[a[0]] ? TEAM_COL[players[a[0]].userData.teamIdx] : 0xffffff));
        const fade = 0.35 + 0.65 * (fr[i].t - (t - 8)) / 8;
        P.set([a[2], -a[3], a[4] * FLOOR_H + 0.08, b[2], -b[3], b[4] * FLOOR_H + 0.08], n * 6);
        C.set([col.r * fade, col.g * fade, col.b * fade, col.r * fade, col.g * fade, col.b * fade], n * 6);
        n++;
      }
    }
  }
  trailGeo.setDrawRange(0, n * 2); trailGeo.attributes.position.needsUpdate = trailGeo.attributes.color.needsUpdate = true;
  // Wahrnehmung: wen sieht / hört der Bot gerade (aus dem Replay, falls aufgezeichnet)
  let m = 0;
  const Q = percGeo.attributes.position.array, D = percGeo.attributes.color.array;
  const pc = fr[fi].perc;
  if (ov.perc && pc) {
    for (const [id, p] of Object.entries(pc)) {
      if (sel != null && +id !== sel) continue;
      const s = pos[id]; if (!s || !s.alive) continue;
      for (const [list, c] of [[p.seen || [], [1, 0.25, 0.25]], [p.heard || [], [1, 0.85, 0.3]]]) for (const e of list) {
        const q = pos[e]; if (!q || m >= 199) continue;
        Q.set([s.x, s.y, s.z + 1.5, q.x, q.y, q.z + 1.2], m * 6); D.set([...c, ...c], m * 6); m++;
      }
    }
  }
  percGeo.setDrawRange(0, m * 2); percGeo.attributes.position.needsUpdate = percGeo.attributes.color.needsUpdate = true;
  // Geräusche als Ringe: Sprinten, Schüsse, Gadgets, Breach (aus der Zeit berechnet, also auch beim Spulen korrekt)
  let r = 0;
  if (ov.sound) {
    const A = fr[fi].agents;
    for (const a of A) {
      if (!a[7] || r > 60) continue;
      const s = pos[a[0]]; if (!s) continue;
      const loud = a[13] === 'sprint' || a[13] === 'run' ? 7 : a[13] === 'walk' ? 3.5 : 0;
      const shot = fr[fi].aim && fr[fi].aim[a[0]] != null;
      for (const [rad, per, c] of [[loud, 0.9, 0xffffff], [shot ? 16 : 0, 0.5, 0xffd24a]]) {
        if (!rad) continue;
        const ph = ((t + hash(a[0] + '' + rad) * per) % per) / per;
        const ring = ringAt(r++); ring.visible = true;
        ring.position.set(s.x, s.y, s.z + 0.06); ring.scale.setScalar(0.3 + ph * rad);
        ring.material.color.set(c); ring.material.opacity = 0.55 * (1 - ph);
      }
    }
    for (const e of F.replay.events) {
      if (r > 70 || e.t > t || t - e.t > 1.5) continue;
      if (!['gadget', 'breach', 'barricade', 'barricade_up', 'kill', 'wallbang', 'hole'].includes(e.type)) continue;
      const p = e.room ? roomPos(e.room) : e.wall ? roomPos(e.wall[0]) : null; if (!p) continue;
      const ph = (t - e.t) / 1.5, ring = ringAt(r++); ring.visible = true;
      ring.position.set(p.x, -p.y, p.z + 0.08); ring.scale.setScalar(0.5 + ph * 22);
      ring.material.color.set(0xff7a3d); ring.material.opacity = 0.7 * (1 - ph);
    }
  }
  for (let i = r; i < ringPool.length; i++) ringPool[i].visible = false;
}

function resetOverview() {
  controls.target.set(center.x, center.y, 0);
  camera.position.set(center.x + radius * 0.3, center.y - radius * 1.15, radius * 0.95);
  controls.update();
}

// ------------------------------------------------------------------ Spieler
function labelTexture(name, hp, col, alive) {
  const c = document.createElement('canvas'); c.width = 256; c.height = 72;
  const x = c.getContext('2d');
  x.fillStyle = 'rgba(7,9,13,.82)'; x.fillRect(0, 6, 256, 52);
  x.fillStyle = col; x.fillRect(0, 6, 6, 52);
  x.font = '700 30px "Barlow Condensed", "Arial Narrow", sans-serif';
  x.fillStyle = alive ? '#eef2f7' : '#6b7584';
  x.fillText(name.toUpperCase(), 16, 38);
  x.fillStyle = 'rgba(255,255,255,.15)'; x.fillRect(16, 46, 224, 6);
  x.fillStyle = col; x.fillRect(16, 46, 224 * hp / 100, 6);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function makePlayer(id, teamIdx, name) {
  const col = TEAM_COL[teamIdx];
  const g = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.5, emissive: col, emissiveIntensity: 0.18 });
  const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.28, 0.95, 4, 10), mat);
  body.rotation.x = Math.PI / 2; body.position.z = 0.78; body.castShadow = true;
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.2, 16, 12), mat);
  head.position.z = 1.58; head.castShadow = true;
  const gun = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.09, 0.12), new THREE.MeshStandardMaterial({ color: 0x111418 }));
  gun.position.set(0.42, -0.12, 1.25);
  const visor = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.26, 0.08), new THREE.MeshBasicMaterial({ color: 0xffffff }));
  visor.position.set(0.18, 0, 1.6);
  const pose = new THREE.Group(); pose.add(body, head, gun, visor);
  // Silhouette durch Wände (Observer-X-Ray)
  const ghostMat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.38, depthTest: false });
  const ghost = new THREE.Group();
  const gb = new THREE.Mesh(body.geometry, ghostMat); gb.rotation.x = Math.PI / 2; gb.position.z = 0.78;
  const gh = new THREE.Mesh(head.geometry, ghostMat); gh.position.z = 1.58;
  ghost.add(gb, gh); ghost.renderOrder = 5;
  pose.add(ghost);
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.45, 0.6, 32), new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.85, side: THREE.DoubleSide }));
  ring.position.z = 0.03;
  const defu = new THREE.Mesh(new THREE.OctahedronGeometry(0.18), new THREE.MeshBasicMaterial({ color: 0xd7ff3a }));
  defu.position.z = 2.55; defu.visible = false;
  const label = new THREE.Sprite(new THREE.SpriteMaterial({ depthTest: false, transparent: true, sizeAttenuation: false }));
  label.scale.set(0.11, 0.031, 1); label.position.z = 2.25; label.renderOrder = 10;
  const cone = new THREE.Mesh(new THREE.CircleGeometry(7, 24, -0.6, 1.2),
    new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.13, depthWrite: false, side: THREE.DoubleSide }));
  cone.position.z = 0.05; cone.renderOrder = 3; cone.visible = false;
  g.add(pose, ring, defu, label, cone);
  for (const m of [body, head]) m.userData.pid = id;
  g.userData = { id, teamIdx, name, col: '#' + col.toString(16).padStart(6, '0'), pose, ghost, ring, defu, label, mat, cone, gun,
                 yaw: 0, key: '', z: 0, hitMeshes: [body, head], lean: 0, init: true, pitch: 0 };
  return g;
}

function setReplay(f) {
  F = f;
  actors.clear(); fx.clear(); players = {};
  const R = f.replay;
  for (const a of R.frames[0].agents) {
    const ti = a[1] === 'attack' ? f.atk_team : 1 - f.atk_team;
    const p = makePlayer(a[0], ti, R.names[a[0]]);
    players[a[0]] = p; actors.add(p);
  }
  S = null; stateG.clear(); HOLE_U.uHN.value = 0;
  if (geomReady && R.map === mapName) buildState();
  if (R.map !== mapName || !boxes.length) {
    mapName = R.map; geomReady = false;
    fetch('/api/geometry?map=' + encodeURIComponent(R.map)).then(r => r.json()).then(buildMap)
      .catch(e => console.warn('Geometrie', e));
  }
}

// Tracer
const tracerGeo = new THREE.BufferGeometry();
tracerGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(60 * 6), 3));
tracerGeo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(60 * 6), 3));
const tracers = new THREE.LineSegments(tracerGeo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.9 }));
tracers.frustumCulled = false; tracers.renderOrder = 6;
scene.add(tracers);
const plantMarker = new THREE.Mesh(new THREE.TorusGeometry(1.2, 0.08, 8, 48), new THREE.MeshBasicMaterial({ color: 0xff3b4f }));
plantMarker.visible = false; scene.add(plantMarker);

// ------------------------------------------------------------------ Kamera
let look = { yaw: 0, pitch: 0, dragYaw: 0, dragPitch: 0 };
let free = { pos: new THREE.Vector3(), yaw: 0, pitch: -0.15, keys: {}, locked: false };
let followDist = 6.5, dragging = false, lastX = 0, lastY = 0, downX = 0, downY = 0;

function setMode(m) {
  const prev = mode; mode = m;
  controls.enabled = m === 'overview';
  if (m === 'overview' && prev !== 'overview') resetOverview();
  if (m === 'free') {
    free.pos.copy(camera.position);
    const d = new THREE.Vector3(); camera.getWorldDirection(d);
    free.yaw = Math.atan2(d.y, d.x); free.pitch = Math.asin(Math.max(-1, Math.min(1, d.z)));
  }
  look.dragYaw = look.dragPitch = 0;
  if (m !== 'free' && document.pointerLockElement) document.exitPointerLock();
}

const el = renderer.domElement;
el.addEventListener('pointerdown', e => { active = true; dragging = true; lastX = downX = e.clientX; lastY = downY = e.clientY; });
window.addEventListener('pointerup', e => {
  if (dragging && Math.hypot(e.clientX - downX, e.clientY - downY) < 4) onClick(e);
  dragging = false;
});
window.addEventListener('pointermove', e => {
  if (!dragging && !free.locked) { lastX = e.clientX; lastY = e.clientY; return; }
  const dx = (free.locked ? e.movementX : e.clientX - lastX), dy = (free.locked ? e.movementY : e.clientY - lastY);
  lastX = e.clientX; lastY = e.clientY;
  if (mode === 'free' && (free.locked || dragging)) {
    free.yaw -= dx * 0.0035; free.pitch = Math.max(-1.45, Math.min(1.45, free.pitch - dy * 0.0035));
  } else if (dragging && (mode === 'follow' || mode === 'pov')) {
    look.dragYaw -= dx * 0.005; look.dragPitch = Math.max(-1.2, Math.min(1.2, look.dragPitch - dy * 0.004));
  }
});
el.addEventListener('wheel', e => {
  if (mode === 'follow') { followDist = Math.max(1.8, Math.min(16, followDist * (e.deltaY > 0 ? 1.1 : 0.9))); e.preventDefault(); }
}, { passive: false });
document.addEventListener('pointerlockchange', () => { free.locked = document.pointerLockElement === el; });
let active = false;
host.addEventListener('pointerenter', () => active = true);
host.addEventListener('pointerleave', () => { active = false; free.keys = {}; });
window.addEventListener('keydown', e => { if (mode === 'free' && (active || free.locked)) { free.keys[e.code] = true; if (e.code === 'Space') e.preventDefault(); } });
window.addEventListener('keyup', e => { free.keys[e.code] = false; });

function onClick(e) {
  if (mode === 'free') { if (!free.locked && el.requestPointerLock) el.requestPointerLock(); return; }
  const r = el.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1), camera);
  const hits = ray.intersectObjects(Object.values(players).flatMap(p => p.userData.hitMeshes), false);
  if (hits.length && hooks.onPick) hooks.onPick(hits[0].object.userData.pid);
}

function resize() {
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  if (renderer.domElement.width !== Math.round(w * renderer.getPixelRatio()) || renderer.domElement.height !== Math.round(h * renderer.getPixelRatio())) {
    renderer.setSize(w, h, false);
    camera.aspect = w / h; camera.updateProjectionMatrix();
  }
}

// Catmull-Rom (uniform, Spannung 0,5): Position ohne Knicke an jedem 0,25-s-Takt
function spline(p0, p1, p2, p3, k) {
  const k2 = k * k, k3 = k2 * k;
  return 0.5 * (2 * p1 + (-p0 + p2) * k + (2 * p0 - 5 * p1 + 4 * p2 - p3) * k2 + (-p0 + 3 * p1 - 3 * p2 + p3) * k3);
}
const angLerp = (a, b, k) => a + Math.atan2(Math.sin(b - a), Math.cos(b - a)) * k;
let lastT = performance.now();

// ------------------------------------------------------------------ Frame
function render(st) {
  const now = performance.now(), dt = Math.min(0.1, (now - lastT) / 1000); lastT = now;
  resize();
  if (!F || !st) { if (mode === 'overview') controls.update(); renderer.render(scene, camera); return; }
  const { a, b, k, t, plant, sel, xray, cut } = st;
  updateState(t, null, xray, cut, now);
  // Etagen-Schnitt
  for (const m of boxes) {
    const f = m.userData.floor;
    m.visible = cut == null || f <= cut || (m.userData.kind === 'ground' && cut >= 0);
    if (cut != null && f > cut && m.userData.kind === 'ground') m.visible = false;
    if (m.userData.gone) m.visible = false;
  }
  const ov = st.overlays || {};
  const B = Object.fromEntries(b.agents.map(x => [x[0], x]));
  // Nachbar-Takte für die Spline: Takt vor a und nach b
  const FR = F.replay.frames, fi = frameIndex(t);
  const P0 = Object.fromEntries((FR[Math.max(0, fi - 1)] || a).agents.map(x => [x[0], x]));
  const P3 = Object.fromEntries((FR[Math.min(FR.length - 1, fi + 2)] || b).agents.map(x => [x[0], x]));
  const pos = {};
  // Ego-Sicht: Namen nur auf der eigenen Etage (sonst schienen sie durch die Decke)
  const selAg = mode === 'pov' && sel != null ? B[sel] : null, selF = selAg ? Math.round(selAg[4]) : null;
  for (const ag of a.agents) {
    const p = players[ag[0]]; if (!p) continue;
    const nb = B[ag[0]] || ag;
    const ud = p.userData;
    const alive = !!nb[7];
    const q0 = P0[ag[0]] || ag, q3 = P3[ag[0]] || nb;
    // nur glätten, solange der Bot lebt und nicht springt (Respawn, Teleport > 3 m pro Takt)
    const smooth = alive && q0[7] && Math.hypot(nb[2] - ag[2], nb[3] - ag[3]) < 3 && Math.hypot(ag[2] - q0[2], ag[3] - q0[3]) < 3 && Math.hypot(q3[2] - nb[2], q3[3] - nb[3]) < 3;
    const x = smooth ? spline(q0[2], ag[2], nb[2], q3[2], k) : ag[2] + (nb[2] - ag[2]) * k;
    const y = smooth ? spline(q0[3], ag[3], nb[3], q3[3], k) : ag[3] + (nb[3] - ag[3]) * k;
    const z = (smooth ? spline(q0[4], ag[4], nb[4], q3[4], k) : ag[4] + (nb[4] - ag[4]) * k) * FLOOR_H;
    const dx = nb[2] - ag[2], dy = nb[3] - ag[3];
    // Blickrichtung: auf das Ziel, sonst Laufrichtung
    const aim = b.aim ? b.aim[ag[0]] : undefined;
    let want = ud.yaw;
    const ya = a.yaw ? a.yaw[ag[0]] : undefined, yb = b.yaw ? b.yaw[ag[0]] : undefined;
    if (ya != null) {   // echte Blickrichtung aus dem Simulator, weich nachgeführt (kein Zucken am Takt)
      want = -(yb != null ? angLerp(ya, yb, k) : ya);
      ud.yaw = Math.abs(Math.atan2(Math.sin(want - ud.yaw), Math.cos(want - ud.yaw))) > 2.6 && !ud.init ? want : angLerp(ud.yaw, want, Math.min(1, dt * 14));
      ud.init = false;
    } else {
      if (aim != null && B[aim]) want = Math.atan2(-(B[aim][3] - y), B[aim][2] - x);
      else if (Math.hypot(dx, dy) > 0.15) want = Math.atan2(-dy, dx);
      ud.yaw = angLerp(ud.yaw, want, Math.min(1, dt * 8));
    }
    // an der Leiter: Gesicht zur Leiter, Waffe weg, Körper wippt mit jedem Griff
    const cl = (b.climb && b.climb[ag[0]]) || (a.climb && a.climb[ag[0]]);
    const ladRot = cl ? idx.ladder[pairKey(cl[0], cl[1])] : undefined;
    if (ladRot != null && alive) ud.yaw = -ladRot;
    ud.gun.visible = !(cl && alive);
    p.position.set(x, -y, z + (cl && alive ? Math.abs(Math.sin(now / 160)) * 0.06 : 0));
    p.rotation.z = ud.yaw;
    // Blickhöhe aus dem Simulator (Kopfhöhe, Treppen, Luken), falls das Replay sie hat
    const pa = a.pitch ? a.pitch[ag[0]] : undefined, pb = b.pitch ? b.pitch[ag[0]] : undefined;
    const pitch = pa != null ? (pb != null ? pa + (pb - pa) * k : pa) : null;
    pos[ag[0]] = { x, y: -y, z, alive, aim: aim == null ? null : aim, crouch: 1, moving: Math.hypot(dx, dy) > 0.1, gadget: nb[14], pitch };
    const stance = nb[11];
    const crouch = stance === 'prone' ? 0.35 : stance === 'crouch' ? 0.68 : (nb[10] && !Math.hypot(dx, dy) ? 0.72 : 1);
    ud.pose.scale.set(1, 1, alive ? crouch : 1); pos[ag[0]].crouch = crouch;
    ud.pose.rotation.y = alive ? 0 : -Math.PI / 2;
    const leanT = alive ? (typeof nb[12] === 'string' ? (nb[12] === 'left' ? -1 : nb[12] === 'right' ? 1 : 0) : (+nb[12] || 0)) : 0;
    ud.lean += (leanT - ud.lean) * Math.min(1, dt * 9);
    ud.pose.rotation.x = ud.lean * 0.28;   // Lehnen links/rechts
    ud.pose.position.z = alive ? 0 : 0.3;
    ud.mat.color.set(alive ? TEAM_COL[ud.teamIdx] : 0x3a3f47);
    ud.mat.emissiveIntensity = alive ? 0.18 : 0;
    ud.ghost.visible = xray && alive && mode !== 'pov';
    ud.ring.visible = alive;
    ud.ring.material.color.set(ag[0] === sel ? 0xd7ff3a : TEAM_COL[ud.teamIdx]);
    ud.defu.visible = alive && !!nb[8];
    ud.defu.rotation.z += dt * 2;
    const key = nb[6] + '|' + alive;
    if (key !== ud.key) { ud.key = key; ud.label.material.map?.dispose(); ud.label.material.map = labelTexture(ud.name, nb[6], ud.col, alive); ud.label.material.needsUpdate = true; }
    ud.label.visible = (xray || mode === 'pov') && !(mode === 'pov' && ag[0] === sel) &&
      !(selF != null && !xray && Math.round(nb[4]) !== selF);
    ud.label.material.opacity = alive ? 1 : 0.45;
    // in der Ego-Sicht den eigenen Körper ausblenden
    ud.pose.visible = !(mode === 'pov' && ag[0] === sel);
    const hidden = cut != null && Math.round(z / FLOOR_H) > cut;
    p.visible = !hidden;
    ud.cone.visible = !!ov.cones && alive && mode !== 'pov' && (!ov.conesSel || sel == null || ag[0] === sel);
  }
  // Tracer: Schüsse dieser Phase, flackernd
  const P = tracerGeo.attributes.position.array, C = tracerGeo.attributes.color.array;
  let n = 0;
  const flick = (Math.floor(now / 70) % 2) === 0;
  // in der Ego-Sicht Spieler direkt vor der Kamera ausblenden (Bots stehen im Raum eng beieinander)
  if (mode === 'pov' && sel != null && pos[sel]) {
    for (const id in pos) if (+id !== sel) {
      const q = pos[id], s0 = pos[sel];
      if (Math.hypot(q.x - s0.x, q.y - s0.y) < 0.9 && Math.abs(q.z - s0.z) < 1) players[id].userData.pose.visible = false;
    }
  }
  for (const id in pos) {
    const s = pos[id];
    if (!s.alive || s.aim == null || !pos[s.aim] || !flick || n >= 60) continue;
    const tg = pos[s.aim], col = new THREE.Color(TEAM_COL[players[id].userData.teamIdx]);
    const yaw = players[id].userData.yaw;
    P.set([s.x + Math.cos(yaw) * 0.8, s.y + Math.sin(yaw) * 0.8, s.z + 1.3, tg.x, tg.y, tg.z + 1.2], n * 6);
    C.set([1, 1, 0.85, col.r, col.g, col.b], n * 6);
    n++;
  }
  // Schüsse durch Wand, Boden oder Decke: Bahn vom Schützen bis zur vermuteten Stelle
  if (flick) for (const e of F.replay.events) {
    if (e.type !== 'wallbang' || e.x == null || e.t > t || t - e.t > 0.6 || n >= 58) continue;
    for (let i = 0; i < 2; i++) {
      const j = i ? 0.25 : -0.25;
      P.set([e.x, -e.y, e.z, e.x2 + j * hash(e.t + 'a' + i), -e.y2 + j * hash(e.t + 'b' + i), e.z2 + j], n * 6);
      C.set([1, 1, 0.85, 1, 0.55, 0.2], n * 6);
      n++;
    }
  }
  tracerGeo.setDrawRange(0, n * 2);
  tracerGeo.attributes.position.needsUpdate = tracerGeo.attributes.color.needsUpdate = true;
  updateOverlays(t, pos, ov, sel, cut);
  lastPos = pos; lastSel = sel;
  // Plant
  if (plant) {
    const r = F.replay.roomById[plant.room];
    plantMarker.visible = true;
    plantMarker.position.set(r.x, -r.y, r.floor * FLOOR_H + 0.1);
    plantMarker.scale.setScalar(1 + 0.25 * Math.sin(now / 160));
  } else plantMarker.visible = false;

  // Kamera
  const me = sel != null ? players[sel] : null;
  if (mode === 'overview') {
    controls.update();
  } else if ((mode === 'follow' || mode === 'pov') && me) {
    const yaw = me.userData.yaw + look.dragYaw;
    if (!dragging) { look.dragYaw *= 0.985; look.dragPitch *= 0.985; }
    const p = me.position;
    if (mode === 'follow') {
      const pitch = 0.72 + look.dragPitch * 0.5;
      const want = new THREE.Vector3(p.x - Math.cos(yaw) * followDist * Math.cos(pitch),
        p.y - Math.sin(yaw) * followDist * Math.cos(pitch), p.z + 1.6 + followDist * Math.sin(pitch));
      const head = new THREE.Vector3(p.x, p.y, p.z + 1.5);
      const dir = want.clone().sub(head); const len = dir.length(); dir.normalize();
      ray.set(head, dir); ray.far = len;
      const hit = ray.intersectObjects(boxes.filter(m => m.visible && m.isMesh), false)[0];
      if (hit) want.copy(head).addScaledVector(dir, Math.max(0.6, hit.distance - 0.35));
      ray.far = Infinity;
      camera.position.lerp(want, Math.min(1, dt * 8));
      camera.lookAt(p.x, p.y, p.z + 1.3);
    } else {
      const s = pos[sel];
      const drone = st.droneCam && S && S.live && S.live.find(d => d.owner === sel && !d.dead);
      if (drone) {
        const dm = S.droneMeshes[drone.id];
        const dy = (dm ? dm.rotation.z : 0) + look.dragYaw;
        const eye = new THREE.Vector3(drone.x, -drone.y, drone.z + 0.18);
        camera.position.copy(eye);
        camera.lookAt(eye.x + Math.cos(dy), eye.y + Math.sin(dy), eye.z + 0.08 + look.dragPitch);
        camera.fov = 92; camera.updateProjectionMatrix();
        const vis = dm ? dm.visible : false; if (dm) dm.visible = false;   // eigene Drohne nicht im Bild
        renderer.render(scene, camera);
        if (dm) dm.visible = vis;
        return { droneView: true };
      }
      const ud = me.userData;
      let aimPitch = 0;
      if (s && s.pitch != null) aimPitch = s.pitch;
      else if (s && s.aim != null && pos[s.aim]) aimPitch = Math.atan2(pos[s.aim].z - s.z, Math.hypot(pos[s.aim].x - s.x, pos[s.aim].y - s.y));
      ud.pitch += (aimPitch - ud.pitch) * Math.min(1, dt * 8);
      const pitch = ud.pitch + look.dragPitch;
      const alive = s && s.alive;
      // Augenhöhe folgt der Haltung, beim Lehnen Kopf seitlich raus und Bild gekippt
      const eyeH = alive ? EYE * (0.35 + 0.65 * (s.crouch ?? 1)) : 0.5;
      const lean = alive ? ud.lean : 0;
      const eye = new THREE.Vector3(p.x + Math.sin(yaw) * lean * 0.38, p.y - Math.cos(yaw) * lean * 0.38, p.z + eyeH - Math.abs(lean) * 0.08);
      // leichter Schritt-Wippen beim Laufen
      if (alive && s.moving) { VM.bob += dt * 9; eye.z += Math.sin(VM.bob * 2) * 0.025; }
      camera.position.copy(eye);
      camera.lookAt(eye.x + Math.cos(yaw) * Math.cos(pitch), eye.y + Math.sin(yaw) * Math.cos(pitch), eye.z + Math.sin(pitch));
      camera.rotateZ(-lean * 0.22);
      camera.fov = 78; camera.updateProjectionMatrix();
      renderer.render(scene, camera);
      if (alive) {
        // Waffe: Schwenken gegen die Drehung, Rückstoß beim Schießen, gesenkt mit Gadget in der Hand
        const dYaw = Math.atan2(Math.sin(yaw - (VM.lastYaw ?? yaw)), Math.cos(yaw - (VM.lastYaw ?? yaw))); VM.lastYaw = yaw;
        VM.sway.x += (Math.max(-0.06, Math.min(0.06, dYaw * 0.9)) - VM.sway.x) * Math.min(1, dt * 10);
        const firing = s.aim != null && pos[s.aim];
        VM.kick = firing && Math.floor(now / 90) % 2 === 0 ? 1 : Math.max(0, VM.kick - dt * 12);
        VM.lower += ((s.gadget ? 1 : 0) - VM.lower) * Math.min(1, dt * 8);
        const bx = s.moving ? Math.sin(VM.bob) * 0.012 : 0, by = s.moving ? Math.abs(Math.cos(VM.bob)) * 0.012 : 0;
        VM.root.position.set(VM.base.x + VM.sway.x + bx, VM.base.y + by - VM.lower * 0.25, VM.base.z + VM.kick * 0.035);
        VM.g.rotation.set(VM.kick * 0.05 - VM.lower * 0.6, VM.sway.x * 2, -lean * 0.15);
        VM.flash.visible = firing && VM.kick > 0.9;
        VM.gadget.visible = !!s.gadget && VM.lower > 0.5;
        VM.gadget.position.set(-0.05, -0.02 + VM.lower * 0.22, -0.3);
        VM.sleeve.color.set(TEAM_COL[ud.teamIdx]);
        const wp = ((F.replay.loadouts || {})[sel] || {}).weapon || 'assault_rifle';
        if (wp !== VM.weapon) {   // Form je Waffe: Sturmgewehr, MP (kurz, langes Magazin), Schrotflinte (langer Lauf, kein Magazin)
          VM.weapon = wp;
          const W = { assault_rifle: [1, 1, 1, 1], smg: [0.6, 0.55, 1.5, 0.7], shotgun: [1.35, 1.1, 0.01, 1.3] }[wp] || [1, 1, 1, 1];
          VM.barrel.scale.y = W[0]; VM.barrel.position.z = -0.45 - 0.11 * W[0];
          VM.stock.scale.z = W[1]; VM.mag.scale.y = W[2]; VM.mag.visible = W[2] > 0.1;
          VM.guard.scale.z = W[3]; VM.guard.position.z = -0.2 - 0.13 * W[3];
          VM.barrel.scale.x = VM.barrel.scale.z = wp === 'shotgun' ? 1.6 : 1;
          VM.flash.position.z = VM.barrel.position.z - 0.11 * W[0] - 0.03;
        }
        vmCam.aspect = camera.aspect; vmCam.updateProjectionMatrix();
        renderer.autoClear = false; renderer.clearDepth(); renderer.render(vmScene, vmCam); renderer.autoClear = true;
      }
      return {};
    }
  } else if (mode === 'free') {
    const sp = (free.keys.ShiftLeft || free.keys.ShiftRight ? 14 : 5) * dt;
    const fwd = new THREE.Vector3(Math.cos(free.yaw), Math.sin(free.yaw), 0);
    const right = new THREE.Vector3(Math.sin(free.yaw), -Math.cos(free.yaw), 0);
    if (free.keys.KeyW) free.pos.addScaledVector(fwd, sp);
    if (free.keys.KeyS) free.pos.addScaledVector(fwd, -sp);
    if (free.keys.KeyD) free.pos.addScaledVector(right, sp);
    if (free.keys.KeyA) free.pos.addScaledVector(right, -sp);
    if (free.keys.Space) free.pos.z += sp;
    if (free.keys.KeyC) free.pos.z -= sp;
    camera.position.copy(free.pos);
    camera.lookAt(free.pos.x + Math.cos(free.yaw) * Math.cos(free.pitch), free.pos.y + Math.sin(free.yaw) * Math.cos(free.pitch),
      free.pos.z + Math.sin(free.pitch));
  }
  camera.fov = mode === 'pov' ? 78 : 55; camera.updateProjectionMatrix();
  renderer.render(scene, camera);
  return {};
}

// Für die Geräusche: Zuhörer, Spielerpositionen, Drohnen, Wände zwischen Zuhörer und Quelle
const aRay = new THREE.Raycaster();
function audio() {
  const fwd = new THREE.Vector3(); camera.getWorldDirection(fwd);
  const up = camera.up.clone().applyQuaternion(camera.quaternion);
  let L = camera.position.clone();
  if ((mode === 'follow' || mode === 'pov') && lastSel != null && lastPos[lastSel]) { const q = lastPos[lastSel]; L = new THREE.Vector3(q.x, q.y, q.z + 1.6); }
  else if (mode === 'overview') L = controls.target.clone().add(new THREE.Vector3(0, 0, 6));
  const occ = mode === 'overview' ? null : (p) => {
    const to = new THREE.Vector3(p[0], p[1], p[2]), dir = to.clone().sub(L), len = dir.length();
    if (len < 0.5) return 0;
    aRay.set(L, dir.normalize()); aRay.far = len - 0.2;
    const hits = aRay.intersectObjects(boxes.filter(m => m.visible && m.isMesh && m.userData.kind !== 'ground'), false);
    return Math.min(3, hits.length);
  };
  const drones = S && S.live ? S.live.map(d => ({ id: d.id, dead: d.dead, pos: [d.x, -d.y, d.z + 0.1] })) : [];
  return { listener: { pos: [L.x, L.y, L.z], fwd: [fwd.x, fwd.y, fwd.z], up: [up.x, up.y, up.z] }, pos: lastPos, occlusion: occ, drones };
}

// loadMap: Geometrie direkt setzen (ohne Replay, z. B. zum Ansehen der Map); view: Kamera setzen
function loadMap(data, name = 'map') { mapName = name; buildMap(data); }
function view(p, t) { camera.position.set(...p); controls.target.set(...t); controls.update(); }
function setTextured(v) { textured = !!v; }
return { setReplay, render, setMode, audio, loadMap, view, setTextured };
}
