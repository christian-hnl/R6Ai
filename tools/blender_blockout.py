"""Baut in Blender einen zusammenhängenden Graubox-Blockout aus einer Map-JSON.

Nutzung: blender --python tools/blender_blockout.py -- maps/chalet_approx.json
oder in Blender (Scripting-Tab) öffnen, MAP_PATH anpassen, Run.

Collections: Keller / EG / OG / Außen / Destructible (zerstörbare Wände und Luken,
Custom Property destructible=True). Jede Wand trägt 'rooms' (welche Räume sie trennt),
jeder Boden 'room', damit Engine und Simulator die Geometrie dem Raum-Graph zuordnen können.
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from blockout_geometry import build_boxes  # noqa: E402

MAP_PATH = "maps/chalet_approx.json"
COLORS = {"floor": (0.62, 0.62, 0.64, 1), "wall": (0.80, 0.80, 0.82, 1), "soft_wall": (0.85, 0.25, 0.20, 1),
          "hatch": (0.95, 0.70, 0.15, 1), "stairs": (0.60, 0.45, 0.90, 1), "path": (0.45, 0.60, 0.40, 1),
          "outside": (0.30, 0.42, 0.30, 1), "railing": (0.95, 0.90, 0.40, 1),
          "prop_low": (0.35, 0.55, 0.85, 1), "prop_high": (0.20, 0.35, 0.70, 1),
          "step": (0.45, 0.32, 0.20, 1), "handrail": (0.25, 0.18, 0.12, 1), "ladder": (0.55, 0.58, 0.62, 1),
          "roof": (0.30, 0.27, 0.25, 1), "terrain": (0.85, 0.88, 0.92, 1)}


def place(data, root_name="Blockout"):
    boxes, unrealized = build_boxes(data)
    root = bpy.data.collections.get(root_name)
    if root:
        for ob in list(root.all_objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        for c in list(root.children_recursive):
            bpy.data.collections.remove(c)
    else:
        root = bpy.data.collections.new(root_name)
        bpy.context.scene.collection.children.link(root)
    colls, mats = {}, {}
    for b in boxes:
        if b["kind"] == "opening":   # nur Marker für Öffnungen, keine Geometrie
            continue
        if b["coll"] not in colls:
            c = bpy.data.collections.new(b["coll"])
            root.children.link(c)
            colls[b["coll"]] = c
        k = b["kind"]
        if k not in mats:
            m = bpy.data.materials.get("R6_" + k) or bpy.data.materials.new("R6_" + k)
            m.diffuse_color = COLORS.get(k, (1, 1, 1, 1))
            mats[k] = m
        sx, sy, sz = (s / 2 for s in b["size"])
        mesh = bpy.data.meshes.new(b["name"])
        mesh.from_pydata([(-sx, -sy, -sz), (sx, -sy, -sz), (sx, sy, -sz), (-sx, sy, -sz),
                          (-sx, -sy, sz), (sx, -sy, sz), (sx, sy, sz), (-sx, sy, sz)], [],
                         # Wicklung gegen den Uhrzeigersinn von außen: Normalen zeigen nach außen
                         # (wichtig für Backface-Culling und Licht in Unity/Unreal)
                         [(3, 2, 1, 0), (5, 6, 7, 4), (1, 5, 4, 0), (2, 6, 5, 1), (3, 7, 6, 2), (0, 4, 7, 3)])
        mesh.materials.append(mats[k])
        ob = bpy.data.objects.new(b["name"], mesh)
        x, y, z = b["loc"]
        ob.location = (x, -y, z)          # Grundriss-y zeigt nach unten, Blender-y nach oben
        ob.rotation_euler = (0, b["tilt"], -b["rot"])
        ob.color = mats[k].diffuse_color
        ob["kind"] = k
        for kk, v in b["props"].items():
            ob[kk] = v
        colls[b["coll"]].objects.link(ob)
    return {"objects": len(boxes), "unrealized": unrealized}


if __name__ == "__main__":
    path = MAP_PATH
    if "--" in sys.argv and len(sys.argv) > sys.argv.index("--") + 1:
        path = sys.argv[sys.argv.index("--") + 1]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    print(place(data, data.get("name", "Blockout")))
