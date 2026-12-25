"""Characters: the OmniteK robot and a cartoon person on one joint skeleton, posed by keyframes.

Faces -Y (towards the default camera). Heights about 1 m (robot) / 1.15 m (person). Poses are written in plain
terms (arm forward/out/bend, leg forward/bend, lean, head yaw/pitch/tilt) and turned into joint rotations here."""
import math

import bpy
from mathutils import Vector

from kit import material, principled, shape

JOINTS = ("hips", "chest", "head", "shA", "elA", "shB", "elB", "hipA", "knA", "hipB", "knB")


def _empty(name, parent, loc):
    e = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(e)
    e.parent, e.location, e.empty_display_size = parent, loc, 0.03
    e.rotation_mode = "XYZ"
    return e


def _part(kind, size, name, parent, loc, color, finish, rot=(0, 0, 0)):
    o = shape(kind, size, name)
    o.data.materials.append(material(name, color, finish))
    o.parent, o.location, o.rotation_euler = parent, loc, rot
    return o


def _cut_mesh(o, z, keep_above):
    """Cut a part flat at world height z, keeping one side and closing the cut with a flat cap. Its rounding
    (bevel) is baked in first, so the outside stays exactly as it was - no groove at the seam."""
    import bmesh
    from mathutils import Matrix
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    for m in list(o.modifiers):
        o.modifiers.remove(m)
    mats = list(o.data.materials)
    o.data = me
    if not me.materials:
        for m in mats:
            me.materials.append(m)
    mw = o.matrix_world
    co = mw.inverted() @ Vector((0, 0, z))
    no = (mw.to_3x3().transposed() @ Vector((0, 0, 1))).normalized()
    bm = bmesh.new()
    bm.from_mesh(me)
    res = bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=co, plane_no=no,
                                 clear_inner=keep_above, clear_outer=not keep_above)
    cut = [e for e in res["geom_cut"] if isinstance(e, bmesh.types.BMEdge)]
    if cut:
        bmesh.ops.holes_fill(bm, edges=cut, sides=0)
    bm.to_mesh(me)
    bm.free()
    me.update()


def _split_waist(cid, j, s, frac=0.4):
    """A real waist (owner 2026-12-23: "the characters are bending near the knee not waist"): the body bent at the
    bottom of its torso, which on these short legs reads as the knees. The torso is cut 40% of the way up: the
    lower part stays with the legs, the upper part (chest, head, arms) bends at the cut, and a joint in the body's
    own colour fills the gap at the back when it bends. Not OMNI (its look stays as it is)."""
    torso = bpy.data.objects.get(f"{cid}.torso")
    hips, chest = j["hips"], j["chest"]
    if torso is None or torso.type != "MESH":
        return
    bpy.context.view_layer.update()
    pts = [torso.matrix_world @ Vector(q) for q in torso.bound_box]
    z0, z1 = min(p.z for p in pts), max(p.z for p in pts)
    if z1 - z0 < 0.08:
        return
    zc = z0 + frac * (z1 - z0)
    # the pieces of the body (not the head or the arms, which ride on the chest): cut, or moved to the hips
    body = [o for o in bpy.data.objects if o.name.startswith(cid + ".") and o.type in ("MESH", "CURVE")
            and o.parent is not None and o.parent.name in (f"{cid}.breath", f"{cid}.chest")]
    for o in body:
        bb = [o.matrix_world @ Vector(q) for q in o.bound_box]
        lo, hi = min(p.z for p in bb), max(p.z for p in bb)
        if hi <= zc + 0.005:                               # all below the waist: it stays with the legs
            mw = o.matrix_world.copy()
            o.parent = hips
            o.matrix_world = mw
        elif lo < zc - 0.005 and o.type == "MESH" and hi - lo > 0.06:
            low = o.copy()
            low.data = o.data.copy()
            low.name = o.name + "_low"
            for col in o.users_collection:
                col.objects.link(low)
            _cut_mesh(o, zc, True)
            _cut_mesh(low, zc, False)
            mw = low.matrix_world.copy()
            low.parent = hips
            low.matrix_world = mw
    # the chest joint moves up to the waist; everything on it stays where it is
    kids = [(k, k.matrix_world.copy()) for k in chest.children]
    cw = chest.matrix_world.translation.z
    sz = max(1e-6, hips.matrix_world.to_3x3().col[2].length)
    chest.location.z += (zc - cw) / sz
    bpy.context.view_layer.update()
    for k, mw in kids:
        k.matrix_world = mw
    bpy.context.view_layer.update()
    # the joint: a rounded piece in the torso's own colour, just inside the body
    w = (max(p.x for p in pts) - min(p.x for p in pts)) * 0.42
    d = (max(p.y for p in pts) - min(p.y for p in pts)) * 0.42
    mid = (min(p.x for p in pts) + max(p.x for p in pts)) / 2, (min(p.y for p in pts) + max(p.y for p in pts)) / 2
    ball = shape("sphere", (2 * w, 2 * d, 0.09 * s), f"{cid}.waist")
    if torso.data.materials:
        ball.data.materials.append(torso.data.materials[0])
    ball.matrix_world = Matrix_translation(Vector((mid[0], mid[1], zc)))
    mw = ball.matrix_world.copy()
    ball.parent = hips
    ball.matrix_world = mw


def _ankles(cid, j):
    """Ankles: each foot turns on its own so it stays flat on the ground whatever the hip and knee do - the foot
    tipped with the leg and its toe or heel went into the floor (owner 2026-12-23: phasing). The sole pieces ride
    on the foot."""
    for side in "AB":
        foot = bpy.data.objects.get(f"{cid}.foot{side}")
        if foot is None:
            continue
        bpy.context.view_layer.update()
        for n in (f"{cid}.sole{side}", f"{cid}.soleglow{side}"):
            o = bpy.data.objects.get(n)
            if o is not None and o.parent is not foot:
                mw = o.matrix_world.copy()
                o.parent = foot
                o.matrix_world = mw
        j[f"foot{side}"] = foot
        foot["rest_x"] = foot.rotation_euler.x


def Matrix_translation(v):
    from mathutils import Matrix
    return Matrix.Translation(v)


def half_depth(c):
    """How far the body's front sticks out from its middle, in its OWN frame - coat, belly and all, arms not
    counted (measured from the bare torso it left out the lab coat: "5 cm of air" was none, 2026-12-23)."""
    body = c.get("_body")
    if body:
        cen, r, _ = body
        return r.y + abs(cen.y)
    return 0.15 * c.get("s", 1.0)


def _upper_points(c, f, bend):
    """Points on the upper body (torso top half, head) as they'd be bent `bend` degrees at the waist."""
    from mathutils import Matrix
    j = c["joints"]
    hips, chest = j["hips"], j["chest"]
    arms = {o for side in "AB" for o in [j[f"sh{side}"]] + list(j[f"sh{side}"].children_recursive)}
    new = c["root"].matrix_world @ Matrix.Translation(hips.location) @ Matrix.Diagonal((*hips.scale, 1.0)) @ \
        chest.matrix_parent_inverse @ Matrix.Translation(chest.location) @ \
        Matrix.Rotation(math.radians(bend), 4, "X") @ Matrix.Diagonal((*chest.scale, 1.0))
    delta = new @ chest.matrix_world.inverted()
    out = []
    for o in chest.children_recursive:
        if o.type != "MESH" or o in arms:
            continue
        cen = sum((Vector(q) for q in o.bound_box), Vector()) / 8
        for q in o.bound_box:                              # its corners pulled in a little: round bodies aren't boxes
            out.append(delta @ (o.matrix_world @ cen.lerp(Vector(q), 0.85)))
    return out


def _idle(cid, head):
    """A child of the head joint that keeps a gentle, never-repeating look-around going on top of every pose,
    so a character standing still is still alive. The posed joint stays the one that verbs key."""
    idle = _empty(f"{cid}.headidle", head, (0, 0, 0))
    for axis, expr in ((2, "0.07*sin(frame/37)+0.04*sin(frame/13)"), (0, "0.035*sin(frame/29+1)")):
        idle.driver_add("rotation_euler", axis).driver.expression = expr
    idle["joint"] = head.name
    return idle


GEAR = ("hardhat", "cap", "antenna", "backpack", "goggles", "toolbelt", "scarf", "crate_back", "headset", "badge")


def _gear(cid, items, hp, chest, s, head_top, trim):
    """Accessories that say what a character does: a hard hat, a backpack, a crate on the back, a headset..."""
    for g in items:
        if g == "hardhat":
            _part("sphere", (0.5 * s, 0.46 * s, 0.26 * s), f"{cid}.hat", hp, (0, 0, head_top), "#facc15", "plastic")
            _part("cylinder", (0.6 * s, 0.56 * s, 0.02), f"{cid}.brim", hp, (0, 0, head_top - 0.05 * s), "#eab308", "plastic")
        elif g == "cap":
            _part("sphere", (0.44 * s, 0.42 * s, 0.2 * s), f"{cid}.cap", hp, (0, 0.02, head_top), trim, "matte")
            _part("box", (0.3 * s, 0.2 * s, 0.02), f"{cid}.peak", hp, (0, -0.22 * s, head_top - 0.06 * s), trim, "matte")
        elif g == "antenna":
            pv = _empty(f"{cid}.spring1", hp, (-0.12 * s, 0, head_top - 0.02 * s))
            _part("cylinder", (0.02, 0.02, 0.2 * s), f"{cid}.ant2", pv, (0, 0, 0.1 * s), "#9aa4b2", "metal")
            _part("sphere", (0.07, 0.07, 0.07), f"{cid}.ant2b", pv, (0, 0, 0.22 * s), trim, "glow")
        elif g == "goggles":
            _part("box", (0.46 * s, 0.06 * s, 0.1 * s), f"{cid}.goggles", hp, (0, -0.2 * s, head_top - 0.12 * s), "#0f172a", "glass")
        elif g == "headset":
            _part("torus", (0.48 * s, 0.4 * s, 0.03), f"{cid}.headset", hp, (0, 0, head_top - 0.12 * s), "#111827", "plastic",
                  (0, math.pi / 2, 0))
            _part("sphere", (0.06, 0.06, 0.06), f"{cid}.mic", hp, (0.15 * s, -0.2 * s, head_top - 0.3 * s), "#111827", "plastic")
        elif g == "backpack":
            _part("round_box", (0.32 * s, 0.16 * s, 0.34 * s), f"{cid}.pack", chest, (0, 0.2 * s, 0.22 * s), trim, "matte")
        elif g == "crate_back":
            _part("round_box", (0.34 * s, 0.3 * s, 0.3 * s), f"{cid}.crate", chest, (0, 0.28 * s, 0.32 * s), trim, "glow")
        elif g == "toolbelt":
            _part("torus", (0.44 * s, 0.32 * s, 0.05 * s), f"{cid}.belt", chest, (0, 0, 0.02), "#78350f", "matte")
        elif g == "scarf":
            _part("torus", (0.3 * s, 0.28 * s, 0.07 * s), f"{cid}.scarf", chest, (0, 0, 0.38 * s), "#ef4444", "matte")
        elif g == "badge":
            _part("box", (0.08 * s, 0.01, 0.1 * s), f"{cid}.idbadge", chest, (0.1 * s, -0.13 * s, 0.26 * s), "#e5e7eb", "plastic")


# --- OMNI, the channel's mascot ------------------------------------------------------------------------------------
# One fixed design in every film (owner, 2026-12-17, from the character sheet): a small warm-grey robot with a big
# rounded head, a black screen for a face showing the glowing infinity of the OmniteK logo, headphone ears with cyan
# rings, two thin antennas, dark joints, chunky boots with glowing soles, and the infinity again on its chest.
# Its expressions are glowing strokes on the screen (no mouth to sync to the voice); in space it wears a glass helmet.
MASCOT_BODY, MASCOT_DARK, MASCOT_GLOW, MASCOT_SCREEN = "#d3ccc6", "#2b2f36", "#22e5f5", "#05070c"


def _lemniscate(a, n=56):
    out = []
    for k in range(n):
        t = 2 * math.pi * k / n
        d = 1 + math.sin(t) ** 2
        out.append((a * math.cos(t) / d, a * math.sin(t) * math.cos(t) / d))
    return out


def _arc(cx, cz, r, a0, a1, n=14):
    return [(cx + r * math.cos(a0 + (a1 - a0) * k / (n - 1)), cz + r * math.sin(a0 + (a1 - a0) * k / (n - 1)))
            for k in range(n)]


def _strokes(name, strokes, parent, loc, width, color):
    """Glowing strokes in the parent's XZ plane (a face on a screen): [(points [(x, z)], closed)]."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.fill_mode = "3D", width, 2, "FULL"
    for pts, closed in strokes:
        sp = cu.splines.new("POLY")
        sp.points.add(len(pts) - 1)
        for k, (x, z) in enumerate(pts):
            sp.points[k].co = (x, 0, z, 1)
        sp.use_cyclic_u = closed
    o = bpy.data.objects.new(name, cu)
    bpy.context.collection.objects.link(o)
    o.parent, o.location = parent, loc
    o.data.materials.append(material(name, color, "glow"))
    return o


def _mascot_faces(cid, holder):
    """Every expression as its own stroke set on the screen; face() shows one at a time."""
    e = 0.075                                              # eye spacing from the centre
    lines = lambda dz=0.0, tilt=0.0: [([(-e - 0.035, dz + tilt), (-e + 0.035, dz - tilt)], False),
                                      ([(e - 0.035, dz - tilt), (e + 0.035, dz + tilt)], False)]
    sets = {
        "normal": [(_lemniscate(0.135), True)],
        "happy": [(_arc(-e, -0.015, 0.038, 0, math.pi), False), (_arc(e, -0.015, 0.038, 0, math.pi), False)],
        "wide": [(_arc(-e, 0, 0.04, 0, 2 * math.pi, 24), True), (_arc(e, 0, 0.04, 0, 2 * math.pi, 24), True)],
        "closed": lines(),
        "squint": lines(),
        "angry": lines(0.0, 0.022),
        "sad": [(_arc(-e, 0.03, 0.038, math.pi, 2 * math.pi), False), (_arc(e, 0.03, 0.038, math.pi, 2 * math.pi), False)],
        "dizzy": [([(-e - 0.03, -0.03), (-e + 0.03, 0.03)], False), ([(-e - 0.03, 0.03), (-e + 0.03, -0.03)], False),
                  ([(e - 0.03, -0.03), (e + 0.03, 0.03)], False), ([(e - 0.03, 0.03), (e + 0.03, -0.03)], False)],
        "wink": [(_arc(-e, 0, 0.036, 0, 2 * math.pi, 24), True),
                 ([(e + 0.03, 0.03), (e - 0.03, 0.0), (e + 0.03, -0.03)], False)],
    }
    out = {}
    for name, strokes in sets.items():
        o = _strokes(f"{cid}.face_{name}", strokes, holder, (0, 0, 0), 0.0075, MASCOT_GLOW)
        o.scale = (1, 1, 1) if name == "normal" else (0, 0, 0)
        out[name] = o
    return out


def _constant(o, path):
    ad = o.animation_data
    for fc in (ad.action.fcurves if ad and ad.action else []):
        if fc.data_path == path:
            for kp in fc.keyframe_points:
                kp.interpolation = "CONSTANT"


def show_at(o, f, on):
    """Switch a part on or off at frame f, with no fade (a screen changing its picture)."""
    o.scale = (1, 1, 1) if on else (0, 0, 0)
    o.keyframe_insert("scale", frame=max(1, int(f)))
    _constant(o, "scale")


def _build_mascot(spec, origin, registry):
    cid = spec["id"]
    size = min(1.6, max(0.35, float((spec.get("look") or {}).get("size", 1.0) or 1.0)))
    s = size
    B, D, G = MASCOT_BODY, MASCOT_DARK, MASCOT_GLOW
    root = _empty(cid, None, origin + Vector((list(spec.get("at", [0, 0, 0])) + [0, 0, 0])[:3]))
    root.empty_display_size = 0.2
    leg, shin = 0.13 * s, 0.15 * s
    hip_h = leg + shin + 0.07 * s
    j = {"hips": _empty(f"{cid}.hips", root, (0, 0, hip_h))}
    j["chest"] = _empty(f"{cid}.chest", j["hips"], (0, 0, 0.02))
    breath = _empty(f"{cid}.breath", j["chest"], (0, 0, 0))
    breath.driver_add("scale", 2).driver.expression = "1+0.015*sin(frame/11)"
    _part("round_box", (0.22 * s, 0.17 * s, 0.09 * s), f"{cid}.pelvis", j["hips"], (0, 0, -0.01 * s), D, "plastic")
    th = 0.27 * s
    _part("round_box", (0.32 * s, 0.24 * s, th), f"{cid}.torso", breath, (0, 0, th / 2 + 0.02 * s), B, "plastic")
    _part("round_box", (0.1 * s, 0.02, 0.022 * s), f"{cid}.lightbar", breath, (0, -0.121 * s, th * 0.82), G, "glow")
    emblem = _strokes(f"{cid}.emblem", [(_lemniscate(0.055 * s), True)], breath, (0, -0.124 * s, th * 0.5), 0.006 * s, G)
    # head: a big rounded box, the black screen face, headphone ears, two antennas
    j["head"] = _empty(f"{cid}.head", j["chest"], (0, 0, th + 0.05 * s))
    hp = _idle(cid, j["head"])
    _part("cylinder", (0.07 * s, 0.07 * s, 0.07 * s), f"{cid}.neck", hp, (0, 0, -0.01 * s), D, "plastic")
    hz = 0.2 * s
    _part("round_box", (0.5 * s, 0.4 * s, 0.37 * s), f"{cid}.skull", hp, (0, 0, hz), B, "plastic")
    _part("round_box", (0.4 * s, 0.03, 0.27 * s), f"{cid}.screen", hp, (0, -0.193 * s, hz), MASCOT_SCREEN, "screen")
    holder = _empty(f"{cid}.faceholder", hp, (0, -0.211 * s, hz))
    holder.scale = (s, s, s)
    faces = _mascot_faces(cid, holder)
    for x in (-1, 1):
        _part("cylinder", (0.16 * s, 0.16 * s, 0.07 * s), f"{cid}.ear{x}", hp, (x * 0.265 * s, 0, hz), D, "plastic",
              (0, math.pi / 2, 0))
        _part("torus", (0.12 * s, 0.12 * s, 0.018 * s), f"{cid}.earring{x}", hp, (x * 0.3 * s, 0, hz), G, "glow",
              (0, math.pi / 2, 0))
        _part("cylinder", (0.018 * s, 0.018 * s, 0.17 * s), f"{cid}.antenna{x}", hp, (x * 0.2 * s, 0.03 * s, hz + 0.25 * s),
              "#9aa4b2", "metal", (0, x * 0.12, 0))
        _part("cylinder", (0.026 * s, 0.026 * s, 0.035 * s), f"{cid}.antip{x}", hp, (x * 0.21 * s, 0.03 * s, hz + 0.34 * s),
              D, "plastic", (0, x * 0.12, 0))
    # the space helmet and thruster pack: only on in space (build.py switches them per sentence)
    gear = _empty(f"{cid}.spacegear", hp, (0, 0, 0))
    _part("sphere", (0.86 * s, 0.86 * s, 0.86 * s), f"{cid}.helmet", gear, (0, 0, hz + 0.03 * s), "#cfefff", "glass")
    pack = _empty(f"{cid}.packholder", breath, (0, 0, 0))
    _part("round_box", (0.22 * s, 0.1 * s, 0.2 * s), f"{cid}.pack", pack, (0, 0.17 * s, th * 0.55), D, "plastic")
    for x in (-1, 1):
        _part("cylinder", (0.05 * s, 0.05 * s, 0.05 * s), f"{cid}.jet{x}", pack, (x * 0.06 * s, 0.19 * s, th * 0.42), G, "glow")
    for o in (gear, pack):
        o.scale = (0, 0, 0)
    # arms: shoulder caps, dark upper arms and elbows, light forearms, dark hands with a thumb
    shoulder_z, shoulder_x = th - 0.03 * s, 0.205 * s
    for side, x in (("A", 1), ("B", -1)):
        sh = j[f"sh{side}"] = _empty(f"{cid}.sh{side}", j["chest"], (x * shoulder_x, 0, shoulder_z))
        # out to the side first, then the swing (2026-12-23): in the old order a raised arm's "out" turned inward and
        # the arm vanished into the head (a fist at the sky, a cheer)
        sh.rotation_mode = "YXZ"
        _part("sphere", (0.1 * s, 0.1 * s, 0.1 * s), f"{cid}.cap{side}", sh, (0, 0, 0), B, "plastic")
        _part("capsule", (0.055 * s, 0.055 * s, 0.13 * s), f"{cid}.upper{side}", sh, (0, 0, -0.08 * s), D, "plastic")
        el = j[f"el{side}"] = _empty(f"{cid}.el{side}", sh, (0, 0, -0.15 * s))
        _part("sphere", (0.065 * s, 0.065 * s, 0.065 * s), f"{cid}.elbow{side}", el, (0, 0, 0), D, "plastic")
        _part("capsule", (0.085 * s, 0.085 * s, 0.14 * s), f"{cid}.fore{side}", el, (0, 0, -0.07 * s), B, "plastic")
        _part("torus", (0.075 * s, 0.075 * s, 0.012 * s), f"{cid}.cuff{side}", el, (0, 0, -0.135 * s), G, "glow")
        _part("round_box", (0.07 * s, 0.05 * s, 0.075 * s), f"{cid}.hand{side}", el, (0, 0, -0.18 * s), D, "plastic")
        _part("capsule", (0.025 * s, 0.025 * s, 0.05 * s), f"{cid}.thumb{side}", el, (-x * 0.035 * s, -0.025 * s, -0.165 * s),
              D, "plastic", (0, x * 0.5, 0))
        _empty(f"{cid}.grip{side}", el, (0, -0.05, -0.22 * s))
    # legs: dark thighs, light boots with a glowing sole
    for side, x in (("A", 1), ("B", -1)):
        hj = j[f"hip{side}"] = _empty(f"{cid}.hip{side}", j["hips"], (x * 0.085 * s, 0, 0))
        _part("capsule", (0.065 * s, 0.065 * s, leg + 0.02), f"{cid}.thigh{side}", hj, (0, 0, -leg / 2), D, "plastic")
        kn = j[f"kn{side}"] = _empty(f"{cid}.kn{side}", hj, (0, 0, -leg))
        _part("round_box", (0.12 * s, 0.13 * s, shin), f"{cid}.shin{side}", kn, (0, 0, -shin / 2), B, "plastic")
        _part("round_box", (0.15 * s, 0.22 * s, 0.075 * s), f"{cid}.foot{side}", kn, (0, -0.035 * s, -shin - 0.03 * s),
              B, "plastic")
        _part("round_box", (0.155 * s, 0.225 * s, 0.022 * s), f"{cid}.sole{side}", kn, (0, -0.035 * s, -shin - 0.07 * s),
              D, "rubber")
        _part("round_box", (0.158 * s, 0.228 * s, 0.008 * s), f"{cid}.soleglow{side}", kn,
              (0, -0.035 * s, -shin - 0.057 * s), G, "glow")
    meshes = [o for o in bpy.data.objects if o.name.startswith(cid + ".") and o.type in ("MESH", "CURVE")]
    registry[cid] = {"root": root, "joints": j, "eyes": [holder], "parts": meshes, "named": {}, "kind": "character",
                     "height": hip_h + th + 0.05 * s + 0.4 * s, "pose": dict(IDLE), "face": "normal", "facing": 0.0,
                     "hip_h": hip_h, "mascot": True, "faces": faces, "spacegear": [gear, pack]}
    return root


def build(spec, origin, registry):
    """One character, designed from its look: robots (body box/round/tall/cube, head box/round/dome, face screen/visor/
    cyclops) and people (outfit, hair style, skin, height), any size, with gear that says what they do."""
    cid, kind = spec["id"], spec.get("kind", "robot")
    look = spec.get("look", {}) or {}
    if look.get("mascot"):
        return _build_mascot(spec, origin, registry)
    body_c = look.get("color", "#eef2f7" if kind == "robot" else "#3b82f6")
    trim = look.get("trim", "#3aa0ff" if kind == "robot" else "#1e293b")
    skin = look.get("skin", "#f1c7a0")
    size = min(1.6, max(0.35, float(look.get("size", 1.0) or 1.0)))
    s = (1.0 if kind == "robot" else 1.12) * size
    body = look.get("body", "box")
    root = _empty(cid, None, origin + Vector((list(spec.get("at", [0, 0, 0])) + [0, 0, 0])[:3]))
    root.empty_display_size = 0.2
    leg, shin = (0.1 * s, 0.09 * s) if body == "cube" else (0.17 * s, 0.16 * s)
    hip_h = leg + shin + 0.05 * s
    j = {}
    j["hips"] = _empty(f"{cid}.hips", root, (0, 0, hip_h))
    j["chest"] = _empty(f"{cid}.chest", j["hips"], (0, 0, 0.02))
    breath = _empty(f"{cid}.breath", j["chest"], (0, 0, 0))
    breath.driver_add("scale", 2).driver.expression = "1+0.018*sin(frame/11)"
    eyes = []
    shoulder_z, shoulder_x = 0.34 * s, 0.25 * s
    if kind == "robot":
        head = look.get("head", "box")
        if body == "cube":            # one cube that is body and head together (a courier, a data block...)
            j["head"] = _empty(f"{cid}.head", j["chest"], (0, 0, 0.05 * s))
            hp = _idle(cid, j["head"])
            _part("round_box", (0.6 * s, 0.55 * s, 0.6 * s), f"{cid}.skull", hp, (0, 0, 0.3 * s), body_c, "plastic")
            face_z, face_y, head_top, shoulder_z, shoulder_x = 0.36 * s, -0.28 * s, 0.6 * s, 0.25 * s, 0.33 * s
            _part("round_box", (0.42 * s, 0.04, 0.26 * s), f"{cid}.screen", hp, (0, face_y + 0.01, face_z), "#0b1020", "screen")
        else:
            torso = {"round": ("sphere", (0.44, 0.36, 0.44)), "tall": ("round_box", (0.38, 0.3, 0.58)),
                     "box": ("round_box", (0.42, 0.32, 0.4))}.get(body, ("round_box", (0.42, 0.32, 0.4)))
            th = torso[1][2] * s
            _part(torso[0], tuple(v * s for v in torso[1]), f"{cid}.torso", breath, (0, 0, th / 2), body_c, "plastic")
            _part("round_box", (0.18 * s, 0.03, 0.08 * s), f"{cid}.badge", breath, (0, -0.16 * s, th * 0.6), trim, "glow")
            shoulder_z = th - 0.06 * s
            j["head"] = _empty(f"{cid}.head", j["chest"], (0, 0, th + 0.03 * s))
            hp = _idle(cid, j["head"])
            hs = 0.85 if body == "tall" else 1.0
            if head == "round":
                _part("sphere", (0.52 * s * hs, 0.46 * s * hs, 0.46 * s * hs), f"{cid}.skull", hp, (0, 0, 0.21 * s), body_c, "plastic")
            else:
                _part("round_box", (0.56 * s * hs, 0.42 * s * hs, 0.4 * s * hs), f"{cid}.skull", hp, (0, 0, 0.2 * s), body_c, "plastic")
            if head == "dome":
                _part("sphere", (0.5 * s, 0.4 * s, 0.3 * s), f"{cid}.dome", hp, (0, 0, 0.4 * s), "#bae6fd", "glass")
            face_z, face_y, head_top = 0.2 * s, -0.2 * s * hs, 0.42 * s
            face = look.get("face", "screen")
            if face == "visor":
                _part("round_box", (0.5 * s * hs, 0.05, 0.14 * s), f"{cid}.screen", hp, (0, face_y, face_z + 0.03), "#0b1020", "screen")
            else:
                _part("round_box", (0.44 * s * hs, 0.05, 0.28 * s * hs), f"{cid}.screen", hp, (0, face_y, face_z), "#0b1020", "screen")
            for x in (-0.3, 0.3):
                _part("cylinder", (0.12 * s, 0.12 * s, 0.06), f"{cid}.ear{x}", hp, (x * s * hs, 0, 0.2 * s), trim, "plastic",
                      (0, math.pi / 2, 0))
            if "antenna" not in look.get("gear", []) and head != "dome":
                pv = _empty(f"{cid}.spring0", hp, (0.12 * s, 0, 0.38 * s))      # springs from its base
                _part("cylinder", (0.02, 0.02, 0.14 * s), f"{cid}.antenna", pv, (0, 0, 0.07 * s), "#9aa4b2", "metal")
                _part("sphere", (0.06, 0.06, 0.06), f"{cid}.bulb", pv, (0, 0, 0.15 * s), trim, "glow")
        eye_xs = (0.0,) if look.get("face") == "cyclops" else (-0.1, 0.1)
        for x in eye_xs:
            eyes.append(_part("sphere", (0.09 * s * (1.5 if len(eye_xs) == 1 else 1), 0.03, 0.12 * s), f"{cid}.eye{x}", hp,
                              (x * s, face_y - 0.035 * s, face_z + 0.01), look.get("eyes", "#8ff3ff"), "glow"))
        if body != "cube" and look.get("face") != "visor":
            feat = _features(cid, hp, s, face_y - 0.04 * s, face_z, eye_xs, look.get("eyes", "#8ff3ff"), "glow",
                             brow_dz=0.1 * s, mouth_dz=-0.095 * s, w=0.09)
        else:
            feat = {}
    else:
        top = look.get("outfit", "shirt")
        top_c = {"labcoat": "#f5f7fa", "vest": "#f97316"}.get(top, body_c)
        _part("round_box", (0.36 * s, 0.24 * s, 0.38 * s), f"{cid}.torso", breath, (0, 0, 0.19 * s), top_c, "matte")
        if top == "labcoat":
            _part("round_box", (0.38 * s, 0.26 * s, 0.2 * s), f"{cid}.coattail", breath, (0, 0, -0.06 * s), top_c, "matte")
            _part("box", (0.08 * s, 0.01, 0.3 * s), f"{cid}.shirt", breath, (0, -0.125 * s, 0.22 * s), body_c, "matte")
        elif top == "suit":
            _part("box", (0.05 * s, 0.01, 0.22 * s), f"{cid}.tie", breath, (0, -0.125 * s, 0.24 * s), "#b91c1c", "plastic")
        elif top == "hoodie":
            _part("sphere", (0.34 * s, 0.2 * s, 0.16 * s), f"{cid}.hood", breath, (0, 0.1 * s, 0.38 * s), top_c, "matte")
        elif top == "vest":
            _part("box", (0.37 * s, 0.01, 0.04 * s), f"{cid}.stripe", breath, (0, -0.125 * s, 0.2 * s), "#e5e7eb", "glow")
        j["head"] = _empty(f"{cid}.head", j["chest"], (0, 0, 0.4 * s))
        hp = _idle(cid, j["head"])
        _part("sphere", (0.07, 0.07, 0.08), f"{cid}.neck", hp, (0, 0, 0.0), skin, "organic")
        _part("sphere", (0.4 * s, 0.36 * s, 0.42 * s), f"{cid}.face", hp, (0, 0, 0.22 * s), skin, "organic")
        _part("sphere", (0.07 * s, 0.05 * s, 0.06 * s), f"{cid}.nose", hp, (0, -0.19 * s, 0.19 * s), skin, "organic")
        for x in (-0.2, 0.2):
            _part("sphere", (0.06 * s, 0.05 * s, 0.09 * s), f"{cid}.earp{x}", hp, (x * s, 0, 0.22 * s), skin, "organic")
        hair_c, style = look.get("hair", "#3b2a20"), look.get("hair_style", "short")
        if style != "bald":
            _part("sphere", (0.42 * s, 0.38 * s, 0.3 * s), f"{cid}.hair", hp, (0, 0.03, 0.33 * s), hair_c, "matte")
        if style == "long":
            _part("round_box", (0.42 * s, 0.14 * s, 0.4 * s), f"{cid}.hairback", hp, (0, 0.14 * s, 0.14 * s), hair_c, "matte")
        elif style == "bun":
            _part("sphere", (0.16 * s, 0.16 * s, 0.16 * s), f"{cid}.bun", hp, (0, 0.12 * s, 0.46 * s), hair_c, "matte")
        elif style == "curly":
            for k in range(6):
                a = k * math.pi / 3
                _part("sphere", (0.14 * s,) * 3, f"{cid}.curl{k}", hp, (0.15 * s * math.cos(a), 0.12 * s * math.sin(a) + 0.03,
                                                                    0.4 * s), hair_c, "matte")
        face_y, head_top = -0.17 * s, 0.46 * s
        for x in (-0.08, 0.08):
            eyes.append(_part("sphere", (0.06 * s, 0.03, 0.08 * s), f"{cid}.eye{x}", hp, (x * s, face_y, 0.24 * s),
                              "#111111", "plastic"))
        feat = _features(cid, hp, s, -0.185 * s, 0.24 * s, (-0.08, 0.08), hair_c if style != "bald" else "#3b2a20",
                         "matte", brow_dz=0.07 * s, mouth_dz=-0.12 * s, w=0.075, mouth_c="#7f1d1d")
        if look.get("glasses"):
            for x in (-0.08, 0.08):
                _part("torus", (0.11 * s, 0.11 * s, 0.015), f"{cid}.lens{x}", hp, (x * s, -0.19 * s, 0.24 * s),
                      "#111111", "plastic", (math.pi / 2, 0, 0))
        if look.get("hat") == "hardhat" and "hardhat" not in look.get("gear", []):
            look = {**look, "gear": list(look.get("gear", [])) + ["hardhat"]}
    _gear(cid, [g for g in look.get("gear", []) if g in GEAR], hp, breath, s, head_top, trim)
    # arms: A on +X, B on -X
    for side, x in (("A", 1), ("B", -1)):
        sh = j[f"sh{side}"] = _empty(f"{cid}.sh{side}", j["chest"], (x * shoulder_x, 0, shoulder_z))
        # out to the side first, then the swing (2026-12-23): in the old order a raised arm's "out" turned inward and
        # the arm vanished into the head (a fist at the sky, a cheer)
        sh.rotation_mode = "YXZ"
        arm_c = body_c if kind == "robot" else ("#f5f7fa" if look.get("outfit") == "labcoat" else
                                                {"vest": "#f97316"}.get(look.get("outfit"), body_c))
        _part("capsule", (0.085 * s, 0.085 * s, 0.2 * s), f"{cid}.upper{side}", sh, (0, 0, -0.09 * s), arm_c,
              "plastic" if kind == "robot" else "matte")
        el = j[f"el{side}"] = _empty(f"{cid}.el{side}", sh, (0, 0, -0.18 * s))
        _part("capsule", (0.075 * s, 0.075 * s, 0.19 * s), f"{cid}.fore{side}", el, (0, 0, -0.08 * s),
              "#c7ced9" if kind == "robot" else arm_c, "plastic" if kind == "robot" else "matte")
        _part("sphere", (0.09 * s, 0.09 * s, 0.09 * s), f"{cid}.hand{side}", el, (0, 0, -0.19 * s),
              trim if kind == "robot" else skin, "plastic" if kind == "robot" else "organic")
        _empty(f"{cid}.grip{side}", el, (0, -0.05, -0.24 * s))
    for side, x in (("A", 1), ("B", -1)):
        hj = j[f"hip{side}"] = _empty(f"{cid}.hip{side}", j["hips"], (x * 0.1 * s, 0, 0))
        _part("capsule", (0.1 * s, 0.1 * s, leg + 0.02), f"{cid}.thigh{side}", hj, (0, 0, -leg / 2),
              "#9aa4b2" if kind == "robot" else look.get("pants", "#334155"), "plastic" if kind == "robot" else "matte")
        kn = j[f"kn{side}"] = _empty(f"{cid}.kn{side}", hj, (0, 0, -leg))
        _part("capsule", (0.09 * s, 0.09 * s, shin + 0.02), f"{cid}.shin{side}", kn, (0, 0, -shin / 2),
              "#9aa4b2" if kind == "robot" else look.get("pants", "#334155"), "plastic" if kind == "robot" else "matte")
        _part("round_box", (0.13 * s, 0.2 * s, 0.07 * s), f"{cid}.foot{side}", kn, (0, -0.04 * s, -shin - 0.02 * s),
              trim if kind == "robot" else look.get("shoes", "#1f2937"), "plastic")
    _split_waist(cid, j, s)
    _ankles(cid, j)
    meshes = [o for o in bpy.data.objects if o.name.startswith(cid + ".") and o.type in ("MESH", "CURVE")]
    torso_half = {"round": 0.22, "tall": 0.19, "box": 0.21, "cube": 0.3}.get(look.get("body", "box"), 0.21) * s \
        if kind == "robot" else 0.18 * s
    reach = 0.18 * s
    min_ao = math.degrees(math.atan2(max(0.0, torso_half + 0.045 * s + 0.012 - shoulder_x), reach)) + 3 \
        if torso_half + 0.045 * s + 0.012 > shoulder_x else 2.0
    registry[cid] = {"root": root, "joints": j, "eyes": eyes, "parts": meshes, "named": {}, "kind": "character",
                     "min_aO": min_ao, "brows": feat.get("brows", []), "mouth": feat.get("mouth", []),
                     "height": hip_h + head_top + shoulder_z, "pose": dict(IDLE), "face": "normal", "facing": 0.0,
                     "hip_h": hip_h, "head_top": head_top, "s": s, "species": kind}
    registry[cid]["_body"] = _body_shape(cid, j, round_=(kind == "robot" and look.get("body") == "round"))
    return root


def _body_shape(cid, j, round_=False):
    """The torso as a rounded box in the chest joint's own frame, at rest: (centre, half sizes, roundness). Arms
    and held things are kept outside it (owner 2026-12-23: arms and the card "phase into their bodies")."""
    # everything on the body: on the chest (torso, badge, emblem, shirt, tie...) but not the head or the arms, and the
    # lower body pieces on the hips (the card went into the bot's chest badge, 2026-12-23)
    keep_out = {o for side in "AB" for o in [j[f"sh{side}"]] + list(j[f"sh{side}"].children_recursive)}
    keep_out |= {j["head"]} | set(j["head"].children_recursive)
    parts = [o for o in j["chest"].children_recursive if o.type == "MESH" and o not in keep_out]
    parts += [o for o in j["hips"].children if o.type == "MESH"]
    if not parts:
        return None
    bpy.context.view_layer.update()
    inv = j["chest"].matrix_world.inverted()
    pts = [inv @ (o.matrix_world @ Vector(q)) for o in parts for q in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return ((lo + hi) / 2, (hi - lo) / 2, 2.0 if round_ else 4.0)


def inside_body(body, p, pad=0.0):
    """Is a point (in the chest's frame) inside the body shape, grown by pad?"""
    c, r, e = body
    return sum(abs((p[i] - c[i]) / max(1e-4, r[i] + pad)) ** e for i in range(3)) < 1.0


def effector(c, side, kind="grip"):
    """The point of the hand that does the job, in the elbow's frame: "grip" (where a held thing sits, in front of
    the palm) or "tip" (the far end of the hand - what touches a button or a key; aiming the grip at a button left
    the hand 5 cm short of it, owner 2026-12-23: "it didn't even press anything")."""
    cache = c.setdefault("_eff", {})
    if (side, kind) in cache:
        return cache[(side, kind)]
    name = c["root"].name
    p = None
    if kind == "tip":
        hand = bpy.data.objects.get(f"{name}.hand{side}")
        if hand is not None:
            pts = [hand.matrix_local @ Vector(q) for q in hand.bound_box]
            zmin = min(q.z for q in pts)
            far = [q for q in pts if q.z < zmin + 1e-4]
            p = Vector((sum(q.x for q in far) / len(far), sum(q.y for q in far) / len(far), zmin))
    if p is None:
        go = bpy.data.objects.get(f"{name}.grip{side}")
        p = go.location.copy() if go else Vector((0, 0, -0.22 * c.get("s", 1.0)))
    cache[(side, kind)] = p
    return p


def seg_radius(c, side, name):
    """One part of the arm's own thickness round its line (m): "upper", "elbow", "fore" or "hand"."""
    cache = c.setdefault("_segr", {})
    if (side, name) in cache:
        return cache[(side, name)]
    o = bpy.data.objects.get(f"{c['root'].name}.{name}{side}")
    r = 0.03 * c.get("s", 1.0)
    if o is not None and o.type == "MESH":
        pts = [o.matrix_world.to_3x3() @ (o.matrix_local.to_3x3() @ Vector(q)) for q in o.bound_box]
        ext = sorted(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3))
        r = ext[1] / 2
    cache[(side, name)] = r
    return r


def arm_radius(c, side):
    """The arm's real thickness round its line (m): the widest of upper arm, elbow, forearm and wrist cuff (the
    margin used was thinner than the forearm itself, and arms grazed through desks and pillars, 2026-12-24)."""
    cache = c.setdefault("_armr", {})
    if side in cache:
        return cache[side]
    best = 0.0
    for n in ("upper", "elbow", "fore", "cuff", "cap"):
        o = bpy.data.objects.get(f"{c['root'].name}.{n}{side}")
        if o is None or o.type != "MESH":
            continue
        pts = [o.matrix_world.to_3x3() @ (o.matrix_local.to_3x3() @ Vector(q)) for q in o.bound_box]
        ext = sorted(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3))
        best = max(best, ext[1] / 2)
    cache[side] = best or 0.04 * c.get("s", 1.0)
    return cache[side]


def hand_radius(c, side):
    """Half the hand's thickness (m): how far the fist reaches round the line of the forearm."""
    h = bpy.data.objects.get(f"{c['root'].name}.hand{side}")
    if h is None:
        return 0.03 * c.get("s", 1.0)
    pts = [h.matrix_world.to_3x3() @ (h.matrix_local.to_3x3() @ Vector(q)) for q in h.bound_box]
    ext = sorted(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3))
    return ext[1] / 2


def wave_fit(c, side="A"):
    """A wave that stays in view: the raised arm and the swing are chosen so the waving hand never goes behind the
    character's own head, seen from the front (owner, 2026-12-24: the mascot's big head hid its waving hand).
    Tries the arm lower and further out, and the swing smaller, until the hand clears the head's outline at both
    ends of the swing. -> {"aF", "aO", "aB", "aT", "amp"} for that side's arm"""
    j = c["joints"]
    chest, head = j.get("chest"), j.get("head")
    base = {"aF": 20, "aO": 140, "aB": 40, "aT": 90, "amp": 28}
    if chest is None or head is None:
        return base
    inv = chest.matrix_world.inverted()
    pts = [inv @ (o.matrix_world @ Vector(q)) for o in head.children_recursive if o.type == "MESH"
           for q in o.bound_box]
    if not pts:
        return base
    hx0, hx1 = min(p.x for p in pts), max(p.x for p in pts)
    hz0, hz1 = min(p.z for p in pts), max(p.z for p in pts)
    hr = hand_radius(c, side) + 0.02
    best = None
    for o_ in (140, 125, 112, 100):
        for b_c, amp in ((40, 28), (32, 24), (24, 20), (18, 16)):
            clear = 1e9
            for b_ in (b_c - amp, b_c + amp):
                hand = _arm_fk(c, side, 20, o_, b_, 90, eff="tip")[-1]
                inside_z = hz0 - hr < hand.z < hz1 + hr
                gap = max(hx0 - hr - hand.x, hand.x - hx1 - hr) if inside_z else 1.0   # >0: clear of the outline
                clear = min(clear, gap)
            if best is None or clear > best[0]:
                best = (clear, o_, b_c, amp)
            if clear > 0:
                return {"aF": 20, "aO": o_, "aB": b_c, "aT": 90, "amp": amp}
    return {"aF": 20, "aO": best[1], "aB": best[2], "aT": 90, "amp": best[3]}


def _arm_fk(c, side, f_, o_, b_, t_, eff="grip"):
    """Elbow, mid-forearm and hand of one arm (chest frame) for these angles - the same maths Blender uses."""
    from mathutils import Euler, Matrix
    j = c["joints"]
    sh, el = j[f"sh{side}"], j[f"el{side}"]
    g = {side: effector(c, side, eff)}
    r = math.radians
    if side == "A":
        rs, re_ = Euler((r(-f_), r(-o_), 0), "YXZ"), Euler((r(-b_), 0, r(t_)), "XYZ")
    else:
        rs, re_ = Euler((r(-f_), r(o_), 0), "YXZ"), Euler((r(-b_), 0, r(-t_)), "XYZ")
    msh = sh.matrix_parent_inverse @ Matrix.Translation(sh.location) @ rs.to_matrix().to_4x4()
    mel = el.matrix_parent_inverse @ Matrix.Translation(el.location) @ re_.to_matrix().to_4x4()
    elbow = msh @ (mel @ Vector((0, 0, 0)))               # the elbow joint
    hand = msh @ mel @ g[side]
    top = msh @ Vector((0, 0, 0))
    # the WHOLE arm, upper arm included (2026-12-23: the upper arm hung inside the lab coat - only the elbow,
    # forearm and hand were checked)
    return [top.lerp(elbow, t) for t in (0.4, 0.7, 1.0)] + [elbow.lerp(hand, t) for t in (0.35, 0.6, 0.8, 0.9, 1.0)]


def _sole_z(c, p, side):
    """Height of one foot's sole above the character's own ground for a pose (root frame; squash ignored)."""
    from mathutils import Matrix
    j = c["joints"]
    hj, kn = j[f"hip{side}"], j[f"kn{side}"]
    soles = c.setdefault("_soles", {})
    ft = j.get(f"foot{side}")
    if side not in soles:                                  # every corner of the shin, and of the foot (with its sole)
        shin = [o.matrix_local @ Vector(q) for o in kn.children if o.type == "MESH" and o is not ft for q in o.bound_box]
        foot = []
        if ft is not None:
            fr = Matrix.Rotation(ft.get("rest_x", 0.0), 4, "X").inverted()
            for o in [ft] + [k for k in ft.children if k.type == "MESH"]:
                ml = Matrix.Identity(4) if o is ft else o.matrix_local
                foot += [ml @ Vector(q) for q in o.bound_box]
        soles[side] = (shin or [Vector((0, 0, -0.2))], foot)
    r = math.radians
    leg_a, leg_b = ("lAF", "lAB") if side == "A" else ("lBF", "lBB")
    m = Matrix.Translation((0, 0, c["hip_h"] + p["bob"])) @ Matrix.Rotation(r(p["lean"] * 0.3), 4, "X") @ \
        hj.matrix_parent_inverse @ Matrix.Translation(hj.location) @ Matrix.Rotation(r(-p[leg_a]), 4, "X") @ \
        kn.matrix_parent_inverse @ Matrix.Translation(kn.location) @ Matrix.Rotation(r(p[leg_b]), 4, "X")
    shin, foot = soles[side]
    zs = [(m @ q).z for q in shin]
    if ft is not None and foot:                            # the foot turned flat by its ankle
        mf = m @ ft.matrix_parent_inverse @ Matrix.Translation(ft.location) @ \
            Matrix.Rotation(ft.get("rest_x", 0.0) - r(p["lean"] * 0.3 - p[leg_a] + p[leg_b]), 4, "X")
        zs += [(mf @ q).z for q in foot]
    return min(zs)


def feet_on_floor(c, p):
    """A pose that lowers the body keeps the feet ON the floor: it sinks only as far as the bent legs allow
    (2026-12-23: a dozing extra's feet sank 11 cm into the floor). Hops (bob up) still leave the ground."""
    if p["bob"] >= 0 or "hipA" not in c.get("joints", {}) or c.get("_ride") is not None or c.get("_inside") \
            or c.get("_lying") or abs(c["root"].rotation_euler.x) > 0.3:     # lying down, fallen over: not on its feet
        return p
    rest = c.get("_rest_sole")
    if rest is None:
        rest = c["_rest_sole"] = min(_sole_z(c, dict(IDLE), s) for s in "AB")
    low = min(_sole_z(c, p, s) for s in "AB")
    if low < rest - 0.005:                                 # a little above: blending to the next pose dips a few cm
        p["bob"] = min(0.0, p["bob"] + (rest - low) + 0.02)
    return p


ARM_JOINTS = {"shA": "YXZ", "shB": "YXZ", "elA": "XYZ", "elB": "XYZ"}


def _put_arm(o, rot, order, f):
    """An arm joint is keyed as a quaternion: blended angle by angle, a solved arm took the long way round between
    poses and the hand whipped through a full spin (owner 2026-12-24). Quaternions blend the short way."""
    from mathutils import Euler
    if o.rotation_mode != "QUATERNION":
        o.rotation_mode = "QUATERNION"
    o.rotation_quaternion = Euler(rot, order).to_quaternion()
    o.keyframe_insert("rotation_quaternion", frame=int(f))


def fix_quat_signs(reg):
    """q and -q are the same turn, but blending between them spins all the way round: every arm joint's keys, in
    time order, keep the sign nearest the key before. -> keys flipped."""
    flipped = 0
    for e in reg.values():
        j = e.get("joints") or {}
        for name in ARM_JOINTS:
            o = j.get(name)
            ad = o.animation_data if o is not None else None
            if not ad or not ad.action:
                continue
            fcs = sorted([fc for fc in ad.action.fcurves if fc.data_path == "rotation_quaternion"], key=lambda fc: fc.array_index)
            if len(fcs) != 4:
                continue
            frames = sorted({kp.co.x for fc in fcs for kp in fc.keyframe_points})
            prev = None
            for fr in frames:
                q = [fc.evaluate(fr) for fc in fcs]
                kps = [next((kp for kp in fc.keyframe_points if abs(kp.co.x - fr) < 0.01), None) for fc in fcs]
                if prev is not None and sum(a * b for a, b in zip(q, prev)) < 0 and all(kps):
                    for kp in kps:
                        kp.co.y = -kp.co.y
                        kp.handle_left.y = -kp.handle_left.y
                        kp.handle_right.y = -kp.handle_right.y
                    q = [-v for v in q]
                    flipped += 1
                prev = q
            for fc in fcs:
                fc.update()
    return flipped


def key_head(c, f, pitch=0.0, yaw=0.0, tilt=0.0):
    """Key only the head (a nod, a head shake): the body and arms carry on with what they're doing (a nod reset the
    arms and wiped a button press, 2026-12-23)."""
    h = c["joints"]["head"]
    h.rotation_euler = (math.radians(pitch), math.radians(tilt), math.radians(yaw))
    h.keyframe_insert("rotation_euler", frame=int(f))


def key_arms(c, arms, f):
    """Key only the arms (the legs and body keep walking): shoulder and elbow turns from a pose's arm keys."""
    p = {**IDLE, **c.get("pose", {}), **arms}
    p.pop("_th", None)
    p = dict(p) if p.pop("_ik", False) else clear_arms(c, dict(p))
    j, r = c["joints"], math.radians
    for name, rot in (("shA", (r(-p["aF"]), r(-p["aO"]), 0)), ("elA", (r(-p["aB"]), 0, r(p.get("aT", 0)))),
                      ("shB", (r(-p["bF"]), r(p["bO"]), 0)), ("elB", (r(-p["bB"]), 0, r(-p.get("bT", 0))))):
        _put_arm(j[name], rot, ARM_JOINTS[name], f)


def hold_arms(c, half, f, up=False):
    """Arm keys that hold a thing of these half sizes in front of the chest (up: raised above the head, shown
    off), a hand on each side of it."""
    fwd, right = facing(c, f)
    sa, _, _ = _arm_points(c, "A", f, 0)
    sb, _, _ = _arm_points(c, "B", f, 0)
    mid = (sa + sb) / 2
    depth = half_depth(c)
    w = min(max(half.x, half.y) + hand_radius(c, "A") + 0.006, 0.32)   # fists just OUTSIDE its edges (the forearm
    # went through a card held with 2 cm to spare - less than the fist's own thickness, 2026-12-24)
    p = mid + fwd * (depth + max(half.x, half.y) * 0.4 + 0.08) - Vector((0, 0, 0.16 * c.get("s", 1.0)))
    if up:                                                 # above the head, a little in front of it (up 0..1 eases)
        top = max((o.matrix_world @ Vector(q)).z for o in c["joints"]["head"].children_recursive
                  if o.type == "MESH" for q in o.bound_box)
        hi_p = mid + fwd * 0.1 + Vector((0, 0, top - mid.z + max(half.x, half.y, half.z) + 0.05))
        # only as high as its own arms reach: over a big head they couldn't, and the card was shoved up out of its
        # hands (2026-12-24). Out of reach -> held up IN FRONT of its face instead.
        _, ul, fl = _arm_points(c, "A", f, 0)
        reach_ = 0.92 * (ul + fl)
        if (hi_p - mid).length > reach_:
            face_z = top - 0.5 * (top - mid.z) * 0.6
            hi_p = mid + fwd * (depth + max(half.x, half.y) * 0.4 + 0.14) + Vector((0, 0, face_z - mid.z))
            if (hi_p - mid).length > reach_:
                hi_p = mid + (hi_p - mid).normalized() * reach_
        u = float(up)
        u = u * u * (3 - 2 * u)
        p = p.lerp(hi_p, u)
    out = {}
    for side, sgn in (("A", 1), ("B", -1)):
        s = sa if side == "A" else sb
        q = p + right * (w * (1 if (s - mid).dot(right) > 0 else -1))
        hints = c.setdefault("_hold_th", {})
        pose_, _, _ = reach_clear(c, q, f, side, avoid=(), bend=0, hint=hints.get(side))   # clear of its own body
        th_ = pose_.get("_th")                             # as it holds; the elbow carries on from where it was
        hints[side] = th_ if isinstance(th_, (int, float)) else 0
        out.update({k: v for k, v in pose_.items() if k[0] in "ab"})
    out["_ik"] = True
    return out


def clear_arms(c, p):
    """Swing an arm out just enough that its elbow, forearm and hand stay outside the body."""
    body = c.get("_body")
    if not body:
        return p
    pad = 0.045 * c.get("s", 1.0)                         # the arm's own thickness and a little air
    for side, kf, ko, kb, kt in (("A", "aF", "aO", "aB", "aT"), ("B", "bF", "bO", "bB", "bT")):
        for _ in range(14):
            pts = _arm_fk(c, side, p[kf], p[ko], p[kb], p.get(kt, 0))
            if not any(inside_body(body, q, pad) for q in pts):
                break
            p[ko] += 5.0
    return p


# --- poses ------------------------------------------------------------------------------------------------------
IDLE = {"lean": 0, "bend": 0, "bob": 0, "yaw": 0, "pitch": 0, "tilt": 0, "aF": 4, "aO": 8, "aB": 12, "bF": 4, "bO": 8, "bB": 12,
        "lAF": 0, "lAB": 0, "lBF": 0, "lBB": 0, "squash": 1.0, "aT": 0, "bT": 0}
POSES = {
    "idle": {},
    "point": {"aF": 88, "aO": 12, "aB": 0, "yaw": 0},
    "point_up": {"aF": 160, "aO": 10, "aB": 0, "pitch": -12},
    "cheer": {"aF": 150, "aO": 35, "aB": 25, "bF": 150, "bO": 35, "bB": 25, "pitch": -10},
    "surprised": {"aF": 60, "aO": 45, "aB": 70, "bF": 60, "bO": 45, "bB": 70, "lean": -12, "pitch": -8},
    "scared": {"aF": 75, "aO": 10, "aB": 125, "bF": 75, "bO": 10, "bB": 125, "lean": -8, "lAF": 20, "lAB": 35,
               "lBF": 20, "lBB": 35, "bob": -0.05, "pitch": 10},
    "shrug": {"aF": 15, "aO": 40, "aB": 85, "bF": 15, "bO": 40, "bB": 85, "tilt": 14},
    "think": {"aF": 55, "aO": 8, "aB": 125, "tilt": 10, "pitch": -6, "bF": 30, "bO": 5, "bB": 90},
    "facepalm": {"aF": 70, "aO": 15, "aB": 140, "pitch": 22, "lean": 8},
    "wipe": {"aF": 115, "aO": 25, "aB": 105, "pitch": -5, "tilt": -8},
    "carry": {"aF": 62, "aO": 6, "aB": 38, "bF": 62, "bO": 6, "bB": 38, "lean": -4},
    "push": {"aF": 88, "aO": 6, "aB": 10, "bF": 88, "bO": 6, "bB": 10, "lean": 22, "lAF": 25, "lAB": 20, "lBF": -15},
    "pull": {"aF": 70, "aO": 6, "aB": 20, "bF": 70, "bO": 6, "bB": 20, "lean": -18, "lAF": -20, "lBF": 20, "lBB": 20},
    "throw_wind": {"aF": -40, "aO": 20, "aB": 60, "lean": -12, "yaw": 15},
    # the dramatic ones (owner, 2026-12-19: "kicking it away, standing on top and crushing it, throwing it out")
    "kick_wind": {"lAF": -42, "lAB": 35, "lean": 10, "aF": 30, "aO": 35, "bF": -25, "bO": 35, "bob": -0.03},
    "kick": {"lAF": 105, "lAB": 0, "lBF": -8, "lean": -16, "aF": -15, "aO": 55, "bF": 45, "bO": 55},
    "lift": {"aF": 168, "aO": 14, "aB": 12, "bF": 168, "bO": 14, "bB": 12, "lean": -6, "pitch": -8},
    "hurl_wind": {"aF": 175, "aO": 10, "aB": 40, "bF": 175, "bO": 10, "bB": 40, "lean": -18, "pitch": -10},
    "hurl": {"aF": 95, "aO": 10, "aB": 0, "bF": 95, "bO": 10, "bB": 0, "lean": 20, "pitch": 6},
    "leap": {"aF": 150, "aO": 28, "bF": 150, "bO": 28, "lAF": 40, "lAB": 65, "lBF": 40, "lBB": 65},
    "stomp": {"lAF": 50, "lAB": 85, "lBF": 50, "lBB": 85, "bob": -0.1, "aF": 115, "aO": 45, "bF": 115, "bO": 45,
              "squash": 0.86},
    "throw": {"aF": 130, "aO": 5, "aB": 0, "lean": 15, "yaw": -10},
    "tired": {"lean": 16, "pitch": 25, "aF": -4, "aO": 4, "aB": 4, "bF": -4, "bO": 4, "bB": 4, "bob": -0.04, "lAB": 15, "lBB": 15},
    "hot": {"aF": 70, "aO": 30, "aB": 100, "pitch": -10, "tilt": 8},
    "sit": {"lAF": 85, "lAB": 85, "lBF": 85, "lBB": 85, "bob": -0.22, "aF": 30, "aB": 40, "bF": 30, "bB": 40},
    # aT 90: the elbow bends SIDEWAYS, so the forearm swings side to side; at 180 it bent toward and away from the
    # camera, the hand pumping back and forth (owner, 2026-12-24: "waves from elbow back and forth"). Measured on
    # every character: aT 90 moves the hand purely sideways. The hand turns with the forearm, as a real one does
    # (owner: "Inward isnt necessary.. Keep it how naturally it would be").
    "wave": {"aF": 20, "aO": 140, "aB": 40, "aT": 90},
    "talk": {"aF": 35, "aO": 25, "aB": 60, "bF": 20, "bO": 10, "bB": 40, "tilt": 6},
    "crouch": {"lAF": 45, "lAB": 70, "lBF": 45, "lBB": 70, "bob": -0.12, "lean": 18, "aF": 40, "aB": 30, "bF": 40, "bB": 30},
    "present": {"aF": 50, "aO": 40, "aB": 20, "bF": 10, "bO": 10, "bB": 20, "tilt": -6},
    "type": {"aF": 70, "aO": 5, "aB": 70, "bF": 70, "bO": 5, "bB": 70, "pitch": 18, "lean": 6},
    "hold_up": {"aF": 165, "aO": 15, "aB": 10, "bF": 165, "bO": 15, "bB": 10, "pitch": -15},
}
FACES = {"normal": (1, 1, 0), "wide": (1.25, 1.35, 0), "happy": (1.1, 0.35, 0), "squint": (1.05, 0.45, 0),
         "angry": (1.0, 0.6, 22), "sad": (0.95, 0.8, -20), "closed": (1.1, 0.1, 0), "dizzy": (0.8, 0.8, 0),
         "wink": (1.0, 0.7, 0)}


def _apply(c, pose, f):
    """Key every joint of character c to `pose` (plain terms) at frame f."""
    p = {**IDLE, **pose}
    j = c["joints"]
    r = math.radians
    p.pop("_th", None)
    if not p.pop("_ik", False):                           # a reach-solved arm is already clear of the body: the
        lo_ao = c.get("min_aO", 0.0)                      # body rules pushed typing hands off the keys (2026-12-23)
        p["aO"], p["bO"] = max(p["aO"], lo_ao), max(p["bO"], lo_ao)
        p = clear_arms(c, p)
    p = feet_on_floor(c, p)

    def put(o, rot=None, loc=None, scale=None):
        if rot is not None:
            o.rotation_euler = rot
            o.keyframe_insert("rotation_euler", frame=f)
        if loc is not None:
            o.location = loc
            o.keyframe_insert("location", frame=f)
        if scale is not None:
            o.scale = scale
            o.keyframe_insert("scale", frame=f)

    # a lean bends mostly at the WAIST (the chest joint: torso, head and arms fold forward) and only a little at the
    # hips - the whole body used to tip like a plank, legs and all (owner 2026-12-23: "why can't the characters bend
    # their hips and body?"). bend: a pure waist bend (reaching down, typing, handing over), legs planted.
    put(j["hips"], (r(p["lean"] * 0.3), 0, 0), (0, 0, c["hip_h"] + p["bob"]),
        (1 / math.sqrt(p["squash"]), 1 / math.sqrt(p["squash"]), p["squash"]))
    put(j["chest"], (r(p["lean"] * 0.7 + p.get("bend", 0)), 0, 0))
    put(j["head"], (r(p["pitch"]), r(p["tilt"]), r(p["yaw"])))
    # arms never sink into the body (2026-12-23: arms passed through round torsos): each character keeps its arms at
    # least this far out from its own sides
    lo_ao = c.get("min_aO", 0.0)
    if p["aO"] < lo_ao:
        p["aO"] = lo_ao
    if p["bO"] < lo_ao:
        p["bO"] = lo_ao

    _put_arm(j["shA"], (r(-p["aF"]), r(-p["aO"]), 0), "YXZ", f)
    _put_arm(j["elA"], (r(-p["aB"]), 0, r(p.get("aT", 0))), "XYZ", f)     # aT/bT: forearm twist (a raised waving hand turns its
    # palm to the camera, thumb toward the head)
    _put_arm(j["shB"], (r(-p["bF"]), r(p["bO"]), 0), "YXZ", f)
    _put_arm(j["elB"], (r(-p["bB"]), 0, r(-p.get("bT", 0))), "XYZ", f)
    put(j["hipA"], (r(-p["lAF"]), 0, 0))
    put(j["knA"], (r(p["lAB"]), 0, 0))
    put(j["hipB"], (r(-p["lBF"]), 0, 0))
    put(j["knB"], (r(p["lBB"]), 0, 0))
    for side, lf, lb in (("A", "lAF", "lAB"), ("B", "lBF", "lBB")):
        ft = j.get(f"foot{side}")
        if ft is not None:                                 # flat on the ground: undo the hip, knee and hip tilt
            put(ft, (ft.get("rest_x", 0.0) - r(p["lean"] * 0.3 - p[lf] + p[lb]), 0, 0))
    c["pose"] = p


JOINT_PATHS = ("rotation_euler", "rotation_quaternion", "location", "scale")


def _drop_pose_keys(c, f):
    """Removes the pose keys at frame f from every joint (a settle key a newer pose has overtaken)."""
    for o in c.get("joints", {}).values():
        ad = o.animation_data
        if o is c.get("root") or not ad or not ad.action:
            continue
        for fc in ad.action.fcurves:
            if fc.data_path in JOINT_PATHS:
                for kp in reversed(list(fc.keyframe_points)):
                    if abs(kp.co.x - f) < 0.5:
                        fc.keyframe_points.remove(kp, fast=True)
                fc.update()


def cut_after(c, f):
    """A new action starts at f: whatever the previous one keyed on the body after f is cut off, the pose at f kept
    as it was (2026-12-23: a robot kept "typing" into the moment it picked up the server and its arms shook up and
    down). Joints and the body's turn; never where it stands (moves hand over on their own). -> keys removed"""
    n = 0
    objs = [o for o in c.get("joints", {}).values() if o is not c.get("root")]
    for o in objs + [c.get("root")]:
        ad = getattr(o, "animation_data", None)
        if not ad or not ad.action:
            continue
        for fc in ad.action.fcurves:
            if fc.data_path not in JOINT_PATHS or (o is c.get("root") and fc.data_path != "rotation_euler"):
                continue
            if not any(kp.co.x > f + 0.5 for kp in fc.keyframe_points):
                continue
            v = fc.evaluate(f)
            for kp in reversed(list(fc.keyframe_points)):
                if kp.co.x > f + 0.5:
                    fc.keyframe_points.remove(kp, fast=True)
                    n += 1
            fc.keyframe_points.insert(f, v, options={"FAST"})
            fc.update()
    c["_settle"] = None
    return n


def pose(c, name_or_dict, f, settle=True):
    """Key a pose at f. A big change overshoots a little and settles 4 frames later (snappier, more alive). If the
    next pose comes before that settle, the settle is dropped: it would otherwise snap the body back for one frame
    and on to the new pose the next (2026-12-23: arms "shaking violently up and down")."""
    target = {**IDLE, **(POSES.get(name_or_dict, {}) if isinstance(name_or_dict, str) else name_or_dict)}
    pend = c.get("_settle")
    if pend and pend[0] < f <= pend[1] + 2:
        _drop_pose_keys(c, pend[1])
        c["_settle"] = None
    before = c["pose"]
    big = settle and sum(abs(target[k] - before.get(k, 0)) for k in ("aF", "aB", "bF", "bB", "lean", "bend", "pitch")) > 60
    if big:
        over = {k: (target[k] + 0.12 * (target[k] - before.get(k, IDLE[k])) if k != "squash" and k in IDLE
                    else target[k]) for k in target}                  # markers ("_ik") pass through untouched
        _apply(c, over, f)
        _apply(c, target, f + 4)
        c["_settle"] = (f, f + 4)
    else:
        _apply(c, target, f)


def hold(c, f):
    _apply(c, c["pose"], f)


def _features(cid, hp, s, y, z, eye_xs, col, fin, brow_dz, mouth_dz, w, mouth_c=None):
    """Eyebrows over the eyes and a mouth of three short pieces (corners can turn up for a smile, down for a frown,
    or open into an O): what makes a face read an emotion at phone size (owner, 2026-12-23: richer faces)."""
    brows = []
    for x in (eye_xs if len(eye_xs) > 1 else (0.0,)):
        bw = 0.09 * s if len(eye_xs) > 1 else 0.16 * s
        brows.append(_part("round_box", (bw, 0.02, 0.022 * s), f"{cid}.brow{x}", hp, (x * s, y, z + brow_dz), col, fin))
    mc = mouth_c or col
    mouth = [_part("round_box", (w * 0.55 * s, 0.02, 0.02 * s), f"{cid}.mouth{k}", hp,
                   (k * w * 0.5 * s, y, z + mouth_dz), mc, fin) for k in (-1, 0, 1)]
    for o in brows + mouth:
        o["base_loc"], o["base_rot"], o["base_scale"] = tuple(o.location), tuple(o.rotation_euler), tuple(o.scale)
    return {"brows": brows, "mouth": mouth}


# what brows and mouth do for each face: (brow raise as a share of the head, brow slant degrees (+ = angry, inner
# ends down), mouth corners degrees (+ = smile), mouth open (1 = closed line, 3 = an O))
FEATURES = {"normal": (0.0, 0, 0, 1.0), "happy": (0.015, -5, 28, 1.0), "wide": (0.05, -8, 0, 3.2),
            "squint": (-0.02, 6, -4, 0.8), "angry": (-0.02, 24, -14, 1.0), "sad": (0.02, -22, -26, 1.0),
            "closed": (0.0, 0, 6, 0.8), "dizzy": (0.02, -12, -18, 1.6), "wink": (0.02, 0, 22, 1.0)}


def features(c, name, f):
    """Key the brows and the mouth to a face at frame f."""
    raise_, slant, corner, open_ = FEATURES.get(name, FEATURES["normal"])
    h = c.get("height", 1.0)
    for k, o in enumerate(c.get("brows") or []):
        side = -1 if o.location.x < 0 else 1
        o.keyframe_insert("location", frame=max(1, f - 3))
        o.keyframe_insert("rotation_euler", frame=max(1, f - 3))
        bx, by, bz = o["base_loc"]
        lift = raise_ * h + (0.02 * h if name == "wink" and side > 0 else 0)
        o.location = (bx, by, bz + lift)
        o.rotation_euler = (0, math.radians(-slant * side), 0)
        o.keyframe_insert("location", frame=f)
        o.keyframe_insert("rotation_euler", frame=f)
    m = c.get("mouth") or []
    if len(m) == 3:
        for o in m:
            o.keyframe_insert("rotation_euler", frame=max(1, f - 3))
            o.keyframe_insert("scale", frame=max(1, f - 3))
            o.keyframe_insert("location", frame=max(1, f - 3))
        left, mid, right = m
        sx = tuple(mid["base_scale"])
        mid.scale = (sx[0] * (0.7 if open_ > 1.5 else 1.0), sx[1], sx[2] * open_)
        for o, side in ((left, -1), (right, 1)):
            bx, by, bz = o["base_loc"]
            o.rotation_euler = (0, math.radians(-corner * side), 0)
            o.location = (bx * (0.6 if open_ > 1.5 else 1.0), by, bz + abs(corner) / 900 * (1 if corner > 0 else -1))
            o.scale = tuple(v * (0.6 if open_ > 1.5 else 1.0) for v in o["base_scale"])
        for o in m:
            o.keyframe_insert("rotation_euler", frame=f)
            o.keyframe_insert("scale", frame=f)
            o.keyframe_insert("location", frame=f)


def jiggle(c, f, amount=1.0, seed=0):
    """Cartoon follow-through: antennas (anything on a "spring" pivot) whip and wobble to rest after a jolt."""
    import random
    rr = random.Random(seed + f)
    springs = [o for o in c["root"].children_recursive if ".spring" in o.name]
    for sp in springs:
        ax = rr.choice((0, 1))
        sign = rr.choice((-1, 1))
        sp.keyframe_insert("delta_rotation_euler", frame=max(1, f - 1))
        for k, (df, a) in enumerate(((2, 1.0), (6, -0.7), (10, 0.45), (14, -0.25), (18, 0.1), (22, 0.0))):
            rot = [0.0, 0.0, 0.0]
            rot[ax] = math.radians(28 * amount) * a * sign
            sp.delta_rotation_euler = rot
            sp.keyframe_insert("delta_rotation_euler", frame=f + df)
    return len(springs)


# brainstorm #19: a character waiting is never a statue; what it does while it waits shows who it is
FIDGETS = {
    "foot_tap": [(0, {"lAF": 10}), (5, {"lAF": 10, "lAB": 22}), (9, {"lAF": 10}), (13, {"lAF": 10, "lAB": 22}),
                 (17, {"lAF": 10}), (21, {"lAF": 10, "lAB": 22}), (25, {})],
    "look_around": [(0, {"yaw": 32}), (10, {"yaw": 32}), (15, {"yaw": -30}), (26, {"yaw": -30}), (31, {})],
    "wring_hands": [(0, {"aF": 40, "aB": 100, "bF": 40, "bB": 100}), (6, {"aF": 46, "aB": 110, "bF": 34, "bB": 94}),
                    (12, {"aF": 34, "aB": 94, "bF": 46, "bB": 110}), (18, {"aF": 46, "aB": 110, "bF": 34, "bB": 94}),
                    (24, {"aF": 40, "aB": 100, "bF": 40, "bB": 100}), (30, {})],
    "hands_on_hips": [(0, {"aO": 48, "aB": 118, "bO": 48, "bB": 118, "lean": -5, "pitch": -10}),
                      (42, {"aO": 48, "aB": 118, "bO": 48, "bB": 118, "lean": -5, "pitch": -10}), (48, {})],
    "stretch": [(0, {"aF": 165, "bF": 165, "aB": 20, "bB": 20, "lean": -8, "pitch": -14}),
                (16, {"aF": 170, "bF": 170, "aB": 10, "bB": 10, "lean": -10, "pitch": -16, "bob": 0.03}), (24, {})],
    "breathe": [(0, {"bob": 0.015, "pitch": -4}), (22, {"bob": -0.01, "pitch": 2}), (44, {"bob": 0.015, "pitch": -4}),
                (60, {})],
    "head_tilt": [(0, {"tilt": 13, "pitch": -4}), (30, {"tilt": 13, "pitch": -4}), (36, {})],
    "bounce": [(0, {"bob": 0.05, "aF": 15, "bF": 15}), (5, {"bob": -0.01}), (10, {"bob": 0.05, "aF": 15, "bF": 15}),
               (15, {"bob": -0.01}), (20, {"bob": 0.05, "aF": 15, "bF": 15}), (25, {})],
    "wobble": [(0, {"tilt": 9, "lean": 6}), (5, {"tilt": -8, "lean": 10, "aO": 50, "bO": 50}),
               (10, {"tilt": 5, "lean": 2, "aO": 30, "bO": 30}), (16, {})],
    "head_shake": [(0, {"yaw": 14, "pitch": 6}), (5, {"yaw": -14, "pitch": 6}), (10, {"yaw": 12, "pitch": 6}),
                   (15, {"yaw": -10, "pitch": 6}), (20, {})],
    "sigh": [(0, {"bob": 0.03, "pitch": -10, "aO": 14, "bO": 14}), (10, {"bob": -0.04, "pitch": 14, "lean": 6}),
             (30, {"bob": -0.04, "pitch": 14, "lean": 6}), (36, {})],
    "scan": [(0, {"yaw": 45}), (9, {"yaw": 45}), (10, {"yaw": 0}), (16, {"yaw": 0}), (17, {"yaw": -45}),
             (26, {"yaw": -45}), (27, {})],
    "twitch": [(0, {"aF": 30, "aB": 40}), (2, {}), (12, {"bF": 30, "bB": 40, "tilt": 6}), (14, {})],
}
FIDGET_POOL = {"energetic": ("bounce", "look_around", "stretch"), "calm": ("breathe", "head_tilt", "stretch"),
               "nervous": ("foot_tap", "look_around", "wring_hands"), "clumsy": ("wobble", "look_around", "head_tilt"),
               "grumpy": ("foot_tap", "head_shake", "sigh"), "proud": ("hands_on_hips", "stretch", "head_tilt"),
               "robotic": ("scan", "twitch", "scan")}


def busy_frames(c):
    """Every frame the character already has a key on (its joints, its body moving or turning): the truth of when
    it is doing something, whatever its beats' nominal lengths say (a walk often runs past its beat)."""
    out = set()
    for o in list(c.get("joints", {}).values()) + [c.get("root")]:
        ad = getattr(o, "animation_data", None)
        if not ad or not ad.action:
            continue
        for fc in ad.action.fcurves:
            if fc.data_path in ("rotation_euler", "location", "scale", "delta_rotation_euler"):
                out.update(int(round(k.co.x)) for k in fc.keyframe_points)
    return sorted(out)


def fidget(c, g0, g1, seed=0, busy=None):
    """Fills an idle stretch [g0, g1] with the character's own little habits (never two in a row the same, never
    more than one every ~2.5 s), only where nothing else is keyed on it within 8 frames (2026-12-23: habits landed
    in the middle of runs and throws and the arms shook). -> how many it played."""
    import bisect
    import random
    rr = random.Random(f"{seed}|{g0}")
    pool = FIDGET_POOL.get(c.get("personality"), ("look_around", "head_tilt", "breathe"))
    busy = busy if busy is not None else busy_frames(c)
    f, last, done = g0 + rr.randint(8, 30), None, 0
    while True:
        name = rr.choice([p for p in pool if p != last] or pool)
        seq = FIDGETS[name]
        if f + seq[-1][0] + 6 > g1:
            break
        i = bisect.bisect_left(busy, f - 8)
        if i < len(busy) and busy[i] <= f + seq[-1][0] + 8:      # something else happens then: wait it out
            f = busy[i] + 12
            continue
        for df, p in seq:
            pose(c, {**POSES["idle"], **p}, f + df, settle=False)
        if name in ("bounce", "wobble", "twitch", "scan"):
            jiggle(c, f + 2, 0.5, seed)
        done += 1
        last = name
        f += seq[-1][0] + rr.randint(30, 75)
    return done


def talk_mouth(c, f0, f1, step=4):
    """The mouth opens and closes while it talks (a speech bubble, "talk")."""
    m = c.get("mouth") or []
    if len(m) != 3:
        return
    mid = m[1]
    sx = tuple(mid["base_scale"])
    for k, f in enumerate(range(f0, f1, step)):
        mid.scale = (sx[0] * (0.8 if k % 2 == 0 else 1.0), sx[1], sx[2] * (2.6 if k % 2 == 0 else 1.0))
        mid.keyframe_insert("scale", frame=f)
    mid.scale = sx
    mid.keyframe_insert("scale", frame=f1)


NO_BLINK = {"wink", "closed", "happy", "squint", "dizzy", "sad"}   # faces that already shape the eyes


def face(c, name, f, back_after=None):
    nb = c.setdefault("_no_blink", [])
    nb[:] = [(a, f if z == 10 ** 6 and f > a else z) for a, z in nb]      # a new face ends an open-ended one
    if name in NO_BLINK:            # no blink on top of a wink or closed eyes (owner, 2026-12-24: the mascot
        nb.append((f, back_after or 10 ** 6))                              # winked, then blinked both eyes over it)
    if c.get("mascot"):                     # the mascot's screen switches picture: the infinity is its normal face
        faces = c["faces"]
        name = name if name in faces else "normal"
        if c.get("face") != name:
            for k, o in faces.items():
                show_at(o, f, k == name)
        if back_after and name != "normal":
            for k, o in faces.items():
                show_at(o, back_after, k == "normal")
            c["face"] = "normal"
        else:
            c["face"] = name
        return
    sx, sz, tilt = FACES.get(name, FACES["normal"])
    features(c, name, f)
    if back_after:
        features(c, "normal", back_after)
    for k, e in enumerate(c["eyes"]):
        if "base" not in e:
            e["base"] = tuple(e.scale)
        b = e["base"]
        e.keyframe_insert("scale", frame=max(1, f - 3))
        e.scale = (b[0] * sx, b[1], b[2] * sz)
        e.keyframe_insert("scale", frame=f)
        e.keyframe_insert("rotation_euler", frame=max(1, f - 3))
        e.rotation_euler = (0, math.radians(tilt * (1 if k == 0 else -1)), 0)
        e.keyframe_insert("rotation_euler", frame=f)
        if back_after:
            e.keyframe_insert("scale", frame=back_after - 3)
            e.keyframe_insert("rotation_euler", frame=back_after - 3)
            e.scale, e.rotation_euler = b, (0, 0, 0)
            e.keyframe_insert("scale", frame=back_after)
            e.keyframe_insert("rotation_euler", frame=back_after)
    c["face"] = name


def blinks(c, last_frame, seed=0):
    """A natural blink every 2.5-4 s, on top of whatever the eyes are doing (a scale multiplier via a child)."""
    import random
    rnd = random.Random(seed)
    f = 20 + rnd.randint(0, 40)
    for e in c["eyes"]:
        e["blinks"] = []
    quiet = c.get("_no_blink", [])
    while f < last_frame:
        if any(a - 8 <= f <= z + 4 for a, z in quiet):     # its face is already doing something with its eyes
            f += 12
            continue
        for e in c["eyes"]:
            dz = e.delta_scale
            for df, v in ((0, 1.0), (2, 0.08), (5, 1.0)):
                e.delta_scale = (1, 1, v)
                e.keyframe_insert("delta_scale", frame=f + df)
            e.delta_scale = dz
        f += rnd.randint(75, 125)


def _yaw_at(root, f):
    """The body's heading (degrees) as animated at frame f (not whatever was last written to it)."""
    ad = root.animation_data
    for fc in (ad.action.fcurves if ad and ad.action else []):
        if fc.data_path == "rotation_euler" and fc.array_index == 2 and len(fc.keyframe_points):
            return math.degrees(fc.evaluate(f))
    return math.degrees(root.rotation_euler.z)


def arm_length(c, side="A", eff="tip"):
    """Shoulder to fingertips, arm straight, at the current frame."""
    _, upper, fore = _arm_points(c, side, bpy.context.scene.frame_current, 0, eff)
    return upper + fore


def _arm_points(c, side, f, bend, eff="grip"):
    """Shoulder (as it would be bent `bend` degrees forward at the waist, hips upright, legs planted), and the arm's
    two lengths, at frame f."""
    from mathutils import Matrix
    bpy.context.scene.frame_set(int(f))
    j = c["joints"]
    hips, chest, sh, el = j["hips"], j["chest"], j[f"sh{side}"], j[f"el{side}"]
    s_w = sh.matrix_world.translation.copy()
    upper = (el.matrix_world.translation - s_w).length
    fore = (el.matrix_world.to_3x3() @ effector(c, side, eff)).length
    s_chest = chest.matrix_world.inverted() @ s_w                # the shoulder in the chest's own frame
    m = c["root"].matrix_world @ Matrix.Translation(hips.location) @ Matrix.Diagonal((*hips.scale, 1.0)) @ \
        chest.matrix_parent_inverse @ Matrix.Translation(chest.location) @ \
        Matrix.Rotation(math.radians(bend), 4, "X") @ Matrix.Diagonal((*chest.scale, 1.0))
    return m @ s_chest, upper, fore


def facing(c, f=None):
    """The way the character faces, flat on the ground (world), and its right hand side."""
    if f is not None:
        bpy.context.scene.frame_set(int(f))
    fwd = c["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
    fwd.z = 0
    fwd = fwd.normalized() if fwd.length > 1e-4 else Vector((0, -1, 0))
    return fwd, Vector((-fwd.y, fwd.x, 0))


def reach(c, point, f, side=None, max_bend=25, bend=None, avoid=None, eff="grip"):
    """The arm angles that put this character's hand (its grip) on a world point at frame f, from its OWN shoulder
    and arm lengths (any robot or person, any size): a two-bone solve in the plane it faces, leaning in from the
    waist when the point is past arm's length or low (2026-12-23: 'use' waved its hands near a button instead of
    pressing it). -> (pose dict for that arm + its waist bend, the arm used, reached?)"""
    fwd, right = facing(c, f)
    if side is None:                                       # the arm on the point's side
        sa, _, _ = _arm_points(c, "A", f, 0)
        sb, _, _ = _arm_points(c, "B", f, 0)
        side = "A" if abs((point - sa).dot(right)) <= abs((point - sb).dot(right)) else "B"
    s0, _, _ = _arm_points(c, side, f, 0, eff)
    if bend is not None:
        bends = [bend]
    elif point.z >= s0.z - 0.04:
        bends = [0]           # at or above the shoulder: reach up, never bend over (owner 2026-12-23: "the objects
    elif point.z >= s0.z - 0.12:      # are taller than the characters then why are they bending?"); just below
        bends = [0, 4, 8, 12]         # it, a slight lean in at most
    else:
        bends = list(range(0, max_bend + 1, 5))
    chosen = bends[0]
    for bnd in bends:
        if bnd and avoid and _hits(_upper_points(c, f, bnd), avoid):
            break             # bending further would put the body INTO the thing
        chosen = bnd
        s, up_len, fo_len = _arm_points(c, side, f, bnd, eff)
        v = point - s
        a, b = v.dot(fwd), v.z
        d = math.hypot(a, b)
        if d <= 0.96 * (up_len + fo_len):
            break
    bend = chosen
    s, up_len, fo_len = _arm_points(c, side, f, bend, eff)
    v = point - s
    a, b = v.dot(fwd), v.z
    d = math.hypot(a, b)
    d = max(abs(up_len - fo_len) + 0.01, min(d, 0.995 * (up_len + fo_len)))
    phi = math.atan2(a, -b)                                # from straight down, forwards positive
    alpha = math.acos(max(-1.0, min(1.0, (up_len ** 2 + d ** 2 - fo_len ** 2) / (2 * up_len * d))))
    inner = math.acos(max(-1.0, min(1.0, (up_len ** 2 + fo_len ** 2 - d ** 2) / (2 * up_len * fo_len))))
    sw = math.degrees(phi - alpha) + bend                  # the body bent forward tips its 'down' backwards
    elbow = 180.0 - math.degrees(inner)
    k = "a" if side == "A" else "b"
    ep = effector(c, side, eff)                            # the point sits a little off the forearm's line: allow for
    elbow -= math.degrees(math.atan2(-ep.y, -ep.z))        # it (hands hovered 5 cm over the keys)
    return {f"{k}F": sw, f"{k}B": elbow, f"{k}O": c.get("min_aO", 6.0), "bend": bend, "lean": 0, "_ik": True}, side, \
        math.hypot(a, b) <= (up_len + fo_len) * 1.0


def _swivel(c, side, tgt, theta, eff="grip"):
    """Exact arm angles (forward, out, elbow bend, forearm twist) that put the hand on `tgt` (chest frame) with the
    elbow swung `theta` degrees round the shoulder-hand line from straight down towards the outside. None if the
    shoulder and elbow joints aren't the plain kind."""
    from mathutils import Matrix
    j = c["joints"]
    sh, el = j[f"sh{side}"], j[f"el{side}"]
    S = (sh.matrix_parent_inverse @ Matrix.Translation(sh.location)) @ Vector((0, 0, 0))
    el_off = el.matrix_parent_inverse @ el.location
    U = el_off.length
    e = effector(c, side, eff)
    F = e.length
    v = tgt - S
    D = v.length
    if D < 1e-4 or U < 1e-4 or F < 1e-4:
        return None
    n = v / D
    D = max(abs(U - F) + 1e-3, min(D, U + F - 1e-3))
    a = (U * U - F * F + D * D) / (2 * D)
    C = S + n * a
    r = math.sqrt(max(0.0, U * U - a * a))
    d0 = Vector((0, 0, -1)) - n * Vector((0, 0, -1)).dot(n)     # "down", square to the shoulder-hand line
    if d0.length < 1e-4:
        d0 = Vector((0, -1, 0)) - n * Vector((0, -1, 0)).dot(n)
    d0.normalize()
    d1 = n.cross(d0)
    out = Vector((1, 0, 0)) if side == "A" else Vector((-1, 0, 0))
    if d1.dot(out) < 0:
        d1 = -d1
    th = math.radians(theta)
    E = C + (d0 * math.cos(th) + d1 * math.sin(th)) * r
    T = S + n * D
    u1 = (E - S).normalized()
    ty = math.asin(max(-1.0, min(1.0, -u1.x)))             # u1 = Rx(tx) Ry(ty) (0,0,-1)
    tx = math.atan2(u1.y, -u1.z)
    from mathutils import Euler
    rsh = Euler((tx, ty, 0), "YXZ").to_matrix()
    fd = rsh.transposed() @ (T - E).normalized()           # the forearm's way, in the upper arm's own frame
    bend = math.acos(max(-1.0, min(1.0, -fd.z)))
    psi = math.atan2(fd.x, -fd.y) if bend > 1e-3 else 0.0
    corr = math.degrees(math.atan2(-e.y, -e.z))            # the hand's point sits a little off the forearm's line
    if side == "A":
        return -math.degrees(tx), -math.degrees(ty), math.degrees(bend) - corr, math.degrees(psi)
    return -math.degrees(tx), math.degrees(ty), math.degrees(bend) - corr, -math.degrees(psi)


def _chest_matrix(c, f, bend):
    """chest-frame -> world, bent `bend` degrees at the waist (hips upright), at frame f."""
    from mathutils import Matrix
    bpy.context.scene.frame_set(int(f))
    j = c["joints"]
    hips, chest = j["hips"], j["chest"]
    return c["root"].matrix_world @ Matrix.Translation(hips.location) @ Matrix.Diagonal((*hips.scale, 1.0)) @ \
        chest.matrix_parent_inverse @ Matrix.Translation(chest.location) @ \
        Matrix.Rotation(math.radians(bend), 4, "X") @ Matrix.Diagonal((*chest.scale, 1.0))


def reach_clear(c, point, f, side, avoid=(), bend=None, eff="grip", swivel=None, hint=None):
    """The arm angles that put the hand ON a point with the WHOLE arm clear of what's around it and of its own body
    (owner 2026-12-23: "half the arm is inside the table", "she taps the button by phasing through the pillar": the
    elbow always bent down, under a desk top at chest height). First the plain reach; if the arm would pass through
    something, the elbow swings out and up over it (a small person reaching onto a high counter), the hand still on
    the point. -> (pose dict for that arm + bend, side, reached?)"""
    base, side, ok = reach(c, point, f, side, bend=bend, eff=eff)
    bnd = base["bend"]
    k = "a" if side == "A" else "b"
    m = _chest_matrix(c, f, bnd)
    mi = m.inverted()
    tgt = mi @ point
    body = c.get("_body")
    pad = arm_radius(c, side) + 0.015                     # (for the body shape)
    # each point of the arm padded by THAT part's own thickness and 1 cm of air: one pad for all (the shoulder cap's)
    # made a forearm 6 cm above a box "touch" it, and no arm was ever clear (2026-12-24)
    seg = [seg_radius(c, side, "upper")] * 2 + [seg_radius(c, side, "elbow")] + [seg_radius(c, side, "fore")] * 2 + \
        [seg_radius(c, side, "hand")] * 2
    grown_by = {}

    def grown_for(i):
        r = (seg[i] if i < len(seg) else seg[-1]) + 0.01
        if r not in grown_by:
            grown_by[r] = [(lo - Vector((r, r, r)), hi + Vector((r, r, r))) for lo, hi in avoid]
        return grown_by[r]

    hr = hand_radius(c, side) + 0.008                     # the fist's own thickness round its line
    tight = [(lo - Vector((hr, hr, hr)), hi + Vector((hr, hr, hr))) for lo, hi in avoid]

    def blocked(fa, oa, ba, ta=0.0):
        """How many points of the arm are inside something (0 = clear)."""
        pts = _arm_fk(c, side, fa, oa, ba, ta, eff)
        n_in = 0
        for i, q in enumerate(pts[:-1]):                   # all but the fingertips, which touch the target
            near_hand = i >= len(pts) - 3                  # the fist itself: its own thickness
            if body and inside_body(body, q, pad * 0.8) and not near_hand:
                n_in += 1
                continue
            w = m @ q
            if any(lo.x < w.x < hi.x and lo.y < w.y < hi.y and lo.z < w.z < hi.z for lo, hi in grown_for(i)):
                n_in += 1
        return n_in

    fa, oa, ba = base[f"{k}F"], base[f"{k}O"], base[f"{k}B"]
    if swivel == "plain" or (swivel is None and hint is None and not blocked(fa, oa, ba)):
        base["_th"] = "plain"
        return base, side, ok
    best = None
    # the elbow round the shoulder-hand line: down, out, up. One action keeps ONE elbow position (`swivel`): picked
    # afresh for each keystroke, the elbows bobbed up and down while the fingertips stayed put (owner 2026-12-24)
    # the whole circle, up to the elbow raised high over the shoulder with the forearm coming straight down
    cands = (0, 20, 40, 60, 80, 100, 120, 140, 160, 180, -20, -40, -60, -80, -100, -120, -140, -160)
    if isinstance(hint, (int, float)):
        # in a continuous move the elbow stays where it was unless it must move: the nearest clear position to last
        # frame's (picked afresh each frame, the arm flipped from elbow-down to elbow-up in 2 frames, 2026-12-24)
        cands = sorted(cands, key=lambda t: abs(((t - hint) + 180) % 360 - 180))
    for th in ((swivel,) if isinstance(swivel, (int, float)) else cands):
        sol = _swivel(c, side, tgt, th, eff)
        if sol is None:
            continue
        x, o, y, t = sol
        e = (_arm_fk(c, side, x, o, y, t, eff)[-1] - tgt).length
        n_in = blocked(x, o, y, t)
        # the least of it inside anything, then on the point, then the least forearm twist and swing (a big twist
        # turned into the hand whipping round as it moved there, 2026-12-24)
        score = (n_in, 0 if e < 0.02 else round(e, 2), round(abs(t) / 30) + round(abs(th) / 60))
        if best is None or score < best[0]:
            best = (score, sol, th)
        if isinstance(hint, (int, float)) and n_in == 0 and e < 0.02:
            best = (score, sol, th)                        # the nearest clear one, not the "best" far away
            break
    if best is None:
        base["_th"] = "plain"
        return base, side, ok
    x, o, y, t = best[1]
    pose = {f"{k}F": x, f"{k}O": o, f"{k}B": y, f"{k}T": t, "bend": bnd, "lean": 0, "_ik": True, "_th": best[2]}
    if best[0][0]:                                         # honest: say so when no way round was found
        print(f"REACH {c['root'].name}.{side} no clear arm: {best[0][0]} points touch")
    return pose, side, best[0][0] == 0 and best[0][1] < 0.03


def _hits(points, boxes, margin=0.01):
    return any(lo.x - margin < p.x < hi.x + margin and lo.y - margin < p.y < hi.y + margin and
               lo.z - margin < p.z < hi.z + margin for p in points for lo, hi in boxes)


def boxes_of(entry, f=None, skip=()):
    """Each solid part's own box (a desk's top, its legs, the monitor), so a body can lean over a desk top."""
    if f is not None:
        bpy.context.scene.frame_set(int(f))
    out = []
    for o in entry.get("parts", []):
        if o.type != "MESH" or o in skip:
            continue
        pts = [o.matrix_world @ Vector(q) for q in o.bound_box]
        out.append((Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
                    Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))))
    return out


def turn(c, f, yaw_deg, frames=6):
    """Turns the body to face yaw_deg over `frames`, the short way round (never a full spin on the spot)."""
    root = c["root"]
    cur = _yaw_at(root, f)
    tgt = yaw_deg + 360.0 * round((cur - yaw_deg) / 360.0)
    root.rotation_euler = (0, 0, math.radians(cur))
    root.keyframe_insert("rotation_euler", frame=f)
    root.rotation_euler = (0, 0, math.radians(tgt))
    root.keyframe_insert("rotation_euler", frame=f + frames)
    c["facing"] = yaw_deg
    head = c.get("joints", {}).get("head")
    last = c.get("_lead_at")
    if head is not None and abs(tgt - cur) > 45 and frames >= 6 and not c.get("mascot") and \
            not (last is not None and abs(f - last) < 14):     # the eyes lead, the body follows (never on a
        c["_lead_at"] = f                                       # quick or repeated turn: the head jerked)
        lead = math.radians(max(-35.0, min(35.0, 0.4 * (tgt - cur))))
        for df, v in ((-1, 0.0), (max(1, frames // 3), lead), (frames, lead * 0.3), (frames + 4, 0.0)):
            head.delta_rotation_euler = (0, 0, v)
            head.keyframe_insert("delta_rotation_euler", frame=max(1, f + df))
        head.delta_rotation_euler = (0, 0, 0)


# GOLDEN LINE (owner, 2026-12-23): characters move as who they are. A personality changes the walk (speed, step,
# arm swing, bounce, posture) and how big and how quick its reactions are (verbs.REACT, acts).
PERSONA = {   # speed, arm swing, bounce, lean, chin (pitch), reaction size, reaction speed (1 = normal)
    "energetic": (1.25, 1.35, 0.055, 6, -4, 1.25, 0.8), "calm": (0.85, 0.7, 0.015, 0, 0, 0.75, 1.25),
    "nervous": (1.12, 0.85, 0.03, 10, 8, 1.1, 0.85), "clumsy": (1.0, 1.25, 0.045, 4, 0, 1.15, 1.0),
    "grumpy": (0.92, 0.6, 0.01, 7, 6, 0.85, 1.1), "proud": (0.9, 0.95, 0.02, -6, -10, 1.0, 1.1),
    "robotic": (1.0, 0.45, 0.0, 0, 0, 0.9, 1.0)}


def persona(c):
    return PERSONA.get(c.get("personality"), (1.0, 1.0, 0.03, 0, 0, 1.0, 1.0))


def walk(c, f0, dest, speed=1.3, run=False, via=(), face_camera=True):
    """Walk (or run) to dest (world XY), through the waypoints `via` (round obstacles), facing the way it goes, steps
    and arm swing; then face the camera again (face_camera=False: it stays facing the way it came, for a move that
    turns to its own target next, so it never turns to the camera and straight back). -> the frame it arrives."""
    root = c["root"]
    start = root.location.copy()
    pts = [Vector((p[0], p[1], start.z)) for p in list(via) + [dest]]
    dist = sum((b - a).length for a, b in zip([start] + pts, pts))
    if dist < 0.05:
        return f0
    sp, sw, bounce, lean_p, chin, _amp, _tempo = persona(c)
    speed = speed * sp * (2.0 if run else 1.0)
    n = max(10, round(dist / speed * 30))
    root.keyframe_insert("location", frame=f0 + 3)
    f, prev = f0 + 3, start
    for p in pts:                                    # one straight leg per waypoint, turning into each
        leg = max(2, round((p - prev).length / max(dist, 1e-6) * n))
        yaw = math.degrees(math.atan2(p.x - prev.x, -(p.y - prev.y)))
        turn(c, max(f0, f - 2), yaw, 5)
        root.location = p
        root.keyframe_insert("location", frame=f + leg)
        f, prev = f + leg, p
    n = f - (f0 + 3)
    # steady speed in the middle, but it picks up speed at the start and slows into the stop (2026-12-23:
    # "stopping and starting looks odd and jittery": it went from standing to full speed in one frame)
    for fc in (root.animation_data.action.fcurves if root.animation_data and root.animation_data.action else []):
        if fc.data_path == "location":
            inside = [kp for kp in fc.keyframe_points if f0 + 3 - 0.5 < kp.co.x < f0 + 3 + n - 0.5]
            for kp in inside:
                kp.interpolation = "LINEAR"
            if inside:
                inside[0].interpolation, inside[0].easing = "SINE", "EASE_IN"
                inside[-1].interpolation, inside[-1].easing = ("SINE", "EASE_OUT") if len(inside) > 1 else \
                    ("SINE", "EASE_IN_OUT")
    # a real walk (2026-12-23: "why do the bots walk so awkwardly"): four poses a step instead of two, contact (heel
    # down, legs spread, body lowest), passing (the swing leg's knee lifts past the standing one, body highest), with
    # the hips swaying over the standing leg and the arms swinging against the legs; the stride fits the speed, so the
    # feet don't skate
    swing = (36 if run else 24) * min(1.3, max(0.8, speed / 1.3))
    step = max(5, round((6 if run else 8) / max(0.7, sp)))         # frames from one contact to the next
    k = 0
    clumsy = c.get("personality") == "clumsy"
    lean = (14 if run else 3) + lean_p
    # anticipation: a little dip and lean back before it sets off (bigger for a run)
    pose(c, {"lean": -4 - (4 if run else 0), "bob": -0.03 - (0.03 if run else 0), "aF": -12 * sw, "bF": -12 * sw,
             "pitch": chin}, f0 + 1, settle=False)
    for f in range(f0 + 3, f0 + 3 + n, step):
        sgn = 1 if k % 2 == 0 else -1
        wob = (6 * math.sin(k * 1.7)) if clumsy else 0.0              # a clumsy one's steps never quite match
        ease = min(1.0, (k + 1) / 2.0, (f0 + 3 + n - f) / max(1, step * 1.5))   # first and last steps are shorter
        a = swing * ease
        contact = {"lAF": a * sgn + wob, "lAB": 6 if sgn > 0 else 18, "lBF": -a * sgn, "lBB": 18 if sgn > 0 else 6,
                   "aF": -a * sgn * 0.85 * sw, "bF": a * sgn * 0.85 * sw, "aB": 20, "bB": 20, "lean": lean,
                   "pitch": chin, "tilt": 3 * sgn * sw + wob * 0.5, "bob": -0.02 - bounce * 0.3}
        passing = {"lAF": (8 if sgn < 0 else -4) * ease + (a * 0.3 if sgn < 0 else 0), "lAB": 45 * ease if sgn < 0 else 4,
                   "lBF": (8 if sgn > 0 else -4) * ease + (a * 0.3 if sgn > 0 else 0), "lBB": 45 * ease if sgn > 0 else 4,
                   "aF": 0, "bF": 0, "aB": 25, "bB": 25, "lean": lean, "pitch": chin, "tilt": -3 * sgn * sw,
                   "bob": bounce * 0.9 + 0.012}
        pose(c, contact, f, settle=False)
        c.setdefault("steps", []).append((f, run))            # a footfall (its sound: build.footsteps)
        if f + step // 2 < f0 + 3 + n:
            pose(c, passing, f + step // 2, settle=False)
        k += 1
    # follow-through: the body carries on a little past the stop, the arms swing forward, then it settles
    pose(c, {"lean": lean + (6 if run else 3), "aF": 12 * sw, "bF": 12 * sw, "aB": 22, "bB": 22, "bob": -0.01,
             "pitch": chin}, f0 + 3 + n + 2, settle=False)
    pose(c, "idle", f0 + 3 + n + 10, settle=False)          # settles over a third of a second, no snap
    if not face_camera:
        return f0 + 3 + n + 2
    turn(c, f0 + 3 + n + 9, 0, 10)                       # only once it has stopped does it turn to us
    return f0 + 3 + n + 19
