"""Das 3D-Modell einer Map ohne Durchdringungen (gebaut mit Sculta, geladen ohne Sculta).

Der Generator (r6sim/blockout.py) liefert Quader, die sich an den Stößen überlappen: Wände stehen
im Boden, Ecken doppelt, Stufen auf der Laufplatte. Für das Standardmodell schneidet Sculta
(tools/sculta_chalet.py) jedes Teil an allen wichtigeren Teilen ab, die es durchdringt. Was übrig
bleibt, berührt sich nur noch. Das Ergebnis liegt als GLB neben der Map (maps/models/<Map>.glb,
dazu <Map>.json mit Prüfsumme und Prüfergebnis) und wird hier mit reinem Python gelesen: das
Dashboard braucht dafür weder Sculta noch einen GLB-Lader.

Reihenfolge (PRIORITY): Böden und Decken bleiben ganz, dann Wände, weiche Wände, Treppen, Geländer,
Möbel, Wege, Gelände. Ein Teil wird nur von wichtigeren beschnitten (bei gleichem Rang vom früheren).
So bleibt der Boden unter einer weggesprengten Wand geschlossen.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct

from .blockout import build_boxes

SKIP = {"opening"}      # nur Marker für Öffnungen, keine Geometrie
PRIORITY = {"floor": 100, "roof": 90, "hatch": 85, "wall": 80, "soft_wall": 70, "step": 65, "stairs": 60,
            "ladder": 55, "handrail": 50, "railing": 50, "prop_high": 40, "prop_low": 40, "path": 30,
            "outside": 20, "terrain": 10}
EPS = 1e-4              # tiefer als das zählt als Durchdringung (m)
_ASCII = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def estimate_sizes(data: dict):
    """Maps ohne Raumgrößen (z. B. Lagerhaus) bekommen geschätzte Rechtecke."""
    rooms = data["rooms"]
    for r in rooms:
        if "w" in r and "d" in r:
            continue
        near = [math.hypot(o["x"] - r["x"], o["y"] - r["y"]) for o in rooms
                if o is not r and o["floor"] == r["floor"]]
        size = min(max(min(near, default=10) * 0.9, 5.0), 16.0)
        r["w"] = r["d"] = size


def map_boxes(path: str) -> tuple[dict, list]:
    """Map laden und ihre Quader bauen, so wie sie Dashboard, Sculta-Modell und Tests sehen."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    estimate_sizes(data)
    return data, build_boxes(data)[0]


def solid(boxes: list) -> list:
    """Die Quader so, wie sie ins Modell gehen: Geländestücke ohne ihre 1 cm Überlappung (die gibt es
    nur gegen durchblitzende Stoßkanten beim Zeichnen einzelner Quader). Gleiche Reihenfolge."""
    out = []
    for b in boxes:
        lap = b["props"].get("lap")
        if lap:
            b = dict(b, size=[b["size"][0] - lap, b["size"][1] - lap, b["size"][2]])
        out.append(b)
    return out


def model_paths(map_path: str) -> tuple[str, str]:
    """(GLB, Begleitdatei) des Modells zu einer Map-Datei."""
    base = os.path.join(os.path.dirname(os.path.abspath(map_path)), "models",
                        os.path.splitext(os.path.basename(map_path))[0])
    return base + ".glb", base + ".json"


def ident(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]", "_", s.translate(_ASCII))
    return s if s and not s[0].isdigit() else "p_" + s


def part_names(boxes: list) -> list:
    """Name jedes Quaders im Modell (eindeutig, nur ASCII), None für Marker und leere Quader."""
    out, used = [], set()
    for b in boxes:
        if b["kind"] in SKIP or min(b["size"]) <= 1e-6:
            out.append(None)
            continue
        n = ident(b["name"])
        while n in used:
            n += "_"
        used.add(n)
        out.append(n)
    return out


def boxes_hash(boxes: list) -> str:
    """Prüfsumme der Quader: passt das gespeicherte Modell noch zur Map und zum Generator?"""
    h = hashlib.sha1()
    for b in boxes:
        vals = list(b["loc"]) + list(b["size"]) + [b.get("rot") or 0.0, b.get("tilt") or 0.0]
        h.update((b["name"] + "|" + b["kind"] + "|" + ",".join(f"{v:.4f}" for v in vals) + "\n").encode())
    return h.hexdigest()


# ------------------------------------------------------------------ Quader im Raum
def frame(b: dict) -> tuple:
    """Mitte und Achsen eines Quaders in Modellkoordinaten (y gespiegelt, Drehung Rz(-rot) * Ry(tilt)
    wie in Blender und arena.js)."""
    a, t = -(b.get("rot") or 0.0), b.get("tilt") or 0.0
    ca, sa, ct, st = math.cos(a), math.sin(a), math.cos(t), math.sin(t)
    axes = ((ca * ct, sa * ct, -st), (-sa, ca, 0.0), (ca * st, sa * st, ct))
    return (b["loc"][0], -b["loc"][1], b["loc"][2]), axes


def _aabb(b: dict) -> tuple:
    c, ax = frame(b)
    h = [s / 2 for s in b["size"]]
    r = [sum(abs(ax[k][i]) * h[k] for k in range(3)) for i in range(3)]
    return tuple(c[i] - r[i] for i in range(3)), tuple(c[i] + r[i] for i in range(3))


def depth(a: dict, b: dict) -> float:
    """Wie tief stecken zwei Quader ineinander (kleinste Überdeckung über alle Trennachsen, m)?
    0 oder weniger: sie berühren sich höchstens."""
    (ca, aa), (cb, ab) = frame(a), frame(b)
    ha, hb = [s / 2 for s in a["size"]], [s / 2 for s in b["size"]]
    d = [cb[i] - ca[i] for i in range(3)]
    axes = list(aa) + list(ab)
    for u in aa:
        for v in ab:
            c = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            n = math.sqrt(c[0] ** 2 + c[1] ** 2 + c[2] ** 2)
            if n > 1e-6:
                axes.append((c[0] / n, c[1] / n, c[2] / n))
    best = math.inf
    for n in axes:
        ra = sum(abs(n[0] * u[0] + n[1] * u[1] + n[2] * u[2]) * h for u, h in zip(aa, ha))
        rb = sum(abs(n[0] * u[0] + n[1] * u[1] + n[2] * u[2]) * h for u, h in zip(ab, hb))
        best = min(best, ra + rb - abs(d[0] * n[0] + d[1] * n[1] + d[2] * n[2]))
        if best <= 0:
            return best
    return best


def _pairs(bbs: dict, eps: float = EPS):
    """Alle Paare, deren achsparallele Hüllen sich um mehr als eps überdecken (Sweep entlang x)."""
    order = sorted(bbs, key=lambda i: bbs[i][0][0])
    active = []
    for i in order:
        lo, hi = bbs[i]
        active = [j for j in active if bbs[j][1][0] - lo[0] > eps]
        for j in active:
            lj, hj = bbs[j]
            if min(hi[1], hj[1]) - max(lo[1], lj[1]) > eps and min(hi[2], hj[2]) - max(lo[2], lj[2]) > eps:
                yield (j, i) if j < i else (i, j)
        active.append(i)


def trim_plan(boxes: list, flips=frozenset()) -> dict:
    """Für jeden Quader (Index) die Quader, an denen er abgeschnitten wird: die wichtigeren, die ihn
    durchdringen. Rückgabe {Index: [Indizes der Schneider]}, nur für Teile des Modells.
    flips: Paare (Teil, Schneider), bei denen ausnahmsweise umgekehrt geschnitten wird (wenn Sculta
    den Schnitt in der üblichen Richtung nicht sauber schließen kann)."""
    names = part_names(boxes)
    boxes = solid(boxes)
    idx = [i for i, n in enumerate(names) if n]
    rank = {i: (-PRIORITY.get(boxes[i]["kind"], 40), i) for i in idx}
    plan = {i: [] for i in idx}
    for i, j in _pairs({i: _aabb(boxes[i]) for i in idx}):
        if depth(boxes[i], boxes[j]) > EPS:
            lo, hi = (i, j) if rank[i] > rank[j] else (j, i)
            if (lo, hi) in flips:
                lo, hi = hi, lo
            plan[lo].append(hi)
    return plan


def build_order(boxes: list, plan: dict) -> list:
    """Indizes der Modellteile in Baureihenfolge: jedes Teil nach allen, an denen es abgeschnitten wird,
    sonst wichtige zuerst."""
    import heapq
    rank = {i: (-PRIORITY.get(boxes[i]["kind"], 40), i) for i in plan}
    waiting = {i: len(set(c)) for i, c in plan.items()}
    users = {i: [] for i in plan}
    for i, cs in plan.items():
        for c in set(cs):
            users[c].append(i)
    heap = [(rank[i], i) for i, n in waiting.items() if n == 0]
    heapq.heapify(heap)
    out = []
    while heap:
        _, i = heapq.heappop(heap)
        out.append(i)
        for u in users[i]:
            waiting[u] -= 1
            if waiting[u] == 0:
                heapq.heappush(heap, (rank[u], u))
    if len(out) != len(plan):
        raise ValueError("Schnittplan hat einen Kreis")
    return out


# ------------------------------------------------------------------ GLB lesen
_COMP = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
_NUM = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _node_matrix(n: dict):
    if "matrix" in n:
        m = n["matrix"]
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    tx, ty, tz = n.get("translation", (0, 0, 0))
    x, y, z, w = n.get("rotation", (0, 0, 0, 1))
    sx, sy, sz = n.get("scale", (1, 1, 1))
    r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[r[0][0] * sx, r[0][1] * sy, r[0][2] * sz, tx], [r[1][0] * sx, r[1][1] * sy, r[1][2] * sz, ty],
            [r[2][0] * sx, r[2][1] * sy, r[2][2] * sz, tz], [0, 0, 0, 1]]


def read_glb(path: str) -> dict:
    """Teile eines GLB als {Name: (Punkte, Dreiecke)}: Punkte in Modellkoordinaten (z nach oben, wie
    die Quader; glTF selbst hat y oben), Dreiecke als Indextripel."""
    with open(path, "rb") as f:
        raw = f.read()
    magic, _, total = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF":
        raise ValueError("kein GLB: " + path)
    off, doc, blob = 12, None, b""
    while off < min(total, len(raw)):
        ln, kind = struct.unpack_from("<I4s", raw, off)
        chunk = raw[off + 8: off + 8 + ln]
        if kind == b"JSON":
            doc = json.loads(chunk.decode("utf-8"))
        elif kind.startswith(b"BIN"):
            blob = chunk
        off += 8 + ln + (-ln % 4)

    def acc(i):
        a = doc["accessors"][i]
        bv = doc["bufferViews"][a["bufferView"]]
        n, fmt = _NUM[a["type"]], _COMP[a["componentType"]]
        size = struct.calcsize(fmt) * n
        start, stride = bv.get("byteOffset", 0) + a.get("byteOffset", 0), bv.get("byteStride") or size
        return [struct.unpack_from("<" + fmt * n, blob, start + k * stride) for k in range(a["count"])]

    out = {}

    def walk(ni, parent):
        n = doc["nodes"][ni]
        m = _mat_mul(parent, _node_matrix(n))
        if "mesh" in n:
            pts, tris = [], []
            for prim in doc["meshes"][n["mesh"]]["primitives"]:
                if prim.get("mode", 4) != 4:
                    continue
                base = len(pts)
                for x, y, z in acc(prim["attributes"]["POSITION"]):
                    wx = m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3]
                    wy = m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3]
                    wz = m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3]
                    pts.append((wx, -wz, wy))        # glTF (y oben) -> Modell (z oben)
                ind = [v[0] for v in acc(prim["indices"])] if "indices" in prim else list(range(len(pts) - base))
                tris += [(base + ind[k], base + ind[k + 1], base + ind[k + 2]) for k in range(0, len(ind) - 2, 3)]
            name = n.get("name") or doc["meshes"][n["mesh"]].get("name") or f"node{ni}"
            out[name] = (pts, tris)
        for c in n.get("children", ()):
            walk(c, m)

    eye = [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]
    scene = doc["scenes"][doc.get("scene", 0)]
    for ni in scene["nodes"]:
        walk(ni, eye)
    return out


def mesh_volume(pts, tris) -> float:
    """Volumen eines geschlossenen Dreiecksnetzes."""
    v = 0.0
    for a, b, c in tris:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = pts[a], pts[b], pts[c]
        v += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return abs(v) / 6.0


def _inside(pts, tris, p) -> bool:
    """Liegt p im geschlossenen Netz? Strahl nach +x, Treffer zählen."""
    n = 0
    px, py, pz = p
    for a, b, c in tris:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = pts[a], pts[b], pts[c]
        if (ay > py and by > py and cy > py) or (ay < py and by < py and cy < py) \
                or (az > pz and bz > pz and cz > pz) or (az < pz and bz < pz and cz < pz):
            continue
        # Dreieck in der yz-Ebene: liegt (py, pz) darin, und wo schneidet der Strahl?
        d = (by - ay) * (cz - az) - (cy - ay) * (bz - az)
        if abs(d) < 1e-12:
            continue
        u = ((py - ay) * (cz - az) - (cy - ay) * (pz - az)) / d
        v = ((by - ay) * (pz - az) - (py - ay) * (bz - az)) / d
        if u < 0 or v < 0 or u + v > 1:
            continue
        if ax + u * (bx - ax) + v * (cx - ax) > px:
            n += 1
    return n % 2 == 1


def overlap_sampled(a, b, n: int = 12) -> float:
    """Schnittvolumen zweier geschlossener Netze (Punkte, Dreiecke) aus Stichproben: ein Gitter von
    n³ Punkten im gemeinsamen Teil ihrer Hüllen, leicht aus den Achsen gerückt. Für die wenigen Paare,
    die Sculta wegen sehr ungleicher Größen nicht selbst schneiden kann."""
    lo = [max(min(p[i] for p in a[0]), min(p[i] for p in b[0])) for i in range(3)]
    hi = [min(max(p[i] for p in a[0]), max(p[i] for p in b[0])) for i in range(3)]
    if any(h - l <= 0 for l, h in zip(lo, hi)):
        return 0.0
    hit = 0
    for i in range(n):
        for j in range(n):
            for k in range(n):
                p = (lo[0] + (hi[0] - lo[0]) * (i + 0.5137) / n, lo[1] + (hi[1] - lo[1]) * (j + 0.4871) / n,
                     lo[2] + (hi[2] - lo[2]) * (k + 0.5063) / n)
                if _inside(a[0], a[1], p) and _inside(b[0], b[1], p):
                    hit += 1
    return hit / n ** 3 * (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])


def to_local(b: dict, pts) -> list:
    """Punkte aus Modellkoordinaten in das eigene System des Quaders (Mitte im Ursprung, ungedreht)."""
    c, ax = frame(b)
    return [tuple(sum((p[i] - c[i]) * u[i] for i in range(3)) for u in ax) for p in pts]


def load(map_path: str, boxes: list) -> dict | None:
    """Gespeichertes Modell zu diesen Quadern: {"meta": ..., "parts": {Index: (Punkte lokal, Dreiecke)},
    "gone": [Indizes ganz verdeckter Teile]}. Nur Teile, die nicht mehr der volle Quader sind.
    None, wenn es kein Modell gibt oder es nicht mehr zur Map passt (dann zeichnet das Dashboard
    die Quader selbst)."""
    glb, meta_path = model_paths(map_path)
    if not (os.path.exists(glb) and os.path.exists(meta_path)):
        return None
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    if meta.get("hash") != boxes_hash(boxes):
        return None
    meshes = read_glb(glb)
    names = part_names(boxes)
    boxes = solid(boxes)
    parts, gone = {}, []
    for i, n in enumerate(names):
        if n is None:
            continue
        if n not in meshes:
            gone.append(i)
            continue
        pts, tris = meshes[n]
        b = boxes[i]
        full = b["size"][0] * b["size"][1] * b["size"][2]
        corners = {(round(p[0], 3), round(p[1], 3), round(p[2], 3)) for p in pts}
        if len(corners) == 8 and abs(mesh_volume(pts, tris) - full) <= 1e-4 * full:
            continue        # unbeschnitten: der Quader selbst
        parts[i] = (to_local(b, pts), tris)
    return {"meta": meta, "parts": parts, "gone": gone}
