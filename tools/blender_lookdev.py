"""Look-Dev-Pass für den Blender-Blockout (Qualität statt Graubox).

Nutzung in Blender (nach tools/blender_blockout.py):
    blender --python tools/blender_lookdev.py -- maps/chalet_approx.json [ausgabe.blend]

Was der Pass macht (übliche Best Practices für Spiel-Level in Blender):
- Benennung: Collections COL_*, Meshes SM_*, Materialien MAT_* (Unity/Unreal erkennen das sauber).
- Kanten: kleine Fase (Bevel, 1,5 cm, mit "Harden Normals") und Weighted-Normal-Modifier, damit
  Kanten Licht fangen statt wie Pappe auszusehen. Nicht destruktiv, beim Export wird angewendet.
- Materialien: prozedurale PBR-Materialien (Putz, Holzbohlen, Dielen, Beton, Schnee, Schindeln,
  Metall) in Weltkoordinaten mit Box-Projektion: keine UV-Nähte, gleiche Kachelgröße auf allen
  Teilen, keine fremden Texturen. Rauheit und Bump variieren leicht (kein Plastik-Look).
- Licht: physikalischer Himmel + Sonne mit weichem Schatten, AgX-Farbraum, EEVEE mit Raytracing,
  warmes Innenlicht pro Raum (Lichtquellen pro Raum, gering, damit nichts schwarz bleibt).
- Kameras für einen Prüf-Render (Außen, Innen, Treppe).
Nur Darstellung: der Simulator nutzt weiter r6sim/blockout.py.
"""
import json
import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from blender_blockout import place  # noqa: E402

FLOOR_H = 3.5
COLL_NAMES = {"Keller": "COL_Keller", "EG": "COL_EG", "OG": "COL_OG", "Außen": "COL_Aussen",
              "Destructible": "COL_Destructible"}
BEVEL_KINDS = {"wall", "soft_wall", "floor", "roof", "prop_low", "prop_high", "step", "hatch", "path"}


# ------------------------------------------------------------------ Knoten-Helfer
class NT:
    def __init__(self, mat):
        mat.use_nodes = True
        self.t = mat.node_tree
        self.t.nodes.clear()
        self.x = 0

    def n(self, kind, x, y, **inp):
        node = self.t.nodes.new(kind)
        node.location = (x, y)
        for k, v in inp.items():
            if k.startswith("_"):
                setattr(node, k[1:], v)
            else:
                node.inputs[k].default_value = v
        return node

    def link(self, a, b):
        self.t.links.new(a, b)


def _box_uv(nt, scale_xy):
    """Weltkoordinaten → 2D-Koordinaten je nach Flächenrichtung (Box-Projektion ohne UVs).
    Senkrechte Flächen: (x+y, z), waagrechte: (x, y). Liefert Vektor-Ausgang."""
    geo = nt.n("ShaderNodeNewGeometry", -1400, 0)
    sep_p = nt.n("ShaderNodeSeparateXYZ", -1200, 100)
    sep_n = nt.n("ShaderNodeSeparateXYZ", -1200, -150)
    nt.link(geo.outputs["Position"], sep_p.inputs[0])
    nt.link(geo.outputs["Normal"], sep_n.inputs[0])
    # Wand in x-Richtung (Normale y) → x, sonst y; das wählt die "laufende" Achse
    absy = nt.n("ShaderNodeMath", -1000, -150, _operation="ABSOLUTE")
    nt.link(sep_n.outputs["Y"], absy.inputs[0])
    along = nt.n("ShaderNodeMix", -800, 50, _data_type="FLOAT")
    nt.link(absy.outputs[0], along.inputs["Factor"])
    nt.link(sep_p.outputs["Y"], along.inputs["A"])
    nt.link(sep_p.outputs["X"], along.inputs["B"])
    wall = nt.n("ShaderNodeCombineXYZ", -600, 100)
    nt.link(along.outputs["Result"], wall.inputs["X"])
    nt.link(sep_p.outputs["Z"], wall.inputs["Y"])
    flat = nt.n("ShaderNodeCombineXYZ", -600, -100)
    nt.link(sep_p.outputs["X"], flat.inputs["X"])
    nt.link(sep_p.outputs["Y"], flat.inputs["Y"])
    absz = nt.n("ShaderNodeMath", -1000, -300, _operation="ABSOLUTE")
    nt.link(sep_n.outputs["Z"], absz.inputs[0])
    up = nt.n("ShaderNodeMath", -800, -300, _operation="GREATER_THAN")
    nt.link(absz.outputs[0], up.inputs[0])
    up.inputs[1].default_value = 0.6
    mix = nt.n("ShaderNodeMix", -400, 0, _data_type="VECTOR")
    nt.link(up.outputs[0], mix.inputs["Factor"])
    nt.link(wall.outputs[0], mix.inputs[4])
    nt.link(flat.outputs[0], mix.inputs[5])
    sc = nt.n("ShaderNodeVectorMath", -250, 0, _operation="MULTIPLY")
    sc.inputs[1].default_value = (1 / scale_xy[0], 1 / scale_xy[1], 1.0)
    nt.link(mix.outputs[1], sc.inputs[0])
    return sc.outputs[0], geo


def _pbr(name, base, rough=0.8, pattern=None, scale=(1.0, 1.0), base2=None, bump=0.15, noise=6.0,
         metallic=0.0, rough_var=0.15):
    """Ein PBR-Material: Grundfarbe mit Muster (brick=Bohlen/Dielen, None=Fleckig), Rauheits- und
    Bumpvariation aus Rauschen in Weltkoordinaten."""
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = NT(mat)
    out = nt.n("ShaderNodeOutputMaterial", 900, 0)
    bsdf = nt.n("ShaderNodeBsdfPrincipled", 600, 0)
    bsdf.inputs["Metallic"].default_value = metallic
    nt.link(bsdf.outputs[0], out.inputs[0])
    vec, geo = _box_uv(nt, scale)
    noi = nt.n("ShaderNodeTexNoise", -100, -300, Scale=noise, Detail=8.0, Roughness=0.6)
    nt.link(geo.outputs["Position"], noi.inputs["Vector"])
    col = nt.n("ShaderNodeMix", 300, 150, _data_type="RGBA")
    col.inputs[6].default_value = base
    col.inputs[7].default_value = base2 or tuple(c * 0.8 for c in base[:3]) + (1,)
    height = noi.outputs["Fac"]
    if pattern == "brick":
        # Größe kommt aus scale (Länge, Höhe einer Bohle in m); Muster selbst ist 1×1
        br = nt.n("ShaderNodeTexBrick", 0, 150, Scale=1.0, **{"Mortar Size": 0.008, "Bias": 0.0})
        br.offset = 0.5
        br.squash = 1.0
        br.inputs["Color1"].default_value = base
        br.inputs["Color2"].default_value = base2 or tuple(c * 0.75 for c in base[:3]) + (1,)
        br.inputs["Mortar"].default_value = tuple(c * 0.55 for c in base[:3]) + (1,)
        br.inputs["Brick Width"].default_value = 1.0
        br.inputs["Row Height"].default_value = 1.0
        nt.link(vec, br.inputs["Vector"])
        grain = nt.n("ShaderNodeTexWave", -100, 400, Scale=0.6, Distortion=3.0, Detail=4.0)
        grain.wave_type = "BANDS"
        grain.bands_direction = "Y"   # Maserung läuft längs der Bohle
        nt.link(vec, grain.inputs["Vector"])
        mul = nt.n("ShaderNodeMix", 200, 300, _data_type="RGBA", _blend_type="MULTIPLY")
        mul.inputs["Factor"].default_value = 0.25
        nt.link(br.outputs["Color"], mul.inputs[6])
        nt.link(grain.outputs["Color"], mul.inputs[7])
        col = mul
        height = br.outputs["Fac"]
    else:
        nt.link(noi.outputs["Fac"], col.inputs["Factor"])
    nt.link(col.outputs[2], bsdf.inputs["Base Color"])
    # Rauheit: Grundwert ± Rauschen
    rr = nt.n("ShaderNodeMapRange", 300, -250)
    rr.inputs["To Min"].default_value = max(0.0, rough - rough_var)
    rr.inputs["To Max"].default_value = min(1.0, rough + rough_var)
    nt.link(noi.outputs["Fac"], rr.inputs["Value"])
    nt.link(rr.outputs["Result"], bsdf.inputs["Roughness"])
    bp = nt.n("ShaderNodeBump", 300, -450, Strength=bump, Distance=0.02)
    nt.link(height, bp.inputs["Height"])
    nt.link(bp.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def materials():
    """Material pro Art (MAT_*). Farben in linearem Raum, Albedo bewusst nicht über 0.8."""
    M = {
        "plaster": _pbr("MAT_Putz", (0.50, 0.46, 0.40, 1), 0.85, scale=(1, 1), noise=14, bump=0.08),
        "logs": _pbr("MAT_Holzbohlen", (0.20, 0.10, 0.045, 1), 0.7, "brick", (3.0, 0.32),
                     (0.13, 0.065, 0.03, 1), bump=0.35),
        "planks": _pbr("MAT_Dielen", (0.30, 0.17, 0.08, 1), 0.55, "brick", (2.0, 0.18),
                       (0.22, 0.12, 0.055, 1), bump=0.2),
        "concrete": _pbr("MAT_Beton", (0.32, 0.32, 0.31, 1), 0.9, scale=(1, 1), noise=4, bump=0.2),
        "snow": _pbr("MAT_Schnee", (0.62, 0.66, 0.72, 1), 0.55, scale=(1, 1), noise=1.2, bump=0.6,
                     base2=(0.50, 0.55, 0.62, 1)),
        "shingles": _pbr("MAT_Schindeln", (0.08, 0.07, 0.07, 1), 0.8, "brick", (0.6, 0.3),
                         (0.05, 0.045, 0.045, 1), bump=0.4),
        "metal": _pbr("MAT_Metall", (0.45, 0.46, 0.48, 1), 0.4, noise=20, bump=0.05, metallic=1.0),
        "soft": _pbr("MAT_Weichwand", (0.66, 0.60, 0.52, 1), 0.85, noise=14, bump=0.08),
        "hatch": _pbr("MAT_Luke", (0.25, 0.15, 0.08, 1), 0.6, "brick", (1.0, 0.15), bump=0.2),
        "dark_wood": _pbr("MAT_Holz_dunkel", (0.09, 0.05, 0.03, 1), 0.5, noise=30, bump=0.05),
        "fabric": _pbr("MAT_Moebel", (0.28, 0.22, 0.17, 1), 0.9, noise=40, bump=0.1),
        "gravel": _pbr("MAT_Kies", (0.25, 0.25, 0.24, 1), 0.95, noise=25, bump=0.5),
    }
    return M


def pick(ob, M):
    k = ob.get("kind", "")
    fl = ob.get("floor", None)
    if fl is None:
        fl = math.floor((ob.location.z - ob.dimensions.z / 2 + 0.4) / FLOOR_H)
    if k == "wall":
        if ob.get("exterior"):
            return [M["concrete"] if fl < 0 else M["logs"], M["plaster"]]
        return [M["plaster"]]
    if k == "soft_wall":
        return [M["soft"]]
    if k == "floor":
        return [M["concrete"] if fl < 0 or ob.name.startswith("floor_b") else M["planks"]]
    if k in ("terrain", "outside"):
        return [M["snow"]]
    if k == "roof":
        return [M["shingles"]]
    if k == "path":
        return [M["gravel"]]
    if k in ("stairs", "step", "hatch"):
        return [M["planks"] if k != "hatch" else M["hatch"]]
    if k in ("handrail", "railing"):
        return [M["dark_wood"]]
    if k == "ladder":
        return [M["metal"]]
    if k in ("prop_low", "prop_high"):
        return [M["fabric"]]
    return [M["plaster"]]


def _exterior_faces(ob, out_dir):
    """Außenwand: Material 0 (Holz) auf der Außenseite und den Stirnseiten, Material 1 (Putz) innen."""
    me = ob.data
    if len(me.materials) < 2:
        return
    # out_dir: "+x"/"-x"/"+y"/"-y" im Grundriss; Blender-y ist gespiegelt
    sign = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, -1), "-y": (0, 1)}.get(out_dir)
    if sign is None:
        return
    rz = ob.rotation_euler.z
    for p in me.polygons:
        nx, ny, nz = p.normal
        wx = nx * math.cos(rz) - ny * math.sin(rz)
        wy = nx * math.sin(rz) + ny * math.cos(rz)
        inward = wx * sign[0] + wy * sign[1] < -0.7
        p.material_index = 1 if inward else 0


def dress(root):
    M = materials()
    for c in root.children_recursive:
        if c.name in COLL_NAMES:
            c.name = COLL_NAMES[c.name]
    for ob in root.all_objects:
        if ob.type != "MESH":
            continue
        k = ob.get("kind", "")
        if not ob.name.startswith("SM_"):
            ob.name = "SM_" + ob.name
        ob.data.name = ob.name
        mats = pick(ob, M)
        ob.data.materials.clear()
        for m in mats:
            ob.data.materials.append(m)
        if len(mats) > 1:
            _exterior_faces(ob, ob.get("out"))
        ob.color = (1, 1, 1, 1)
        for p in ob.data.polygons:
            p.use_smooth = True
        # kleine Fase + gewichtete Normalen: Kanten fangen Licht, Flächen bleiben plan
        if k in BEVEL_KINDS and min(ob.dimensions) > 0.05:
            bv = ob.modifiers.new("Fase", "BEVEL")
            bv.width = 0.015 if k != "prop_low" and k != "prop_high" else 0.025
            bv.segments = 2
            bv.limit_method = "ANGLE"
            bv.harden_normals = True
            wn = ob.modifiers.new("Normalen", "WEIGHTED_NORMAL")
            wn.keep_sharp = True
        ob.visible_shadow = True
    return M


def world_and_light(scene, sun_elev=28.0, sun_rot=215.0):
    scene.render.engine = "BLENDER_EEVEE"
    ee = scene.eevee
    for attr, v in (("use_raytracing", True), ("use_shadows", True), ("use_fast_gi", True),
                    ("shadow_ray_count", 2), ("shadow_step_count", 8), ("taa_render_samples", 64)):
        if hasattr(ee, attr):
            setattr(ee, attr, v)
    if hasattr(ee, "ray_tracing_options"):
        ee.ray_tracing_options.resolution_scale = "1"
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass
    w = scene.world or bpy.data.worlds.new("WLD_Himmel")
    scene.world = w
    w.name = "WLD_Himmel"
    w.use_nodes = True
    t = w.node_tree
    t.nodes.clear()
    sky = t.nodes.new("ShaderNodeTexSky")
    sky.sky_type = "MULTIPLE_SCATTERING"
    sky.sun_elevation = math.radians(sun_elev)
    sky.sun_rotation = math.radians(sun_rot)
    sky.sun_disc = False      # die Sonne kommt als Licht, sonst doppelt
    bg = t.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 0.22
    out = t.nodes.new("ShaderNodeOutputWorld")
    t.links.new(sky.outputs[0], bg.inputs[0])
    t.links.new(bg.outputs[0], out.inputs[0])
    sun = bpy.data.objects.get("LGT_Sonne")
    if sun is None:
        sun = bpy.data.objects.new("LGT_Sonne", bpy.data.lights.new("LGT_Sonne", "SUN"))
        scene.collection.objects.link(sun)
    sun.data.energy = 2.6
    sun.data.angle = math.radians(1.5)
    sun.data.color = (1.0, 0.95, 0.88)
    sun.rotation_euler = (math.radians(90 - sun_elev), 0, math.radians(sun_rot))


def room_lights(data, scene):
    """Warmes Innenlicht: ein flaches Flächenlicht unter der Decke jedes Innenraums."""
    coll = bpy.data.collections.get("COL_Licht") or bpy.data.collections.new("COL_Licht")
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    for ob in list(coll.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for r in data["rooms"]:
        if r.get("outside"):
            continue
        w, d = r.get("w", 8.0), r.get("d", 8.0)
        li = bpy.data.lights.new(f"LGT_{r['id']}", "AREA")
        li.shape = "RECTANGLE"
        li.size, li.size_y = max(0.5, w * 0.6), max(0.5, d * 0.6)
        li.energy = 110.0 * w * d / 16.0
        li.color = (1.0, 0.82, 0.62)
        ob = bpy.data.objects.new(f"LGT_{r['id']}", li)
        ob.location = (r["x"], -r["y"], r["floor"] * FLOOR_H + FLOOR_H - 0.35)
        coll.objects.link(ob)


def light_probe(scene, bake=True):
    """Volumen-Lichtsonde über dem Haus: ohne sie leuchtet der Himmel in EEVEE auch innen
    (Räume wirken blau und flach). Mit Sonde: indirektes Licht und Verdeckung innen stimmen."""
    xs, ys = [], []
    for ob in scene.objects:
        if ob.get("kind") == "wall":
            xs.append(ob.location.x)
            ys.append(ob.location.y)
    if not xs:
        return None
    pr = bpy.data.objects.get("LP_Haus")
    if pr is None:
        pr = bpy.data.objects.new("LP_Haus", bpy.data.lightprobes.new("LP_Haus", "VOLUME"))
        scene.collection.objects.link(pr)
    sx, sy = (max(xs) - min(xs)) / 2 + 1, (max(ys) - min(ys)) / 2 + 1
    pr.location = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, 1.75)
    pr.scale = (sx, sy, 5.6)
    pr.data.resolution_x, pr.data.resolution_y, pr.data.resolution_z = int(sx / 0.6), int(sy / 0.6), 9
    pr.data.bake_samples = 512
    if bake:
        for o in scene.objects:
            o.select_set(False)
        bpy.context.view_layer.objects.active = pr
        pr.select_set(True)
        bpy.ops.object.lightprobe_cache_bake(subset="ACTIVE")
    return pr


def export_fbx(path, root_name):
    """FBX für Unity/Unreal: Modifier angewendet (Fasen, Normalen), Maßstab 1 m, Y oben, -Z vorne,
    Transformationen eingebrannt. Lichter, Kameras und Sonde bleiben draußen."""
    for o in bpy.context.scene.objects:
        o.select_set(False)
    for ob in bpy.data.collections[root_name].all_objects:
        ob.select_set(True)
    bpy.ops.export_scene.fbx(filepath=path, use_selection=True, apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
                             axis_forward="-Z", axis_up="Y", use_mesh_modifiers=True, mesh_smooth_type="FACE",
                             bake_space_transform=True, object_types={"MESH"}, add_leaf_bones=False)


def cameras(scene):
    shots = {"CAM_Aussen_SO": ((62, -78, 30), (15, -21, 2)),
             "CAM_Aussen_NW": ((-30, 22, 14), (15, -21, 2)),
             "CAM_Treppe": ((16.5, -13.2, 1.7), (16.5, -19.0, -2.6)),
             "CAM_Fassade": ((4, -50, 3.0), (12, -30, 3.0)),
             "CAM_Innen": ((18.5, -14.0, 1.7), (24.0, -17.0, 1.2))}
    out = {}
    for name, (pos, tgt) in shots.items():
        ob = bpy.data.objects.get(name)
        if ob is None:
            ob = bpy.data.objects.new(name, bpy.data.cameras.new(name))
            scene.collection.objects.link(ob)
        ob.location = pos
        d = [t - p for t, p in zip(tgt, pos)]
        ob.rotation_euler = (math.atan2(math.hypot(d[0], d[1]), -d[2]), 0, math.atan2(d[1], d[0]) - math.pi / 2)
        ob.data.lens = 24 if "Treppe" in name else 35
        ob.data.clip_start = 0.05
        out[name] = ob
    return out


def build(map_path, save_as=None):
    with open(map_path, encoding="utf-8") as f:
        data = json.load(f)
    root_name = data.get("name", "Blockout")
    info = place(data, root_name)
    root = bpy.data.collections[root_name]
    dress(root)
    scene = bpy.context.scene
    world_and_light(scene)
    room_lights(data, scene)
    light_probe(scene)
    cameras(scene)
    if save_as:
        bpy.ops.wm.save_as_mainfile(filepath=save_as)
    return info


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    print(build(args[0] if args else "maps/chalet_approx.json", args[1] if len(args) > 1 else None))
