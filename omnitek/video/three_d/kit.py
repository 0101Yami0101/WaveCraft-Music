"""Blender-side building blocks: materials, shapes, objects from a plan's parts, places (sets), the look.

Runs inside Blender (bpy). Everything here is general: no topic or object is special-cased."""
import math
import os

import bpy
from mathutils import Matrix, Vector

import plan  # noqa: E402  (pure Python, same folder: repeat_offsets)

FPS = 30
PLACE_GAP = 320.0          # places sit this far apart on X, so one place never shows in another's shot

FINISH = {   # metallic, roughness, extra
    "matte": (0.0, 0.85, {}), "plastic": (0.0, 0.32, {"Coat Weight": 0.4}), "metal": (0.45, 0.45, {}),
    "chrome": (1.0, 0.07, {}), "rubber": (0.0, 0.95, {}), "glass": (0.0, 0.04, {"alpha": 0.28}),
    "glow": (0.0, 0.5, {"emit": 3.0}), "screen": (0.0, 0.25, {"emit": 1.4}), "organic": (0.0, 0.5, {"Subsurface Weight": 0.25}),
    "blink": (0.0, 0.4, {"emit": 2.5, "blink": True}),
    "earth": (0.0, 0.6, {}),
}
EARTH = os.environ.get("OMNITEK_EARTH", "/root/earth.jpg")   # NASA Blue Marble (public domain), baked into the image


def _earth(m, nt, p):
    """The real Earth on a sphere: the Blue Marble picture wrapped by a spherical projection of the object's own
    coordinates (plan.globe_dir puts pins on the same map). Without the picture: a stylised blue-green planet."""
    m["no_merge"] = True                                       # its own coordinates must stay its own
    tc = nt.nodes.new("ShaderNodeTexCoord")
    if os.path.isfile(EARTH):
        img = nt.nodes.new("ShaderNodeTexImage")
        img.image = bpy.data.images.load(EARTH, check_existing=True)
        img.projection = "SPHERE"
        nt.links.new(tc.outputs["Object"], img.inputs["Vector"])
        nt.links.new(img.outputs["Color"], p.inputs["Base Color"])
        p.inputs["Emission Strength"].default_value = 0.0
        return
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 2.2
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*rgb("#1d4ed8"), 1)
    ramp.color_ramp.elements[1].color = (*rgb("#3f8f3a"), 1)
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.52, 0.56
    nt.links.new(nz.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], p.inputs["Base Color"])


def rgb(h, default="#888888"):
    h = (h if isinstance(h, str) and h.startswith("#") and len(h) == 7 else default).lstrip("#")
    return tuple((int(h[i:i + 2], 16) / 255) ** 2.2 for i in (0, 2, 4))


def _shutter_at_frame(scene):
    for host in (getattr(scene, "cycles", None), scene.render):
        try:
            host.motion_blur_position = "START"
            return True
        except Exception:
            continue
    return False


def material(name, color, finish="matte"):
    metal, rough, extra = FINISH.get(finish, FINISH["matte"])
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m["finish"] = finish                                       # what it's made of: effects adapt to it (verbs.traits)
    m.blend_method, m.shadow_method = "OPAQUE", "OPAQUE"      # solid; verbs.alpha switches a material that fades
    nt = m.node_tree
    p = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    c = (*rgb(color), 1)
    p.inputs["Base Color"].default_value = c
    p.inputs["Metallic"].default_value, p.inputs["Roughness"].default_value = metal, rough
    p.inputs["Emission Color"].default_value = c
    p.inputs["Emission Strength"].default_value = extra.get("emit", 0.0)
    p.inputs["Alpha"].default_value = extra.get("alpha", 1.0)
    if finish == "earth":
        _earth(m, nt, p)
    if extra.get("alpha", 1.0) < 1:                           # glass: smooth see-through, not a grainy dither
        m.blend_method, m.shadow_method = "BLEND", "NONE"
        m.show_transparent_back = False
        m["see_through"] = True
        if finish == "glass":   # like real glass: almost clear face-on, visible at its edges (a flat tint washed out
            lw = nt.nodes.new("ShaderNodeLayerWeight")      # whatever sat inside a glass shell: an Earth went cyan)
            lw.inputs["Blend"].default_value = 0.35
            rim = nt.nodes.new("ShaderNodeMapRange")
            rim.inputs["To Min"].default_value, rim.inputs["To Max"].default_value = 0.05, 0.55
            nt.links.new(lw.outputs["Facing"], rim.inputs["Value"])
            nt.links.new(rim.outputs["Result"], p.inputs["Alpha"])
    for k in ("Coat Weight", "Subsurface Weight"):
        if k in extra:
            p.inputs[k].default_value = extra[k]
    if extra.get("blink"):          # LEDs etc.: each one flickers on its own, from where it sits (so LEDs can be
        geo = nt.nodes.new("ShaderNodeNewGeometry")      # merged into one object and still differ)
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.inputs["Scale"].default_value = 14.0
        nt.links.new(geo.outputs["Position"], vor.inputs["Vector"])
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(vor.outputs["Color"], sep.inputs[0])
        time = nt.nodes.new("ShaderNodeValue")
        d = time.outputs[0].driver_add("default_value").driver
        d.expression = "frame/9"
        add = nt.nodes.new("ShaderNodeMath")
        add.operation = "MULTIPLY_ADD"
        add.inputs[1].default_value = 40.0
        nt.links.new(sep.outputs[0], add.inputs[0])
        nt.links.new(time.outputs[0], add.inputs[2])
        sine = nt.nodes.new("ShaderNodeMath")
        sine.operation = "SINE"
        nt.links.new(add.outputs[0], sine.inputs[0])
        amp = nt.nodes.new("ShaderNodeMapRange")
        amp.inputs["From Min"].default_value, amp.inputs["To Min"].default_value = -1.0, 0.2
        amp.inputs["To Max"].default_value = 4.0
        nt.links.new(sine.outputs[0], amp.inputs["Value"])
        nt.links.new(amp.outputs[0], p.inputs["Emission Strength"])
    return m


def principled(m):
    return next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def _smooth(o, angle=0.6):
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    try:
        bpy.ops.object.shade_smooth_by_angle(angle=angle)
    except Exception:
        bpy.ops.object.shade_smooth()
    o.select_set(False)


def _bevel(o, width, segments=2):
    b = o.modifiers.new("bevel", "BEVEL")
    b.width, b.segments, b.limit_method = width, segments, "ANGLE"


def _lathe(name, profile, segments=40):
    """A profile [[radius, z], ...] spun round the Z axis: bulbs, bottles, vases, bolts, lenses."""
    import bmesh
    bm = bmesh.new()
    rings = []
    for r, z in profile:
        rings.append([bm.verts.new((max(float(r), 0.0) * math.cos(2 * math.pi * k / segments),
                                    max(float(r), 0.0) * math.sin(2 * math.pi * k / segments), float(z)))
                      for k in range(segments)])
    for a, b in zip(rings, rings[1:]):
        for k in range(segments):
            try:
                bm.faces.new((a[k], a[(k + 1) % segments], b[(k + 1) % segments], b[k]))
            except ValueError:
                pass
    for ring in (rings[0], rings[-1]):
        try:
            bm.faces.new(ring)
        except ValueError:
            pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    return o


def _extrude(name, outline, depth):
    """A flat outline [[x, y], ...] given thickness: logos, chip outlines, gears, leaves, arrows, map shapes."""
    import bmesh
    bm = bmesh.new()
    vs = [bm.verts.new((float(x), float(y), -depth / 2)) for x, y in outline]
    try:
        f = bm.faces.new(vs)
    except ValueError:
        bm.free()
        return None
    ext = bmesh.ops.extrude_face_region(bm, geom=[f])
    bmesh.ops.translate(bm, vec=(0, 0, depth), verts=[v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    _bevel(o, depth * 0.2, 2)
    return o


def shape(kind, size, name="part", points=None, text=None, lumpy=0.3, folds=0.0):
    """A unit-correct mesh (or curve) of `size` metres, centred on its origin (tubes: through `points`)."""
    sx, sy, sz = (max(float(v), 0.003) for v in (list(size) + [0.1, 0.1, 0.1])[:3])
    if kind == "lathe" and points and len(points) >= 2:
        return _lathe(name, [(list(p) + [0, 0])[:2] for p in points[:64]])
    if kind == "extrude" and points and len(points) >= 3:
        o = _extrude(name, [(list(p) + [0, 0])[:2] for p in points[:128]], sz)
        if o:
            return o
        kind = "box"
    if kind == "tube" and points and len(points) >= 2:
        cu = bpy.data.curves.new(name, "CURVE")
        cu.dimensions, cu.bevel_depth, cu.bevel_resolution = "3D", max(sx, 0.004) / 2, 3
        cu.use_fill_caps = True
        sp = cu.splines.new("BEZIER")
        sp.bezier_points.add(len(points) - 1)
        for bp, pt in zip(sp.bezier_points, points):
            bp.co = Vector((list(pt) + [0, 0, 0])[:3])
            bp.handle_left_type = bp.handle_right_type = "AUTO"
        o = bpy.data.objects.new(name, cu)
        bpy.context.collection.objects.link(o)
        return o
    if kind == "text":
        cu = bpy.data.curves.new(name, "FONT")
        cu.body = str(text or "")[:24]
        cu.align_x, cu.align_y, cu.size = "CENTER", "CENTER", sz
        cu.extrude, cu.bevel_depth = sz * 0.08, sz * 0.02
        o = bpy.data.objects.new(name, cu)
        bpy.context.collection.objects.link(o)
        return o
    key_ = ("torus", round(min(sz / max(sx, 1e-3), 0.45), 2)) if kind == "torus" else (
        "sphere" if kind in ("ellipsoid", "capsule") else kind if kind in _KINDS else "box")
    big = max(sx, sy, sz)                       # curved surfaces get more facets the bigger they are, so a 220 m
    res = 1 if big <= 2 else (2 if big <= 20 else 3)      # planet's rim is a smooth curve, not a polygon
    me = _template((key_, res)).copy()          # data, not editing commands: fast however big the scene is
    me.name = name
    me.transform(Matrix.Diagonal((sx, sy, 1.0 if kind == "plane" else (sx if kind == "torus" else sz), 1.0)))
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    o["kind"] = kind                            # (round ones get finer when the camera comes close: refine_curves)
    if kind in ("box", "round_box") or kind not in _KINDS:
        _bevel(o, min(sx, sy, sz) * (0.28 if kind == "round_box" else 0.1), 3 if kind == "round_box" else 2)
    elif kind == "cylinder":
        _bevel(o, min(sx, sz) * 0.06, 2)
    if kind == "blob":
        tex = bpy.data.textures.new(name, "CLOUDS")
        tex.noise_scale = 0.35
        d = o.modifiers.new("lumps", "DISPLACE")
        d.texture, d.strength = tex, min(sx, sy, sz) * 0.25 * float(lumpy)
    if float(folds or 0) > 0 and kind in ("blob", "sphere", "ellipsoid", "capsule"):
        sub = o.modifiers.new("fine", "SUBSURF")        # ridged folds: brain gyri, coral, bark, crumpled paper
        sub.levels = sub.render_levels = 2
        tex = bpy.data.textures.new(name + ".folds", "MUSGRAVE")
        tex.musgrave_type, tex.noise_intensity = "RIDGED_MULTIFRACTAL", 1.0
        tex.noise_scale = min(sx, sy, sz) * (0.12 + 0.08 * (1 - float(folds)))     # folds sized to the part itself
        tex.offset, tex.gain = 1.0, 2.0
        d = o.modifiers.new("folds", "DISPLACE")
        d.texture, d.strength, d.mid_level = tex, min(sx, sy, sz) * 0.09 * float(folds), 0.8
    return o


_KINDS = ("box", "round_box", "cylinder", "sphere", "ellipsoid", "capsule", "cone", "torus", "plane", "blob")
_TEMPLATES = {}


def _template(key_):
    """A unit mesh per primitive, made once with bmesh; smooth faces with sharp edges where the angle is hard."""
    if key_ in _TEMPLATES:
        return _TEMPLATES[key_]
    import bmesh
    bm = bmesh.new()
    base, res = key_ if isinstance(key_, tuple) and len(key_) == 2 and isinstance(key_[1], int) else (key_, 1)
    kind = base[0] if isinstance(base, tuple) else base
    seg = {1: 20, 2: 48, 3: 192}[res]
    if kind == "cylinder":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=0.5, radius2=0.5, depth=1)
    elif kind == "cone":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=0.5, radius2=0.0, depth=1)
    elif kind == "sphere":                    # with a map, so a planet's own picture can wrap round it
        bm.loops.layers.uv.new("UVMap")
        bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=max(12, seg // 2), radius=0.5, calc_uvs=True)
    elif kind == "blob":
        bmesh.ops.create_icosphere(bm, subdivisions=4 if res == 1 else 5, radius=0.5)
    elif kind == "plane":
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
    elif kind == "torus":
        minor = 0.5 * base[1]
        major = 0.5 - minor
        rows, cols = 28 * res, 10 + 4 * (res - 1)
        verts = [[bm.verts.new(((major + minor * math.cos(b)) * math.cos(a), (major + minor * math.cos(b)) * math.sin(a),
                                minor * math.sin(b)))
                  for b in (2 * math.pi * j / cols for j in range(cols))] for a in (2 * math.pi * i / rows for i in range(rows))]
        for i in range(rows):
            for j in range(cols):
                bm.faces.new((verts[i][j], verts[(i + 1) % rows][j], verts[(i + 1) % rows][(j + 1) % cols],
                              verts[i][(j + 1) % cols]))
    else:
        bmesh.ops.create_cube(bm, size=1.0)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:                        # keep hard edges hard (boxes, cylinder rims), the rest smooth
        if e.is_manifold and e.calc_face_angle(0) > math.radians(40):
            e.smooth = False
    if kind == "sphere":                      # a ball has no hard edges anywhere (its poles were creasing)
        for e in bm.edges:
            e.smooth = True
    me = bpy.data.meshes.new(f"tmpl.{key_}")
    bm.to_mesh(me)
    bm.free()
    _TEMPLATES[key_] = me
    return me


def _hex(c):
    return "#%02x%02x%02x" % tuple(int(max(0.0, min(1.0, v)) ** (1 / 2.2) * 255) for v in c[:3])


def _texture_image(m):
    """The image a material's colour comes from, if any."""
    p = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if m and m.use_nodes else None
    inp = p.inputs["Base Color"] if p else None
    if not (inp and inp.is_linked):
        return None
    n = inp.links[0].from_node
    while n and n.type != "TEX_IMAGE" and n.inputs and any(i.is_linked for i in n.inputs):
        n = next(i.links[0].from_node for i in n.inputs if i.is_linked)
    return n.image if n is not None and n.type == "TEX_IMAGE" and n.image else None


def _see_through(m):
    """The model's own material is meant to be seen through (alpha below 1, an alpha map, or a blend mode)."""
    if not (m and m.use_nodes):
        return False
    p = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if p is None:
        return False
    a = p.inputs["Alpha"]
    return a.is_linked or a.default_value < 0.99 or m.blend_method in ("BLEND", "HASHED", "CLIP")


def _varied(m, spread=0.06):
    """Its texture really carries a picture (continents, panels, markings), not one flat colour: flattening it to
    an average would erase what makes the thing recognisable (a planet Earth became a plain ball)."""
    img = _texture_image(m)
    px = _pixels(img)
    if px is None:
        return img is not None            # a picture we can't read: keep it rather than flatten it to a guess
    return float(px[:, :3].std(axis=0).mean()) > spread


def _pixels(img, most=4096):
    """Up to `most` RGBA pixels of an image, read straight from it (a shrunk copy came back empty for images packed
    inside a .glb, so every downloaded model was flattened to one colour). -> numpy array (n, 4) or None."""
    import numpy as np
    if img is None:
        return None
    try:
        w, h = img.size
        if w * h == 0:
            img.reload()
            w, h = img.size
        if w * h == 0:
            return None
        a = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
        a = a.reshape(-1, 4)
        return a[:: max(1, len(a) // most)]
    except Exception:
        return None


def _base_colour(m):
    """A material's overall colour: its base colour, or the average of its colour texture."""
    p = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if m and m.use_nodes else None
    if not p:
        return (0.6, 0.6, 0.6), 0.0
    metal = p.inputs["Metallic"].default_value
    inp = p.inputs["Base Color"]
    if inp.is_linked:
        n = inp.links[0].from_node
        while n and n.type != "TEX_IMAGE" and n.inputs and any(i.is_linked for i in n.inputs):
            n = next(i.links[0].from_node for i in n.inputs if i.is_linked)
        if n is not None and n.type == "TEX_IMAGE" and n.image:
            px = _pixels(n.image)
            if px is not None and len(px):
                return tuple(float(v) for v in px[:, :3].mean(axis=0)), metal
    return tuple(inp.default_value[:3]), metal


def _import_asset(spec, root):
    """A downloaded model (glTF/GLB, data only) as this object's parts: cleaned, cut down to a polygon budget,
    sized to the director's real size and recoloured in the film's palette. -> parts, or [] if it failed."""
    path = (spec.get("asset") or {}).get("path")
    if not path or not os.path.isfile(path):
        return []
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.gltf(filepath=path)
    except Exception as exc:
        print("ASSET IMPORT FAILED", spec["id"], exc)
        return []
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == "MESH"]
    for o in meshes:                                   # keep where each piece really is, then drop the scaffolding
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
    for o in new:
        if o.type != "MESH":
            bpy.data.objects.remove(o)
    if not meshes:
        return []
    size = list(spec.get("size") or [])
    big = max(size) if size else 0.5
    budget = 30000 if big >= 0.6 else 12000
    faces = sum(len(o.data.polygons) for o in meshes)
    dg = bpy.context.evaluated_depsgraph_get()
    if faces > budget:                                 # high poly: decimated to fit the scene
        for o in meshes:
            d = o.modifiers.new("cut", "DECIMATE")
            d.ratio = max(0.01, budget / faces)
        dg.update()
        for o in meshes:
            me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
            o.modifiers.clear()
            o.data = me
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo = Vector(map(min, *pts))
    hi = Vector(map(max, *pts))
    ext = hi - lo
    box = (size + [big] * 3)[:3] if size else [big] * 3        # fits inside the director's box, proportions kept
    s = min(box[k] / max(ext[k], 1e-6) for k in range(3) if box[k] > 0.02 or k < 2)
    ctr = (lo + hi) / 2
    shared = {}
    for i, o in enumerate(meshes):
        mw = o.matrix_world.copy()
        o.matrix_world = Matrix.Scale(s, 4) @ Matrix.Translation(-ctr) @ mw
        mw = o.matrix_world.copy()
        o.parent = root
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_basis = mw                           # root still sits at the world origin here
        for slot in o.material_slots:                 # the film's look: flat colours from the model's own
            if slot.material and _see_through(slot.material):     # an atmosphere, a cloud layer, a window: it
                slot.material["see_through"] = True
                slot.material.blend_method = "BLEND"            # stays see-through (made solid, a model's thin
                slot.material.shadow_method = "NONE"            # atmosphere shells hid its whole planet)
                continue
            if slot.material and _varied(slot.material):          # ...unless its picture IS the thing
                img = _texture_image(slot.material)
                if img is not None and not img.packed_file:
                    try:
                        img.pack()                    # travels inside the scene file to the render machines
                    except Exception:
                        pass
                slot.material.blend_method = "OPAQUE"
                continue
            colour, metal = _base_colour(slot.material)
            key_ = (_hex(colour), metal > 0.5)
            if key_ not in shared:
                shared[key_] = material(f"{spec['id']}.a{len(shared)}", key_[0], "metal" if key_[1] else "plastic")
            slot.material = shared[key_]
        if not o.material_slots:
            o.data.materials.append(material(f"{spec['id']}.plain", "#9aa3b2", "plastic"))
        o.name = f"{spec['id']}.{i}"
        o["part"] = str(i)
        o["shell"] = False
        o["copy"] = 0
    kept = sum(1 for o in meshes for sl in o.material_slots if sl.material and not sl.material.name.startswith(spec["id"] + ".a"))
    print("ASSET", spec["id"], f"{faces} faces ->", sum(len(o.data.polygons) for o in meshes), "scale", round(s, 3),
          f"textures kept {kept}")
    return meshes


def build_object(spec, origin, registry):
    """An object from the plan: an empty at its place, one child per part (repeats as linked copies). With an
    "asset", the downloaded model is its parts instead."""
    root = bpy.data.objects.new(spec["id"], None)
    bpy.context.collection.objects.link(root)
    root.empty_display_size = 0.1
    if spec.get("front"):
        root["front"] = spec["front"]           # which way its nose points in its design (verbs.front_axis)
    parts, named, shared = [], {}, {}
    if spec.get("asset"):
        parts = _import_asset(spec, root)
        if parts:
            root.location = origin + Vector((list(spec.get("at", [0, 0, 0])) + [0, 0, 0])[:3])
            root.rotation_euler = (0, 0, math.radians(float(spec.get("turn", 0))))
            registry[spec["id"]] = {"root": root, "parts": parts, "named": named, "kind": "object"}
            return root
    for i, p in enumerate(spec.get("parts", [])[:90]):
        kind = p.get("shape", "box")
        size = list(p.get("size", [0.2, 0.2, 0.2]))
        if i and kind not in ("tube", "text"):   # details sit a hair proud of the body: faces that would lie exactly
            eps = 0.0005 * (1 + i % 4)           # on top of each other (a pane in its frame) never flicker
            size = [v + max(eps, v * 0.003) for v in size]
        base = shape(kind, size, f"{spec['id']}.{p.get('name') or i}", p.get("points"),
                     p.get("text"), p.get("lumpy", 0.3), p.get("folds", 0))
        mkey = (p.get("color", "#8a8f9c"), p.get("finish", "matte"), bool(p.get("shell")))
        if mkey not in shared:       # parts of one object share a material per colour+finish: far fewer shaders
            shared[mkey] = material(f"{spec['id']}.{len(shared)}", mkey[0], mkey[1])
        base.data.materials.append(shared[mkey])
        copies = [base]
        for off in plan.repeat_offsets(p)[1:]:          # rows and columns of copies (plan.repeat_offsets)
            c = base.copy()
            bpy.context.collection.objects.link(c)
            c["offset"] = off
            copies.append(c)
        at = Vector((list(p.get("at", [0, 0, 0])) + [0, 0, 0])[:3])
        rot = [math.radians(float(a)) for a in (list(p.get("rot", [0, 0, 0])) + [0, 0, 0])[:3]]
        for k, c in enumerate(copies):
            c.parent = root
            off = Vector(c.get("offset", (0, 0, 0)))
            c.location, c.rotation_euler = at + off, rot
            c["part"] = p.get("name") or str(i)
            c["shell"] = bool(p.get("shell"))
            c["copy"] = k
            parts.append(c)
        if p.get("name"):
            named.setdefault(p["name"], []).extend(copies)
    root.location = origin + Vector((list(spec.get("at", [0, 0, 0])) + [0, 0, 0])[:3])
    root.rotation_euler = (0, 0, math.radians(float(spec.get("turn", 0))))
    registry[spec["id"]] = {"root": root, "parts": parts, "named": named, "kind": "object"}
    return root


# --- places -------------------------------------------------------------------------------------------------
HDRI_GROUND = 150.0          # radius of the ground under a real background: past the camera's reach and into the haze
_HDRI_IMAGES: dict = {}


def hdri_image(path):
    """A place's HDRI (hdri.py downloaded it to the Volume), loaded once."""
    if path not in _HDRI_IMAGES:
        img = bpy.data.images.load(path, check_existing=True)
        img.pack()                   # into the saved scene: the GPU render container has no Volume to read it from
        _HDRI_IMAGES[path] = img
    return _HDRI_IMAGES[path]


def ground_colour(img):
    """The HDRI's own ground just below the horizon (equirectangular: rows 30-46% up from the bottom), so our ground
    runs into it without a seam. Plain RGB, kept in a believable range."""
    import numpy as np
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    band = px.reshape(h, w, 4)[int(h * 0.30):int(h * 0.46), :, :3]
    c = np.median(band.reshape(-1, 3), axis=0)
    return tuple(float(min(max(v, 0.02), 0.9)) for v in c)


BACKDROP_Y, BACKDROP_W = 150.0, 520.0   # the painted sky wall outdoors: past every ridge, wider than any lens sees
GROUND_FRONT = 180.0    # outdoor ground also runs this far in front of the action: no camera ever sees its near edge
GROUND_DEPTH = 420      # outdoor ground runs this far back: well past camera.REACH, out to where it meets the sky


ROOM_DIMS = {}           # place id -> (half width, back y, front y, ceiling) of a styled room (rooms.py): camera, verbs


def build_place(spec, index):
    """A set: floor, walls or horizon, fog for depth, and its own three-point lighting. An open place with an HDRI
    (hdri.py) stands on a wide ground in the HDRI's own ground colour; the HDRI is its sky and surroundings."""
    o = Vector((index * PLACE_GAP, 0, 0))
    kind = spec.get("kind", "room")
    import look
    spec["_light_k"] = look.apply_time(spec)          # its time of day and weather tint it first
    real = bool(spec.get("hdri", {}).get("path")) and kind in ("outdoor", "void")
    spec["_hdri"] = real
    floor_c, wall_c, light_c = spec.get("floor", "#3b4252"), spec.get("wall", "#2e3440"), spec.get("light", "#ffe2c0")
    # the ground reaches past anything the camera can see (camera.REACH): outdoors it runs out to the backdrop and
    # wide to the sides (but short of the next place, PLACE_GAP away), so a wide shot never shows where it ends
    outdoor = kind not in ("room", "inside")
    styled = plan.room_dims(spec) if kind == "room" else None
    if styled:                     # a real interior of its style and size (rooms.py): its own shell and furniture
        import rooms
        spec["style"] = plan.room_style(spec)
        ROOM_DIMS[spec["id"]] = rooms.build(spec, o)
    else:
        fl = shape("plane", (PLACE_GAP - 2, GROUND_DEPTH + GROUND_FRONT, 1) if outdoor else (60, 60, 1), f"floor.{spec['id']}")
        fl.location = o + Vector((0, (GROUND_DEPTH - GROUND_FRONT) / 2, 0)) if outdoor else o
        m = material(fl.name, floor_c, "plastic" if kind in ("room", "inside") else "matte")
        principled(m).inputs["Roughness"].default_value = 0.55 if kind in ("room", "inside") else 0.8
        if kind == "inside":                                    # a glowing circuit grid underfoot
            nt = m.node_tree
            br = nt.nodes.new("ShaderNodeTexBrick")
            br.inputs["Scale"].default_value, br.inputs["Mortar Size"].default_value = 9.0, 0.006
            br.inputs["Color1"].default_value = br.inputs["Color2"].default_value = (0, 0, 0, 1)
            br.inputs["Mortar"].default_value = (*rgb(spec.get("accent", "#38bdf8")), 1)
            nt.links.new(br.outputs["Color"], principled(m).inputs["Emission Color"])
            principled(m).inputs["Emission Strength"].default_value = 0.7
        fl.data.materials.append(m)
        if real:                                               # a wide round ground in the background's colours
            bpy.data.objects.remove(fl, do_unlink=True)
            bpy.ops.mesh.primitive_circle_add(vertices=96, radius=HDRI_GROUND, fill_type="NGON", location=o)
            fl = bpy.context.object
            fl.name = f"floor.{spec['id']}"
            gm = bpy.data.materials.new(fl.name)
            gm.use_nodes = True
            bsdf = principled(gm)
            try:
                col = ground_colour(hdri_image(spec["hdri"]["path"]))
            except Exception as exc:                            # an unreadable file: the place's own floor colour
                print(f"hdri ground colour failed for {spec['id']}: {exc}")
                col = rgb(floor_c)
            bsdf.inputs["Base Color"].default_value = (*col, 1)
            bsdf.inputs["Roughness"].default_value = 0.9
            fl.data.materials.append(gm)
        if outdoor:                                             # a lake, sea or river: real water (water.py)
            import water
            water.build(spec, o, PLACE_GAP - 2, GROUND_DEPTH, GROUND_FRONT)
        if kind == "space":                                     # nothing to stand on: the floor only catches nothing
            fl.hide_render = True
            fl["never_render"] = True
        if kind in ("room", "inside"):
            # back and BOTH sides, tall and long, so a camera swinging round inside never sees past a wall's end
            for name, loc, rot in (("back", (0, 9, 8), (math.pi / 2, 0, 0)), ("side", (-9, 0, 8), (math.pi / 2, 0, math.pi / 2)),
                                   ("right", (9, 0, 8), (math.pi / 2, 0, -math.pi / 2))):
                w = shape("plane", (60, 16, 1), f"wall.{name}.{spec['id']}")
                w.location, w.rotation_euler = o + Vector(loc), rot
                w.data.materials.append(material(w.name, wall_c, "matte"))
    # fog: depth without clutter
    bpy.ops.mesh.primitive_cube_add(size=1, location=o + Vector((0, 0, 7)))
    fog = bpy.context.object
    fog.name, fog.scale = f"fog.{spec['id']}", (60, 60, 14)
    if outdoor:      # no fog box outdoors: its edges drew squares on the ground and smudges in the sky
        fog.hide_render = True
        fog["never_render"] = True
    fm = bpy.data.materials.new(fog.name)
    fm.use_nodes = True
    nt = fm.node_tree
    nt.nodes.remove(next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"))
    vol = nt.nodes.new("ShaderNodeVolumePrincipled")
    vol.inputs["Density"].default_value = 0.0 if kind == "space" else 0.0015 * min(float(spec.get("fog", 0.5)), 0.6) * (
        0.4 if real else 1.0)                              # a light haze only: the background carries the depth
    vol.inputs["Color"].default_value = (*rgb(light_c), 1)
    nt.links.new(vol.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Volume"])
    fog.data.materials.append(fm)
    # key (warm/the place's colour), fill (cool), rim (accent) — soft area lights
    rig_ = (("key", (4, -5, 7), 2600, light_c, 5), ("fill", (-6, -4, 3), 900, "#c7d4ff", 7),
            ("rim", (-2, 7, 6), 1500, spec.get("accent", "#38bdf8"), 4), ("top", (0, 1, 9), 1200, "#ffffff", 10))
    if kind == "space":           # hard sunlight from one side, the planet's blue bounce from below, a thin rim
        rig_ = (("key", (9, -4, 5), 5200, "#fff4e0", 2), ("fill", (-3, -2, -6), 1600, "#7fb4ff", 12),
                ("rim", (-4, 8, 4), 1600, spec.get("accent", "#7dd3fc"), 3))
    if outdoor and kind != "space":   # daylight over the whole ground: no lit pool with darkness round it
        # the fill goes high: an area light only shines forward, and a low one drew a hard pale edge across the
        # ground where its plane cut it (owner saw it as a "square" under the action, 2026-12-19)
        rig_ = tuple(r if r[0] != "fill" else ("fill", (-7, -6, 9), 1100, r[3], 9) for r in rig_)
        rig_ = rig_ + (("sky", (0, 10, 34), 26000, light_c, 70),)
    for kind_, loc, energy, col, size in rig_:
        ld = bpy.data.lights.new(f"{kind_}.{spec['id']}", "AREA")
        ld.energy, ld.size, ld.color = energy * (0.6 if real else 1.0) * spec.get("_light_k", 1.0), size, rgb(col)
        ld.specular_factor = 0.0      # no light panels mirrored in glossy floors (glowing things still reflect)
        lo = bpy.data.objects.new(ld.name, ld)
        bpy.context.collection.objects.link(lo)
        lo.location = o + Vector(loc)
        tc = lo.constraints.new("TRACK_TO")
        tgt = bpy.data.objects.new(f"{ld.name}.aim", None)
        bpy.context.collection.objects.link(tgt)
        tgt.location = o + Vector((0, 0, 0.8))
        tc.target, tc.track_axis, tc.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
    if not styled:
        ambient(spec, o)
    try:
        look.weather(spec, o, index)
    except Exception as exc:                              # weather never breaks a film
        print("WEATHER FAILED", spec.get("id"), exc)
    return o


def _glow_mat(name, color, strength):
    m = material(name, color, "glow")
    principled(m).inputs["Emission Strength"].default_value = strength
    return m


def _block(name, size, loc, mat, rot=(0, 0, 0)):
    b = shape("box", size, name)
    b.location, b.rotation_euler = loc, rot
    b.modifiers.clear()                        # plain blocks: no bevel needed at background distance
    b.data.materials.append(mat)
    return b


def ambient(spec, o):
    """The surroundings every place gets by its kind, so no set is ever bare: depth layers, light sources, colour.
    Deterministic per place (seeded by its id). Kept outside the action area (x -4..4, y -3..3)."""
    import random
    rnd = random.Random(spec["id"])
    kind = spec.get("kind", "room")
    accent, wall, sky = spec.get("accent", "#38bdf8"), spec.get("wall", "#2e3440"), spec.get("sky", "#0b1020")
    pid = spec["id"]
    if kind == "space":                  # space has its own depth: stars and the planet, no painted backdrop
        _space(spec, o, rnd)
        return
    real = spec.get("_hdri")             # a real background: no painted backdrop, hills or skyline in front of it
    if real:
        if kind == "outdoor" and any(w in (pid + " " + str(spec.get("dressing", ""))).lower()
                                     for w in ("street", "road", "city", "town", "avenue", "traffic")):
            _street(spec, o)
        midground(spec, o, rnd)
        return
    # a glowing gradient backdrop far behind: colour and depth instead of a flat black void. Rooms only: outdoors the
    # ground melts into the sky (_melt_into_sky), and a painted wall out there showed its edges in wide shots
    bpy.ops.mesh.primitive_plane_add(size=1, location=o + Vector((0, 34, 10)), rotation=(math.pi / 2, 0, 0))
    bd = bpy.context.object
    if kind not in ("room", "inside"):   # outdoors: no painted wall at all (it showed as a square in the sky);
        bd.hide_render = True             # the sky colour and the place's scenery make the horizon
        bd["never_render"] = True
    bd.name, bd.scale = f"backdrop.{pid}", (90, 30, 1)
    m = bpy.data.materials.new(bd.name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.remove(next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"))
    em = nt.nodes.new("ShaderNodeEmission")
    tc, ramp = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeValToRGB")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Y"], ramp.inputs[0])
    ramp.color_ramp.elements[0].color = (*rgb(accent), 1)
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[1].color = (*rgb(sky), 1)
    ramp.color_ramp.elements[1].position = 0.55
    nt.links.new(ramp.outputs[0], em.inputs["Color"])
    em.inputs["Strength"].default_value = 0.45
    nt.links.new(em.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
    bd.data.materials.append(m)
    dark = material(f"amb.dark.{pid}", wall, "metal")
    glow = _glow_mat(f"amb.glow.{pid}", accent, 3.0)
    if kind == "room":
        trim = material(f"amb.trim.{pid}", "#0f172a", "plastic")
        for i in range(-4, 5):                                   # wall panels with lit seams
            _block(f"amb.panel.{pid}", (3.6, 0.12, 5.2), o + Vector((i * 3.8, 8.9, 3.0)), dark)
            _block(f"amb.seam.{pid}", (0.05, 0.14, 5.0), o + Vector((i * 3.8 + 1.9, 8.85, 3.0)), glow)
        _block(f"amb.base.{pid}", (40, 0.2, 0.25), o + Vector((0, 8.8, 0.12)), trim)
        lights = _glow_mat(f"amb.ceil.{pid}", "#fff4e0", 1.8)
        for x in (-4, 0, 4):                                     # ceiling lights: small, high, soft
            for y in (1.0, 4.5):
                _block(f"amb.ceil.{pid}", (0.9, 0.9, 0.05), o + Vector((x, y, 8.0)), lights)
        for x in (-7.5, 7.5):                                    # pillars framing the set
            _block(f"amb.pillar.{pid}", (0.7, 0.7, 7), o + Vector((x, 5.5, 3.5)), trim)
        sl = bpy.data.lights.new(f"amb.shaft.{pid}", "SPOT")      # sunlight from off-screen: a visible shaft
        sl.energy, sl.spot_size, sl.color, sl.shadow_soft_size = 3000, math.radians(30), rgb("#ffe9c7"), 0.2
        so = bpy.data.objects.new(sl.name, sl)
        bpy.context.collection.objects.link(so)
        so.location, so.rotation_euler = o + Vector((-5, 9.5, 4.0)), (math.radians(-60), 0, math.radians(10))
    elif kind == "inside":
        gold = material(f"amb.gold.{pid}", "#d4a017", "metal")
        for i in range(46):                                      # a silicon skyline: blocks with lit tops
            x, y = rnd.uniform(-16, 16), rnd.uniform(6.5, 20)
            h = rnd.uniform(0.6, 5.5)
            w = rnd.uniform(0.8, 2.4)
            _block(f"amb.tower.{pid}", (w, w * rnd.uniform(0.6, 1.4), h), o + Vector((x, y, h / 2)), dark)
            _block(f"amb.cap.{pid}", (w * 1.02, w * 0.3, 0.06), o + Vector((x, y - w * 0.3, h)), glow)
        for i in range(14):                                      # gold traces running off into the distance
            x = rnd.uniform(-9, 9)
            pts = [(x, -6, 0.01), (x + rnd.uniform(-1, 1), 2, 0.01), (x + rnd.uniform(-3, 3), 14, 0.01)]
            t = shape("tube", (0.05, 0.05, 0.05), f"amb.trace.{pid}", points=pts)
            t.location = o
            t.data.materials.append(gold)
        via = _glow_mat(f"amb.via.{pid}", accent, 5.0)
        for i in range(40):
            x, y = rnd.uniform(-10, 10), rnd.uniform(-5, 12)
            if abs(x) < 4 and -3 < y < 3:
                continue
            v = shape("cylinder", (0.14, 0.14, 0.04), f"amb.via.{pid}")
            v.location = o + Vector((x, y, 0.02))
            v.data.materials.append(via)
    elif kind == "space":
        _space(spec, o, rnd)
        return                                                   # no props floating around in orbit
    elif kind == "outdoor":
        scenery(spec, o, rnd)
    else:                                                        # void/studio: a lit ring on the floor
        bpy.ops.mesh.primitive_torus_add(major_radius=5.5, minor_radius=0.03, location=o + Vector((0, 1, 0.02)))
        bpy.context.object.data.materials.append(glow)
    midground(spec, o, rnd)


SCENERY = plan.SCENERY


def scenery_for(spec) -> list:
    """The place's own low-poly surroundings (the film says which, from SCENERY); a street or open land if it doesn't."""
    asked = [s for s in (spec.get("scenery") or []) if s in SCENERY]
    if asked:
        return asked[:3]
    words = (spec["id"] + " " + str(spec.get("dressing", ""))).lower()
    if any(w in words for w in ("street", "road", "city", "town", "avenue", "traffic")):
        return ["street", "city"]
    return ["hills"]


def scenery(spec, o, rnd):
    """Low-poly surroundings built for this place, in rings well behind the action (y 18..120) and out past both
    sides, so every wide shot has a real world behind it and never an edge. Each kind keeps to its own depth band."""
    pid, floor = spec["id"], spec.get("floor", "#3f6b3a")
    dark = material(f"amb.dark.{pid}", spec.get("wall", "#2e3440"), "metal")
    # in proportion to the story's own things (owner, 2026-12-19: a data centre looked tiny next to the chimneys):
    # far scenery is built at a fraction of real size, set by the biggest thing standing in this place
    biggest = max([r for _, _, r in spec.get("_avoid") or []] or [1.5])
    k = min(max(SCENERY_SCALE * biggest, 0.15), 0.45)
    before = set(bpy.data.objects)
    _scenery_kinds(spec, o, rnd, pid, floor, dark, k)
    for ob in set(bpy.data.objects) - before:
        if ob.name.startswith(("amb.road", "amb.dash", "amb.kerb", "amb.pave", "amb.pole", "amb.bulb", "amb.pylon", "amb.arm",
                               "amb.wire", "amb.sea", "amb.field")):
            continue                     # the near street is life-size; pylons are built to k; flat things stay flat
        ob.scale = ob.scale * k
        ob.location.z = o.z + (ob.location.z - o.z) * k


SCENERY_SCALE = 0.2      # far scenery size per metre of the biggest foreground thing's radius


def _scenery_kinds(spec, o, rnd, pid, floor, dark, k):
    for kind in scenery_for(spec):
        if kind == "street":
            _street(spec, o)
        elif kind == "hills":
            m = material(f"amb.hill.{pid}", floor, "matte")
            for i in range(26):
                x, y = rnd.uniform(-90, 90), rnd.uniform(22, 70)
                w, h = rnd.uniform(9, 22), rnd.uniform(2, 7) * (1 + y / 40)
                b = shape("blob", (w, w * 0.7, h * 2), f"amb.hill.{pid}", lumpy=0.4)
                b.location = o + Vector((x, y, 0))
                b.data.materials.append(m)
        elif kind == "mountains":
            rock, cap = material(f"amb.rock.{pid}", "#6b7280", "matte"), material(f"amb.cap.{pid}", "#f1f5f9", "matte")
            for i in range(14):
                x, y, h = rnd.uniform(-120, 120), rnd.uniform(80, 125), rnd.uniform(25, 55)
                c = shape("cone", (h * 1.3, h * 1.1, h), f"amb.peak.{pid}")
                c.location = o + Vector((x, y, h / 2))
                c.data.materials.append(rock)
                t = shape("cone", (h * 0.39, h * 0.33, h * 0.3), f"amb.cap.{pid}")
                t.location = o + Vector((x, y - h * 0.02, h * 0.86))
                t.data.materials.append(cap)
        elif kind == "forest":
            leaf, trunk = material(f"amb.leaf.{pid}", "#2f6b3a", "matte"), material(f"amb.trunk.{pid}", "#5b3a29", "matte")
            for i in range(70):
                x, y = rnd.uniform(-70, 70), rnd.uniform(16, 50)
                if abs(x) < 12 and y < 22:
                    continue
                h = rnd.uniform(4, 9)
                _block(f"amb.trunk.{pid}", (0.4, 0.4, h * 0.3), o + Vector((x, y, h * 0.15)), trunk)
                c = shape("cone", (h * 0.5, h * 0.5, h * 0.8), f"amb.tree.{pid}")
                c.location = o + Vector((x, y, h * 0.3 + h * 0.4))
                c.data.materials.append(leaf)
        elif kind == "city":
            lit = material(f"amb.lit.{pid}", "#fde68a", "blink")
            for i in range(44):
                x, h, w = rnd.uniform(-80, 80), rnd.uniform(8, 34), rnd.uniform(4, 9)
                y = rnd.uniform(26, 60)
                _block(f"amb.bldg.{pid}", (w, 5, h), o + Vector((x, y, h / 2)), dark)
                for k in range(int(h // 3)):
                    _block(f"amb.win.{pid}", (w * 0.7, 0.05, 0.5), o + Vector((x, y - 2.52, 2 + k * 3)), lit)
        elif kind == "industrial":
            hall, stack = material(f"amb.hall.{pid}", "#64748b", "metal"), material(f"amb.stack.{pid}", "#94a3b8", "matte")
            band = _glow_mat(f"amb.band.{pid}", "#ef4444", 2.0)
            for i in range(10):
                x, y = rnd.uniform(-70, 70), rnd.uniform(28, 55)
                w, d, h = rnd.uniform(10, 20), rnd.uniform(8, 14), rnd.uniform(5, 10)
                _block(f"amb.hall.{pid}", (w, d, h), o + Vector((x, y, h / 2)), hall)
                if rnd.random() < 0.6:
                    sh = rnd.uniform(18, 32)
                    c = shape("cylinder", (1.6, 1.6, sh), f"amb.stack.{pid}")
                    c.location = o + Vector((x + w * 0.3, y, sh / 2))
                    c.data.materials.append(stack)
                    _block(f"amb.band.{pid}", (1.7, 1.7, 0.6), o + Vector((x + w * 0.3, y, sh - 1.5)), band)
        elif kind == "power_lines":
            steel = material(f"amb.pylon.{pid}", "#9ca3af", "metal")
            ys = rnd.uniform(30, 45)
            for x in range(-120, 121, 40):
                _block(f"amb.pylon.{pid}", (0.6 * k, 0.6 * k, 22 * k), o + Vector((x, ys, 11 * k)), steel)
                _block(f"amb.arm.{pid}", (7 * k, 0.4 * k, 0.4 * k), o + Vector((x, ys, 20 * k)), steel)
            for dx in (-3.2 * k, 3.2 * k):
                t = shape("tube", (0.06, 0.06, 0.06), f"amb.wire.{pid}",
                          points=[(-120, ys, 19.6 * k), (0, ys, 17.5 * k), (120, ys, 19.6 * k)])
                t.location = o + Vector((dx, 0, 0))
                t.data.materials.append(steel)
        elif kind == "sea":
            water = material(f"amb.sea.{pid}", "#1e5a8a", "plastic")
            principled(water).inputs["Roughness"].default_value = 0.15
            _block(f"amb.sea.{pid}", (PLACE_GAP - 4, 300, 0.04), o + Vector((0, 175, 0.03)), water)
        elif kind == "desert":
            sand = material(f"amb.dune.{pid}", "#d6b27a", "matte")
            for i in range(22):
                x, y = rnd.uniform(-100, 100), rnd.uniform(22, 80)
                w = rnd.uniform(14, 30)
                b = shape("blob", (w, w * 0.5, rnd.uniform(3, 8)), f"amb.dune.{pid}", lumpy=0.25)
                b.location = o + Vector((x, y, 0))
                b.data.materials.append(sand)
        elif kind == "farmland":
            crops = [material(f"amb.field{i}.{pid}", c, "matte") for i, c in
                     enumerate(("#6a994e", "#a7c957", "#d4a373", "#8ab17d"))]
            for i in range(30):
                x, y = rnd.uniform(-90, 90), rnd.uniform(18, 70)
                _block(f"amb.field.{pid}", (rnd.uniform(12, 24), rnd.uniform(6, 12), 0.15), o + Vector((x, y, 0.08)),
                       crops[i % 4])
        elif kind == "snow":
            snow = material(f"amb.snow.{pid}", "#eef2f7", "matte")
            for i in range(24):
                x, y = rnd.uniform(-90, 90), rnd.uniform(22, 70)
                w = rnd.uniform(10, 22)
                b = shape("blob", (w, w * 0.6, rnd.uniform(3, 9)), f"amb.drift.{pid}", lumpy=0.3)
                b.location = o + Vector((x, y, 0))
                b.data.materials.append(snow)


def _street(spec, o):
    """A road along the place (x), its kerb and street lamps: the near part of a street, real background or not."""
    pid = spec["id"]
    road = material(f"amb.road.{pid}", "#262a33", "matte")
    _block(f"amb.road.{pid}", (60, 5, 0.02), o + Vector((0, 4.5, 0.01)), road)
    line = _glow_mat(f"amb.line.{pid}", "#fde68a", 1.0)
    for i in range(-12, 13):
        _block(f"amb.dash.{pid}", (1.2, 0.12, 0.025), o + Vector((i * 2.5, 4.5, 0.02)), line)
    kerb = material(f"amb.kerb.{pid}", "#6b7280", "matte")
    _block(f"amb.kerb.{pid}", (60, 0.3, 0.16), o + Vector((0, 1.95, 0.08)), kerb)
    _block(f"amb.kerb.{pid}", (60, 0.3, 0.16), o + Vector((0, 7.05, 0.08)), kerb)      # the far side: a pavement
    walk = material(f"amb.pave.{pid}", "#9ca3af", "matte")                              # people walk along it
    _block(f"amb.pave.{pid}", (60, 2.2, 0.12), o + Vector((0, 8.25, 0.06)), walk)
    pole = material(f"amb.pole.{pid}", "#1f2937", "metal")
    bulb = _glow_mat(f"amb.bulb.{pid}", "#ffd9a0", 8.0)
    for x in (-6.5, 6.5, -13, 13):
        _block(f"amb.pole.{pid}", (0.12, 0.12, 4.2), o + Vector((x, 2.3, 2.1)), pole)
        _block(f"amb.bulb.{pid}", (0.5, 0.3, 0.14), o + Vector((x, 2.3, 4.25)), bulb)


def _space(spec, o, rnd):
    """Orbit: a star field, Earth's curve below with its glowing blue atmosphere, a distant moon."""
    import bmesh
    bm = bmesh.new()
    for _ in range(700):                                         # stars: tiny bright specks on a far shell
        d = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))).normalized()
        if d.y < -0.2:
            d.y = -d.y                                           # mostly behind the action, where the camera looks
        r = rnd.uniform(0.1, 0.28)                               # small and sharp: never mistaken for particles
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=r, matrix=Matrix.Translation(d * 140))
    me = bpy.data.meshes.new(f"amb.stars.{spec['id']}")
    bm.to_mesh(me)
    bm.free()
    st = bpy.data.objects.new(me.name, me)
    bpy.context.collection.objects.link(st)
    st.location = o
    st.data.materials.append(_glow_mat(f"amb.stars.{spec['id']}", "#f8fafc", 4.0))
    if spec.get("_globe"):           # the story has its own globe here: no second, giant Earth behind it
        _sun_and_moon(spec, o)
        return
    earth = shape("sphere", (220, 220, 220), f"amb.earth.{spec['id']}")
    earth.location = o + Vector((0, 95, -96))                   # its curve rises behind the action, lower frame
    em = material(earth.name, "#1d4ed8", "plastic")
    nt = em.node_tree
    p = principled(em)
    tex = nt.nodes.new("ShaderNodeTexNoise")
    tex.inputs["Scale"].default_value, tex.inputs["Detail"].default_value = 3.0, 8.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.5, 0.62
    ramp.color_ramp.elements[0].color = (*rgb("#1e40af"), 1)          # ocean
    ramp.color_ramp.elements[1].color = (*rgb("#f1f5f9"), 1)          # cloud
    nt.links.new(tex.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], p.inputs["Base Color"])
    earth.data.materials.append(em)
    air = shape("sphere", (222.4, 222.4, 222.4), f"amb.air.{spec['id']}")   # a thin bright atmosphere on the limb
    air.location = earth.location
    am = material(air.name, "#60a5fa", "glow")
    an = am.node_tree
    lw = an.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.5
    edge = an.nodes.new("ShaderNodeMath")                       # glow only at the very edge of the planet
    edge.operation, edge.inputs[1].default_value = "POWER", 10.0
    an.links.new(lw.outputs["Facing"], edge.inputs[0])
    mix = an.nodes.new("ShaderNodeMath")
    mix.operation, mix.inputs[1].default_value = "MULTIPLY", 2.5
    an.links.new(edge.outputs[0], mix.inputs[0])
    an.links.new(mix.outputs[0], principled(am).inputs["Emission Strength"])
    an.links.new(edge.outputs[0], principled(am).inputs["Alpha"])
    am.blend_method, am.shadow_method = "BLEND", "NONE"
    air.data.materials.append(am)
    _sun_and_moon(spec, o)


def _sun_and_moon(spec, o):
    sun = bpy.data.lights.new(f"amb.sun.{spec['id']}", "SUN")      # the Sun: lights the planet and the hardware
    sun.energy, sun.angle, sun.color = 4.0, math.radians(1.0), rgb("#fff4e0")
    so = bpy.data.objects.new(sun.name, sun)
    bpy.context.collection.objects.link(so)
    so.location, so.rotation_euler = o + Vector((0, 0, 20)), (math.radians(55), 0, math.radians(70))
    moon = shape("sphere", (6, 6, 6), f"amb.moon.{spec['id']}")
    moon.location = o + Vector((-38, 110, 34))
    mm = material(moon.name, "#cbd5e1", "matte")
    pm = principled(mm)                       # a faint glow: lit from behind by the Sun it never reads as a black hole
    pm.inputs["Emission Color"].default_value = (*rgb("#cbd5e1"), 1)
    pm.inputs["Emission Strength"].default_value = 0.18
    moon.data.materials.append(mm)


def _prop(name, items, loc, turn=0.0):
    """A small static prop from (shape, size, offset, colour, finish) tuples, placed at loc."""
    for k, (kind, size, off, col, fin) in enumerate(items):
        o = shape(kind, size, f"{name}.{k}")
        o.location = loc + Vector(off)
        o.rotation_euler.z = turn
        o.data.materials.append(material(f"{name}.{k}", col, fin))


def _midground_item(kind, rnd, accent):
    """One prop that belongs in this kind of place (only general, real-world things)."""
    if kind == "room":
        pick = rnd.choice(["desk", "plant", "cabinet", "cart", "chair", "desk"])
        if pick == "desk":
            return [("round_box", (1.4, 0.7, 0.05), (0, 0, 0.75), "#6b4f3a", "plastic"),
                    ("cylinder", (0.05, 0.05, 0.75), (-0.6, -0.28, 0.37), "#1f2937", "metal"),
                    ("cylinder", (0.05, 0.05, 0.75), (0.6, -0.28, 0.37), "#1f2937", "metal"),
                    ("cylinder", (0.05, 0.05, 0.75), (-0.6, 0.28, 0.37), "#1f2937", "metal"),
                    ("cylinder", (0.05, 0.05, 0.75), (0.6, 0.28, 0.37), "#1f2937", "metal"),
                    ("round_box", (0.55, 0.04, 0.34), (0, 0.18, 1.02), "#111827", "plastic"),
                    ("box", (0.5, 0.02, 0.29), (0, 0.155, 1.02), rnd.choice(["#7dd3fc", "#a7f3d0", accent]), "screen"),
                    ("cylinder", (0.04, 0.04, 0.12), (0, 0.2, 0.82), "#111827", "plastic"),
                    ("round_box", (0.4, 0.14, 0.02), (0, -0.1, 0.785), "#374151", "plastic"),
                    ("cylinder", (0.08, 0.08, 0.1), (0.45, -0.05, 0.83), rnd.choice(["#ef4444", "#f59e0b", "#e5e7eb"]), "plastic")]
        if pick == "plant":
            return [("cylinder", (0.36, 0.36, 0.42), (0, 0, 0.21), "#9a3412", "matte"),
                    ("blob", (0.7, 0.7, 0.9), (0, 0, 0.8), "#15803d", "matte"),
                    ("blob", (0.5, 0.5, 0.6), (0.18, 0.1, 1.15), "#16a34a", "matte")]
        if pick == "cabinet":
            return [("round_box", (0.8, 0.6, 1.3), (0, 0, 0.65), "#475569", "metal"),
                    ("box", (0.3, 0.02, 0.03), (0, -0.31, 1.05), "#cbd5e1", "chrome"),
                    ("box", (0.3, 0.02, 0.03), (0, -0.31, 0.65), "#cbd5e1", "chrome"),
                    ("box", (0.3, 0.02, 0.03), (0, -0.31, 0.25), "#cbd5e1", "chrome"),
                    ("box", (0.25, 0.2, 0.3), (0.1, 0, 1.45), "#e5e7eb", "matte")]
        if pick == "cart":
            return [("round_box", (0.9, 0.55, 0.06), (0, 0, 0.8), "#94a3b8", "metal"),
                    ("round_box", (0.9, 0.55, 0.06), (0, 0, 0.35), "#94a3b8", "metal"),
                    ("cylinder", (0.04, 0.04, 0.8), (-0.42, -0.25, 0.45), "#64748b", "metal"),
                    ("cylinder", (0.04, 0.04, 0.8), (0.42, 0.25, 0.45), "#64748b", "metal"),
                    ("round_box", (0.3, 0.25, 0.25), (-0.15, 0, 0.96), accent, "plastic"),
                    ("cylinder", (0.12, 0.12, 0.05), (-0.4, -0.25, 0.06), "#111827", "rubber"),
                    ("cylinder", (0.12, 0.12, 0.05), (0.4, 0.25, 0.06), "#111827", "rubber")]
        return [("round_box", (0.5, 0.5, 0.08), (0, 0, 0.48), "#1f2937", "plastic"),
                ("round_box", (0.5, 0.08, 0.55), (0, 0.22, 0.78), "#1f2937", "plastic"),
                ("cylinder", (0.06, 0.06, 0.4), (0, 0, 0.24), "#64748b", "metal"),
                ("cylinder", (0.5, 0.5, 0.03), (0, 0, 0.03), "#334155", "metal")]
    if kind == "inside":
        pick = rnd.choice(["caps", "resistors", "package", "inductor"])
        if pick == "caps":
            return [("cylinder", (0.5, 0.5, 1.2), (k * 0.6, 0, 0.6), "#334155", "metal") for k in range(3)] + \
                   [("cylinder", (0.52, 0.52, 0.1), (k * 0.6, 0, 1.1), accent, "glow") for k in range(3)]
        if pick == "resistors":
            out = []
            for k in range(4):
                out += [("capsule", (0.22, 0.22, 0.8), (k * 0.4, 0, 0.12), "#d6b98c", "plastic"),
                        ("cylinder", (0.24, 0.24, 0.06), (k * 0.4, 0, 0.0), rnd.choice(["#ef4444", "#f59e0b", "#7c3aed"]), "plastic")]
            return [(sh, sz, off, col, fin) for sh, sz, off, col, fin in out]
        if pick == "package":
            return [("round_box", (1.4, 1.4, 0.3), (0, 0, 0.15), "#111827", "plastic"),
                    ("cylinder", (0.12, 0.12, 0.01), (-0.5, -0.5, 0.31), "#9ca3af", "metal")] + \
                   [("box", (0.08, 0.3, 0.05), (-0.6 + k * 0.2, -0.8, 0.05), "#d4d4d8", "chrome") for k in range(7)] + \
                   [("box", (0.08, 0.3, 0.05), (-0.6 + k * 0.2, 0.8, 0.05), "#d4d4d8", "chrome") for k in range(7)]
        return [("torus", (1.0, 1.0, 0.35), (0, 0, 0.2), "#b45309", "metal"),
                ("cylinder", (0.5, 0.5, 0.42), (0, 0, 0.21), "#1f2937", "metal")]
    if kind == "outdoor":
        pick = rnd.choice(["tree", "car", "bin", "hydrant", "tree", "bench"])
        if pick == "tree":
            return [("cylinder", (0.25, 0.25, 1.6), (0, 0, 0.8), "#78350f", "matte"),
                    ("blob", (1.6, 1.6, 1.6), (0, 0, 2.2), "#166534", "matte"), ("blob", (1.0, 1.0, 1.0), (0.4, 0.3, 2.8), "#15803d", "matte")]
        if pick == "car":
            col = rnd.choice(["#dc2626", "#2563eb", "#e5e7eb", "#facc15", "#0f766e"])
            return [("round_box", (2.2, 1.0, 0.55), (0, 0, 0.5), col, "plastic"),
                    ("round_box", (1.2, 0.95, 0.45), (-0.1, 0, 0.95), col, "plastic"),
                    ("round_box", (1.1, 0.97, 0.35), (-0.1, 0, 0.97), "#93c5fd", "glass"),
                    ("cylinder", (0.4, 0.4, 0.2), (-0.7, -0.5, 0.2), "#111827", "rubber"),
                    ("cylinder", (0.4, 0.4, 0.2), (0.7, -0.5, 0.2), "#111827", "rubber"),
                    ("cylinder", (0.4, 0.4, 0.2), (-0.7, 0.5, 0.2), "#111827", "rubber"),
                    ("cylinder", (0.4, 0.4, 0.2), (0.7, 0.5, 0.2), "#111827", "rubber"),
                    ("box", (0.05, 0.25, 0.1), (1.11, -0.3, 0.55), "#fef3c7", "glow"),
                    ("box", (0.05, 0.25, 0.1), (1.11, 0.3, 0.55), "#fef3c7", "glow")]
        if pick == "bin":
            return [("cylinder", (0.5, 0.5, 0.8), (0, 0, 0.4), "#14532d", "metal"),
                    ("cylinder", (0.56, 0.56, 0.06), (0, 0, 0.82), "#166534", "metal")]
        if pick == "hydrant":
            return [("cylinder", (0.26, 0.26, 0.6), (0, 0, 0.3), "#dc2626", "plastic"),
                    ("sphere", (0.28, 0.28, 0.2), (0, 0, 0.62), "#dc2626", "plastic"),
                    ("cylinder", (0.1, 0.1, 0.4), (0, 0, 0.35), "#b91c1c", "plastic")]
        return [("box", (1.4, 0.4, 0.06), (0, 0, 0.45), "#92400e", "matte"),
                ("box", (1.4, 0.05, 0.35), (0, 0.2, 0.68), "#92400e", "matte"),
                ("box", (0.05, 0.4, 0.45), (-0.6, 0, 0.22), "#1f2937", "metal"),
                ("box", (0.05, 0.4, 0.45), (0.6, 0, 0.22), "#1f2937", "metal")]
    return [("round_box", (0.6, 0.6, 2.2), (0, 0, 1.1), "#312e81", "plastic"),
            ("torus", (0.5, 0.5, 0.05), (0, -0.31, 1.5), accent, "glow")]


WATER_WORDS = ("lake", "sea", "ocean", "river", "harbour", "harbor", "pond", "beach", "bay", "marina", "canal",
               "coast", "water")


def by_water(spec):
    """An outdoor place on the water (a lake, a harbour, a beach): it gets waterside things, never parked cars."""
    words = (str(spec.get("id", "")) + " " + str(spec.get("dressing", ""))).lower()
    return "sea" in (spec.get("scenery") or []) or any(w in words for w in WATER_WORDS)


def _waterside_item(rnd, ground=None):
    """Rocks, reeds and little marker buoys: what stands around a lake or a harbour (owner, 2026-12-22: a boat
    race on a lake was dressed with parked cars and bins, which read as sofas)."""
    pick = rnd.choice(["buoy", "buoy", "rocks"] if ground == "water" else ["rocks", "reeds", "buoy", "rocks", "reeds"])
    if pick == "rocks":
        return [("blob", (1.1, 0.9, 0.6), (0, 0, 0.25), "#64748b", "matte"),
                ("blob", (0.7, 0.6, 0.45), (0.7, 0.2, 0.18), "#475569", "matte"),
                ("blob", (0.5, 0.45, 0.3), (-0.55, -0.25, 0.12), "#6b7280", "matte")]
    if pick == "reeds":
        return [("cylinder", (0.04, 0.04, 1.1 + 0.2 * k % 3), (-0.3 + 0.15 * k, 0.1 * (k % 2), 0.55), "#4d7c0f", "matte")
                for k in range(5)] + [("capsule", (0.07, 0.07, 0.22), (-0.15, 0.1, 1.15), "#78350f", "matte"),
                                      ("capsule", (0.07, 0.07, 0.22), (0.15, 0.0, 1.2), "#78350f", "matte")]
    # a channel-marker buoy: striped cone body on a float, a little lamp on top (the old orange drum with a white
    # ring read as a cushion, 2026-12-24)
    c = rnd.choice(["#dc2626", "#16a34a", "#f59e0b"])
    return [("cylinder", (0.42, 0.42, 0.22), (0, 0, 0.05), c, "plastic"),
            ("cone", (0.3, 0.3, 0.7), (0, 0, 0.5), c, "plastic"),
            ("cylinder", (0.25, 0.25, 0.12), (0, 0, 0.5), "#f8fafc", "plastic"),
            ("sphere", (0.12, 0.12, 0.12), (0, 0, 0.92), "#fde68a", "glow")]


def midground(spec, o, rnd):
    """Props between the action and the far background, both sides and behind, so the frame is never empty."""
    kind, accent = spec.get("kind", "room"), spec.get("accent", "#38bdf8")
    avoid = spec.get("_avoid") or []          # the story's objects and where characters stand: props keep clear

    def free(x, y):
        return all((x - ax) ** 2 + (y - ay) ** 2 > (ar + 0.9) ** 2 for ax, ay, ar in avoid)
    makers = [lambda side=side: (rnd.uniform(4.4, 7.0) * side, rnd.uniform(-1.8, 5.5)) for side in (-1, 1)
              for _ in range(3)] + [lambda: (rnd.uniform(-3.5, 3.5), rnd.uniform(4.0, 6.5)) for _ in range(3)]
    for k, make in enumerate(makers):
        spot = next((xy for xy in (make() for _ in range(10)) if free(*xy)), None)
        if spot is None:
            continue
        if spec.get("ground") == "water" and k % 2:            # open water: keep it open, half as many things
            continue
        item = _waterside_item(rnd, spec.get("ground")) if kind == "outdoor" and by_water(spec) \
            else _midground_item(kind, rnd, accent)
        _prop(f"mid.{spec['id']}.{k}", item, o + Vector((spot[0], spot[1], 0)),
              rnd.uniform(-0.6, 0.6))


def outline(objs):
    """Ink outlines (the inverted-hull trick): every solid thing gets a thin dark edge, so shapes read clearly
    against any background. Glowing, see-through and effect pieces are left as they are."""
    ink = bpy.data.materials.get("ink") or material("ink", "#07080d", "matte")
    ink.use_backface_culling = True
    principled(ink).inputs["Roughness"].default_value = 1.0
    if bpy.context.scene.render.engine == "CYCLES" and not ink.get("cycles_hull"):
        # Cycles ignores backface culling when rendering: the hull wrapped every thing in a dark shell (the "grey"
        # Cycles look, 2026-12-19). Its camera-facing side is made see-through instead; only the rim shows.
        nt = ink.node_tree
        out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
        geo, clear, mix = (nt.nodes.new(t) for t in ("ShaderNodeNewGeometry", "ShaderNodeBsdfTransparent",
                                                     "ShaderNodeMixShader"))
        # ...and invisible to every other ray, or the shells cast shadows over everything (outdoors went black)
        path, ink_on, see = nt.nodes.new("ShaderNodeLightPath"), nt.nodes.new("ShaderNodeMath"), nt.nodes.new("ShaderNodeMath")
        ink_on.operation, see.operation = "SUBTRACT", "SUBTRACT"          # ink only where camera AND front-facing
        nt.links.new(path.outputs["Is Camera Ray"], ink_on.inputs[0])
        nt.links.new(geo.outputs["Backfacing"], ink_on.inputs[1])
        see.inputs[0].default_value = 1.0
        nt.links.new(ink_on.outputs[0], see.inputs[1])
        see.use_clamp = True
        nt.links.new(see.outputs[0], mix.inputs[0])
        nt.links.new(principled(ink).outputs[0], mix.inputs[1])
        nt.links.new(clear.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
        ink["cycles_hull"] = True
    done = set()
    n = 0
    for o in objs:
        if o.type != "MESH" or o.get("no_outline") or o.name.startswith((
                "fog.", "amb.sky", "label", "spark", "ring", "smoke", "fx", "packet", "heat", "beam", "lane", "wire",
                "wake", "popup", "water.", "sand.")):
            continue
        mats = [m for m in o.data.materials if m and m.use_nodes and
                any(n.type == "BSDF_PRINCIPLED" for n in m.node_tree.nodes)]
        if not mats or all(m.blend_method != "OPAQUE" or
                           principled(m).inputs["Emission Strength"].default_value > 1.0 for m in mats):
            continue
        dims = sorted(o.dimensions)
        if dims[-1] < 0.01 or dims[0] < 0.002 and dims[1] < 0.02:
            continue
        if o.data not in done:
            o.data.materials.append(ink)
            done.add(o.data)
        m = o.modifiers.new("ink", "SOLIDIFY")
        m.thickness = min(max(dims[-1] * 0.006, 0.0008), 0.012)
        m.offset, m.use_flip_normals, m.use_rim = 1.0, True, False
        m.material_offset = len(o.data.materials) - 1
        n += 1
    return n


def look(scene, width=1080, height=1920, percent=100, samples=24, fast=False):
    """The render look. fast: the cloud's cost-saving settings (lighter fog, shadows and motion blur), meant for
    rendering at 540x960 and upscaling in the final video."""
    scene.render.engine = "BLENDER_EEVEE"
    e = scene.eevee
    for k, v in (("use_bloom", True), ("bloom_intensity", 0.02), ("bloom_threshold", 1.8), ("use_gtao", True),
                 ("gtao_distance", 1.0), ("gtao_factor", 1.4), ("use_ssr", True), ("use_soft_shadows", True), ("taa_render_samples", samples),
                 ("volumetric_tile_size", "8"), ("volumetric_samples", 48), ("use_volumetric_shadows", True),
                 ("shadow_cube_size", "1024"), ("shadow_cascade_size", "2048"), ("use_motion_blur", True),
                 ("motion_blur_shutter", 0.35)):
        try:
            setattr(e, k, v)
        except Exception:
            pass
    try:
        scene.render.use_motion_blur = True
        _shutter_at_frame(scene)                          # never reaching back across a cut (see above)
    except Exception:
        pass
    if fast:
        for k, v in (("volumetric_tile_size", "16"), ("volumetric_samples", 24), ("use_volumetric_shadows", False),
                     ("shadow_cube_size", "512"), ("shadow_cascade_size", "1024"), ("motion_blur_steps", 1),
                     ("gtao_quality", 0.1)):
            try:
                setattr(e, k, v)
            except Exception:
                pass
    scene.view_settings.view_transform = "AgX" if "AgX" in [i.identifier for i in
                                                            type(scene.view_settings).bl_rna.properties["view_transform"].enum_items] else "Filmic"
    try:
        scene.view_settings.look = "AgX - Punchy" if scene.view_settings.view_transform == "AgX" else "Medium High Contrast"
    except Exception:
        pass
    scene.view_settings.exposure = 0.75
    scene.view_settings.use_curve_mapping = True            # a gentle S-curve: deeper darks, cleaner highlights
    cm = scene.view_settings.curve_mapping.curves[3]
    cm.points[0].location, cm.points[1].location = (0.0, 0.0), (1.0, 1.0)
    cm.points.new(0.2, 0.17)                                # contrast from a gentle curve, not from darkness
    cm.points.new(0.7, 0.78)
    scene.view_settings.curve_mapping.update()
    r = scene.render
    r.resolution_x, r.resolution_y, r.resolution_percentage, r.fps = width, height, percent, FPS


EEVEE_BOUNCE = 1.2     # local EEVEE tests: the sky's light on things x this (see eevee_bounce); camera sees it x1
EEVEE_AMBIENT = 1.1    # ...plus this much steady warm light from all round, whatever the sky
# measured 2026-12-24 against local Cycles stills of the same frames (mean brightness EEVEE / Cycles): night rooms
# 0.09-0.25 -> 0.91-1.01, day rooms 1.02-1.12, a sunny lake 1.2. Without the ambient, night rooms were near-black.


def eevee_bounce(scene, k=None, ambient=None):
    """EEVEE has no light bouncing off floors and walls, which Cycles (the cloud's engine) has, so the same scene
    came out much darker in local EEVEE tests (owner, 2026-12-24: "Why is it so dark?"). Stand-in: the world lights
    things k times stronger than the camera sees it, plus a steady warm ambient (a night room's sky is black, so a
    boost of the sky alone did nothing there). Only for EEVEE renders; the sky in the frame is unchanged.
    -> True if applied"""
    k = EEVEE_BOUNCE if k is None else float(k)
    ambient = EEVEE_AMBIENT if ambient is None else float(ambient)
    w = scene.world
    if not w or not w.use_nodes or w.get("eevee_bounce"):
        return False
    nt = w.node_tree
    bg = next((n for n in nt.nodes if n.type == "BACKGROUND"), None)
    out = next((n for n in nt.nodes if n.type == "OUTPUT_WORLD"), None)
    if bg is None or out is None:
        return False
    base = bg.inputs["Strength"].default_value
    path, inv, mul = nt.nodes.new("ShaderNodeLightPath"), nt.nodes.new("ShaderNodeMath"), nt.nodes.new("ShaderNodeMath")
    inv.operation, mul.operation = "SUBTRACT", "MULTIPLY_ADD"     # 1 - camera ; (that * (k-1)*base) + base
    inv.inputs[0].default_value = 1.0
    nt.links.new(path.outputs["Is Camera Ray"], inv.inputs[1])
    nt.links.new(inv.outputs[0], mul.inputs[0])
    mul.inputs[1].default_value = (k - 1.0) * base
    mul.inputs[2].default_value = base
    nt.links.new(mul.outputs[0], bg.inputs["Strength"])
    if ambient > 0:                                  # light from all round, never seen as the sky itself
        amb, bg2, add = nt.nodes.new("ShaderNodeMath"), nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeAddShader")
        amb.operation = "MULTIPLY"
        amb.inputs[1].default_value = ambient
        nt.links.new(inv.outputs[0], amb.inputs[0])
        bg2.inputs["Color"].default_value = (1.0, 0.95, 0.88, 1)
        nt.links.new(amb.outputs[0], bg2.inputs["Strength"])
        nt.links.new(bg.outputs[0], add.inputs[0])
        nt.links.new(bg2.outputs[0], add.inputs[1])
        nt.links.new(add.outputs[0], out.inputs["Surface"])
    w["eevee_bounce"] = k
    return True


def cycles(scene, samples=24):
    """Cycles on the GPU (OptiX, else CUDA), few samples + the OptiX denoiser; fog cubes off (volumes are slow there)."""
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
            for d in prefs.devices:
                d.use = d.type == kind
            if any(d.use for d in prefs.devices):
                break
        except Exception:
            continue
    c = scene.cycles
    c.device = "GPU"
    c.samples, c.use_adaptive_sampling, c.adaptive_threshold = samples, True, 0.05
    c.use_denoising = True
    try:
        c.denoiser = "OPTIX"
    except Exception:
        pass
    c.adaptive_min_samples = max(2, samples // 4)
    try:
        c.denoising_input_passes, c.denoising_prefilter = "RGB_ALBEDO_NORMAL", "FAST"
    except Exception:
        pass
    # few bounces + fast GI (the rest of the light as ambient, like EEVEE's): most of Cycles' look, a fraction of
    # its cost; transparent bounces stay high enough for the ink rims and glass
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces = 4, 1, 1, 4
    c.transparent_max_bounces, c.volume_bounces = 8, 0
    c.caustics_reflective = c.caustics_refractive = False
    c.blur_glossy = 1.0
    for k, v in (("use_fast_gi", True), ("fast_gi_method", "REPLACE"), ("ao_bounces_render", 1),
                 ("use_light_tree", False)):
        try:
            setattr(c, k, v)
        except Exception:
            pass
    try:
        scene.world.light_settings.distance = 6.0         # fast GI's reach (EEVEE's AO-like contact shading)
    except Exception:
        pass
    scene.render.use_persistent_data = True               # scene kept on the GPU between frames: no rebuild per frame
    scene.render.motion_blur_shutter = 0.35
    # the shutter opens AT the frame, never half a frame before it: centred, the first frame after a hard cut
    # blended the camera's old and new places into a ghostly haze (2026-12-23)
    _shutter_at_frame(scene)
    # EEVEE: glass and see-through effects cast no shadow (shadow_method NONE); Cycles would let them darken what
    # is under them. Same here: their shadow rays pass straight through.
    for m in bpy.data.materials:
        if m.name == "ink" or not m.use_nodes or m.get("cycles_noshadow") or getattr(m, "shadow_method", "") != "NONE":
            continue
        nt = m.node_tree
        out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.inputs["Surface"].is_linked), None)
        if not out:
            continue
        src = out.inputs["Surface"].links[0].from_socket
        path, clear, mix = (nt.nodes.new(t) for t in ("ShaderNodeLightPath", "ShaderNodeBsdfTransparent",
                                                     "ShaderNodeMixShader"))
        nt.links.new(path.outputs["Is Shadow Ray"], mix.inputs[0])
        nt.links.new(src, mix.inputs[1])
        nt.links.new(clear.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
        m["cycles_noshadow"] = True
    # the haze boxes go entirely: volumes are slow in Cycles and render far heavier than EEVEE's light haze, and
    # merely hiding them was undone by the per-place visibility keys (hide_offstage), which turned the floor black
    # under them and made it flicker as shots changed (2026-12-19)
    for o in [o for o in scene.objects if o.name.startswith("fog.")]:
        bpy.data.objects.remove(o, do_unlink=True)
    # EEVEE's bloom: a light glow in the compositor (cheap at 540x960)
    try:
        scene.use_nodes = True
        nt = scene.node_tree
        rl = next(n for n in nt.nodes if n.type == "R_LAYERS")
        comp = next(n for n in nt.nodes if n.type == "COMPOSITE")
        glare = nt.nodes.new("CompositorNodeGlare")
        glare.glare_type, glare.quality, glare.threshold, glare.size, glare.mix = "FOG_GLOW", "MEDIUM", 1.2, 7, -0.75
        nt.links.new(rl.outputs["Image"], glare.inputs["Image"])
        nt.links.new(glare.outputs["Image"], comp.inputs["Image"])
    except Exception as e:
        print("no Cycles bloom:", e)
