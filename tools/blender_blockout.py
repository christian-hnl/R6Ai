"""Erzeugt in Blender einen Graubox-Blockout aus einer Map-JSON (maps/*.json).

Nutzung in Blender: Scripting-Tab -> dieses Skript öffnen -> MAP_PATH anpassen -> Run.
Oder: blender --python tools/blender_blockout.py -- maps/lagerhaus.json

Ergebnis (ohne Texturen):
- Collection "Rooms": Boden + Wände je Raum (Größe aus w/d, sonst 8x8 m)
- Collection "Destructible": weiche Wände (rot), Custom Property destructible=True
- Collection "Openings": Türen, Fenster, Luken, Treppen, Leitern als Marker
Jedes Objekt trägt Custom Properties (room/link/kind), damit eine Engine oder
der Simulator die Geometrie wieder dem Raum-Graph zuordnen kann.
"""
import json
import math
import sys

import bpy

MAP_PATH = "maps/lagerhaus.json"
FLOOR_H = 3.5
WALL_T = 0.15
WALL_H = 3.0

COLORS = {"room": (0.55, 0.56, 0.58, 1), "outside": (0.30, 0.42, 0.30, 1),
          "soft_wall": (0.85, 0.25, 0.20, 1), "hard_wall": (0.20, 0.20, 0.22, 1),
          "door": (0.20, 0.75, 0.90, 1), "window": (0.55, 0.85, 1.0, 1), "hatch": (0.95, 0.75, 0.20, 1),
          "stairs": (0.70, 0.55, 0.95, 1), "ladder": (0.70, 0.55, 0.95, 1), "overlook": (0.95, 0.95, 0.5, 1)}


def mat(name, rgba):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = rgba
    return m


def coll(name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c


def box(name, loc, size, collection, material, props):
    mesh = bpy.data.meshes.new(name)
    sx, sy, sz = (s / 2 for s in size)
    v = [(-sx, -sy, -sz), (sx, -sy, -sz), (sx, sy, -sz), (-sx, sy, -sz),
         (-sx, -sy, sz), (sx, -sy, sz), (sx, sy, sz), (-sx, sy, sz)]
    f = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    mesh.from_pydata(v, [], f)
    mesh.materials.append(material)
    ob = bpy.data.objects.new(name, mesh)
    ob.location = loc
    ob.color = material.diffuse_color
    for k, val in props.items():
        ob[k] = val
    collection.objects.link(ob)
    return ob


def build(data, clear=True):
    if clear:
        for name in ("Rooms", "Destructible", "Openings"):
            c = bpy.data.collections.get(name)
            if c:
                for ob in list(c.objects):
                    bpy.data.objects.remove(ob, do_unlink=True)
    rooms_c, dest_c, open_c = coll("Rooms"), coll("Destructible"), coll("Openings")
    rooms = {r["id"]: r for r in data["rooms"]}
    for r in data["rooms"]:
        w, d = r.get("w", 8.0), r.get("d", 8.0)
        z = r.get("floor", 0) * FLOOR_H
        x, y = r["x"], -r["y"]
        outside = r.get("outside", False)
        m = mat("R6_outside" if outside else "R6_room", COLORS["outside" if outside else "room"])
        props = {"room": r["id"], "room_name": r.get("name", r["id"]), "floor": r.get("floor", 0)}
        box(f"{r['id']}_floor", (x, y, z - 0.1), (w, d, 0.2), rooms_c, m, props)
        if outside:
            continue
        wm = mat("R6_wall", (0.75, 0.75, 0.77, 1))
        for side, (dx, dy, sw, sd) in {"N": (0, d / 2, w, WALL_T), "S": (0, -d / 2, w, WALL_T),
                                       "E": (w / 2, 0, WALL_T, d), "W": (-w / 2, 0, WALL_T, d)}.items():
            box(f"{r['id']}_wall_{side}", (x + dx, y + dy, z + WALL_H / 2), (sw, sd, WALL_H), rooms_c, wm,
                dict(props, wall=side))
    for l in data["links"]:
        a, b = rooms[l["a"]], rooms[l["b"]]
        kind = l["kind"]
        ax, ay, az = a["x"], -a["y"], a.get("floor", 0) * FLOOR_H
        bx, by, bz = b["x"], -b["y"], b.get("floor", 0) * FLOOR_H
        mx, my = (ax + bx) / 2, (ay + by) / 2
        ang = math.atan2(by - ay, bx - ax)
        props = {"link": f"{l['a']}|{l['b']}", "kind": kind, "oneway": bool(l.get("oneway", False))}
        m = mat(f"R6_{kind}", COLORS.get(kind, (1, 1, 1, 1)))
        if kind in ("soft_wall", "hard_wall"):
            ob = box(f"{kind}_{l['a']}_{l['b']}", (mx, my, min(az, bz) + WALL_H / 2), (0.3, 3.0, WALL_H),
                     dest_c if kind == "soft_wall" else open_c, m, dict(props, destructible=(kind == "soft_wall")))
        elif kind == "hatch":
            ob = box(f"hatch_{l['a']}_{l['b']}", (bx, by, max(az, bz) - 0.1), (1.2, 1.2, 0.25), dest_c, m,
                     dict(props, destructible=True))
        elif kind in ("stairs", "ladder"):
            length = max(math.hypot(bx - ax, by - ay), 3.0)
            ob = box(f"{kind}_{l['a']}_{l['b']}", (mx, my, (az + bz) / 2), (length, 1.2, 0.2), open_c, m, props)
            ob.rotation_euler = (0, -math.atan2(bz - az, length), ang)
            continue
        else:
            h = 2.2 if kind == "door" else 1.0
            zc = min(az, bz) + (h / 2 if kind == "door" else 1.4)
            ob = box(f"{kind}_{l['a']}_{l['b']}", (mx, my, zc), (0.35, 1.0 if kind == "door" else 1.4, h),
                     open_c, m, props)
        ob.rotation_euler = (0, 0, ang)
    return {"rooms": len(data["rooms"]), "links": len(data["links"])}


if __name__ == "__main__":
    path = MAP_PATH
    if "--" in sys.argv and len(sys.argv) > sys.argv.index("--") + 1:
        path = sys.argv[sys.argv.index("--") + 1]
    with open(path, encoding="utf-8") as f:
        print(build(json.load(f)))
