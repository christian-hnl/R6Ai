// 3D-Arena für das Trainings-Dashboard (eine Instanz pro Viewer: Live und Replay) (three.js, Z zeigt nach oben wie in Blender).
// Geometrie kommt vom Server (/api/geometry, gleicher Generator wie der Blender-Blockout),
// Spielerpositionen aus den Replay-Frames der Featured-Runde.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const FLOOR_H = 3.5, EYE = 1.62;
const TEAM_COL = [0xff8a2a, 0x2fc6ff];
const KIND_COL = {
  wall: 0x46505f, floor: 0x262d38, soft_wall: 0x8a4b45, hatch: 0x7a5a3a, stairs: 0x5d6878,
  railing: 0x9aa4b2, path: 0x313a2f, outside: 0x1c241c, prop_low: 0x6b5c45, prop_high: 0x7d6a4c,
};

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
let F = null, mode = 'overview', players = {};
const ray = new THREE.Raycaster();

// ------------------------------------------------------------------ Map
function floorOf(b) { return Math.floor((b.loc[2] - b.size[2] / 2 + 0.35) / FLOOR_H); }

function buildMap(data) {
  world.clear();
  boxes = [];
  const mats = {};
  const bb = new THREE.Box3();
  for (const b of data.boxes) {
    const kind = b.kind;
    if (kind === 'opening') continue;   // nur Marker für Tür-/Fensteröffnungen (Barrikaden), keine Wand
    if (!mats[kind]) {
      mats[kind] = new THREE.MeshStandardMaterial({ color: KIND_COL[kind] ?? 0x555555, roughness: 0.85, metalness: 0.05,
        transparent: kind === 'railing', opacity: kind === 'railing' ? 0.6 : 1 });
    }
    const g = new THREE.BoxGeometry(Math.max(b.size[0], 0.02), Math.max(b.size[1], 0.02), Math.max(b.size[2], 0.02));
    const m = new THREE.Mesh(g, mats[kind]);
    m.position.set(b.loc[0], -b.loc[1], b.loc[2]);
    m.rotation.set(0, b.tilt || 0, -(b.rot || 0), 'ZYX');
    m.castShadow = kind !== 'floor' && kind !== 'outside' && kind !== 'path';
    m.receiveShadow = true;
    m.userData.floor = floorOf(b);
    m.userData.kind = kind;
    world.add(m);
    boxes.push(m);
    if (kind !== 'outside' && kind !== 'path') bb.expandByObject(m);
    // Kanten für den Blockout-Look
    if (kind === 'wall' || kind === 'soft_wall' || kind.startsWith('prop')) {
      const e = new THREE.LineSegments(new THREE.EdgesGeometry(g),
        new THREE.LineBasicMaterial({ color: kind === 'soft_wall' ? 0xff8f7a : 0x8b9bb0, transparent: true, opacity: 0.22 }));
      m.add(e);
    }
  }
  bb.getCenter(center);
  radius = Math.max(bb.max.x - bb.min.x, bb.max.y - bb.min.y) / 2 + 6;
  // Boden mit Raster rund um das Gebäude
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(radius * 6, radius * 6),
    new THREE.MeshStandardMaterial({ color: 0x10151c, roughness: 1 }));
  ground.position.set(center.x, center.y, -0.32);
  ground.receiveShadow = true;
  ground.userData.floor = 0;
  ground.userData.kind = 'ground';
  world.add(ground); boxes.push(ground);
  const grid = new THREE.GridHelper(radius * 6, Math.round(radius * 6 / 4), 0x2a3442, 0x161d27);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(center.x, center.y, -0.3);
  grid.userData.floor = 0;
  world.add(grid); boxes.push(grid);
  floors = [...new Set(data.boxes.map(floorOf))].filter(f => f >= -1 && f <= 2).sort((a, b) => a - b);
  hooks.onFloors && hooks.onFloors(floors);
  const s = sun.shadow.camera;
  s.left = s.bottom = -radius * 1.4; s.right = s.top = radius * 1.4; s.near = 1; s.far = 400;
  s.updateProjectionMatrix();
  sun.position.set(center.x - 40, center.y - 60, 90);
  sun.target.position.copy(center);
  resetOverview();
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
  g.add(pose, ring, defu, label);
  for (const m of [body, head]) m.userData.pid = id;
  g.userData = { id, teamIdx, name, col: '#' + col.toString(16).padStart(6, '0'), pose, ghost, ring, defu, label, mat,
                 yaw: 0, key: '', z: 0, hitMeshes: [body, head] };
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
  if (R.map !== mapName || !boxes.length) {
    mapName = R.map;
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

const angLerp = (a, b, k) => a + Math.atan2(Math.sin(b - a), Math.cos(b - a)) * k;
let lastT = performance.now();

// ------------------------------------------------------------------ Frame
function render(st) {
  const now = performance.now(), dt = Math.min(0.1, (now - lastT) / 1000); lastT = now;
  resize();
  if (!F || !st) { if (mode === 'overview') controls.update(); renderer.render(scene, camera); return; }
  const { a, b, k, t, plant, sel, xray, cut } = st;
  // Etagen-Schnitt
  for (const m of boxes) {
    const f = m.userData.floor;
    m.visible = cut == null || f <= cut || (m.userData.kind === 'ground' && cut >= 0);
    if (cut != null && f > cut && m.userData.kind === 'ground') m.visible = false;
  }
  const B = Object.fromEntries(b.agents.map(x => [x[0], x]));
  const pos = {};
  for (const ag of a.agents) {
    const p = players[ag[0]]; if (!p) continue;
    const nb = B[ag[0]] || ag;
    const ud = p.userData;
    const x = ag[2] + (nb[2] - ag[2]) * k, y = ag[3] + (nb[3] - ag[3]) * k;
    const z = (ag[4] + (nb[4] - ag[4]) * k) * FLOOR_H;
    const alive = !!nb[7];
    const dx = nb[2] - ag[2], dy = nb[3] - ag[3];
    // Blickrichtung: auf das Ziel, sonst Laufrichtung
    const aim = b.aim ? b.aim[ag[0]] : undefined;
    let want = ud.yaw;
    if (aim != null && B[aim]) want = Math.atan2(-(B[aim][3] - y), B[aim][2] - x);
    else if (Math.hypot(dx, dy) > 0.15) want = Math.atan2(-dy, dx);
    ud.yaw = angLerp(ud.yaw, want, Math.min(1, dt * 8));
    p.position.set(x, -y, z);
    p.rotation.z = ud.yaw;
    pos[ag[0]] = { x, y: -y, z, alive, aim: aim == null ? null : aim };
    const stance = nb[11];
    const crouch = stance === 'prone' ? 0.35 : stance === 'crouch' ? 0.68 : (nb[10] && !Math.hypot(dx, dy) ? 0.72 : 1);
    ud.pose.scale.set(1, 1, alive ? crouch : 1);
    ud.pose.rotation.y = alive ? 0 : -Math.PI / 2;
    ud.pose.rotation.x = alive ? (nb[12] || 0) * 0.28 : 0;   // Lehnen links/rechts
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
    ud.label.visible = (xray || mode === 'pov') && !(mode === 'pov' && ag[0] === sel);
    ud.label.material.opacity = alive ? 1 : 0.45;
    // in der Ego-Sicht den eigenen Körper ausblenden
    ud.pose.visible = !(mode === 'pov' && ag[0] === sel);
    const hidden = cut != null && Math.round(z / FLOOR_H) > cut;
    p.visible = !hidden;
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
  tracerGeo.setDrawRange(0, n * 2);
  tracerGeo.attributes.position.needsUpdate = tracerGeo.attributes.color.needsUpdate = true;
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
      let pitch = look.dragPitch;
      if (s && s.aim != null && pos[s.aim]) pitch += Math.atan2(pos[s.aim].z - s.z, Math.hypot(pos[s.aim].x - s.x, pos[s.aim].y - s.y));
      const eye = new THREE.Vector3(p.x, p.y, p.z + (s && s.alive ? EYE : 0.5));
      camera.position.copy(eye);
      camera.lookAt(eye.x + Math.cos(yaw) * Math.cos(pitch), eye.y + Math.sin(yaw) * Math.cos(pitch), eye.z + Math.sin(pitch));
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
}

return { setReplay, render, setMode };
}
