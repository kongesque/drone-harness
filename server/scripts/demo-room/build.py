"""Build the simulator's room: furnish it, light it, bake the light into the textures, and write one small .glb.

Not needed to run anything: the result is in git (server/src/drone_harness/simroom/room.glb). Run it only to change
the room. It needs Blender's Python module and a graphics card with OptiX, in an environment of its own:

    uv venv --python 3.13 ~/.cache/demo-room/venv && uv pip install --python ~/.cache/demo-room/venv/bin/python \\
        bpy==5.3.1 oidn==0.2.1 pillow numpy
    python3 -I scripts/demo-room/fetch.py ~/.cache/demo-room/assets            # downloads what sources.json lists
    ~/.cache/demo-room/venv/bin/python scripts/demo-room/build.py --assets ~/.cache/demo-room/assets --preview /tmp/look
    ~/.cache/demo-room/venv/bin/python scripts/demo-room/build.py --assets ~/.cache/demo-room/assets --work ~/.cache/demo-room/bake

Metres, and Blender's axes: x to the right of the drone at takeoff, y ahead, z up. The .glb has the web page's axes
(x right, y up, z back). The takeoff point is the origin of both. `drone_harness/simroom/scene.py` describes the file.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import random
import sys

import bpy  # first: it brings bmesh and mathutils
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).parent))
import export  # noqa: E402

WEST, EAST, SOUTH, NORTH, TALL = -3.1, 3.1, -3.4, 3.6, 2.7
SIDES = {"n": 0, "e": -90, "s": 180, "w": 90}  # how a thing whose front is towards -y turns to stand at that wall
WINDOWS = [(-1.55, -0.25), (0.75, 2.05)]       # in the west wall: from and to, along y
SILL, LINTEL, REVEAL = 0.45, 2.3, 0.2
EXPOSURE = 1.27
parser = argparse.ArgumentParser()
parser.add_argument("--assets", type=Path, required=True)
parser.add_argument("--work", type=Path, default=Path("bake"), help="where the bakes are kept, so that one can be done again")
parser.add_argument("--preview", type=Path, help="only draw some views, into this folder")
parser.add_argument("--views", default="")
parser.add_argument("--only", default="", help="bake these again, and only these")
parser.add_argument("--part", default="", help="1/2: bake only the first half of what is missing, and write nothing (two can run at once)")
parser.add_argument("--samples", type=int, default=256)
parser.add_argument("--out", type=Path, default=Path(__file__).parents[2] / "src/drone_harness/simroom/room.glb")
args = parser.parse_args()

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.preferences.filepaths.use_scripts_auto_execute = False  # the models are other people's files
S = bpy.context.scene
THINGS: list[dict] = []       # what is worth finding, for the tests
random.seed(7)


# ---- small helpers ----------------------------------------------------------------------------------------
def material(name, color=(0.8, 0.8, 0.8), rough=0.6, metal=0.0, image=None, scale=None, tint=None, bump=None,
             glow=0.0, coat=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    b = nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value, b.inputs["Metallic"].default_value = rough, metal
    b.inputs["Coat Weight"].default_value = coat
    if image is not None:
        t = nodes.new("ShaderNodeTexImage")
        t.image = image if isinstance(image, bpy.types.Image) else load_image(image)
        source = t.outputs["Color"]
        if tint:
            mix = nodes.new("ShaderNodeMix")
            mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
            mix.inputs["Factor"].default_value = 1
            mix.inputs["B"].default_value = (*tint, 1)
            links.new(source, mix.inputs["A"])
            source = mix.outputs["Result"]
        links.new(source, b.inputs["Base Color"])
    if bump is not None:
        t = nodes.new("ShaderNodeTexImage")
        t.image = load_image(bump)
        t.image.colorspace_settings.name = "Non-Color"
        n = nodes.new("ShaderNodeNormalMap")
        n.uv_map = "tile"
        links.new(t.outputs["Color"], n.inputs["Color"])
        links.new(n.outputs["Normal"], b.inputs["Normal"])
    if glow:
        b.inputs["Emission Color"].default_value = (*color, 1)
        b.inputs["Emission Strength"].default_value = glow
    return m


def load_image(path):
    return bpy.data.images.load(str(args.assets / path), check_existing=True)


def picture(name, pil):
    path = args.work / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    pil.convert("RGB").save(path)
    return bpy.data.images.load(str(path.absolute()), check_existing=False)


def add(name, verts, faces, mat, uvs=None, smooth=False):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    if uvs is not None:
        layer = mesh.uv_layers.new(name="tile")
        layer.data.foreach_set("uv", np.asarray(uvs, np.float32).ravel())
    mesh.materials.append(mat)
    if smooth:
        mesh.shade_smooth()
    ob = bpy.data.objects.new(name, mesh)
    S.collection.objects.link(ob)
    return ob


def box(name, lo, hi, mat, bevel=0.004):
    x, y, z = zip(lo, hi)
    v = [(x[i], y[j], z[k]) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    f = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    ob = add(name, v, f, mat)
    if bevel:
        mod = ob.modifiers.new("b", "BEVEL")
        mod.width, mod.segments = min(bevel, min(b - a for a, b in zip(lo, hi)) / 2.5), 2
    return ob


def lathe(name, profile, mat, at=(0, 0, 0), steps=32):
    v = [(r * math.cos(2 * math.pi * i / steps), r * math.sin(2 * math.pi * i / steps), z) for r, z in profile for i in range(steps)]
    f = [(a * steps + i, a * steps + (i + 1) % steps, (a + 1) * steps + (i + 1) % steps, (a + 1) * steps + i)
         for a in range(len(profile) - 1) for i in range(steps)]
    ob = add(name, v, f, mat, smooth=True)
    ob.location = at
    return ob


def active(obs):
    return bpy.context.temp_override(active_object=obs[0], object=obs[0], selected_objects=obs, selected_editable_objects=obs)


def flatten(ob):
    """Modifiers and transform into the mesh itself."""
    mesh = bpy.data.meshes.new_from_object(ob.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    mesh.transform(ob.matrix_world)
    if ob.matrix_world.determinant() < 0:
        mesh.flip_normals()
    ob.modifiers.clear()
    ob.parent = None
    ob.data = mesh
    ob.matrix_world = Matrix.Identity(4)


def join(name, obs):
    bpy.context.view_layer.update()
    renamed = set()
    for ob in obs:
        flatten(ob)
        if not ob.data.uv_layers:
            ob.data.uv_layers.new(name="tile")
        old = [layer.name for layer in ob.data.uv_layers]
        names = {n: "tile" if i == 0 else f"uv{i}" for i, n in enumerate(old)}  # one name, or joining keeps them apart
        for n in old:
            ob.data.uv_layers[n].name = f"~{n}"
        for n in old:
            ob.data.uv_layers[f"~{n}"].name = names[n]
        for mat in {m for m in ob.data.materials if m and m.name not in renamed}:
            renamed.add(mat.name)
            for node in mat.node_tree.nodes:
                if hasattr(node, "uv_map") and node.uv_map in names:
                    node.uv_map = names[node.uv_map]
    for ob in obs:
        ob.select_set(False)
    if len(obs) > 1:
        with active(obs):
            bpy.ops.object.join()
    obs[0].name = obs[0].data.name = name
    layer = obs[0].data.uv_layers["tile"]
    layer.active = layer.active_render = True
    return obs[0]


def bounds(ob):
    c = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", c)
    c = c.reshape(-1, 3)
    return c.min(0), c.max(0)


def triangles(ob):
    ob.data.calc_loop_triangles()
    return len(ob.data.loop_triangles)


def model(name, *, want=None, swap=None, scale=1.0, tris=None):
    """A downloaded model as one mesh, standing on z = 0 around the origin."""
    folder, before = args.assets / name, set(bpy.data.objects)
    path = folder / f"{name}.gltf"
    bpy.ops.import_scene.gltf(filepath=str(path if path.exists() else folder / "plain.glb"))
    new = [o for o in bpy.data.objects if o not in before]
    parts = [o for o in new if o.type == "MESH" and (want is None or any(w in o.name for w in want))]
    if swap:
        parts = [swap(o) or o for o in parts]
    rest = [o for o in new if o not in parts]
    ob = join(name, parts)
    for o in rest:
        bpy.data.objects.remove(o)
    if tris and triangles(ob) > tris:
        weld = ob.modifiers.new("w", "WELD")  # glTF splits a mesh at every seam, and thinning would tear it there
        weld.merge_threshold = 1e-5
        flatten(ob)
        mod = ob.modifiers.new("d", "DECIMATE")
        mod.ratio = tris / triangles(ob)
        flatten(ob)
    lo, hi = bounds(ob)
    ob.data.transform(Matrix.Scale(scale, 4) @ Matrix.Translation((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])))
    return ob


def split(ob, name):
    """The faces with one material, as an object of their own."""
    slot = next(i for i, m in enumerate(ob.data.materials) if m.name == name)
    other = bpy.data.objects.new(name, ob.data.copy())
    S.collection.objects.link(other)
    for o, keep in ((ob, False), (other, True)):
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if (f.material_index == slot) != keep], context="FACES")
        bm.to_mesh(o.data)
        bm.free()
    for o, drop in ((ob, [slot]), (other, [i for i in range(len(ob.data.materials)) if i != slot])):
        with active([o]):
            for i in sorted(drop, reverse=True):
                kept = [p.material_index - (p.material_index > i) for p in o.data.polygons]
                o.data.materials.pop(index=i)
                o.data.polygons.foreach_set("material_index", kept)
    return other


def put(ob, x, y, z=0.0, turn=0.0, tip=None):
    ob.data.transform(Matrix.Translation((x, y, z)) @ Matrix.Rotation(math.radians(turn), 4, "Z") @ (tip or Matrix.Identity(4)))
    ob.data.update()
    return ob


def top_at(x, y, below=TALL - 0.1):
    """The height of what lies under a place, so that nothing floats."""
    bpy.context.view_layer.update()
    hit, where, *_ = S.ray_cast(bpy.context.evaluated_depsgraph_get(), Vector((x, y, below)), Vector((0, 0, -1)))
    return where.z if hit else 0.0


def thing(name, ob, words=None):
    lo, hi = bounds(ob)
    THINGS.append({"name": name, "x": round(float(lo[1] + hi[1]) / 2, 3), "y": round(float(lo[0] + hi[0]) / 2, 3),
                   "z": round(float(lo[2]), 3), "tall": round(float(hi[2] - lo[2]), 3)})


BAKES: list[dict] = []


def bake(ob, mode="baked", size=1024, wall=None, quality=86, both=False, even=False):
    """How the mesh goes into the file. `baked`: one picture with colour and light. `lit`: a tiled picture and a light
    map. `leaf`: its own picture, with the light in the corners of the mesh, or
    the same one everywhere (`even`). `wall`: hidden with that wall."""
    BAKES.append(dict(ob=ob, name=ob.name, mode=mode, size=size, wall=wall, quality=quality, both=both, even=even))
    return ob


# ---- the shell --------------------------------------------------------------------------------------------
TEX = "tex/{}_{}.jpg"
FLOOR = material("floor", rough=0.35, image=TEX.format("herringbone_parquet", "Diffuse"), bump=TEX.format("herringbone_parquet", "nor_gl"))
PLASTER = TEX.format("beige_wall_001", "Diffuse")
WHITE = material("paint", (0.86, 0.84, 0.80), 0.55)
paints = {"n": (1.75, 1.88, 1.98), "e": (1.75, 1.88, 1.98), "w": (1.75, 1.88, 1.98), "s": (0.62, 0.84, 0.74), "top": (1.75, 1.9, 2.1)}


def sheet(name, origin, across, up, wide, high, holes, mat, tile, size, wall):
    """A flat surface facing across × up, with openings. Its light map covers it once."""
    xs = sorted({0, wide, *(h[0] for h in holes), *(h[1] for h in holes)})
    ys = sorted({0, high, *(h[2] for h in holes), *(h[3] for h in holes)})
    o, a, u = Vector(origin), Vector(across), Vector(up)
    verts, faces, uv, light = [], [], [], []
    for x0, x1 in zip(xs, xs[1:]):
        for y0, y1 in zip(ys, ys[1:]):
            if any(h[0] <= x0 and x1 <= h[1] and h[2] <= y0 and y1 <= h[3] for h in holes):
                continue
            n = len(verts)
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                verts.append(o + a * x + u * y)
                uv.append((x / tile, y / tile))
                light.append((x / wide, y / high))
            faces.append((n, n + 1, n + 2, n + 3))
    ob = add(name, verts, faces, mat, uv)
    ob.data.uv_layers.new(name="bake").data.foreach_set("uv", np.asarray(light, np.float32).ravel())
    return bake(ob, "lit", (size, max(64, round(size * high / wide / 4) * 4)), wall)


long, wide = NORTH - SOUTH, EAST - WEST
paint = {k: material(f"paint-{k}", rough=0.7, image=PLASTER, tint=c, bump=TEX.format("beige_wall_001", "nor_gl")) for k, c in paints.items()}
sheet("floor", (WEST, SOUTH, 0), (1, 0, 0), (0, 1, 0), wide, long, [], FLOOR, 2.6, 768, None)
sheet("ceiling", (WEST, NORTH, TALL), (1, 0, 0), (0, -1, 0), wide, long, [], paint["top"], 3.0, 256, "top")
sheet("wall-n", (WEST, NORTH, 0), (1, 0, 0), (0, 0, 1), wide, TALL, [], paint["n"], 3.0, 512, "n")
sheet("wall-s", (EAST, SOUTH, 0), (-1, 0, 0), (0, 0, 1), wide, TALL, [], paint["s"], 3.0, 512, "s")
sheet("wall-e", (EAST, NORTH, 0), (0, -1, 0), (0, 0, 1), long, TALL, [], paint["e"], 3.0, 512, "e")
sheet("wall-w", (WEST, SOUTH, 0), (0, 1, 0), (0, 0, 1), long, TALL,
      [(a - SOUTH, b - SOUTH, SILL, LINTEL) for a, b in WINDOWS], paint["w"], 3.0, 512, "w")

# Fittings, all of a wall in one picture: skirting, windows, curtains, door, pictures, clock.
fit: dict[str, list] = {k: [] for k in "nesw"}
SKIRT = dict(bevel=0.006)
fit["n"].append(box("s", (WEST, NORTH - 0.016, 0), (EAST, NORTH, 0.09), WHITE, **SKIRT))
fit["s"].append(box("s", (WEST, SOUTH, 0), (EAST, SOUTH + 0.016, 0.09), WHITE, **SKIRT))
fit["w"].append(box("s", (WEST, SOUTH, 0), (WEST + 0.016, NORTH, 0.09), WHITE, **SKIRT))
DOOR = (1.62, 2.44)
fit["e"] += [box("s", (EAST - 0.016, SOUTH, 0), (EAST, DOOR[0] - 0.08, 0.09), WHITE, **SKIRT),
             box("s", (EAST - 0.016, DOOR[1] + 0.08, 0), (EAST, NORTH, 0.09), WHITE, **SKIRT)]
brass = material("brass", (0.72, 0.52, 0.25), 0.3, 1.0)
for lo, hi in (((DOOR[0] - 0.08, 0), (DOOR[0], 2.13)), ((DOOR[1], 0), (DOOR[1] + 0.08, 2.13)), ((DOOR[0] - 0.08, 2.05), (DOOR[1] + 0.08, 2.13))):
    fit["e"].append(box("frame", (EAST - 0.028, lo[0], lo[1]), (EAST, hi[0], hi[1]), WHITE))
fit["e"].append(box("door", (EAST - 0.012, DOOR[0], 0.005), (EAST, DOOR[1], 2.05), WHITE, bevel=0))
for z0, z1 in ((0.18, 0.92), (1.06, 1.9)):
    for y0, y1 in ((DOOR[0] + 0.1, DOOR[0] + 0.38), (DOOR[1] - 0.38, DOOR[1] - 0.1)):
        fit["e"].append(box("panel", (EAST - 0.02, y0, z0), (EAST - 0.004, y1, z1), WHITE, bevel=0.007))
fit["e"] += [box("handle", (EAST - 0.065, DOOR[0] + 0.05, 0.985), (EAST - 0.05, DOOR[0] + 0.18, 1.005), brass),
             box("handle", (EAST - 0.06, DOOR[0] + 0.05, 0.985), (EAST - 0.01, DOOR[0] + 0.066, 1.005), brass)]

linen = material("linen", image=TEX.format("rough_linen", "Diffuse"), tint=(1, 1, 1), rough=0.95)
_l = linen.node_tree
_b = _l.nodes["Principled BSDF"]
_l.links.remove(_b.inputs["Base Color"].links[0])
_b.inputs["Base Color"].default_value = (0.78, 0.70, 0.58, 1)
_t, _m = _l.nodes.new("ShaderNodeBsdfTranslucent"), _l.nodes.new("ShaderNodeMixShader")  # light comes through
_t.inputs["Color"].default_value, _m.inputs["Fac"].default_value = (0.85, 0.72, 0.55, 1), 0.35
_l.links.new(_b.outputs[0], _m.inputs[1]), _l.links.new(_t.outputs[0], _m.inputs[2])
_l.links.new(_m.outputs[0], _l.nodes["Material Output"].inputs[0])
dark = material("dark metal", (0.03, 0.03, 0.032), 0.4, 0.6)


def curtain(y0, y1, at):
    steps, rows, folds = 60, 7, round((y1 - y0) / 0.095)
    v = []
    for k in range(rows + 1):
        z = 2.44 - (2.44 - 0.03) * k / rows
        for i in range(steps + 1):
            s = i / steps
            wave = math.sin(s * folds * 2 * math.pi + 0.35 * math.sin(3 * s + k * 0.12)) * (0.022 + 0.018 * k / rows)
            v.append((at + wave, y0 + (y1 - y0) * s, z))
    n = steps + 1
    f = [(k * n + i, k * n + i + 1, (k + 1) * n + i + 1, (k + 1) * n + i) for k in range(rows) for i in range(steps)]
    f = [q[::-1] for q in f]
    return add("curtain", v, f, linen, smooth=True)


for a, b in WINDOWS:
    out = WEST - REVEAL
    # The opening's four sides, seen from inside, and the window in it.
    for lo, hi in (((out, a, SILL - 0.03), (WEST + 0.05, b, SILL)), ((out, a - 0.02, SILL), (WEST, a, LINTEL)),
                   ((out, b, SILL), (WEST, b + 0.02, LINTEL)), ((out, a, LINTEL), (WEST, b, LINTEL + 0.02))):
        fit["w"].append(box("reveal", lo, hi, WHITE, bevel=0.003))
    mid = (a + b) / 2
    for y0, y1, z0, z1 in ((a, a + 0.06, SILL, LINTEL), (b - 0.06, b, SILL, LINTEL), (a, b, SILL, SILL + 0.06), (a, b, LINTEL - 0.06, LINTEL),
                           (mid - 0.035, mid + 0.035, SILL, LINTEL), (a, b, 1.72, 1.755)):
        fit["w"].append(box("sash", (out + 0.02, y0, z0), (out + 0.07, y1, z1), WHITE, bevel=0.005))
    fit["w"].append(box("rod", (WEST + 0.075, a - 0.36, 2.45), (WEST + 0.095, b + 0.36, 2.47), dark, bevel=0.008))
    fit["w"] += [curtain(a - 0.33, a + 0.07, WEST + 0.085), curtain(b - 0.07, b + 0.33, WEST + 0.085)]


def print_art(kind):
    """A picture for the wall, made here."""
    im = Image.new("RGB", (900, 1200), "#efe6d6")
    d = ImageDraw.Draw(im)
    if kind == 0:
        for r, c in ((330, "#c8643c"), (250, "#efe6d6"), (190, "#d99a3d"), (110, "#efe6d6"), (60, "#2f4a48")):
            d.pieslice((450 - r, 640 - r, 450 + r, 640 + r), 180, 360, fill=c)
        d.rectangle((120, 640, 780, 652), fill="#2f4a48")
        d.ellipse((560, 190, 700, 330), fill="#2f4a48")
        d.rectangle((120, 700, 780, 860), fill="#5d7f78")
        d.rectangle((120, 880, 560, 960), fill="#d99a3d")
    elif kind == 1:
        d.rounded_rectangle((180, 160, 520, 900), 170, fill="#5d7f78")
        d.rounded_rectangle((400, 420, 720, 1040), 160, fill="#c8643c")
        d.rounded_rectangle((400, 420, 520, 900), 60, fill="#2f4a48")
        d.ellipse((600, 170, 740, 310), fill="#d99a3d")
    else:
        im = Image.new("RGB", (1500, 950), "#ece2cf")
        d = ImageDraw.Draw(im)
        d.ellipse((930, 150, 1180, 400), fill="#d9793f")
        for base, c, seed in ((430, "#b9c4b4", 1), (540, "#86a096", 4), (650, "#4f716b", 9), (770, "#2b4644", 6)):
            pts = [(x, base + 55 * math.sin(x / 190 + seed) + 32 * math.sin(x / 71 + 2 * seed)) for x in range(80, 1421, 6)]
            d.polygon([(80, 870), *pts, (1420, 870)], fill=c)
        d.rectangle((0, 870, 1500, 950), fill="#ece2cf")
    return im.filter(ImageFilter.GaussianBlur(0.8))


def framed(kind, side, along, z, w, h, frame):
    """A framed print, flat on a wall, its middle `along` it at height `z`."""
    def flat(name, x0, x1, z0, z1, d0, d1, mat, bevel=0.003):
        return box(name, (x0, -d1, z0), (x1, -d0, z1), mat, bevel)
    b = 0.022
    parts = [flat("f", -w / 2, w / 2, h / 2 - b, h / 2, 0.002, 0.03, frame), flat("f", -w / 2, w / 2, -h / 2, b - h / 2, 0.002, 0.03, frame),
             flat("f", -w / 2, b - w / 2, -h / 2, h / 2, 0.002, 0.03, frame), flat("f", w / 2 - b, w / 2, -h / 2, h / 2, 0.002, 0.03, frame)]
    x, y = w / 2 - b, h / 2 - b
    art = add("art", [(-x, -0.012, -y), (x, -0.012, -y), (x, -0.012, y), (-x, -0.012, y)], [(0, 1, 2, 3)],
              material(f"art{kind}", rough=0.5, image=picture(f"art{kind}", print_art(kind))), [(0, 0), (1, 0), (1, 1), (0, 1)])
    ob = join("framed", [art, *parts])
    at = {"n": (along, NORTH), "s": (along, SOUTH), "e": (EAST, along), "w": (WEST, along)}[side]
    fit[side].append(put(ob, *at, z, SIDES[side]))


oak = material("oak", (0.42, 0.26, 0.13), 0.5)
framed(2, "s", 0.95, 1.62, 1.26, 0.8, oak)
framed(0, "e", 0.92, 1.62, 0.48, 0.64, dark)
framed(1, "e", 0.26, 1.62, 0.48, 0.64, dark)
clock = put(model("wall_clock", scale=1.15), 0, 0, 0)
put(clock, -1.32, NORTH - 0.03, 1.72)
thing("clock", clock)
fit["n"].append(clock)

# ---- north: the television ----------------------------------------------------------------------------------
sideboard = bake(put(model("modern_wooden_cabinet", tris=6000), 0.35, NORTH - 0.3), size=1024)
gloss = material("screen", (0.006, 0.007, 0.009), 0.12, coat=0.4)
rim = material("rim", (0.02, 0.02, 0.022), 0.35, 0.5)
tv_x, tv_y, tv_z = 0.35, NORTH - 0.28, 0.68 + 0.075
tv = join("tv", [box("t", (tv_x - 0.615, tv_y, tv_z), (tv_x + 0.615, tv_y + 0.035, tv_z + 0.705), rim, 0.006),
                 box("t", (tv_x - 0.603, tv_y - 0.002, tv_z + 0.014), (tv_x + 0.603, tv_y + 0.01, tv_z + 0.693), gloss, 0),
                 box("t", (tv_x - 0.05, tv_y + 0.005, 0.69), (tv_x + 0.05, tv_y + 0.03, tv_z + 0.05), rim),
                 box("t", (tv_x - 0.26, tv_y - 0.09, 0.68), (tv_x + 0.26, tv_y + 0.12, 0.692), rim)])
thing("tv", tv)
bake(tv, size=512)
shelves = bake(put(model("wooden_display_shelves_01"), 2.3, NORTH - 0.2, 0, 90), size=768)

# ---- plants ---------------------------------------------------------------------------------------------------
tree = model("pachira_aquatica_01", want=("_d",), scale=0.86, tris=12000)
pot = lathe("pot", [(0.001, 0), (0.15, 0), (0.165, 0.02), (0.205, 0.34), (0.205, 0.36), (0.188, 0.36), (0.18, 0.3), (0.001, 0.3)],
            material("pot", (0.80, 0.77, 0.70), 0.45))
earth = lathe("earth", [(0.001, 0.312), (0.186, 0.305)], material("earth", (0.05, 0.034, 0.022), 1.0))
pot = join("tree-pot", [pot, earth])
TREE = (-2.45, 2.95)
bake(put(pot, *TREE), size=256)
bake(put(tree, TREE[0] + 0.02, TREE[1], 0.3, 40), "leaf", both=True)
bench = bake(put(model("small_wooden_table_01"), WEST + 0.36, 0.25, 0, 90), size=512)
fern = put(model("potted_plant_02", scale=0.8, tris=12000), WEST + 0.36, 0.27, top_at(WEST + 0.36, 0.27), 200)
thing("potted plant", fern)
bake(fern, "leaf", both=True)

# ---- east: the desk --------------------------------------------------------------------------------------------
desk = bake(put(model("wooden_table_02", scale=0.94), EAST - 0.42, 0.55, 0, 90), size=1024)


def cane(ob):
    """The chair's woven back is modelled strand by strand, half a million triangles: a picture of it on a sheet instead."""
    if ob.name != "cane_chair":
        return None
    p = np.array([ob.matrix_world @ v.co for v in list(ob.data.vertices)[::7]])
    turn, away, mid = np.arctan2(p[:, 0], p[:, 1] + 0.11), np.hypot(p[:, 0], p[:, 1] + 0.11), (p[:, 2].min() + p[:, 2].max()) / 2
    a, z = np.linspace(turn.min(), turn.max(), 37), np.linspace(0, 1, 7)
    edge = [p[abs(turn - t) < 0.05, 2] for t in a]
    fit_ = np.polynomial.polynomial.polyfit(turn, away, 8)
    lean = np.polyfit(p[:, 2] - mid, away - np.polynomial.polynomial.polyval(turn, fit_), 1)
    verts, uv = [], []
    for up in z:
        for t, e in zip(a, edge):
            h = e.min() - 0.003 + (e.max() - e.min() + 0.006) * up
            d = np.polynomial.polynomial.polyval(t, fit_) + np.polyval(lean, h - mid)
            verts.append((d * math.sin(t), d * math.cos(t) - 0.11, h))
            uv.append((t * 0.27 / 0.056, h / 0.056))
    n = len(a)
    faces = [(k * n + i, k * n + i + 1, (k + 1) * n + i + 1, (k + 1) * n + i) for k in range(len(z) - 1) for i in range(n - 1)]
    big, cells = 1024, 4
    im = Image.new("RGBA", (big, big), (150, 108, 62, 0))
    d, u = ImageDraw.Draw(im), big // cells
    for lay, c in ((0, (176, 132, 82, 255)), (1, (205, 163, 108, 255)), (2, (222, 183, 127, 255))):
        for k in range(-cells, 2 * cells + 1):
            for s_ in (0.40, 0.60) if lay else (0,):
                at_ = (k + s_) * u
                if lay == 0:
                    d.line((k * u, 0, k * u + big, big), fill=c, width=26), d.line((k * u, big, k * u + big, 0), fill=c, width=26)
                elif lay == 1:
                    d.line((0, at_, big, at_), fill=c, width=24)
                else:
                    d.line((at_, 0, at_, big), fill=c, width=24)
    path = args.work / "cane.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    im.resize((512, 512), Image.Resampling.LANCZOS).save(path)
    m = material("cane", rough=0.6, image=bpy.data.images.load(str(path.absolute())))
    t = next(x for x in m.node_tree.nodes if x.type == "TEX_IMAGE")
    m.node_tree.links.new(t.outputs["Alpha"], m.node_tree.nodes["Principled BSDF"].inputs["Alpha"])
    return add("weave", verts, faces, m, [uv[i] for q in faces for i in q], smooth=True)


chair = put(model("cane_chair", swap=cane, tris=13000), 1.98, 1.02, 0, 108)
chair.name = "chair"
thing("chair", chair)
bake(split(chair, "cane"), "leaf", both=True, even=True)
bake(chair, size=1024)
DESK = top_at(EAST - 0.4, 0.55)


def bottle(name, color, x, y, z, turn):
    ob = model("bottle_matte", tris=3400, scale=1.04)
    body, strap = material(name, color, 0.32, coat=0.25), material("strap", (0.02, 0.02, 0.022), 0.7)
    for slot in ob.material_slots:
        slot.material = strap if "ubber" in slot.material.name else body
    ob.name = ob.data.name = name
    put(ob, x, y, z, turn)
    thing(name.replace("-", " "), ob)
    return bake(ob, size=384, quality=92)


bottle("red-bottle", (0.62, 0.012, 0.012), EAST - 0.62, 0.42, DESK, 160)
bake(put(model("open_book", scale=0.85, tris=3000), EAST - 0.42, 0.8, DESK, -100), size=512)
lamp = put(model("industrial_pipe_lamp", scale=1.15, tris=3500), EAST - 0.25, 0.17, DESK, -60)
bake(lamp, size=512)

# ---- south: where one sits -------------------------------------------------------------------------------------
rug_mat = material("rug", rough=1.0, image=TEX.format("curly_teddy_natural", "Diffuse"), tint=(1.0, 0.95, 0.88), bump=TEX.format("curly_teddy_natural", "nor_gl"))
RUG = (-0.35, 2.35, -2.75, -1.2)
rx0, rx1, ry0, ry1 = RUG
rug = sheet("rug", (rx0, ry0, 0.012), (1, 0, 0), (0, 1, 0), rx1 - rx0, ry1 - ry0, [], rug_mat, 0.6, 384, None)
bake(join("rug-edge", [box("e", lo, hi, material("binding", (0.13, 0.17, 0.15), 0.9), 0.003) for lo, hi in (
    ((rx0 - 0.03, ry0 - 0.03, 0), (rx1 + 0.03, ry0, 0.014)), ((rx0 - 0.03, ry1, 0), (rx1 + 0.03, ry1 + 0.03, 0.014)),
    ((rx0 - 0.03, ry0, 0), (rx0, ry1, 0.014)), ((rx1, ry0, 0), (rx1 + 0.03, ry1, 0.014)))]), size=256)


def cloth(ob, colour=(0.64, 0.55, 0.44)):
    """The sofa's one picture is too coarse for its cloth: weave linen into those parts, and keep the wood as it is."""
    m, mesh = ob.data.materials[0], ob.data
    nodes, links = m.node_tree.nodes, m.node_tree.links
    b = nodes["Principled BSDF"]
    own = next(n for n in nodes if n.type == "TEX_IMAGE" and n.image.name.endswith("_clr"))
    im = own.image
    w, h = im.size
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)
    # Cloth is pale and wood is not, but both have specks of the other: so each loose piece of the mesh is one or the other.
    piece = np.arange(len(mesh.vertices))
    ends = np.array([e.vertices for e in mesh.edges])
    while True:
        low = np.minimum(piece[ends[:, 0]], piece[ends[:, 1]])
        before = piece.copy()
        np.minimum.at(piece, ends[:, 0], low), np.minimum.at(piece, ends[:, 1], low)
        piece = piece[piece]
        if (piece == before).all():
            break
    at, uv = np.empty(len(mesh.loops), np.int32), np.empty(len(mesh.loops) * 2, np.float32)
    mesh.loops.foreach_get("vertex_index", at)
    mesh.uv_layers.active.data.foreach_get("uv", uv)
    x, y = (uv.reshape(-1, 2) % 1 * (w - 1, h - 1)).astype(int).T
    pale, wood = px[y, x, :3].min(-1), px[..., :3].min(-1) < 0.42
    is_cloth = np.zeros(len(mesh.vertices), np.float32)
    for k in np.unique(piece):
        is_cloth[piece == k] = np.median(pale[piece[at] == k]) > 0.45
    print("@@ cloth:", len(np.unique(piece)), "pieces,", round(float(is_cloth.mean()), 2), "of the corners")
    mesh.attributes.new("cloth", "FLOAT", "POINT").data.foreach_set("value", is_cloth)
    px[~wood, :3] = np.median(px[wood][:, :3], 0)  # the pale specks on the wood
    im.pixels.foreach_set(px.ravel())
    im.update()
    which = nodes.new("ShaderNodeAttribute")
    which.attribute_name = "cloth"
    linen_ = np.asarray(Image.open(args.assets / TEX.format("rough_linen", "Diffuse")).convert("RGB"), np.float32) / 255
    mean = (((linen_ + 0.055) / 1.055) ** 2.4).mean((0, 1))
    weave, place, at, mix, tint, less = (nodes.new(f"ShaderNode{k}") for k in ("TexImage", "TexCoord", "Mapping", "Mix", "Mix", "Math"))
    weave.image, weave.projection, weave.projection_blend = load_image(TEX.format("rough_linen", "Diffuse")), "BOX", 0.3
    at.inputs["Scale"].default_value = (2.6, 2.6, 2.6)
    links.new(place.outputs["Object"], at.inputs[0]), links.new(at.outputs[0], weave.inputs[0])
    tint.data_type, tint.blend_type, mix.data_type = "RGBA", "MULTIPLY", "RGBA"
    tint.inputs["Factor"].default_value = 1
    tint.inputs["B"].default_value = (*(c / float(k) for c, k in zip(colour, mean)), 1)
    links.new(weave.outputs["Color"], tint.inputs["A"])
    links.new(which.outputs["Fac"], mix.inputs["Factor"])
    links.new(own.outputs["Color"], mix.inputs["A"]), links.new(tint.outputs["Result"], mix.inputs["B"])
    links.new(mix.outputs["Result"], b.inputs["Base Color"])
    less.operation = "SUBTRACT"
    less.inputs[0].default_value = 1
    links.new(which.outputs["Fac"], less.inputs[1])
    links.new(less.outputs[0], next(n for n in nodes if n.type == "NORMAL_MAP").inputs["Strength"])


sofa = model("sofa", scale=0.85, tris=17000)
cloth(sofa)
bake(put(sofa, 1.0, SOUTH + 0.52, 0, 180), size=1024)
thing("couch", sofa)
table = bake(put(model("modern_coffee_table_01"), 1.0, -1.93, 0.012, 90), size=1024)
TABLE = top_at(0.7, -1.9)
bowl = put(model("wooden_bowl_01", scale=0.95, tris=2500), 1.12, -1.95, TABLE)
apple = model("food_apple_01", tris=1000)
apples = [put(apple, 0.72, -1.83, TABLE, 20)]
thing("apple", apple)
bake(apple, size=256, quality=92)
for i, (dx, dy, dz) in enumerate(((-0.05, 0.03, 0.022), (0.05, 0.035, 0.024), (0.0, -0.055, 0.024))):
    other = model("food_apple_01", tris=600, scale=0.95)
    other.name = f"apple-{i}"
    apples.append(put(other, 1.12 + dx, -1.95 + dy, TABLE + dz, 80 * i, Matrix.Rotation(0.25 * (i - 1), 4, "X")))
bake(join("fruit-bowl", [bowl, *apples[1:]]), size=512)

side = bake(put(model("side_table_01"), -0.72, -2.62), size=768)
bottle("blue-bottle", (0.008, 0.095, 0.62), -0.72, -2.54, top_at(-0.72, -2.54), 20)

lounge = bake(put(model("mid_century_lounge_chair", scale=0.92), -2.12, -2.1, 0, 132), size=768)
stand = put(model("floor_lamp", tris=5000, scale=1.02), -2.72, -2.98)
shade = bpy.data.materials.new("shade")
shade.use_nodes = True
_n = shade.node_tree
_e, _p = _n.nodes.new("ShaderNodeEmission"), _n.nodes["Principled BSDF"]
_a = _n.nodes.new("ShaderNodeAddShader")
_p.inputs["Base Color"].default_value = (0.85, 0.78, 0.66, 1)
_e.inputs["Color"].default_value, _e.inputs["Strength"].default_value = (1.0, 0.72, 0.42, 1), 0.75
_n.links.new(_p.outputs[0], _a.inputs[0]), _n.links.new(_e.outputs[0], _a.inputs[1])
_n.links.new(_a.outputs[0], _n.nodes["Material Output"].inputs[0])
for slot in stand.material_slots:
    if "polyester" in slot.material.name:
        slot.material = shade
bake(stand, size=384)

# ---- south-east: shelves, and the backpack beside them -----------------------------------------------------------
CAB = (EAST - 0.27, -1.98)
cabinet = bake(put(model("drawer_cabinet", tris=6000), *CAB, 0, -90), size=1024)
bag = put(model("backpack", scale=0.9, tris=10000), EAST - 0.42, -0.72, 0, -72)
thing("backpack", bag)


def leather(name, light):
    """The maker's name off the bag, and its leather a little lighter: it stands in a dark corner."""
    im = bpy.data.images[name]
    n = im.size[0]
    px = np.empty(n * n * 4, np.float32)
    im.pixels.foreach_get(px)
    px = px.reshape(n, n, 4)[::-1].copy()
    k = n / 1024
    yy, xx = np.mgrid[0:n, 0:n] / k
    for cx, cy, turn, long_, high, dx, dy in ((322, 453, 46, 62, 20, -46, 44), (740, 888, 90, 80, 22, 44, 0)):
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        along, across = (xx - cx) * c + (yy - cy) * s, -(xx - cx) * s + (yy - cy) * c
        soft = np.clip(1.5 - np.maximum(abs(along) - long_, abs(across) - high) / 3, 0, 1)[..., None]
        px[..., :3] = px[..., :3] * (1 - soft) + np.roll(px, (round(-dy * k), round(-dx * k)), (0, 1))[..., :3] * soft
    px[..., :3] = np.clip(px[..., :3] * light, 0, 1)
    im.pixels.foreach_set(px[::-1].ravel())
    im.update()


leather("Bag Leather_BaseColor_sRGB", 1.35), leather("Bag Leather_Normal_Raw", 1)
leather("Bag Leather_Metallic_Raw-Bag Leather_Roughness_Raw", 1)
bake(bag, size=1024, quality=88)

with bpy.data.libraries.load(str(args.assets / "book_set/book_set.blend"), link=False) as (src, dst):
    dst.objects = sorted(n for n in src.objects if n.startswith(("book_hard", "book_soft")))
BOOKS = [o for o in dst.objects if o is not None and o.type == "MESH"]
random.shuffle(BOOKS)


def row(count, start, step, z, turn, lean=0.0):
    """Books side by side on a shelf, their backs towards the room."""
    out, at = [], 0.0
    for _ in range(count):
        ob = BOOKS.pop()
        S.collection.objects.link(ob)
        ob.location, ob.rotation_euler = (0, 0, 0), (0, 0, 0)
        bpy.context.view_layer.update()
        flatten(ob)
        lo, hi = bounds(ob)
        ob.data.transform(Matrix.Translation((-lo[0], -(lo[1] + hi[1]) / 2, -lo[2])))
        across = float(hi[0] - lo[0]) + 0.001
        weld = ob.modifiers.new("w", "WELD")
        weld.merge_threshold = 1e-5
        mod = ob.modifiers.new("d", "DECIMATE")
        mod.ratio = 0.08
        out.append(put(ob, start[0] + step[0] * at, start[1] + step[1] * at, z, turn))
        at += across
    return out


levels = [top_at(CAB[0], CAB[1], z) for z in (2.2, 1.62, 1.25)]
books = row(9, (CAB[0] - 0.03, CAB[1] + 0.47), (0, -1), levels[1], -90) + row(7, (CAB[0] - 0.03, CAB[1] + 0.12), (0, -1), levels[2], -90)
bays = {}
for bx in (1.95, 2.3, 2.65):
    for bz in (0.95, 1.3, 1.5):
        bays[bx, bz] = top_at(bx, NORTH - 0.2, bz)
books += row(5, (1.8, NORTH - 0.2), (1, 0), bays[1.95, 1.3], 0) + row(6, (2.5, NORTH - 0.2), (1, 0), bays[2.65, 0.95], 0)
bake(join("books", books), size=1024)
small = [put(model("ceramic_vase_02", tris=1500, scale=0.7), CAB[0], CAB[1] - 0.27, levels[1]),
         put(model("wooden_bowl_02", tris=2000, scale=1.3), CAB[0], CAB[1] + 0.3, levels[0]),
         put(model("ceramic_vase_02", tris=1500, scale=0.66), 2.3, NORTH - 0.2, bays[2.3, 0.95]),
         put(model("ceramic_vase_02", tris=2000, scale=0.95), -0.55, NORTH - 0.3, top_at(-0.55, NORTH - 0.3), 40)]
bake(join("ornaments", small), size=512)
succulent = put(model("potted_plant_04", tris=3000), 1.25, NORTH - 0.3, top_at(1.25, NORTH - 0.3), 30)
bake(succulent, "leaf", both=True)

# ---- the ceiling lamp over the desk, and the landing mat ------------------------------------------------------------
globe = model("modern_ceiling_lamp_01", scale=0.82, tris=2500)
put(globe, EAST - 0.5, 0.55, TALL - float(bounds(globe)[1][2]))
glow = material("globe", (1.0, 0.86, 0.66), 0.3, glow=1.1)
GLOBE = float(bounds(globe)[0][2]) + 0.17
_z = np.array([(p.center.z, p.index) for p in globe.data.polygons])
globe.data.materials.append(glow)
_c = Vector((EAST - 0.5, 0.55, 0))
for p in globe.data.polygons:
    if p.center.z < GLOBE + 0.09 and (p.center - Vector((_c.x, _c.y, p.center.z))).length > 0.02:
        p.material_index = len(globe.data.materials) - 1
bake(globe, size=256, wall="top")

mat_picture = Image.new("RGB", (1024, 1024), "#262829")
_d = ImageDraw.Draw(mat_picture)
_d.ellipse((60, 60, 964, 964), outline="#e9e4d8", width=26)
for _x in (372, 612):
    _d.rounded_rectangle((_x, 320, _x + 40, 704), 8, fill="#e9e4d8")
_d.rounded_rectangle((372, 492, 652, 532), 8, fill="#e9e4d8")
_d.polygon([(512, 150), (556, 214), (468, 214)], fill="#d9793f")
R, N = 0.31, 72
ring = [(R * math.cos(2 * math.pi * i / N), R * math.sin(2 * math.pi * i / N)) for i in range(N)]
mat_top = add("mat", [(x, y, 0.008) for x, y in ring], [tuple(range(N))],
              material("mat", rough=0.85, image=picture("mat", mat_picture.filter(ImageFilter.GaussianBlur(1)))),
              [(0.5 + x / R / 2, 0.5 + y / R / 2) for x, y in ring])
mat_side = add("mat-side", [(x, y, z) for z in (0, 0.008) for x, y in ring],
               [(i, (i + 1) % N, N + (i + 1) % N, N + i) for i in range(N)], material("mat side", (0.02, 0.02, 0.02), 0.9))
bake(join("landing-mat", [mat_top, mat_side]), size=512)

for side_name, parts in fit.items():
    bake(join(f"fittings-{side_name}", parts), size=1024 if side_name in "we" else 512, wall=side_name, both=side_name == "w")

# ---- light ------------------------------------------------------------------------------------------------------
view = Image.open(args.assets / "tex/meadow.jpg").crop((500, 1050, 2850, 2420)).resize((1174, 684), Image.Resampling.LANCZOS)
view = Image.fromarray(np.uint8(255 * np.clip((np.asarray(view.filter(ImageFilter.GaussianBlur(1.6))) / 255.0) ** 0.8 * 1.02 + 0.03, 0, 1)))
far, y0, y1, z1 = WEST - 0.6, SOUTH + 0.3, NORTH - 0.3, TALL - 0.05
outside = add("outside", [(far, y0, 0), (far, y1, 0), (far, y1, z1), (far, y0, z1)], [(0, 1, 2, 3)], material("outside"))
layer = outside.data.uv_layers.new(name="bake")
for loop in outside.data.loops:
    co = outside.data.vertices[loop.vertex_index].co
    layer.data[loop.index].uv = ((co.y - y0) / (y1 - y0), co.z / z1)
outside_picture = picture("outside", view)
o = outside.data.materials[0].node_tree
em, tx = o.nodes.new("ShaderNodeEmission"), o.nodes.new("ShaderNodeTexImage")
tx.image, em.inputs["Strength"].default_value = outside_picture, 1.6
o.links.new(tx.outputs[0], em.inputs[0]), o.links.new(em.outputs[0], o.nodes["Material Output"].inputs[0])
for ray in ("diffuse", "shadow", "transmission"):
    setattr(outside, f"visible_{ray}", False)
BAKES.append(dict(ob=outside, name="outside", mode="picture", image=view, wall="w", quality=82, both=False, size=0))


def light(kind, at, power, color, *, size=0.1, towards=None, wide_=None, high=None, portal=False):
    data = bpy.data.lights.new(kind, kind)
    data.energy, data.color = power, color
    if kind == "SUN":
        data.angle = size
    elif kind == "AREA":
        data.shape, data.size, data.size_y = "RECTANGLE", wide_, high
        data.cycles.is_portal = portal
    else:
        data.shadow_soft_size = size
    ob = bpy.data.objects.new(kind, data)
    ob.location = at
    if towards is not None:
        ob.rotation_euler = Vector(towards).to_track_quat("-Z", "Y").to_euler()
    S.collection.objects.link(ob)
    return ob


light("SUN", (0, 0, 5), 9.0, (1.0, 0.86, 0.68), size=math.radians(1.2), towards=(1.0, -0.32, -0.74))
for a, b in WINDOWS:
    light("AREA", (WEST - REVEAL, (a + b) / 2, (SILL + LINTEL) / 2), 62, (0.86, 0.93, 1.0), towards=(1, 0, 0), wide_=b - a, high=LINTEL - SILL)
warm = (1.0, 0.70, 0.42)
light("POINT", (-2.72, -2.98, 1.34), 14, warm, size=0.06)
light("POINT", (EAST - 0.5, 0.55, GLOBE - 0.26), 16, warm, size=0.12)
light("POINT", (EAST - 0.36, 0.24, DESK + 0.24), 2.0, warm, size=0.03)
fill = light("AREA", (0.2, 0, TALL - 0.02), 60, (1.0, 0.95, 0.88), towards=(0, 0, -1), wide_=4.6, high=5.4)  # keeps the corners from going dark
fill.visible_glossy = fill.visible_camera = False
world = bpy.data.worlds.new("sky")
S.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.72, 0.84, 1.0, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.6

S.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
prefs.compute_device_type = "OPTIX"
prefs.get_devices()
for device in prefs.devices:
    device.use = device.type == "OPTIX"
S.cycles.device = "GPU"
S.cycles.sample_clamp_indirect = 6
S.cycles.max_bounces, S.cycles.diffuse_bounces, S.cycles.glossy_bounces = 8, 6, 3
S.view_settings.view_transform = "Standard"
S.view_settings.exposure = math.log2(EXPOSURE)

eye = bpy.data.objects.new("eye", bpy.data.cameras.new("eye"))
S.collection.objects.link(eye)
S.camera = eye
eye.location = (0, 0, 1.0)

count = {b["name"]: triangles(b["ob"]) for b in BAKES}
print("@@ triangles", sum(count.values()), dict(sorted(count.items(), key=lambda kv: -kv[1])[:14]), flush=True)
print("@@ things", THINGS, flush=True)

if args.preview:
    args.preview.mkdir(parents=True, exist_ok=True)
    S.cycles.samples, S.cycles.use_denoising = 40, True
    S.render.resolution_x, S.render.resolution_y = 640, 480
    eye.data.sensor_width = 36
    views = {f"look{n * 45:03}": ((0, 0, 1.0), n * 45, 10, 55.1) for n in range(8)}
    views |= {"photo": ((-0.35, 2.6, 1.05), 0, 10, 55), "sofa": ((0.9, -1.2, 1.1), 180, 14, 60), "chair": ((1.0, 0.6, 1.0), 70, 14, 55),
              "lounge": ((-1.2, -1.2, 1.0), 222, 14, 55), "corner-sw": ((-2.6, -2.9, 2.3), 42, 24, 75), "corner-ne": ((2.7, 3.2, 2.3), 218, 24, 75), "corner-nw": ((-2.6, 3.2, 2.3), 140, 24, 75),
              "blue": ((-0.35, -1.45, 1.0), 197, 12, 55), "red": ((1.5, 0.2, 1.1), 78, 12, 55), "bag": ((1.4, -0.4, 0.9), 104, 20, 55)}
    chosen = [v for v in args.views.split(",") if v] or list(views)
    for name in chosen:
        at, heading, down, fov = views[name]
        eye.location = at
        eye.data.angle = math.radians(fov)
        eye.rotation_euler = (math.radians(90 - down), 0, -math.radians(heading))
        S.render.filepath = str((args.preview / f"{name}.png").absolute())
        bpy.ops.render.render(write_still=True)
    sys.exit()

room = {"west": WEST, "east": EAST, "south": SOUTH, "north": NORTH, "tall": TALL}
export.bake_all(S, BAKES, args.work, args.samples, {n for n in args.only.split(",") if n}, args.part)
if not args.part:
    export.write(BAKES, args.work, args.out, EXPOSURE, {"room": room, "things": THINGS})
