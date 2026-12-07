// Geräusche für das Trainings-Dashboard.
// Alle Klänge werden zur Laufzeit mit der Web-Audio-API synthetisiert (Rauschen, Oszillatoren,
// Filter, Hüllkurven). Es gibt keine Samples und nichts ist aus einem Spiel übernommen.
// Lizenz: wie das Repository (eigene Arbeit), siehe tools/SOUNDS.md.
//
// Räumlichkeit: Jede Quelle hat eine Position in Weltkoordinaten (wie die 3D-Arena: x, -y, z).
// Der Zuhörer sitzt beim verfolgten Spieler (Verfolgen/Ego-Sicht), sonst an der Kamera bzw. dem
// Orbit-Ziel. Wände zwischen Quelle und Zuhörer dämpfen und machen den Klang dumpfer (Raycast der Arena).

const WEAPON = {   // Schussfolge, Feuerstoß, Klangfarbe
  assault_rifle: { gap: 0.095, burst: [3, 5], pause: 0.45, body: 1400, thump: 95, len: 0.16, gain: 0.9 },
  smg:           { gap: 0.065, burst: [4, 7], pause: 0.4,  body: 2200, thump: 120, len: 0.11, gain: 0.75 },
  shotgun:       { gap: 0.9,   burst: [1, 1], pause: 0.9,  body: 700,  thump: 60, len: 0.32, gain: 1.25 },
};
const STEP = {   // Schrittlänge in m, Lautstärke, Helligkeit
  sprint: [1.25, 0.55, 1.0], run: [1.05, 0.42, 0.9], walk: [0.8, 0.2, 0.7], careful: [0.7, 0.08, 0.55], sneak: [0.65, 0.05, 0.45],
  hold: [0.5, 0.04, 0.4],      // kleine Korrekturschritte beim Halten
};
const CRAWL = [0.45, 0.06];    // Liegen/Kriechen: Strecke pro Geräusch, Lautstärke
// Stillstehen (agents[13] = "still") macht bewusst kein Geräusch.
const FLASH_DELAY = 1.0, FRAG_DELAY = 1.6;

export function createSound() {
  let ctx = null, master = null, comp = null, noise = null, amb = null;
  let on = false, vol = 0.7;
  const voices = new Set();
  const st = { lastT: null, walk: {}, shoot: {}, drones: {}, reinf: null, round: null, beepNext: 0 };
  let listener = null, occl = null;
  try { on = localStorage.getItem('r6snd') === '1'; vol = +(localStorage.getItem('r6vol') ?? 0.7); } catch (e) {}

  function init() {
    if (ctx) return;
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    comp = ctx.createDynamicsCompressor(); comp.threshold.value = -14; comp.ratio.value = 6;
    master = ctx.createGain(); master.gain.value = on ? vol : 0;
    master.connect(comp).connect(ctx.destination);
    const n = ctx.sampleRate * 2, buf = ctx.createBuffer(1, n, ctx.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    noise = buf;
    // leiser Raumton, damit Stille nicht "tot" klingt
    const src = ctx.createBufferSource(); src.buffer = noise; src.loop = true;
    const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 220;
    amb = ctx.createGain(); amb.gain.value = 0.035;
    src.connect(lp).connect(amb).connect(master); src.start();
  }
  function setOn(v) {
    on = v; try { localStorage.setItem('r6snd', v ? '1' : '0'); } catch (e) {}
    if (v) { init(); ctx.resume(); }
    if (master) master.gain.setTargetAtTime(on ? vol : 0, ctx.currentTime, 0.05);
    if (!v) for (const d of Object.values(st.drones)) d.g.gain.setTargetAtTime(0, ctx.currentTime, 0.05);
  }
  function setVolume(v) {
    vol = v; try { localStorage.setItem('r6vol', String(v)); } catch (e) {}
    if (master && on) master.gain.setTargetAtTime(vol, ctx.currentTime, 0.05);
  }

  // ---------------------------------------------------------------- Bausteine
  // Ausgang einer Quelle: Wand-Filter -> Panner -> Master. Gibt den Eingangsknoten zurück.
  function out(pos, opt = {}) {
    if (voices.size > 40) return null;               // bei 8x nicht übersteuern
    const now = ctx.currentTime;
    const g = ctx.createGain(); g.gain.value = opt.gain ?? 1;
    let node = g;
    const walls = pos && occl ? occl(pos) : 0;
    if (walls > 0) {
      const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = Math.max(350, 5200 / (1 + walls * 1.6));
      g.gain.value *= Math.pow(0.55, walls);
      node.connect(lp); node = lp;
    }
    if (pos && listener) {
      const p = ctx.createPanner();
      p.panningModel = 'HRTF'; p.distanceModel = 'inverse';
      p.refDistance = opt.ref ?? 3; p.rolloffFactor = opt.roll ?? 1.1; p.maxDistance = 120;
      p.positionX.value = pos[0]; p.positionY.value = pos[1]; p.positionZ.value = pos[2];
      node.connect(p); node = p;
    }
    node.connect(master);
    const v = { g, end: now + (opt.len ?? 1) + 0.2 };
    voices.add(v);
    setTimeout(() => { voices.delete(v); try { g.disconnect(); } catch (e) {} }, ((opt.len ?? 1) + 0.4) * 1000);
    return g;
  }
  function burst(dst, at, len, { f = 1000, q = 1, type = 'bandpass', a = 0.002, peak = 1, f2 = null } = {}) {
    const s = ctx.createBufferSource(); s.buffer = noise; s.playbackRate.value = 0.8 + Math.random() * 0.4;
    const bf = ctx.createBiquadFilter(); bf.type = type; bf.frequency.setValueAtTime(f, at); bf.Q.value = q;
    if (f2) bf.frequency.exponentialRampToValueAtTime(f2, at + len);
    const e = ctx.createGain(); e.gain.setValueAtTime(0, at); e.gain.linearRampToValueAtTime(peak, at + a);
    e.gain.exponentialRampToValueAtTime(0.0008, at + len);
    s.connect(bf).connect(e).connect(dst); s.start(at, Math.random() * 1.5); s.stop(at + len + 0.05);
  }
  function tone(dst, at, len, { f = 440, f2 = null, type = 'sine', a = 0.003, peak = 0.5 } = {}) {
    const o = ctx.createOscillator(); o.type = type; o.frequency.setValueAtTime(f, at);
    if (f2) o.frequency.exponentialRampToValueAtTime(f2, at + len);
    const e = ctx.createGain(); e.gain.setValueAtTime(0, at); e.gain.linearRampToValueAtTime(peak, at + a);
    e.gain.exponentialRampToValueAtTime(0.0008, at + len);
    o.connect(e).connect(dst); o.start(at); o.stop(at + len + 0.05);
  }

  // ---------------------------------------------------------------- Klänge
  const S = {
    step(pos, kind, outside, at = 0) {
      const [, loud, bright] = STEP[kind] || STEP.walk;
      const d = out(pos, { gain: loud, len: 0.2, ref: 2.2, roll: 1.4 }); if (!d) return;
      const t = ctx.currentTime + at;
      if (outside) burst(d, t, 0.09, { f: 2400 * bright, q: 0.6, peak: 0.9 });              // Kies/Schnee
      else { burst(d, t, 0.05, { f: 140 + 60 * bright, q: 1.5, type: 'lowpass', peak: 1.4 });  // Holzboden: Schlag + Knarzen
             burst(d, t + 0.01, 0.04, { f: 1800 * bright, q: 2, peak: 0.35 }); }
    },
    sneak(pos, outside, at = 0) {   // Schleichen: weiches Abrollen + Stoff, kaum Aufprall
      const d = out(pos, { gain: STEP.sneak[1], len: 0.4, ref: 1.6, roll: 1.8 }); if (!d) return;
      const t = ctx.currentTime + at;
      burst(d, t, 0.12, { f: outside ? 1500 : 260, q: 0.9, type: outside ? 'bandpass' : 'lowpass', peak: 0.7, a: 0.03 });   // Abrollen
      burst(d, t + 0.05, 0.22, { f: 3200, q: 0.6, peak: 0.18, a: 0.06 });                                                      // Kleidung
    },
    crawl(pos, outside, at = 0) {   // Kriechen im Liegen: Schleifen über den Boden, Ellbogen, Ausrüstung
      const d = out(pos, { gain: CRAWL[1], len: 0.7, ref: 1.6, roll: 1.8 }); if (!d) return;
      const t = ctx.currentTime + at;
      burst(d, t, 0.45, { f: outside ? 2200 : 900, q: 0.5, peak: 0.6, a: 0.12, f2: outside ? 1200 : 500 });   // Schleifen
      burst(d, t + 0.18, 0.04, { f: 180, type: 'lowpass', peak: 0.8 });                                     // Ellbogen
      if (Math.random() < 0.4) tone(d, t + 0.3, 0.05, { f: 1900 + Math.random() * 600, type: 'triangle', peak: 0.05 });   // Ausrüstung klappert leise
    },
    stance(pos, from, to) {   // Hinhocken, Hinlegen, Aufstehen
      const big = to === 'prone' || from === 'prone';
      const d = out(pos, { gain: big ? 0.14 : 0.06, len: 0.8, ref: 2, roll: 1.6 }); if (!d) return;
      const t = ctx.currentTime;
      burst(d, t, big ? 0.35 : 0.2, { f: 2600, q: 0.6, peak: 0.5, a: 0.04, f2: 1400 });                     // Stoff
      if (to === 'prone') { burst(d, t + 0.3, 0.07, { f: 120, type: 'lowpass', peak: 1.3 });                // Körper auf dem Boden
                            burst(d, t + 0.34, 0.05, { f: 1400, q: 3, peak: 0.25 }); }                      // Waffe/Ausrüstung
      else if (from === 'prone') tone(d, t + 0.2, 0.06, { f: 1700, type: 'triangle', peak: 0.05 });
    },
    plaster(pos, n = 3, at = 0) {   // Einschüsse in Gips/Holz: kurze Splitter, Staub rieselt
      const d = out(pos, { gain: 0.35, len: 0.6 + n * 0.08, ref: 3 }); if (!d) return;
      const t = ctx.currentTime + at;
      for (let i = 0; i < n; i++) burst(d, t + i * 0.08, 0.03, { f: 2500 + Math.random() * 1500, q: 2, peak: 0.6 });
      burst(d, t + 0.05, 0.5, { f: 5000, q: 0.5, peak: 0.08, a: 0.05 });
    },
    shot(pos, w, at, hs) {
      const W = WEAPON[w] || WEAPON.assault_rifle;
      const d = out(pos, { gain: W.gain, len: W.len + 0.6, ref: 6, roll: 0.9 }); if (!d) return;
      const t = ctx.currentTime + at;
      burst(d, t, 0.012, { f: 6000, type: 'highpass', peak: 0.9 });                             // Knall
      burst(d, t, W.len, { f: W.body, q: 0.8, peak: 1.2, f2: W.body * 0.4 });                   // Körper
      tone(d, t, W.len * 1.4, { f: W.thump, f2: 35, peak: 0.9 });                               // Druck
      burst(d, t + 0.03, W.len + 0.5, { f: 600, type: 'lowpass', peak: 0.18 });                 // Hall
      if (w === 'shotgun') burst(d, t, 0.25, { f: 300, type: 'lowpass', peak: 1.2 });
    },
    hit(pos, hs) {   // Treffer; Kopftreffer mit hellem "Ping"
      const d = out(pos, { gain: 0.6, len: 0.5, ref: 4 }); if (!d) return;
      const t = ctx.currentTime;
      burst(d, t, 0.06, { f: 400, type: 'lowpass', peak: 1 });
      if (hs) { tone(d, t, 0.35, { f: 2650, peak: 0.35 }); tone(d, t, 0.25, { f: 3980, peak: 0.15 }); }
    },
    boom(pos, big = 1, at = 0) {
      const d = out(pos, { gain: big, len: 2.4, ref: 9, roll: 0.7 }); if (!d) return;
      const t = ctx.currentTime + at;
      tone(d, t, 0.9 * big, { f: 70, f2: 25, peak: 1.2 });
      burst(d, t, 1.6 * big, { f: 900, type: 'lowpass', peak: 1.3, f2: 120 });
      burst(d, t, 0.05, { f: 4000, type: 'highpass', peak: 0.8 });
      for (let i = 0; i < 7; i++) burst(d, t + 0.25 + Math.random() * 0.9, 0.05, { f: 1500 + Math.random() * 2500, q: 3, peak: 0.25 }); // Trümmer
    },
    wood(pos, n = 3, at = 0) {   // Barrikade/Wand mit Nahkampf: splitterndes Holz
      const d = out(pos, { gain: 0.8, len: n * 0.35 + 0.5, ref: 4 }); if (!d) return;
      const t = ctx.currentTime + at;
      for (let i = 0; i < n; i++) {
        const ti = t + i * (0.28 + Math.random() * 0.1);
        burst(d, ti, 0.07, { f: 160, type: 'lowpass', peak: 1.4 });
        burst(d, ti + 0.01, 0.18, { f: 1100 + Math.random() * 900, q: 4, peak: 0.6 });
      }
    },
    reinforce(pos, at) {   // Hydraulik hoch, dann metallisches Einrasten
      const d = out(pos, { gain: 0.55, len: 2.2, ref: 4 }); if (!d) return;
      const t = ctx.currentTime + at;
      tone(d, t, 1.4, { f: 90, f2: 210, type: 'sawtooth', peak: 0.12, a: 0.2 });
      burst(d, t, 1.4, { f: 500, q: 2, peak: 0.25, f2: 1200 });
      tone(d, t + 1.4, 0.6, { f: 330, type: 'triangle', peak: 0.5 }); tone(d, t + 1.4, 0.5, { f: 847, peak: 0.25 });
      burst(d, t + 1.4, 0.08, { f: 200, type: 'lowpass', peak: 1.2 });
    },
    charge(pos) {   // Sprengladung setzen: Klacken + Piepen
      const d = out(pos, { gain: 0.5, len: 1.4, ref: 3 }); if (!d) return;
      const t = ctx.currentTime;
      burst(d, t, 0.05, { f: 900, q: 3, peak: 1 });
      for (let i = 0; i < 3; i++) tone(d, t + 0.4 + i * 0.3, 0.08, { f: 1900, type: 'square', peak: 0.12 });
    },
    burn(pos) {   // harte Sprengung: Brennen vor dem Knall
      const d = out(pos, { gain: 0.6, len: 3.4, ref: 4 }); if (!d) return;
      const t = ctx.currentTime;
      burst(d, t, 3.2, { f: 3000, q: 0.7, peak: 0.5, a: 0.3 });
      for (let i = 0; i < 18; i++) burst(d, t + Math.random() * 3, 0.02, { f: 4000, type: 'highpass', peak: 0.5 });
    },
    throwPin(pos) { const d = out(pos, { gain: 0.5, len: 0.4, ref: 2.5 }); if (!d) return; burst(d, ctx.currentTime, 0.03, { f: 3500, q: 5, peak: 1 }); burst(d, ctx.currentTime + 0.12, 0.05, { f: 1200, q: 2, peak: 0.6 }); },
    smoke(pos, at) {
      const d = out(pos, { gain: 0.5, len: 5, ref: 5 }); if (!d) return;
      const t = ctx.currentTime + at;
      burst(d, t, 0.05, { f: 600, q: 2, peak: 1 });
      burst(d, t + 0.05, 4.5, { f: 4500, q: 0.5, peak: 0.45, a: 0.3, f2: 1500 });
    },
    flash(pos, at) {
      const d = out(pos, { gain: 1, len: 3, ref: 7 }); if (!d) return;
      const t = ctx.currentTime + at;
      burst(d, t, 0.3, { f: 3000, type: 'highpass', peak: 1.2 });
      tone(d, t, 0.4, { f: 120, f2: 40, peak: 0.8 });
      tone(d, t + 0.05, 2.5, { f: 3800, peak: 0.08, a: 0.1 });   // Klingeln
    },
    zap(pos) {   // Drohne zerstört
      const d = out(pos, { gain: 0.6, len: 0.7, ref: 3 }); if (!d) return;
      const t = ctx.currentTime;
      tone(d, t, 0.25, { f: 1400, f2: 120, type: 'sawtooth', peak: 0.3 });
      burst(d, t + 0.05, 0.3, { f: 2500, q: 1, peak: 0.6, f2: 400 });
      burst(d, t + 0.1, 0.08, { f: 250, type: 'lowpass', peak: 0.9 });
    },
    droneDeploy(pos) { const d = out(pos, { gain: 0.4, len: 0.6, ref: 2.5 }); if (!d) return; burst(d, ctx.currentTime, 0.06, { f: 300, type: 'lowpass', peak: 1 }); tone(d, ctx.currentTime + 0.1, 0.4, { f: 300, f2: 900, type: 'sawtooth', peak: 0.08 }); },
    place(pos) { const d = out(pos, { gain: 0.45, len: 0.5, ref: 3 }); if (!d) return; burst(d, ctx.currentTime, 0.06, { f: 220, type: 'lowpass', peak: 1.2 }); tone(d, ctx.currentTime + 0.05, 0.25, { f: 520, type: 'triangle', peak: 0.2 }); },
    beep(pos, f = 2100) { const d = out(pos, { gain: 0.35, len: 0.3, ref: 5 }); if (!d) return; tone(d, ctx.currentTime, 0.12, { f, type: 'square', peak: 0.12 }); },
    defuse(pos) { const d = out(pos, { gain: 0.5, len: 1, ref: 5 }); if (!d) return; for (let i = 0; i < 3; i++) tone(d, ctx.currentTime + i * 0.12, 0.1, { f: 2400 - i * 500, type: 'square', peak: 0.12 }); },
  };

  // Drohnen: Dauerton je Drohne, Lautstärke und Ort laufend nachgeführt
  function droneLoop(id, pos, alive) {
    let D = st.drones[id];
    if (!D) {
      const o = ctx.createOscillator(); o.type = 'sawtooth'; o.frequency.value = 150 + Math.random() * 30;
      const o2 = ctx.createOscillator(); o2.type = 'square'; o2.frequency.value = o.frequency.value * 1.51;
      const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 900;
      const g = ctx.createGain(); g.gain.value = 0;
      const p = ctx.createPanner(); p.panningModel = 'HRTF'; p.distanceModel = 'inverse'; p.refDistance = 1.5; p.rolloffFactor = 1.6;
      const m2 = ctx.createGain(); m2.gain.value = 0.3;
      o.connect(lp); o2.connect(m2).connect(lp); lp.connect(g).connect(p).connect(master);
      o.start(); o2.start();
      D = st.drones[id] = { o, o2, lp, g, p, last: null };
    }
    const now = ctx.currentTime;
    D.p.positionX.setTargetAtTime(pos[0], now, 0.05); D.p.positionY.setTargetAtTime(pos[1], now, 0.05); D.p.positionZ.setTargetAtTime(pos[2], now, 0.05);
    const moving = D.last ? Math.hypot(pos[0] - D.last[0], pos[1] - D.last[1]) > 0.005 : false;
    D.last = pos;
    const walls = occl ? occl(pos) : 0;
    D.lp.frequency.setTargetAtTime(Math.max(250, 1100 / (1 + walls)), now, 0.1);
    D.g.gain.setTargetAtTime(alive ? (moving ? 0.07 : 0.025) * Math.pow(0.6, walls) : 0, now, 0.08);
    D.o.frequency.setTargetAtTime(moving ? 175 : 140, now, 0.2);
    D.seen = true;
  }
  function stopDrones(all) {
    for (const [id, D] of Object.entries(st.drones)) {
      if (all || !D.seen) { D.g.gain.setTargetAtTime(0, ctx.currentTime, 0.05); setTimeout(() => { try { D.o.stop(); D.o2.stop(); } catch (e) {} }, 300); delete st.drones[id]; }
      else D.seen = false;
    }
  }

  // ---------------------------------------------------------------- pro Bild
  // u = { t, playing, speed, R, frame, pos (Weltkoord. je Spieler), listener, occlusion, drones, roundKey }
  function update(u) {
    if (!on || !ctx || !u || !u.R) { st.lastT = u ? u.t : null; return; }
    const { t, R } = u;
    if (u.roundKey !== st.round) { st.round = u.roundKey; st.lastT = null; st.walk = {}; st.shoot = {}; stopDrones(true); }
    listener = u.listener; occl = u.occlusion;
    if (listener) {
      const L = ctx.listener, now = ctx.currentTime, [x, y, z] = listener.pos, [fx, fy, fz] = listener.fwd, [ux, uy, uz] = listener.up;
      if (L.positionX) {
        L.positionX.setTargetAtTime(x, now, 0.02); L.positionY.setTargetAtTime(y, now, 0.02); L.positionZ.setTargetAtTime(z, now, 0.02);
        L.forwardX.setTargetAtTime(fx, now, 0.02); L.forwardY.setTargetAtTime(fy, now, 0.02); L.forwardZ.setTargetAtTime(fz, now, 0.02);
        L.upX.value = ux; L.upY.value = uy; L.upZ.value = uz;
      } else { L.setPosition(x, y, z); L.setOrientation(fx, fy, fz, ux, uy, uz); }
    }
    const prev = st.lastT; st.lastT = t;
    // Drohnen-Dauerton auch im Stand der Wiedergabe (leise), Ereignisse nur beim Vorwärtslaufen
    for (const d of u.drones || []) droneLoop(d.id, d.pos, !d.dead && u.playing);
    stopDrones(false);
    if (prev == null || !u.playing || t <= prev || t - prev > 1.0) return;
    const fast = u.speed >= 4, P = u.pos || {};
    const at = id => P[id] ? [P[id].x, P[id].y, P[id].z + 1.0] : null;
    const roomAt = room => { const r = R.roomById[room]; return r ? [r.x, -r.y, r.floor * 3.5 + 1] : null; };
    const W = id => ((R.loadouts || {})[id] || {}).weapon || 'assault_rifle';

    // Ereignisse im Zeitfenster (prev, t]
    for (const e of R.events) {
      if (e.t <= prev || e.t > t) continue;
      const p = at(e.by) || roomAt(e.room);
      if (e.type === 'kill') S.hit(at(e.victim) || p, e.hs);
      else if (e.type === 'wallbang') S.shot(p, W(e.by), 0);
      else if (e.type === 'barricade') S.wood(p, 3);
      else if (e.type === 'barricade_up') S.wood(p, 2);
      else if (e.type === 'breach' && e.how === 'melee') S.wood(p, 5);
      else if (e.type === 'breach') {
        const charged = R.events.some(g => g.type === 'gadget' && g.by === e.by && (g.gadget === 'breach' || g.gadget === 'hard_breach') && e.t - g.t < 5 && e.t >= g.t);
        if (charged) S.boom(p, 1); else S.wood(p, 5);
      }
      else if (e.type === 'hole' && e.t > 0) {
        const hp = e.x != null ? [e.x, -e.y, (e.z0 ?? 0) + (e.orient === 'f' ? 0 : 1)] : p;
        if (e.kind === 'hatch') S.boom(hp, 0.8);
        else if (e.kind === 'bullet' || (e.kind === 'floor' && e.cause === 'bullet')) S.plaster(hp, 2);
        else if (e.kind === 'melee' || (e.kind === 'floor' && e.cause === 'melee')) S.wood(hp, 2);
        else if (e.kind === 'blast' || e.kind === 'full' || e.kind === 'floor') { /* Knall kommt von Granate/Ladung */ }
        else S.wood(hp, 4);
      }
      else if (e.type === 'open_wall' && e.how === 'shoot') { const sp = at(e.by) || p; for (let i = 0; i < 6; i++) S.shot(sp, W(e.by), i * 0.11); }
      else if (e.type === 'drone_destroyed') S.zap(roomAt(e.room) || p);
      else if (e.type === 'plant') { S.place(p); st.beepNext = e.t + 1; st.plantPos = p; }
      else if (e.type === 'defuse') { S.defuse(p); st.plantPos = null; }
      else if (e.type === 'gadget') {
        const tp = roomAt(e.room) || p, sc = 1 / Math.max(1, u.speed);
        if (e.gadget === 'breach') S.charge(p);
        else if (e.gadget === 'hard_breach') S.burn(p);
        else if (e.gadget === 'drone') S.droneDeploy(p);
        else if (e.gadget === 'smoke') { S.throwPin(p); S.smoke(tp, 0.6 * sc); }
        else if (e.gadget === 'flash') { S.throwPin(p); S.flash(tp, FLASH_DELAY * sc); }
        else if (e.gadget === 'frag') { S.throwPin(p); S.boom(tp, 0.7, FRAG_DELAY * sc); }
        else if (e.gadget === 'impact') S.boom(tp, 0.5);
        else S.place(p);
      }
    }
    // Verstärken in der Vorbereitung: gestaffelt über die ersten Sekunden
    const setup = R.events.find(e => e.type === 'setup');
    if (setup && setup.reinforced) setup.reinforced.forEach((k, i) => {
      const tt = 0.4 + i * 0.7;
      if (tt > prev && tt <= t) { const a = R.roomById[k[0]], b = R.roomById[k[1]]; if (a && b) S.reinforce([(a.x + b.x) / 2, -(a.y + b.y) / 2, Math.min(a.floor, b.floor) * 3.5 + 1.2], 0); }
    });
    // Defuser piept nach dem Plant
    if (st.plantPos && t >= st.beepNext) { S.beep(st.plantPos); st.beepNext = t + 1; }
    if (!R.events.some(e => e.type === 'plant' && e.t <= t)) st.plantPos = null;

    // Schritte: zurückgelegte Strecke je Spieler, Tempo aus agents[13], Haltung aus agents[11]
    // (Liegen = Kriechen, Schleichen = weiches Abrollen, "still" = bewusst lautlos)
    for (const a of u.frame.agents) {
      const id = a[0], q = P[id]; if (!q || !a[7]) continue;
      const w = st.walk[id] || (st.walk[id] = { x: q.x, y: q.y, d: 0, stance: a[11] });
      const step = Math.hypot(q.x - w.x, q.y - w.y); w.x = q.x; w.y = q.y;
      const r = R.roomById[a[5]], outside = r && r.outside, fp = [q.x, q.y, q.z + 0.05];
      if (a[11] && w.stance && a[11] !== w.stance && !fast) S.stance(fp, w.stance, a[11]);
      w.stance = a[11];
      const kind = a[13]; if (kind === 'still' || step > 3) continue;
      const prone = a[11] === 'prone';
      if (!prone && !STEP[kind]) continue;
      w.d += step;
      const len = (prone ? CRAWL[0] : STEP[kind][0]) * (fast ? 2.5 : 1);
      if (w.d >= len) {
        w.d = 0;
        if (prone) S.crawl(fp, outside);
        else if (kind === 'sneak' || kind === 'careful') S.sneak(fp, outside);
        else S.step(fp, kind, outside);
      }
    }
    // Schüsse: Feuerstöße, solange ein Bot auf ein Ziel hält (frames[].aim)
    const aim = u.frame.aim || {};
    for (const [sid, tg] of Object.entries(aim)) {
      if (tg == null) continue;
      const id = +sid, Wp = W(id), Wd = WEAPON[Wp] || WEAPON.assault_rifle;
      const s = st.shoot[id] || (st.shoot[id] = { next: 0 });
      if (t < s.next) continue;
      const n = fast ? 1 : Wd.burst[0] + Math.floor(Math.random() * (Wd.burst[1] - Wd.burst[0] + 1));
      const p = at(id); if (!p) continue;
      for (let i = 0; i < n; i++) S.shot(p, Wp, i * Wd.gap);
      s.next = t + (n * Wd.gap + Wd.pause + Math.random() * 0.3) * Math.max(1, u.speed * 0.5);
    }
  }

  return { update, setOn, setVolume, get on() { return on; }, get volume() { return vol; } };
}
