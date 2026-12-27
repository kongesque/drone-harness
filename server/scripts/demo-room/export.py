"""Bake the light of build.py's room into pictures, and write them with the meshes into one .glb.

Every surface is drawn without any light of its own, by the server and by the web page, with the same few lines of
arithmetic (`drone_harness/simroom/scene.py` has them). A material's `extras.mode` says which:

- `baked`: the picture is what one sees.
- `lit`: a picture that repeats (floor, walls), times the light on it from a second picture.
- `leaf`: a picture with holes in it (leaves, the chair's cane), times the light in the corners of the mesh.
"""
from __future__ import annotations

import ctypes
import io
import json
import math
from pathlib import Path
import struct

import bpy
import bmesh
import numpy as np
from PIL import Image

SHOULDER = 0.62  # below this, light is shown as it is; above it bends towards white and never burns out


def tone(x):
    return np.where(x <= SHOULDER, x, SHOULDER + (1 - SHOULDER) * np.tanh((x - SHOULDER) / (1 - SHOULDER)))


def srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


def denoise(picture):
    """Intel's Open Image Denoise, called directly: its Python package cannot say that light goes above 1."""
    import importlib.util as util

    ctypes.CDLL(str(Path(bpy.__file__).parents[4] / "lib/libtbb.so.12"), mode=ctypes.RTLD_GLOBAL)  # the threads it needs
    lib = ctypes.CDLL(str(next(Path(util.find_spec("oidn").origin).parent.glob("lib.linux.x64/libOpenImageDenoise.so*"))))
    P, I, Z, N = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_char_p
    for name, result, takes in (("NewDevice", P, [I]), ("CommitDevice", None, [P]), ("NewFilter", P, [P, N]), ("CommitFilter", None, [P]),
                                ("SetSharedFilterImage", None, [P, N, P, I, Z, Z, Z, Z, Z]), ("SetFilter1b", None, [P, N, ctypes.c_bool]),
                                ("ExecuteFilter", None, [P]), ("ReleaseFilter", None, [P]), ("ReleaseDevice", None, [P])):
        call = getattr(lib, f"oidn{name}")
        call.restype, call.argtypes = result, takes
    source = np.ascontiguousarray(picture, np.float32)
    result = np.zeros_like(source)
    device = lib.oidnNewDevice(0)
    lib.oidnCommitDevice(device)
    work = lib.oidnNewFilter(device, b"RT")
    h, w = source.shape[:2]
    for name, a in ((b"color", source), (b"output", result)):
        lib.oidnSetSharedFilterImage(work, name, a.ctypes.data, 3, w, h, 0, 0, 0)
    lib.oidnSetFilter1b(work, b"hdr", True)
    lib.oidnCommitFilter(work)
    lib.oidnExecuteFilter(work)
    lib.oidnReleaseFilter(work)
    lib.oidnReleaseDevice(device)
    return result


# ---- baking -----------------------------------------------------------------------------------------------
def _shape(b):
    size = b["size"]
    return size if isinstance(size, tuple) else (size, size)


def _unwrap(ob):
    """A second set of texture coordinates in which no two faces share a place: the model's own where they are so."""
    tile, layer = ob.data.uv_layers["tile"], ob.data.uv_layers.new(name="bake")
    uv = np.empty(len(ob.data.loops) * 2, np.float32)
    tile.data.foreach_get("uv", uv)
    ob.data.uv_layers.active = tile
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    own = False
    if uv.min() > -1e-4 and uv.max() < 1.0001 and uv.max() > 0.3:
        bpy.context.scene.tool_settings.use_uv_select_sync = False
        bpy.ops.uv.select_all(action="DESELECT")
        bpy.ops.uv.select_overlap()
        mesh = bmesh.from_edit_mesh(ob.data)
        shared = sum(f.calc_area() for f in mesh.faces if any(c.uv_select_vert for c in f.loops)) / sum(f.calc_area() for f in mesh.faces)
        own = shared < 0.004
        print("@@ uv", ob.name, "shared", round(shared, 3), flush=True)
    if own:
        bpy.ops.object.mode_set(mode="OBJECT")
        ob.select_set(False)
        ob.data.uv_layers["bake"].data.foreach_set("uv", uv)
        return
    ob.data.uv_layers.active = ob.data.uv_layers["bake"]
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.002, area_weight=0.0, correct_aspect=True, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.select_set(False)
    ob.data.uv_layers["tile"].active_render = True


def _target(ob, image):
    """Every material of the object writes into this picture; returns what undoes it."""
    made = []
    for m in {m for m in ob.data.materials if m}:
        node = m.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = image
        m.node_tree.nodes.active = node
        made.append((m, node))
    return lambda: [m.node_tree.nodes.remove(n) for m, n in made]


def _bake_one(S, b, work, samples):
    ob, mode = b["ob"], b["mode"]
    S.cycles.samples = samples
    for other in S.objects:
        other.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    ob.data.uv_layers.active = ob.data.uv_layers["bake"] if "bake" in ob.data.uv_layers else ob.data.uv_layers[0]
    S.render.bake.view_from = "ACTIVE_CAMERA"
    if mode == "leaf":
        mesh = ob.data
        light = mesh.color_attributes.new("light", "FLOAT_COLOR", "POINT")
        mesh.color_attributes.active_color = light
        bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, target="VERTEX_COLORS")
        out = np.empty(len(mesh.vertices) * 4, np.float32)
        mesh.color_attributes["light"].data.foreach_get("color", out)
        light = _through_holes(mesh, out.reshape(-1, 4)[:, :3])
        if b["even"]:  # too many holes for its few corners: what most of the lit ones get
            light[:] = np.percentile(light, 75, axis=0)
        np.save(work / f"{b['name']}.npy", light)
        return
    w, h = _shape(b)
    image = bpy.data.images.new("target", w, h, float_buffer=True, alpha=False)
    image.colorspace_settings.name = "Non-Color"
    undo = _target(ob, image)
    unplug = []
    if mode == "lit":  # the light alone; the fine relief is in the repeated picture already
        for m in ob.data.materials:
            for link in list(m.node_tree.nodes["Principled BSDF"].inputs["Normal"].links):
                unplug.append((m.node_tree, link.from_socket, link.to_socket))
                m.node_tree.links.remove(link)
    kind = dict(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}) if mode == "lit" else dict(type="COMBINED")
    bpy.ops.object.bake(**kind, margin=max(6, w // 128), margin_type="EXTEND", target="IMAGE_TEXTURES", use_clear=True)
    undo()
    for tree, a, c in unplug:
        tree.links.new(a, c)
    px = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(px)
    bpy.data.images.remove(image)
    np.save(work / f"{b['name']}.npy", denoise(px.reshape(h, w, 4)[::-1, :, :3]).astype(np.float16))


def _through_holes(mesh, light):
    """A corner of the mesh that lies in a hole of its picture gets no light: it takes that of its neighbours."""
    at, slot = np.empty(len(mesh.loops), np.int32), np.empty(len(mesh.polygons), np.int32)
    mesh.loops.foreach_get("vertex_index", at)
    mesh.polygons.foreach_get("material_index", slot)
    sizes = np.array([p.loop_total for p in mesh.polygons])
    slot, uv = np.repeat(slot, sizes), np.empty(len(at) * 2, np.float32)
    mesh.uv_layers["tile"].data.foreach_get("uv", uv)
    uv, known = uv.reshape(-1, 2) % 1, np.ones(len(light), bool)
    for i, m in enumerate(mesh.materials):
        image, _, alpha = _source(m)
        if alpha:
            w, h = image.size
            px = np.empty(w * h * 4, np.float32)
            image.pixels.foreach_get(px)
            mine = slot == i
            u, v = np.minimum(uv[mine] * (w, h), (w - 1, h - 1)).astype(int).T
            known[at[mine]] &= px.reshape(h, w, 4)[v, u, 3] > 0.9
    edges = np.array([e.vertices for e in mesh.edges])
    light = light.copy()
    for _ in range(40):
        total, count = np.zeros_like(light), np.zeros(len(light))
        for a, b in (edges.T, edges.T[::-1]):
            np.add.at(total, a, light[b] * known[b, None])
            np.add.at(count, a, known[b])
        new = ~known & (count > 0)
        if not new.any():
            break
        light[new], known[new] = total[new] / count[new, None], True
    return light


def bake_all(S, bakes, work, samples, only, part):
    work.mkdir(parents=True, exist_ok=True)
    for b in bakes:
        if b["mode"] == "baked":
            _unwrap(b["ob"])
    todo = [b for b in bakes if b["mode"] != "picture" and (b["name"] in only if only else not (work / f"{b['name']}.npy").exists())]
    if part:
        k, n = map(int, part.split("/"))
        todo = sorted(todo, key=lambda b: -_shape(b)[0] if b["mode"] != "leaf" else 0)[k - 1::n]
    for b in todo:
        print("@@ baking", b["name"], b["mode"], b["size"], flush=True)
        _bake_one(S, b, work, samples)


# ---- writing ----------------------------------------------------------------------------------------------
def _webp(im, quality):
    out = io.BytesIO()
    im.save(out, "WEBP", quality=quality, method=6, exact=True)
    return out.getvalue()


def _source(mat):
    """A material's own picture and its paint (a factor on it), or a plain colour."""
    b = mat.node_tree.nodes.get("Principled BSDF")
    link = b.inputs["Base Color"].links
    tint, node = np.ones(3), link[0].from_node if link else None
    if node is not None and node.type == "MIX":
        tint = np.array(node.inputs["B"].default_value[:3])
        node = node.inputs["A"].links[0].from_node
    while node is not None and node.type != "TEX_IMAGE":
        inputs = [i for i in node.inputs if i.links]
        node = inputs[0].links[0].from_node if inputs else None
    if node is None:
        return None, np.array(b.inputs["Base Color"].default_value[:3]), False
    return node.image, tint, bool(b.inputs["Alpha"].links)


def _pixels(image, alpha, most):
    w, h = image.size
    px = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(px)
    im = Image.fromarray(np.uint8(np.clip(px.reshape(h, w, 4)[::-1], 0, 1) * 255 + 0.5), "RGBA")
    im = im if alpha else im.convert("RGB")
    return im.resize((most, round(most * h / w)), Image.Resampling.LANCZOS) if w > most else im


class _Glb:
    def __init__(self):
        self.blob, self.j = bytearray(), {
            "asset": {"version": "2.0", "generator": "drone-harness demo-room"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
            "materials": [], "textures": [], "images": [], "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497},
                                                                       {"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
            "accessors": [], "bufferViews": [], "extensionsUsed": ["KHR_materials_unlit", "KHR_mesh_quantization", "EXT_texture_webp"],
            "extensionsRequired": ["KHR_mesh_quantization", "EXT_texture_webp"]}

    def view(self, data, **more):
        self.blob.extend(b"\0" * (-len(self.blob) % 4))
        self.j["bufferViews"].append({"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data), **more})
        self.blob.extend(data)
        return len(self.j["bufferViews"]) - 1

    def accessor(self, a, kind, code, *, target=34962, normalized=False, edges=False):
        pad = -a.dtype.itemsize * (a.shape[1] if a.ndim > 1 else 1) % 4 if target == 34962 else 0
        size = a.dtype.itemsize * (a.shape[1] if a.ndim > 1 else 1) + pad
        if pad:
            raw = np.zeros((len(a), size), np.uint8)
            raw[:, :size - pad] = np.ascontiguousarray(a).view(np.uint8).reshape(len(a), -1)
        else:
            raw = np.ascontiguousarray(a)
        view = self.view(raw.tobytes(), target=target, **({"byteStride": size} if target == 34962 else {}))
        acc = {"bufferView": view, "componentType": code, "count": len(a), "type": kind}
        if normalized:
            acc["normalized"] = True
        if edges:
            acc["min"], acc["max"] = a.min(0).tolist(), a.max(0).tolist()
        self.j["accessors"].append(acc)
        return len(self.j["accessors"]) - 1

    def texture(self, data, sampler):
        view = self.view(data)
        self.j["images"].append({"bufferView": view, "mimeType": "image/webp"})
        self.j["textures"].append({"sampler": sampler, "extensions": {"EXT_texture_webp": {"source": len(self.j["images"]) - 1}}})
        return len(self.j["textures"]) - 1

    def material(self, **m):
        self.j["materials"].append({"extensions": {"KHR_materials_unlit": {}}, **m})
        return len(self.j["materials"]) - 1

    def save(self, path):
        self.blob.extend(b"\0" * (-len(self.blob) % 4))
        self.j["buffers"] = [{"byteLength": len(self.blob)}]
        text = json.dumps(self.j, separators=(",", ":")).encode()
        text += b" " * (-len(text) % 4)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(self.blob)) + struct.pack("<I4s", len(text), b"JSON") + text
                         + struct.pack("<I4s", len(self.blob), b"BIN\0") + bytes(self.blob))


def _corners(mesh, layer):
    uv = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers[layer].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    return np.stack([uv[:, 0], 1 - uv[:, 1]], 1)


def write(bakes, work, path, exposure, extras):
    g, shared = _Glb(), {}
    sizes = {}

    def own_picture(mat, most, quality):
        image, factor, alpha = _source(mat)
        if image is None:
            return None, factor, False
        key = (image.name, alpha)
        if key not in shared:
            data = _webp(_pixels(image, alpha, most), quality)
            sizes[f"~{image.name}"] = len(data)
            shared[key] = g.texture(data, 0)
        return shared[key], factor, alpha

    for b in bakes:
        ob, mode, name = b["ob"], b["mode"], b["name"]
        mesh = ob.data
        mesh.calc_loop_triangles()
        nt = len(mesh.loop_triangles)
        tri, at, slot = np.empty(nt * 3, np.int32), np.empty(len(mesh.loops), np.int32), np.empty(nt, np.int32)
        mesh.loop_triangles.foreach_get("loops", tri)
        mesh.loop_triangles.foreach_get("material_index", slot)
        mesh.loops.foreach_get("vertex_index", at)
        co = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)[:, [0, 2, 1]] * (1, 1, -1)  # Blender's axes to glTF's
        lo, hi = co.min(0), co.max(0)
        mid, half = (lo + hi) / 2, float((hi - lo).max()) / 2 or 1.0
        pos = np.round((co - mid) / half * 32767).astype(np.int16)
        light = np.load(work / f"{name}.npy").astype(np.float32) * exposure if mode != "picture" else None
        first = len(g.blob)

        materials = {}
        if mode in ("baked", "picture"):
            im = b["image"] if mode == "picture" else Image.fromarray(np.uint8(srgb(tone(light)) * 255 + 0.5))
            t = g.texture(_webp(im, b["quality"]), 1)
            one = g.material(name=name, doubleSided=b["both"], extras={"mode": "baked"},
                             pbrMetallicRoughness={"baseColorTexture": {"index": t}, "metallicFactor": 0})
            slot[:] = 0
            materials[0] = one
        elif mode == "lit":
            top = float(np.percentile(light, 99.98))
            t = g.texture(_webp(Image.fromarray(np.uint8(np.sqrt(np.clip(light / top, 0, 1)) * 255 + 0.5)), 95), 1)
            own, factor, _ = own_picture(mesh.materials[0], 1024, 86)
            most = float(factor.max())
            slot[:] = 0
            materials[0] = g.material(name=name, extras={"mode": "lit", "light": round(top * most, 4)}, occlusionTexture={"index": t, "texCoord": 1},
                                      pbrMetallicRoughness={"baseColorTexture": {"index": own}, "metallicFactor": 0,
                                                            "baseColorFactor": [*(round(float(f), 4) for f in factor / most), 1]})
        else:
            top = float(np.percentile(light, 99.5))
            for i in sorted(set(slot.tolist())):
                mat = mesh.materials[i]
                own, factor, alpha = own_picture(mat, 512, 84)
                pbr = {"metallicFactor": 0, "baseColorFactor": [*(round(float(f), 4) for f in np.clip(factor, 0, 1)), 1]}
                if own is not None:
                    pbr["baseColorTexture"] = {"index": own}
                materials[i] = g.material(name=f"{name}-{i}", doubleSided=b["both"], extras={"mode": "leaf", "light": round(top, 4)}, pbrMetallicRoughness=pbr,
                                          **({"alphaMode": "MASK", "alphaCutoff": 0.5} if alpha else {}))
            tint = np.uint8(np.sqrt(np.clip(light / top, 0, 1)) * 255 + 0.5)

        uv0 = _corners(mesh, "tile" if mode in ("lit", "leaf") else "bake")
        uv1 = _corners(mesh, "bake") if mode == "lit" else None
        primitives = []
        for i, m in materials.items():
            loops = tri.reshape(-1, 3)[slot == i].ravel()
            flat = mode in ("baked", "picture")
            a = np.round(np.clip(uv0[loops], 0, 1) * 65535).astype(np.uint16) if flat else uv0[loops]
            key = np.concatenate([at[loops][:, None].astype(np.float64), a, *([uv1[loops]] if uv1 is not None else [])], 1)
            _, pick, index = np.unique(key, axis=0, return_index=True, return_inverse=True)
            index = index.ravel()
            v = at[loops][pick]
            attributes = {"POSITION": g.accessor(pos[v], "VEC3", 5122, normalized=True, edges=True),
                          "TEXCOORD_0": g.accessor(a[pick], "VEC2", 5123 if flat else 5126, normalized=flat)}
            if uv1 is not None:
                attributes["TEXCOORD_1"] = g.accessor(uv1[loops][pick], "VEC2", 5126)
            if mode == "leaf":
                attributes["COLOR_0"] = g.accessor(np.concatenate([tint[v], np.full((len(v), 1), 255, np.uint8)], 1), "VEC4", 5121, normalized=True)
            wide = len(v) > 65535
            primitives.append({"attributes": attributes, "material": m,
                               "indices": g.accessor(index.astype(np.uint32 if wide else np.uint16), "SCALAR", 5125 if wide else 5123, target=34963)})
        g.j["meshes"].append({"name": name, "primitives": primitives})
        g.j["nodes"].append({"name": name, "mesh": len(g.j["meshes"]) - 1, "translation": [round(float(c), 6) for c in mid], "scale": [half] * 3,
                             **({"extras": {"wall": b["wall"]}} if b["wall"] else {})})
        g.j["scenes"][0]["nodes"].append(len(g.j["nodes"]) - 1)
        sizes[name] = len(g.blob) - first
    g.j["scenes"][0]["extras"] = {**extras, "shoulder": SHOULDER}
    g.save(path)
    print("@@ wrote", path, round(path.stat().st_size / 1e6, 2), "MB", {k: v // 1000 for k, v in sorted(sizes.items(), key=lambda kv: -kv[1])[:40]}, flush=True)
