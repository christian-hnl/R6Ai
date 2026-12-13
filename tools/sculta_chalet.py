"""Baut das Map-Modell (gleicher Generator wie Blender-Blockout und 3D-Dashboard) mit Sculta.

Sculta (https://github.com/wrong-nebula/sculta, GPL-3.0) ist ein kleines, reines Rust-Programm für
3D-Modelle ohne GPU. Es wird hier nur als externes Werkzeug aufgerufen, nicht eingebunden.
Damit geht ohne Blender und ohne den PC:

- `.glb` der ganzen Map (glTF 2.0, Meter, PBR-Farben je Art, Hierarchie Etage/Art/Objekt),
  lädt direkt in three.js, Blender, Unity, Godot.
- Vorschaubilder (iso, oben, 4 Ansichten) in wenigen Millisekunden, auch in CI.
- Kein Teil steckt in einem anderen: jedes Teil wird an den wichtigeren Teilen abgeschnitten, die
  es durchdringt (Reihenfolge in r6sim/model.py), und danach wird jedes Paar nachgemessen.
- Prüfung: wasserdicht/manifold je Teil, und mit `--lint` der Kontaktgraph von Sculta.

Nutzung:
    cargo install --git https://github.com/wrong-nebula/sculta sculta-cli   # oder: npx -y sculta-3d
    python tools/sculta_chalet.py maps/chalet_approx.json --out build/chalet
      -> build/chalet.sculta, build/chalet.glb, Vorschauen build/chalet_{iso,top,quad,haus_so,haus_nw}.png
    python tools/sculta_chalet.py maps/chalet_approx.json --install
      -> zusätzlich maps/models/chalet_approx.glb und .json: das Standardmodell des 3D-Dashboards.
         Nach jeder Änderung an der Map oder am Generator neu ausführen (sonst zeichnet das Dashboard
         wieder die Quader, bis das Modell zur Map passt).
    Optional: --bevel 0.015 (Kantenfase wie im Blender-Lookdev), --lint, --no-trim, --sculta PFAD.

Koordinaten: Grundriss-y zeigt nach unten, im Modell wird y gespiegelt (wie Blender/arena.js),
Drehung (0, tilt, -rot) in der Reihenfolge Rz*Ry*Rx wie in Blender und three.js ('ZYX').
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from r6sim import model  # noqa: E402
from r6sim.blockout import build_boxes  # noqa: E402
from r6sim.model import SKIP, ident as _ident  # noqa: E402,F401

# Farbe (sRGB 0..1), Rauheit, Metall je Art. Angelehnt an tools/blender_lookdev.py / arena.js.
MATS = {
    "wall": ((0.86, 0.83, 0.77), 0.9, 0.0),        # Putz
    "wall_ext": ((0.55, 0.38, 0.24), 0.85, 0.0),   # Holzverkleidung außen
    "soft_wall": ((0.88, 0.47, 0.38), 0.9, 0.0),
    "floor": ((0.58, 0.44, 0.30), 0.8, 0.0),       # Dielen
    "hatch": ((0.95, 0.70, 0.15), 0.8, 0.0),
    "stairs": ((0.50, 0.36, 0.24), 0.8, 0.0),
    "step": ((0.45, 0.32, 0.20), 0.8, 0.0),
    "handrail": ((0.25, 0.18, 0.12), 0.7, 0.0),
    "railing": ((0.30, 0.22, 0.15), 0.7, 0.0),
    "ladder": ((0.55, 0.58, 0.62), 0.4, 0.8),
    "path": ((0.55, 0.53, 0.50), 0.95, 0.0),       # Kies/Beton
    "outside": ((0.60, 0.58, 0.55), 0.95, 0.0),
    "roof": ((0.30, 0.27, 0.25), 0.85, 0.0),       # Schindeln
    "terrain": ((0.90, 0.92, 0.95), 0.95, 0.0),    # Schnee
    "prop_low": ((0.35, 0.40, 0.48), 0.7, 0.1),
    "prop_high": ((0.25, 0.30, 0.38), 0.7, 0.1),
}

def _f(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".") if v else "0"


def mat_key(b: dict) -> str:
    k = b["kind"]
    if k == "wall" and b["props"].get("exterior"):
        return "wall_ext"
    return k if k in MATS else "prop_low"


def build_script(data: dict, bevel: float = 0.0, trim: bool = True, boxes: list | None = None,
                 drop: frozenset = frozenset(), flips: frozenset = frozenset()) -> tuple[str, dict]:
    """Sculta-Pipe-Skript für alle Quader der Map. Rückgabe (Skript, Statistik).
    trim: jedes Teil an den wichtigeren abschneiden, die es durchdringen (wichtige zuerst gebaut).
    drop: Namen von Teilen, die ganz in anderen verschwinden und deshalb wegfallen.
    flips: Paare (Teil, Schneider) als Indizes, bei denen umgekehrt geschnitten wird."""
    unrealized = []
    if boxes is None:
        boxes, unrealized = build_boxes(data)
    names = model.part_names(boxes)
    plan = model.trim_plan(boxes, flips) if trim else {}
    if trim:
        boxes = model.solid(boxes)
    out = [f"# Erzeugt von tools/sculta_chalet.py aus {data.get('name', 'Map')}. Nicht von Hand ändern."]
    used, n, cuts = set(), 0, 0
    for i in (model.build_order(boxes, plan) if trim else [i for i, nm in enumerate(names) if nm]):
        b, name = boxes[i], names[i]
        if name in drop:
            continue
        sx, sy, sz = b["size"]
        x, y, z = b["loc"]
        mk = mat_key(b)
        used.add(mk)
        rot = ""
        if b.get("rot") or b.get("tilt"):
            rot = f", rot=(0, {_f(math.degrees(b.get('tilt') or 0))}, {_f(-math.degrees(b.get('rot') or 0))})"
        line = f"{name} = box({_f(sx)}, {_f(sy)}, {_f(sz)}, at=({_f(x)}, {_f(-y)}, {_f(z)}){rot})"
        if bevel > 0 and min(sx, sy, sz) > 4 * bevel and b["kind"] in ("wall", "soft_wall", "floor", "roof", "step"):
            line += f" | bevel(all, {_f(bevel)})"
        for j in plan.get(i, ()):
            if names[j] not in drop:
                line += f" | cut({names[j]})"
                cuts += 1
        line += f" | mat(\"{mk}\", color=({', '.join(_f(c) for c in MATS[mk][0])}), " \
                f"roughness={_f(MATS[mk][1])}, metallic={_f(MATS[mk][2])})"
        line += f" | group(\"{_ident(b['coll'])}/{mk}\")"
        out.append(line)
        n += 1
    return "\n".join(out) + "\n", {"parts": n, "materials": sorted(used), "unrealized": len(unrealized),
                                    "house_bbox": house_bbox(boxes), "cuts": cuts,
                                    "trimmed": sum(1 for v in plan.values() if v)}


MEM_LIMIT = 4 << 30     # Sculta darf höchstens so viel Speicher belegen (ein entgleister Schnitt frisst sonst alles)


def _limit():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEM_LIMIT, MEM_LIMIT))
    except Exception:       # Windows: keine Grenze
        pass


def _eval_json(sculta: list[str], path: str, strict: bool = True) -> dict | None:
    """Sculta auswerten. None, wenn das Programm abstürzt (Speicher) statt ein Ergebnis zu melden."""
    p = subprocess.run(sculta + ["eval", "--strict" if strict else "--no-strict", "--scene", "--json", path],
                       capture_output=True, text=True, preexec_fn=_limit if os.name == "posix" else None)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return None


def _crash_line(sculta: list[str], script: str, path: str) -> str:
    """Name des Teils, bei dem Sculta abstürzt: kürzestes Anfangsstück des Skripts, das nicht mehr läuft."""
    lines = script.splitlines()
    lo, hi = 1, len(lines)          # lo Zeilen laufen, hi Zeilen stürzen ab
    while hi - lo > 1:
        mid = (lo + hi) // 2
        with open(path + ".part", "w", encoding="utf-8") as f:
            f.write("\n".join(lines[:mid]) + "\n")
        if _eval_json(sculta, path + ".part") is None:
            hi = mid
        else:
            lo = mid
    os.remove(path + ".part")
    return lines[hi - 1].split(" = ", 1)[0]


def build_trimmed(data: dict, boxes: list, sculta: list[str], path: str, bevel: float = 0.0) -> tuple[dict, dict]:
    """Skript ohne Durchdringungen schreiben und mit Sculta auswerten. Teile, von denen nach dem
    Abschneiden nichts bleibt (sie lagen ganz in wichtigeren), fallen weg. Schließt Sculta einen
    Schnitt nicht sauber (schräge Treppe gegen Geländezelle) oder stürzt daran ab, wird dieses Paar
    umgekehrt geschnitten.
    Rückgabe (Statistik, Auswertung von Sculta als dict mit den Teilen)."""
    names = model.part_names(boxes)
    index = {n: i for i, n in enumerate(names) if n}
    drop, flips, tried = set(), set(), set()
    for _ in range(400):
        script, stats = build_script(data, bevel, True, boxes, frozenset(drop), frozenset(flips))
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
        res = _eval_json(sculta, path)
        if res is not None and res.get("ok"):
            stats["dropped"] = sorted(drop)
            stats["flipped"] = sorted((names[a], names[b]) for a, b in flips)
            return stats, res
        if res is None:
            name, why, err = _crash_line(sculta, script, path), "crash", "Absturz (Speicher)"
        else:
            err = res.get("error", "")
            m = re.search(r"invariant violation on '([^']+)': (empty result|non-manifold result)", err)
            if not m:
                raise RuntimeError("sculta eval fehlgeschlagen:\n" + err[-3000:])
            name, why = m.group(1), m.group(2)
        i = index[name]
        if why == "empty result":
            if name in drop:
                raise RuntimeError("sculta eval fehlgeschlagen:\n" + err[-3000:])
            drop.add(name)
            continue
        # schräge Schneider zuerst umdrehen: an ihnen entstehen die fast deckungsgleichen Flächen
        plan = model.trim_plan(boxes, frozenset(flips))
        cands = [c for c in plan[i] if frozenset((i, c)) not in tried and names[c] not in drop]
        cands.sort(key=lambda c: not (boxes[c].get("rot") or boxes[c].get("tilt") or
                                      boxes[i].get("rot") or boxes[i].get("tilt")))
        if not cands:
            raise RuntimeError("sculta eval fehlgeschlagen (kein Ausweg mehr):\n" + err[-3000:])
        c = cands[0]
        tried.add(frozenset((i, c)))
        if (c, i) in flips:
            flips.discard((c, i))
        else:
            flips.add((i, c))
    raise RuntimeError("zu viele Versuche")


def verify(script_path: str, parts: dict, sculta: list[str], glb: str | None = None) -> dict:
    """Vollständige Nachmessung: für jedes Paar fertiger Teile, deren Hüllen sich überdecken, bildet
    Sculta die Schnittmenge. Rückgabe {"pairs": geprüfte Paare, "worst": größtes Schnittvolumen in m³,
    "hits": [(a, b, Volumen)] über der Toleranz, "sampled": Paare, die Sculta nicht auflösen konnte
    (sehr ungleiche Größen) und die deshalb mit Stichproben am fertigen GLB gemessen wurden}.
    (Sculta lint bricht bei 4096 Paaren ab und sagt nichts über den Rest.)"""
    bbs = {n: (tuple(p["bbox_min"]), tuple(p["bbox_max"])) for n, p in parts.items()}
    pairs = sorted(model._pairs(bbs))
    with open(script_path, encoding="utf-8") as f:
        script = f.read()
    base = script.count("\n")
    hits, worst, hard, film = [], 0.0, [], 0.0
    chunk = 2000
    for k0 in range(0, len(pairs), chunk):
        todo = pairs[k0:k0 + chunk]
        while True:
            lines = [f"chk{k} = {a} | intersect({b})" for k, (a, b) in enumerate(todo)]
            tmp = script_path + ".check"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(script + "\n".join(lines) + "\n")
            res = _eval_json(sculta, tmp, strict=False)
            if res is None:
                # Absturz an einem Paar: das kürzeste Stück der Prüfzeilen suchen, das nicht mehr läuft
                lo, hi = 0, len(lines)
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    with open(tmp, "w", encoding="utf-8") as f:
                        f.write(script + "\n".join(lines[:mid]) + "\n")
                    if _eval_json(sculta, tmp, strict=False) is None:
                        hi = mid
                    else:
                        lo = mid
                os.remove(tmp)
                hard.append(todo.pop(hi - 1))
                continue
            os.remove(tmp)
            if "parts" in res:      # "ok" ist hier falsch, sobald eine Schnittmenge leer ist (das ist das Ziel)
                break
            m = re.match(r"line (\d+): ", res.get("error", ""))
            k = int(m.group(1)) - base - 1 if m else -1
            if not 0 <= k < len(todo):
                raise RuntimeError("Nachmessung fehlgeschlagen:\n" + res.get("error", "")[-2000:])
            hard.append(todo.pop(k))        # Sculta löst dieses Paar nicht auf: unten mit Stichproben
        for k, (a, b) in enumerate(todo):
            part = res["parts"].get(f"chk{k}", {})
            v = part.get("volume", 0.0)
            thick = 2 * v / part["surface_area"] if part.get("surface_area") else 0.0    # mittlere Dicke
            if v > VOL_TOL and thick <= THICK_TOL:
                film = max(film, thick)     # hauchdünner Rest an einer Berührfläche (Rundung des Kerns)
                continue
            worst = max(worst, v)
            if v > VOL_TOL:
                hits.append((a, b, v))
    if hard and glb:
        meshes = model.read_glb(glb)
        for a, b in hard:
            v = model.overlap_sampled(meshes[a], meshes[b])
            worst = max(worst, v)
            if v > VOL_TOL:
                hits.append((a, b, v))
    return {"pairs": len(pairs), "worst": worst, "hits": hits, "sampled": len(hard), "film": film}


VOL_TOL = 1e-6      # m³ (1 cm³): darunter ist es Rundung an einer Berührfläche
THICK_TOL = 5e-4    # m: im Mittel dünner als ein halber Millimeter ist ein Film an der Berührfläche (Rundung
                    # beim Schneiden), kein Ineinanderstecken


HOUSE_COLLS = {"Keller", "EG", "OG", "Dach", "Destructible", "Objekte"}


def house_bbox(boxes: list[dict]) -> tuple[list[float], list[float]]:
    """Umriss nur des Hauses (ohne Gelände) in Modellkoordinaten (y gespiegelt)."""
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for b in boxes:
        if b["coll"] not in HOUSE_COLLS or b["kind"] in SKIP:
            continue
        x, y, z = b["loc"]
        r = [s / 2 for s in b["size"]]
        for i, c in enumerate((x, -y, z)):
            lo[i] = min(lo[i], c - max(r[:2]) if i < 2 else c - r[2])
            hi[i] = max(hi[i], c + max(r[:2]) if i < 2 else c + r[2])
    return lo, hi


def house_cameras(bbox, size: int = 1024) -> dict[str, dict]:
    """Prüf-Kameras wie im Blender-Lookdev (CAM_Aussen_SO / _NW): Perspektive schräg von oben aufs Haus."""
    lo, hi = bbox
    c = [(a + b) / 2 for a, b in zip(lo, hi)]
    r = max(hi[0] - lo[0], hi[1] - lo[1]) * 0.5
    d = r * 2.1
    cams = {}
    # Grundriss-Süden = Modell -y, Osten = +x
    for name, (dx, dy) in {"so": (1, -1), "nw": (-1, 1)}.items():
        eye = [c[0] + dx * d * 0.7, c[1] + dy * d * 0.7, c[2] + d * 0.75]
        cams[name] = {"eye": eye, "target": c, "up": [0, 0, 1], "width": size, "height": size * 3 // 4,
                      "fov_y_degrees": 40}
    return cams


def find_sculta(explicit: str | None = None) -> list[str] | None:
    if explicit:
        return [explicit]
    if os.environ.get("SCULTA_BIN"):
        return [os.environ["SCULTA_BIN"]]
    if shutil.which("sculta"):
        return [shutil.which("sculta")]
    if shutil.which("npx"):
        return [shutil.which("npx"), "-y", "sculta-3d"]
    return None


def run(script_path: str, out: str, sculta: list[str], lint: bool = False, size: int = 1024,
        cams: dict | None = None, cam_script: str | None = None) -> dict:
    res = {"images": []}
    cmd = sculta + ["eval", "--strict", "--scene", "--out", out + ".glb", "--render", out + "_iso.png",
                    "--view", "iso", "--size", str(size), script_path]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("sculta eval fehlgeschlagen:\n" + (p.stderr or p.stdout)[-3000:])
    head = p.stdout.splitlines()[0] if p.stdout else ""
    res["eval"] = head
    res["not_watertight"] = sum(1 for ln in p.stdout.splitlines() if ln.startswith("- ") and "WT=ok" not in ln)
    for view in ("top", "quad"):
        subprocess.run(sculta + ["render", "--scene", "--view", view, "--size", str(size), "--out", f"{out}_{view}.png", script_path],
                       capture_output=True, text=True, check=True)
        res["images"].append(f"{out}_{view}.png")
    for name, cam in (cams or {}).items():
        cam_path = f"{out}_cam_{name}.json"
        with open(cam_path, "w", encoding="utf-8") as f:
            json.dump(cam, f)
        # (cam_script: Sculta zeichnet Teile, an denen geschnitten wurde, in dieser Ansicht durchsichtig;
        # die Hausbilder kommen deshalb aus den gleich aussehenden unbeschnittenen Quadern)
        p = subprocess.run(sculta + ["render", "--scene", "--camera", cam_path, "--out", f"{out}_haus_{name}.png",
                                     cam_script or script_path], capture_output=True, text=True)
        os.remove(cam_path)
        if p.returncode == 0:   # --camera gibt es nur im nativen Programm, nicht in der npm-Version
            res["images"].append(f"{out}_haus_{name}.png")
    if lint:
        p = subprocess.run(sculta + ["lint", "--json", script_path], capture_output=True, text=True)
        res["lint"] = p.stdout
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("map", nargs="?", default="maps/chalet_approx.json")
    ap.add_argument("--out", default=None, help="Pfad ohne Endung (Standard: build/<Map>)")
    ap.add_argument("--bevel", type=float, default=0.0)
    ap.add_argument("--lint", action="store_true")
    ap.add_argument("--no-trim", action="store_true", help="Quader unbeschnitten lassen (wie der Blender-Blockout)")
    ap.add_argument("--install", action="store_true",
                    help="Modell als Standardmodell der Map ablegen (maps/models/<Map>.glb und .json)")
    ap.add_argument("--sculta", default=None)
    ap.add_argument("--size", type=int, default=1024, help="Bildgröße der Vorschauen in Pixeln")
    ap.add_argument("--script-only", action="store_true", help="nur .sculta schreiben, Sculta nicht starten")
    a = ap.parse_args(argv)
    stem = os.path.splitext(os.path.basename(a.map))[0]
    out = a.out or os.path.join("build", stem.replace("_approx", ""))
    data, boxes = model.map_boxes(a.map)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    sculta = find_sculta(a.sculta)
    trim = not a.no_trim
    if a.install and (not trim or a.bevel > 0):
        print("--install geht nur mit dem beschnittenen Modell ohne Fase.")
        return 2
    if a.script_only or not sculta or not trim:
        script, stats = build_script(data, a.bevel, trim, boxes)
        with open(out + ".sculta", "w", encoding="utf-8") as f:
            f.write(script)
        parts = None
    else:
        stats, ev = build_trimmed(data, boxes, sculta, out + ".sculta", a.bevel)
        parts = ev["parts"]
    print(f"{out}.sculta: {stats['parts']} Teile, {stats['cuts']} Schnitte an {stats['trimmed']} Teilen, "
          f"Materialien {', '.join(stats['materials'])}")
    if a.script_only:
        return 0
    if not sculta:
        print("Sculta nicht gefunden (SCULTA_BIN, sculta im PATH oder npx). Nur das Skript wurde geschrieben.")
        return 1
    cam_script = None
    if parts is not None:
        cam_script = out + "_quader.sculta"
        with open(cam_script, "w", encoding="utf-8") as f:
            f.write(build_script(data, a.bevel, False, boxes)[0])
    res = run(out + ".sculta", out, sculta, a.lint, a.size, house_cameras(stats["house_bbox"], a.size), cam_script)
    if cam_script:
        os.remove(cam_script)
    print(res["eval"])
    print(f"nicht wasserdicht: {res['not_watertight']}")
    check = None
    if parts is not None:
        if stats["dropped"]:
            print(f"ganz verdeckt und weggelassen: {', '.join(stats['dropped'])}")
        if stats["flipped"]:
            print("umgekehrt geschnitten: " + ", ".join(f"{b} an {a}" for a, b in stats["flipped"]))
        check = verify(out + ".sculta", parts, sculta, out + ".glb")
        print(f"Nachmessung: {check['pairs']} Paare mit überdeckten Hüllen ({check['sampled']} davon per "
              f"Stichprobe), größtes Schnittvolumen {check['worst'] * 1e6:.3f} cm³, dickster Film an einer "
              f"Berührfläche {check['film'] * 1000:.3f} mm, über der Toleranz: {len(check['hits'])}")
        for h in check["hits"][:20]:
            print(f"  {h[0]} / {h[1]}: {h[2] * 1e6:.1f} cm³")
    if a.lint:
        with open(out + "_lint.json", "w", encoding="utf-8") as f:
            f.write(res["lint"])
        print(f"Lint: {out}_lint.json")
    print(f"Fertig: {out}.glb, {out}_iso.png, " + ", ".join(res["images"]))
    if a.install:
        if res["not_watertight"] or check is None or check["hits"]:
            print("Nicht abgelegt: das Modell ist nicht sauber (siehe oben).")
            return 3
        glb, meta_path = model.model_paths(a.map)
        os.makedirs(os.path.dirname(glb), exist_ok=True)
        shutil.copyfile(out + ".glb", glb)
        ver = subprocess.run(sculta + ["--version"], capture_output=True, text=True).stdout.strip()
        meta = {"map": os.path.basename(a.map), "hash": model.boxes_hash(boxes), "sculta": ver,
                "parts": stats["parts"], "trimmed": stats["trimmed"], "cuts": stats["cuts"],
                "dropped": stats["dropped"], "flipped": stats["flipped"], "checked_pairs": check["pairs"], "sampled_pairs": check["sampled"],
                "worst_overlap_cm3": round(check["worst"] * 1e6, 4), "contact_film_mm": round(check["film"] * 1000, 4), "not_watertight": res["not_watertight"]}
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"Standardmodell: {glb} ({os.path.getsize(glb) // 1024} KB), {meta_path}")
    return 0 if not (check and check["hits"]) else 3


if __name__ == "__main__":
    sys.exit(main())
