"""Sculta-Modell der Map: Skript passt zu den Blockout-Quadern, kein Teil steckt in einem anderen, das
gespeicherte Standardmodell (maps/models/) passt zur Map; mit Sculta (falls installiert) echter Neubau."""
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from sculta_chalet import SKIP, build_script, build_trimmed, find_sculta, house_bbox, house_cameras, verify  # noqa: E402

from r6sim import model  # noqa: E402
from r6sim.blockout import build_boxes  # noqa: E402

MAP = os.path.join(ROOT, "maps", "chalet_approx.json")
with open(MAP, encoding="utf-8") as _f:
    DATA = json.load(_f)
BOXES = [b for b in build_boxes(DATA)[0] if b["kind"] not in SKIP and min(b["size"]) > 1e-6]
SCRIPT, STATS = build_script(DATA, trim=False)       # die Quader selbst, in ihrer Reihenfolge
LINES = [ln for ln in SCRIPT.splitlines() if ln and not ln.startswith("#")]
HAVE_SCULTA = bool(os.environ.get("SCULTA_BIN") or shutil.which("sculta"))
LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*) = box\(([^,]+), ([^,]+), ([^,]+), at=\(([^,]+), ([^,]+), ([^)]+)\)"
                     r"(?:, rot=\(0, ([^,]+), ([^)]+)\))?\)")


def test_one_part_per_box_with_unique_names():
    assert STATS["parts"] == len(BOXES) == len(LINES)
    names = [ln.split(" = ", 1)[0] for ln in LINES]
    assert len(set(names)) == len(names)
    assert all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n) for n in names)
    assert "wall_ext" in STATS["materials"] and "terrain" in STATS["materials"]


def test_transform_matches_blender_and_arena():
    """y gespiegelt, Drehung (0, tilt, -rot) in Grad wie Blender (XYZ) und arena.js ('ZYX')."""
    for b, ln in zip(BOXES, LINES):
        m = LINE_RE.match(ln)
        assert m, ln
        size = [float(v) for v in m.group(2, 3, 4)]
        at = [float(v) for v in m.group(5, 6, 7)]
        assert size == pytest.approx(b["size"], abs=1e-3)
        assert at == pytest.approx([b["loc"][0], -b["loc"][1], b["loc"][2]], abs=1e-3)
        if b.get("rot") or b.get("tilt"):
            assert float(m.group(8)) == pytest.approx(math.degrees(b["tilt"]), abs=1e-3)
            assert float(m.group(9)) == pytest.approx(-math.degrees(b["rot"]), abs=1e-3)
        else:
            assert m.group(8) is None


def test_house_cameras_look_at_house():
    lo, hi = house_bbox(build_boxes(DATA)[0])
    assert all(h > l for l, h in zip(lo, hi))
    assert hi[0] - lo[0] < 80 and hi[1] - lo[1] < 80   # nur das Haus, nicht das ganze Gelände
    for cam in house_cameras((lo, hi)).values():
        assert cam["eye"][2] > hi[2] and 0 < cam["fov_y_degrees"] < 180


def _glb_json(path):
    with open(path, "rb") as f:
        head = f.read(20)
        assert head[:4] == b"glTF"
        n = struct.unpack("<I", head[12:16])[0]
        return json.loads(f.read(n))


def test_trim_plan_covers_every_overlap_and_builds_cutters_first():
    """Jedes Paar Quader, das ineinander steckt, wird geschnitten (das unwichtigere am wichtigeren),
    und im Skript steht jeder Schneider vor dem Teil, das an ihm abgeschnitten wird."""
    boxes = build_boxes(DATA)[0]
    plan = model.trim_plan(boxes)
    solid = model.solid(boxes)
    names = model.part_names(boxes)
    cut = {frozenset((i, j)) for i, cs in plan.items() for j in cs}
    assert len(cut) > 1000
    for pair in cut:
        i, j = tuple(pair)
        assert model.depth(solid[i], solid[j]) > model.EPS
    # Böden bleiben ganz (der Boden unter einer weggesprengten Wand hat keinen Schlitz), Gelände weicht allem
    assert not any(plan[i] for i in plan if boxes[i]["kind"] == "floor" and not boxes[i]["props"].get("landing"))
    assert all(model.PRIORITY[boxes[j]["kind"]] >= model.PRIORITY[boxes[i]["kind"]] for i, cs in plan.items() for j in cs)
    # Stichprobe über alle Paare: was nicht im Plan steht, berührt sich höchstens
    idx = [i for i, n in enumerate(names) if n]
    bbs = {i: model._aabb(solid[i]) for i in idx}
    for i, j in model._pairs(bbs):
        if frozenset((i, j)) not in cut:
            assert model.depth(solid[i], solid[j]) <= model.EPS, (names[i], names[j])
    order = model.build_order(boxes, plan)
    pos = {i: k for k, i in enumerate(order)}
    assert sorted(order) == idx
    assert all(pos[j] < pos[i] for i, cs in plan.items() for j in cs)
    script, stats = build_script(DATA)
    assert stats["cuts"] == sum(len(cs) for cs in plan.values()) and stats["parts"] == len(idx)
    seen = set()
    for ln in script.splitlines()[1:]:
        name = ln.split(" = ", 1)[0]
        assert all(c in seen for c in re.findall(r"\| cut\(([A-Za-z0-9_]+)\)", ln)), name
        seen.add(name)


def test_stored_model_matches_map_and_has_no_overlaps():
    """Das Standardmodell im Repo gehört zu genau diesen Quadern, jedes Teil liegt in seinem Quader und
    ist geschlossen, und geschnittene Paare überdecken sich nicht mehr (Stichproben am GLB, ohne Sculta)."""
    _, boxes = model.map_boxes(MAP)
    glb, meta_path = model.model_paths(MAP)
    assert os.path.exists(glb) and os.path.exists(meta_path)
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    if meta["hash"] != model.boxes_hash(boxes) and not HAVE_SCULTA:
        pytest.skip("Sculta-Modell passt nicht mehr zur Map (Dashboard zeichnet die Quader). Neu bauen: "
                    "python tools/sculta_chalet.py maps/chalet_approx.json --install")
    assert meta["hash"] == model.boxes_hash(boxes), "python tools/sculta_chalet.py maps/chalet_approx.json --install"
    assert meta["not_watertight"] == 0 and meta["worst_overlap_cm3"] < 1.0 and meta["contact_film_mm"] < 0.5
    meshes = model.read_glb(glb)
    names, solid = model.part_names(boxes), model.solid(boxes)
    assert set(meshes) | set(meta["dropped"]) == {n for n in names if n}
    for i, n in enumerate(names):
        if n not in meshes:
            continue
        pts, tris = meshes[n]
        half = [v / 2 for v in solid[i]["size"]]
        assert all(abs(p[k]) <= half[k] + 1e-3 for p in model.to_local(solid[i], pts) for k in range(3)), n
        edges = {}
        for a, b, c in tris:
            for e in ((a, b), (b, c), (c, a)):
                key = tuple(sorted((tuple(round(v, 4) for v in pts[e[0]]), tuple(round(v, 4) for v in pts[e[1]]))))
                edges[key] = edges.get(key, 0) + 1
        assert all(v % 2 == 0 for v in edges.values()), n       # geschlossen: jede Kante an gerader Zahl Flächen
    plan = model.trim_plan(boxes, frozenset((names.index(a), names.index(b)) for a, b in meta["flipped"]))
    pairs = sorted((i, j) for i, cs in plan.items() for j in cs if names[i] in meshes and names[j] in meshes)
    worst = 0.0
    for i, j in pairs[::12]:
        worst = max(worst, model.overlap_sampled(meshes[names[i]], meshes[names[j]], 5))
    assert worst < 1e-6, worst
    m = model.load(MAP, boxes)
    assert m is not None and len(m["gone"]) == len(meta["dropped"]) and len(m["parts"]) > 400


def test_dashboard_gets_the_sculta_model():
    """/api/geometry: Standard ist das Sculta-Modell (Netze im System des Quaders), sonst die Quader."""
    from r6sim.train import geometry_payload
    _, boxes = model.map_boxes(MAP)
    if model.load(MAP, boxes) is None:
        pytest.skip("Sculta-Modell passt nicht mehr zur Map")
    p = geometry_payload("chalet", MAP)
    assert p["model"]["source"] == "sculta" and len(p["boxes"]) == len(boxes)
    meshed = [b for b in p["boxes"] if "mesh" in b]
    assert len(meshed) > 400 and all(b["kind"] not in SKIP for b in meshed)
    for b in meshed:
        ms = b["mesh"]
        assert len(ms["p"]) % 3 == 0 and len(ms["i"]) % 3 == 0 and max(ms["i"]) < len(ms["p"]) // 3
        assert all(abs(v) <= max(b["size"]) / 2 + 1e-3 for v in ms["p"])
    assert all(b["size"][0] % 0.5 < 1e-6 or b["size"][0] % 0.5 > 0.5 - 1e-6 for b in p["boxes"] if b["props"].get("lap"))
    other = geometry_payload("nix", os.path.join(ROOT, "maps", "lagerhaus.json"))
    assert other["model"]["source"] in ("boxes", "sculta") and not any("mesh" in b for b in other["boxes"]
                                                                       if other["model"]["source"] == "boxes")


@pytest.mark.skipif(not HAVE_SCULTA, reason="Sculta nicht installiert")
def test_sculta_trims_and_verifies_every_pair(tmp_path):
    """Neubau mit Sculta: alle Teile wasserdicht, und die vollständige Nachmessung findet kein Paar mehr,
    das ineinander steckt."""
    sculta = find_sculta()
    _, boxes = model.map_boxes(MAP)
    path = str(tmp_path / "chalet.sculta")
    stats, ev = build_trimmed(DATA, boxes, sculta, path)
    assert all(p["watertight"] and p["non_manifold_edges"] == 0 for p in ev["parts"].values())
    assert stats["parts"] == len(ev["parts"]) and len(stats["dropped"]) < 20
    p = subprocess.run(sculta + ["eval", "--strict", "--scene", "--out", str(tmp_path / "chalet.glb"), path],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    check = verify(path, ev["parts"], sculta, str(tmp_path / "chalet.glb"))
    assert check["pairs"] > 1000 and check["hits"] == [], check["hits"][:5]
    assert check["film"] < 5e-4


@pytest.mark.skipif(not HAVE_SCULTA, reason="Sculta nicht installiert")
def test_sculta_builds_watertight_glb(tmp_path):
    sculta = find_sculta()
    script = tmp_path / "chalet.sculta"
    script.write_text(SCRIPT, encoding="utf-8")
    out = tmp_path / "chalet.glb"
    p = subprocess.run(sculta + ["eval", "--strict", "--scene", "--out", str(out), str(script)],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert f"parts={len(BOXES)}" in p.stdout
    assert all("WT=ok NM=0" in ln for ln in p.stdout.splitlines() if ln.startswith("- "))
    g = _glb_json(out)
    assert sum(1 for n in g["nodes"] if "mesh" in n) == len(BOXES)
    assert {m["name"] for m in g["materials"]} >= {"wall", "wall_ext", "floor", "terrain"}
