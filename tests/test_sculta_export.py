"""Sculta-Export der Map: Skript passt zu den Blockout-Quadern; mit Sculta (falls installiert) echtes GLB."""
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
from sculta_chalet import SKIP, build_script, find_sculta, house_bbox, house_cameras  # noqa: E402

from r6sim.blockout import build_boxes  # noqa: E402

MAP = os.path.join(ROOT, "maps", "chalet_approx.json")
with open(MAP, encoding="utf-8") as _f:
    DATA = json.load(_f)
BOXES = [b for b in build_boxes(DATA)[0] if b["kind"] not in SKIP and min(b["size"]) > 1e-6]
SCRIPT, STATS = build_script(DATA)
LINES = [ln for ln in SCRIPT.splitlines() if ln and not ln.startswith("#")]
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


@pytest.mark.skipif(not (os.environ.get("SCULTA_BIN") or shutil.which("sculta")), reason="Sculta nicht installiert")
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
