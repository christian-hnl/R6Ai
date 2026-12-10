"""Baut das Map-Modell (gleicher Generator wie Blender-Blockout und 3D-Dashboard) mit Sculta.

Sculta (https://github.com/wrong-nebula/sculta, GPL-3.0) ist ein kleines, reines Rust-Programm für
3D-Modelle ohne GPU. Es wird hier nur als externes Werkzeug aufgerufen, nicht eingebunden.
Damit geht ohne Blender und ohne den PC:

- `.glb` der ganzen Map (glTF 2.0, Meter, PBR-Farben je Art, Hierarchie Etage/Art/Objekt),
  lädt direkt in three.js, Blender, Unity, Godot.
- Vorschaubilder (iso, oben, 4 Ansichten) in wenigen Millisekunden, auch in CI.
- Prüfung: wasserdicht/manifold je Quader, und mit `--lint` der Kontaktgraph
  (welche Teile sich durchdringen statt nur zu berühren).

Nutzung:
    cargo install --git https://github.com/wrong-nebula/sculta sculta-cli   # oder: npx -y sculta-3d
    python tools/sculta_chalet.py maps/chalet_approx.json --out build/chalet
      -> build/chalet.sculta, build/chalet.glb, Vorschauen build/chalet_{iso,top,quad,haus_so,haus_nw}.png
    Optional: --bevel 0.015 (Kantenfase wie im Blender-Lookdev), --lint, --sculta PFAD.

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
from r6sim.blockout import build_boxes  # noqa: E402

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
SKIP = {"opening"}   # nur Marker für Öffnungen, keine Geometrie
_ASCII = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def _ident(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]", "_", s.translate(_ASCII))
    return s if s and not s[0].isdigit() else "p_" + s


def _f(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".") if v else "0"


def mat_key(b: dict) -> str:
    k = b["kind"]
    if k == "wall" and b["props"].get("exterior"):
        return "wall_ext"
    return k if k in MATS else "prop_low"


def build_script(data: dict, bevel: float = 0.0) -> tuple[str, dict]:
    """Sculta-Pipe-Skript für alle Quader der Map. Rückgabe (Skript, Statistik)."""
    boxes, unrealized = build_boxes(data)
    out = [f"# Erzeugt von tools/sculta_chalet.py aus {data.get('name', 'Map')}. Nicht von Hand ändern."]
    used, names, n = set(), set(), 0
    for b in boxes:
        if b["kind"] in SKIP:
            continue
        sx, sy, sz = b["size"]
        if min(sx, sy, sz) <= 1e-6:
            continue
        x, y, z = b["loc"]
        name = _ident(b["name"])
        while name in names:
            name += "_"
        names.add(name)
        mk = mat_key(b)
        used.add(mk)
        rot = ""
        if b.get("rot") or b.get("tilt"):
            rot = f", rot=(0, {_f(math.degrees(b.get('tilt') or 0))}, {_f(-math.degrees(b.get('rot') or 0))})"
        line = f"{name} = box({_f(sx)}, {_f(sy)}, {_f(sz)}, at=({_f(x)}, {_f(-y)}, {_f(z)}){rot})"
        if bevel > 0 and min(sx, sy, sz) > 4 * bevel and b["kind"] in ("wall", "soft_wall", "floor", "roof", "step"):
            line += f" | bevel(all, {_f(bevel)})"
        line += f" | mat(\"{mk}\", color=({', '.join(_f(c) for c in MATS[mk][0])}), " \
                f"roughness={_f(MATS[mk][1])}, metallic={_f(MATS[mk][2])})"
        line += f" | group(\"{_ident(b['coll'])}/{mk}\")"
        out.append(line)
        n += 1
    return "\n".join(out) + "\n", {"parts": n, "materials": sorted(used), "unrealized": len(unrealized),
                                    "house_bbox": house_bbox(boxes)}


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
        cams: dict | None = None) -> dict:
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
        p = subprocess.run(sculta + ["render", "--scene", "--camera", cam_path, "--out", f"{out}_haus_{name}.png",
                                     script_path], capture_output=True, text=True)
        os.remove(cam_path)
        if p.returncode == 0:   # --camera gibt es nur im nativen Programm, nicht in der npm-Version
            res["images"].append(f"{out}_haus_{name}.png")
    if lint:
        p = subprocess.run(sculta + ["lint", "--json", script_path], capture_output=True, text=True)
        res["lint"] = p.stdout[-200000:]
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("map", nargs="?", default="maps/chalet_approx.json")
    ap.add_argument("--out", default="build/chalet", help="Pfad ohne Endung")
    ap.add_argument("--bevel", type=float, default=0.0)
    ap.add_argument("--lint", action="store_true")
    ap.add_argument("--sculta", default=None)
    ap.add_argument("--size", type=int, default=1024, help="Bildgröße der Vorschauen in Pixeln")
    ap.add_argument("--script-only", action="store_true", help="nur .sculta schreiben, Sculta nicht starten")
    a = ap.parse_args(argv)
    with open(a.map, encoding="utf-8") as f:
        data = json.load(f)
    script, stats = build_script(data, a.bevel)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out + ".sculta", "w", encoding="utf-8") as f:
        f.write(script)
    print(f"{a.out}.sculta: {stats['parts']} Teile, Materialien {', '.join(stats['materials'])}")
    if a.script_only:
        return 0
    sculta = find_sculta(a.sculta)
    if not sculta:
        print("Sculta nicht gefunden (SCULTA_BIN, sculta im PATH oder npx). Nur das Skript wurde geschrieben.")
        return 1
    res = run(a.out + ".sculta", a.out, sculta, a.lint, a.size, house_cameras(stats["house_bbox"], a.size))
    print(res["eval"])
    print(f"nicht wasserdicht: {res['not_watertight']}")
    if a.lint:
        with open(a.out + "_lint.json", "w", encoding="utf-8") as f:
            f.write(res["lint"])
        print(f"Lint: {a.out}_lint.json")
    print(f"Fertig: {a.out}.glb, {a.out}_iso.png, " + ", ".join(res["images"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
