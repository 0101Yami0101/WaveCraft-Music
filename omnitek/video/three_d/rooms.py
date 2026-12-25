"""Real interiors (owner, 2026-12-22: a film's five places "looked like a single scene": every room was the same
18 m hall of dark panels, so a dev office, a home office and a lab were the same picture with a desk in it).

A room now has a STYLE (office, living room, kitchen, bedroom, bathroom, lab, server room, control room, warehouse,
factory, garage, classroom, shop, cafe, hospital, the inside of a bus, a train or a plane, OMNI's studio, a hall) and a
SIZE (plan.ROOM_SIZES): its own walls, floor and ceiling (paint, tiles, brick, wood, concrete, carpet...), windows
(day or night, by the place's colours), a door, ceiling lights of its kind, and the furniture that says what the room
is, along its walls. The story's own things stand in the middle; the furniture keeps clear of them (spec["_avoid"]).

Walls and ceiling never block the place's lights (they cast no shadows: the set is lit like a film set, from outside
the walls), and the camera stays inside them (camera.py reads kit.ROOM_DIMS). Runs inside Blender."""
import math
import random

import bpy
from mathutils import Matrix, Vector

import plan
from kit import material, principled, rgb, shape

# style: walls (pattern, colour, second colour), floor (pattern, colour, second colour), ceiling lights, windows
STYLES = {
    "office": dict(wall=("paint", "#c9d3df", None), floor=("carpet", "#3e4c63", "#34405a"), lights="panels",
                   windows="band", door="left"),
    "living_room": dict(wall=("paint", "#e4d6bf", None), floor=("wood", "#9a6a44", "#86593a"), lights="pendants",
                        windows="tall", door="right"),
    "kitchen": dict(wall=("tiles", "#eef2f5", "#d5dce3"), floor=("checker", "#d6d3d1", "#57534e"), lights="spots",
                    windows="small", door="left"),
    "bedroom": dict(wall=("paint", "#b9c4e8", None), floor=("wood", "#a1744d", "#8c6241"), lights="pendants",
                    windows="tall", door="left"),
    "bathroom": dict(wall=("tiles", "#e0f2fe", "#bae6fd"), floor=("tiles", "#e2e8f0", "#94a3b8"), lights="spots",
                     windows="small", door="left"),
    "lab": dict(wall=("paint", "#e8eef3", None), floor=("lino", "#d4dde6", None), lights="panels", windows="band",
                door="right"),
    "server_room": dict(wall=("panels", "#1f2a3c", "#16202f"), floor=("grid", "#4b5567", "#2b3240"), lights="strips",
                        windows=None, door="left"),
    "control_room": dict(wall=("panels", "#1b2436", "#131b29"), floor=("carpet", "#2a3447", "#222a3a"), lights="spots",
                         windows=None, door="left"),
    "warehouse": dict(wall=("corrugated", "#8a96a3", "#6f7b88"), floor=("concrete", "#8d8f92", "#7a7c80"),
                      lights="high_bay", windows="high", door="roller"),
    "factory": dict(wall=("brick", "#8c4a3a", "#6e3a2e"), floor=("concrete", "#7d8085", "#6b6e73"), lights="high_bay",
                    windows="high", door="roller"),
    "garage": dict(wall=("brick", "#9a5a46", "#7d4838"), floor=("concrete", "#8a8c90", "#74767b"), lights="strips",
                   windows="small", door="roller"),
    "classroom": dict(wall=("paint", "#e9e2c9", None), floor=("lino", "#c8b89a", None), lights="panels",
                      windows="band", door="right"),
    "shop": dict(wall=("paint", "#f3f4f6", None), floor=("tiles", "#e5e7eb", "#cbd5e1"), lights="panels",
                 windows="shopfront", door="front"),
    "cafe": dict(wall=("brick", "#a0644c", "#8a5440"), floor=("wood", "#7c5236", "#6a452d"), lights="pendants",
                 windows="tall", door="right"),
    "hospital": dict(wall=("paint", "#dff3ee", None), floor=("lino", "#cfe3df", None), lights="panels",
                     windows="tall", door="left"),
    "bus_interior": dict(wall=("paint", "#d8dee6", None), floor=("lino", "#5b6472", None), lights="strips",
                         windows="sides", door=None),
    "train_interior": dict(wall=("paint", "#dde3ea", None), floor=("carpet", "#3b4a6b", "#33405e"), lights="strips",
                           windows="sides", door=None),
    "plane_cabin": dict(wall=("paint", "#eef1f5", None), floor=("carpet", "#36456a", "#2f3c5d"), lights="strips",
                        windows="portholes", door=None),
    "studio": dict(wall=("panels", "#121a2e", "#0d1424"), floor=("lino", "#0f172a", None), lights="none",
                   windows=None, door=None),
    "hall": dict(wall=("panels", "#2b3446", "#222a3a"), floor=("lino", "#454f61", None), lights="high_bay",
                 windows="high", door="roller"),
}


# --- materials ------------------------------------------------------------------------------------------------------
def _no_shadow(o, m=None):
    """Walls and ceilings never block the set's lights (they shine in from outside, like a film set's)."""
    try:
        o.visible_shadow = False                 # Cycles
    except Exception:
        pass
    if m is not None:
        try:
            m.shadow_method = "NONE"             # EEVEE
        except Exception:
            pass


def _coords(nt, axes):
    """World position (metres) on two axes: a pattern keeps its real size on any wall."""
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Position"], sep.inputs[0])
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sep.outputs[axes[0].upper()], comb.inputs[0])
    nt.links.new(sep.outputs[axes[1].upper()], comb.inputs[1])
    return comb.outputs[0]


BRICKS = {   # pattern: (brick width, row height, mortar size, offset, mortar colour or None for darker)
    "tiles": (0.3, 0.3, 0.012, 0.0, "#f8fafc"), "brick": (0.42, 0.13, 0.014, 0.5, "#c9bfb2"),
    "wood": (1.4, 0.19, 0.004, 0.5, None), "panels": (1.6, 2.2, 0.01, 0.0, None), "grid": (0.6, 0.6, 0.012, 0.0, None),
}


def pattern(name, kind, c1, c2=None, axes="xy", finish="matte"):
    """A wall or floor material of a real pattern: tiles, brick, wood planks, panels, a checker, concrete, carpet,
    corrugated metal, plain paint or lino."""
    m = material(name, c1, finish)
    nt = m.node_tree
    bsdf = principled(m)
    c2 = c2 or c1
    if kind in BRICKS:
        w, h, mortar, off, mc = BRICKS[kind]
        t = nt.nodes.new("ShaderNodeTexBrick")
        t.offset = off
        t.inputs["Scale"].default_value = 1.0
        t.inputs["Brick Width"].default_value = w
        t.inputs["Row Height"].default_value = h
        t.inputs["Mortar Size"].default_value = mortar
        t.inputs["Color1"].default_value = (*rgb(c1), 1)
        t.inputs["Color2"].default_value = (*rgb(c2), 1)
        mcol = rgb(mc) if mc else tuple(v * 0.55 for v in rgb(c2))
        t.inputs["Mortar"].default_value = (*mcol, 1)
        nt.links.new(_coords(nt, axes), t.inputs["Vector"])
        nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
    elif kind == "checker":
        t = nt.nodes.new("ShaderNodeTexChecker")
        t.inputs["Scale"].default_value = 1.0 / 0.5
        t.inputs["Color1"].default_value = (*rgb(c1), 1)
        t.inputs["Color2"].default_value = (*rgb(c2), 1)
        nt.links.new(_coords(nt, axes), t.inputs["Vector"])
        nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
    elif kind in ("concrete", "carpet", "corrugated"):
        if kind == "corrugated":
            t = nt.nodes.new("ShaderNodeTexWave")
            t.inputs["Scale"].default_value = 9.0
            t.inputs["Distortion"].default_value = 0.0
        else:
            t = nt.nodes.new("ShaderNodeTexNoise")
            t.inputs["Scale"].default_value = 3.0 if kind == "concrete" else 60.0
            t.inputs["Detail"].default_value = 6.0
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*rgb(c2), 1)
        ramp.color_ramp.elements[1].color = (*rgb(c1), 1)
        nt.links.new(_coords(nt, axes), t.inputs["Vector"])
        nt.links.new(t.outputs["Fac"] if kind != "corrugated" else t.outputs["Color"], ramp.inputs[0])
        nt.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = 0.9 if kind == "carpet" else 0.7
    if kind == "lino":
        bsdf.inputs["Roughness"].default_value = 0.35
    elif kind == "wood":
        bsdf.inputs["Roughness"].default_value = 0.45
    elif kind in ("tiles", "checker"):
        bsdf.inputs["Roughness"].default_value = 0.25
    return m


def _glow(name, color, strength):
    m = material(name, color, "glow")
    principled(m).inputs["Emission Strength"].default_value = strength
    return m


# --- building blocks ------------------------------------------------------------------------------------------------
def _plane(name, w, h, loc, rot, mat):
    o = shape("plane", (w, h, 1), name)
    o.location, o.rotation_euler = loc, rot
    o.data.materials.append(mat)
    return o


def _put(name, items, loc, turn=0.0):
    """A piece of furniture from (shape, size, offset, colour, finish) tuples, built facing -y, turned about z
    (offsets turn with it) and placed at loc."""
    rz = Matrix.Rotation(turn, 3, "Z")
    out = []
    for k, it in enumerate(items):
        kind, size, off, col, fin = it[:5]
        rot = it[5] if len(it) > 5 else (0, 0, 0)
        o = shape(kind, size, f"{name}.{k}")
        o.location = loc + rz @ Vector(off)
        o.rotation_euler = (rot[0], rot[1], rot[2] + turn)
        o.data.materials.append(material(f"{name}.{k}", col, fin))
        out.append(o)
    return out


def B(size, off, col, fin="matte", rot=(0, 0, 0)):
    return ("box", size, off, col, fin, rot)


def R(size, off, col, fin="plastic", rot=(0, 0, 0)):
    return ("round_box", size, off, col, fin, rot)


def C(size, off, col, fin="plastic", rot=(0, 0, 0)):
    return ("cylinder", size, off, col, fin, rot)


def S(size, off, col, fin="plastic"):
    return ("sphere", size, off, col, fin)


# --- furniture: each built facing -y (towards the camera), standing on z=0; -> (parts, (width, depth)) -------------
def desk_pc(rnd, acc):
    screen = rnd.choice(["#7dd3fc", "#a7f3d0", acc])
    return [R((1.4, 0.7, 0.05), (0, 0, 0.75), "#d6c3a5"), B((0.05, 0.62, 0.72), (-0.66, 0, 0.37), "#475569", "metal"),
            B((0.05, 0.62, 0.72), (0.66, 0, 0.37), "#475569", "metal"), R((0.56, 0.04, 0.34), (0, 0.18, 1.02), "#111827"),
            B((0.51, 0.02, 0.29), (0, 0.155, 1.02), screen, "screen"), C((0.04, 0.04, 0.12), (0, 0.2, 0.82), "#111827"),
            R((0.42, 0.14, 0.02), (0, -0.1, 0.785), "#374151"),
            C((0.08, 0.08, 0.1), (0.48, -0.05, 0.83), rnd.choice(["#ef4444", "#f59e0b", "#e5e7eb"]))], (1.4, 0.7)


def office_chair(rnd, acc):
    col = rnd.choice(["#1f2937", "#334155", "#7c2d12"])
    return [R((0.5, 0.5, 0.08), (0, 0, 0.48), col), R((0.48, 0.08, 0.5), (0, 0.22, 0.8), col),
            C((0.06, 0.06, 0.4), (0, 0, 0.25), "#64748b", "metal"), C((0.5, 0.5, 0.04), (0, 0, 0.04), "#334155", "metal")], (0.6, 0.6)


def bookshelf(rnd, acc):
    wood = rnd.choice(["#7c5a3c", "#e7e5e4", "#3f3f46"])
    parts = [B((0.04, 0.34, 1.9), (-0.58, 0, 0.95), wood), B((0.04, 0.34, 1.9), (0.58, 0, 0.95), wood),
             B((1.2, 0.02, 1.9), (0, 0.16, 0.95), wood)]
    for k in range(5):
        z = 0.06 + k * 0.45
        parts.append(B((1.16, 0.32, 0.03), (0, 0, z), wood))
        if k < 4:
            x = -0.52
            while x < 0.5:
                w = rnd.uniform(0.04, 0.08)
                h = rnd.uniform(0.24, 0.36)
                parts.append(B((w, 0.24, h), (x + w / 2, -0.02, z + 0.015 + h / 2),
                               rnd.choice(["#b91c1c", "#1d4ed8", "#15803d", "#ca8a04", "#7c3aed", "#0f766e", "#e5e7eb"])))
                x += w + 0.01
    return parts, (1.2, 0.36)


def plant(rnd, acc):
    return [C((0.34, 0.34, 0.4), (0, 0, 0.2), rnd.choice(["#9a3412", "#e7e5e4", "#334155"]), "matte"),
            ("blob", (0.7, 0.7, 0.9), (0, 0, 0.8), "#15803d", "matte"), ("blob", (0.5, 0.5, 0.6), (0.16, 0.1, 1.16), "#16a34a", "matte")], (0.6, 0.6)


def whiteboard(rnd, acc):
    return [B((1.8, 0.04, 1.1), (0, 0, 1.5), "#cbd5e1", "metal"), B((1.72, 0.02, 1.02), (0, -0.02, 1.5), "#f8fafc", "plastic"),
            B((0.8, 0.01, 0.04), (-0.3, -0.035, 1.7), "#2563eb"), B((0.5, 0.01, 0.04), (-0.42, -0.035, 1.55), "#dc2626"),
            B((0.9, 0.01, 0.04), (-0.25, -0.035, 1.4), "#16a34a"), C((0.36, 0.36, 0.01), (0.5, -0.035, 1.55), "#2563eb", rot=(math.pi / 2, 0, 0)),
            B((1.2, 0.08, 0.03), (0, -0.05, 0.94), "#94a3b8", "metal")], (1.8, 0.08)


def wall_clock(rnd, acc):
    return [C((0.42, 0.42, 0.05), (0, 0, 2.1), "#f8fafc", rot=(math.pi / 2, 0, 0)),
            ("torus", (0.44, 0.44, 0.04), (0, 0, 2.1), "#111827", "plastic", (math.pi / 2, 0, 0)),
            B((0.02, 0.01, 0.14), (0, -0.03, 2.15), "#111827"), B((0.1, 0.01, 0.02), (0.04, -0.03, 2.1), "#111827")], (0.44, 0.06)


def picture(rnd, acc):
    w, h = rnd.choice([(0.8, 0.6), (0.6, 0.8), (1.0, 0.6)])
    art = rnd.choice(["#f59e0b", "#0ea5e9", "#22c55e", "#ec4899", acc])
    return [B((w, 0.04, h), (0, 0, 1.6), "#1f2937"), B((w - 0.08, 0.01, h - 0.08), (0, -0.025, 1.6), art),
            S((w * 0.3, 0.01, w * 0.3), (w * 0.12, -0.03, 1.6 + h * 0.1), "#fef3c7", "matte")], (w, 0.05)


def water_cooler(rnd, acc):
    return [R((0.36, 0.36, 1.0), (0, 0, 0.5), "#e5e7eb"), C((0.3, 0.3, 0.42), (0, 0, 1.22), "#7dd3fc", "glass"),
            B((0.06, 0.03, 0.05), (-0.07, -0.19, 0.8), "#2563eb"), B((0.06, 0.03, 0.05), (0.07, -0.19, 0.8), "#dc2626")], (0.4, 0.4)


def sofa(rnd, acc):
    col = rnd.choice(["#475569", "#7c3aed", "#0f766e", "#9f1239", "#a16207"])
    return [R((2.0, 0.9, 0.4), (0, 0, 0.22), col, "matte"), R((0.92, 0.75, 0.16), (-0.47, -0.05, 0.5), col, "matte"),
            R((0.92, 0.75, 0.16), (0.47, -0.05, 0.5), col, "matte"), R((2.0, 0.22, 0.55), (0, 0.36, 0.7), col, "matte"),
            R((0.2, 0.9, 0.62), (-1.0, 0, 0.33), col, "matte"), R((0.2, 0.9, 0.62), (1.0, 0, 0.33), col, "matte"),
            R((0.36, 0.14, 0.36), (-0.6, 0.18, 0.72), rnd.choice(["#fbbf24", "#f8fafc", acc]), "matte")], (2.2, 0.95)


def tv_unit(rnd, acc):
    return [R((1.8, 0.45, 0.5), (0, 0, 0.25), "#3f3f46"), B((0.02, 0.4, 0.3), (0, -0.02, 0.25), "#27272a"),
            R((1.3, 0.06, 0.76), (0, 0.05, 1.0), "#0a0a0a"), B((1.24, 0.02, 0.7), (0, 0.015, 1.0), "#60a5fa", "screen"),
            C((0.3, 0.2, 0.03), (0, 0.05, 0.52), "#27272a")], (1.8, 0.5)


def coffee_table(rnd, acc):
    return [R((1.1, 0.6, 0.05), (0, 0, 0.42), "#a16207"), C((0.05, 0.05, 0.4), (-0.48, -0.24, 0.2), "#1f2937", "metal"),
            C((0.05, 0.05, 0.4), (0.48, -0.24, 0.2), "#1f2937", "metal"), C((0.05, 0.05, 0.4), (-0.48, 0.24, 0.2), "#1f2937", "metal"),
            C((0.05, 0.05, 0.4), (0.48, 0.24, 0.2), "#1f2937", "metal"), C((0.09, 0.09, 0.1), (0.25, 0, 0.5), "#f8fafc")], (1.1, 0.6)


def rug(rnd, acc):
    return [R((2.6, 1.8, 0.015), (0, 0, 0.008), rnd.choice(["#7f1d1d", "#1e3a8a", "#365314", "#78350f"]), "matte"),
            R((2.3, 1.5, 0.017), (0, 0, 0.009), rnd.choice(["#fcd34d", "#e5e7eb", "#fca5a5"]), "matte"),
            R((2.1, 1.3, 0.019), (0, 0, 0.01), rnd.choice(["#7f1d1d", "#1e3a8a", "#365314"]), "matte")], (2.6, 1.8)


def floor_lamp(rnd, acc):
    return [C((0.3, 0.3, 0.03), (0, 0, 0.015), "#1f2937", "metal"), C((0.03, 0.03, 1.5), (0, 0, 0.76), "#1f2937", "metal"),
            ("cone", (0.42, 0.42, 0.32), (0, 0, 1.6), "#fde68a", "glow")], (0.4, 0.4)


def bed(rnd, acc):
    sheet = rnd.choice(["#e0f2fe", "#fef3c7", "#ede9fe", "#dcfce7"])
    blanket = rnd.choice(["#1d4ed8", "#be123c", "#047857", "#7c3aed"])
    return [R((1.6, 2.1, 0.3), (0, 0, 0.2), "#78350f"), R((1.5, 2.0, 0.22), (0, 0, 0.45), sheet, "matte"),
            R((1.52, 1.3, 0.08), (0, -0.33, 0.58), blanket, "matte"), R((0.6, 0.38, 0.14), (-0.36, 0.72, 0.6), "#f8fafc", "matte"),
            R((0.6, 0.38, 0.14), (0.36, 0.72, 0.6), "#f8fafc", "matte"), R((1.66, 0.1, 1.0), (0, 1.05, 0.5), "#78350f")], (1.7, 2.2)


def nightstand(rnd, acc):
    return [R((0.5, 0.42, 0.55), (0, 0, 0.28), "#92400e"), B((0.2, 0.02, 0.03), (0, -0.22, 0.4), "#e5e7eb", "chrome"),
            C((0.12, 0.12, 0.22), (0, 0, 0.67), "#e5e7eb"), ("cone", (0.3, 0.3, 0.22), (0, 0, 0.88), "#fde68a", "glow")], (0.5, 0.45)


def wardrobe(rnd, acc):
    col = rnd.choice(["#e7e5e4", "#78350f", "#475569"])
    return [R((1.2, 0.6, 2.0), (0, 0, 1.0), col), B((0.01, 0.02, 1.9), (0, -0.3, 1.0), "#1f2937"),
            B((0.03, 0.03, 0.3), (-0.08, -0.32, 1.1), "#cbd5e1", "chrome"), B((0.03, 0.03, 0.3), (0.08, -0.32, 1.1), "#cbd5e1", "chrome")], (1.2, 0.62)


def counter_run(rnd, acc, length=3.0):
    parts = [R((length, 0.62, 0.86), (0, 0, 0.43), "#f8fafc"), R((length + 0.04, 0.66, 0.05), (0, 0, 0.885), "#3f3f46", "plastic")]
    n = max(2, int(length / 0.6))
    for k in range(n):
        x = -length / 2 + (k + 0.5) * length / n
        parts += [B((length / n - 0.03, 0.01, 0.78), (x, -0.315, 0.43), "#e2e8f0"),
                  B((0.14, 0.02, 0.025), (x, -0.33, 0.78), "#94a3b8", "chrome")]
    return parts, (length, 0.66)


def upper_cabinets(rnd, acc, length=3.0):
    parts = [R((length, 0.35, 0.7), (0, 0.13, 1.85), "#f8fafc")]
    n = max(2, int(length / 0.6))
    for k in range(n):
        x = -length / 2 + (k + 0.5) * length / n
        parts += [B((length / n - 0.03, 0.01, 0.64), (x, -0.05, 1.85), "#e2e8f0"),
                  B((0.025, 0.02, 0.14), (x + length / n * 0.35, -0.06, 1.65), "#94a3b8", "chrome")]
    return parts, (length, 0.35)


def stove(rnd, acc):          # a hob sits on the counter (z 0.91)
    return [R((0.62, 0.55, 0.03), (0, 0, 0.92), "#111827", "plastic")] + \
           [("torus", (0.18, 0.18, 0.02), (x, y, 0.94), "#f97316", "glow") for x in (-0.15, 0.15) for y in (-0.12, 0.12)] + \
           [R((0.6, 0.02, 0.5), (0, -0.33, 0.55), "#1f2937", "glass"), B((0.4, 0.03, 0.03), (0, -0.35, 0.82), "#cbd5e1", "chrome")], (0.62, 0.6)


def sink(rnd, acc):
    return [R((0.6, 0.45, 0.04), (0, 0, 0.9), "#cbd5e1", "chrome"), C((0.03, 0.03, 0.3), (0, 0.18, 1.05), "#cbd5e1", "chrome"),
            C((0.025, 0.025, 0.18), (0, 0.1, 1.2), "#cbd5e1", "chrome", (math.pi / 2, 0, 0))], (0.6, 0.45)


def fridge_tall(rnd, acc):
    col = rnd.choice(["#e5e7eb", "#94a3b8", "#1f2937"])
    return [R((0.75, 0.7, 1.85), (0, 0, 0.925), col, "metal"), B((0.73, 0.01, 0.01), (0, -0.355, 1.2), "#64748b"),
            B((0.03, 0.04, 0.4), (0.3, -0.37, 1.45), "#cbd5e1", "chrome"), B((0.03, 0.04, 0.3), (0.3, -0.37, 0.8), "#cbd5e1", "chrome")], (0.75, 0.72)


def dining_table(rnd, acc):
    top = rnd.choice(["#a16207", "#e7e5e4", "#57534e"])
    parts = [R((1.4, 0.8, 0.05), (0, 0, 0.75), top)] + \
            [C((0.05, 0.05, 0.73), (x, y, 0.37), "#1f2937", "metal") for x in (-0.62, 0.62) for y in (-0.32, 0.32)]
    for x in (-0.35, 0.35):
        parts += [R((0.42, 0.42, 0.05), (x, 0.62, 0.46), "#57534e"), R((0.42, 0.05, 0.45), (x, 0.82, 0.7), "#57534e")]
    return parts, (1.4, 1.5)


def lab_bench(rnd, acc):
    parts = [R((2.0, 0.75, 0.06), (0, 0, 0.9), "#1f2937"), R((2.0, 0.7, 0.86), (0, 0.02, 0.43), "#e5e7eb"),
             R((2.0, 0.05, 0.5), (0, 0.36, 1.18), "#cbd5e1")]
    for k, x in enumerate((-0.7, -0.35, 0.1, 0.45, 0.75)):
        liquid = rnd.choice(["#22d3ee", "#a3e635", "#f472b6", "#facc15", acc])
        if k % 2:
            parts += [S((0.16, 0.16, 0.16), (x, -0.05, 1.02), "#e0f2fe", "glass"), C((0.04, 0.04, 0.12), (x, -0.05, 1.14), "#e0f2fe", "glass"),
                      S((0.12, 0.12, 0.08), (x, -0.05, 1.0), liquid, "glow")]
        else:
            parts += [C((0.07, 0.07, 0.22), (x, -0.08, 1.04), "#e0f2fe", "glass"), C((0.06, 0.06, 0.12), (x, -0.08, 0.99), liquid, "glow")]
    return parts, (2.0, 0.78)


def fume_hood(rnd, acc):
    return [R((1.4, 0.8, 2.2), (0, 0.05, 1.1), "#e5e7eb"), B((1.2, 0.02, 0.8), (0, -0.36, 1.3), "#bae6fd", "glass"),
            B((1.2, 0.6, 0.02), (0, 0, 0.92), "#1f2937"), B((1.2, 0.02, 0.1), (0, -0.37, 2.05), acc, "glow")], (1.4, 0.85)


def stool(rnd, acc):
    return [C((0.36, 0.36, 0.05), (0, 0, 0.66), rnd.choice(["#1f2937", "#b91c1c", "#0f766e"])),
            C((0.04, 0.04, 0.64), (0, 0, 0.32), "#94a3b8", "metal"), ("torus", (0.3, 0.3, 0.02), (0, 0, 0.25), "#94a3b8", "metal")], (0.4, 0.4)


def server_rack(rnd, acc):
    parts = [R((0.7, 1.0, 2.1), (0, 0, 1.05), "#111827", "metal"), B((0.62, 0.02, 1.96), (0, -0.505, 1.05), "#1f2937", "metal")]
    for k in range(8):
        z = 0.3 + k * 0.22
        parts += [B((0.5, 0.01, 0.12), (0, -0.52, z), "#0f172a"),
                  B((0.04, 0.01, 0.02), (-0.2 + 0.08 * (k % 3), -0.53, z), rnd.choice(["#22c55e", "#22d3ee", acc]), "glow")]
    return parts, (0.72, 1.02)


def cooling_unit(rnd, acc):
    return [R((1.0, 0.8, 1.9), (0, 0, 0.95), "#cbd5e1", "metal"), B((0.8, 0.02, 0.5), (0, -0.41, 1.4), "#64748b", "metal"),
            C((0.5, 0.5, 0.03), (0, -0.42, 0.7), "#334155", "metal", (math.pi / 2, 0, 0)), B((0.2, 0.02, 0.08), (0.3, -0.42, 1.75), "#22d3ee", "screen")], (1.0, 0.82)


def pallet_rack(rnd, acc):
    parts = []
    for x in (-1.3, 1.3):
        for y in (-0.45, 0.45):
            parts.append(B((0.08, 0.08, 4.2), (x, y, 2.1), "#1d4ed8", "metal"))
    for z in (1.3, 2.6, 3.9):
        for y in (-0.45, 0.45):
            parts.append(B((2.68, 0.08, 0.12), (0, y, z), "#f97316", "metal"))
    for z in (0.0, 1.36, 2.66):
        for x in (-0.8, 0.0, 0.8):
            if rnd.random() < 0.85:
                h = rnd.uniform(0.6, 1.0)
                parts.append(B((0.72, 0.8, h), (x, 0, z + 0.12 + h / 2), rnd.choice(["#c08a53", "#b07b46", "#d4a373"]), "matte"))
                parts.append(B((0.76, 0.84, 0.1), (x, 0, z + 0.06), "#a8794a", "matte"))
    return parts, (2.8, 1.0)


def pallet_boxes(rnd, acc):
    parts = [B((1.2, 1.0, 0.14), (0, 0, 0.07), "#a8794a")]
    for k in range(rnd.randint(2, 4)):
        parts.append(B((0.55, 0.45, 0.4), ((k % 2 - 0.5) * 0.58, ((k // 2) % 2 - 0.5) * 0.48, 0.34 + 0.42 * (k // 4)),
                       rnd.choice(["#c08a53", "#d4a373"]), "matte"))
    return parts, (1.2, 1.0)


def conveyor(rnd, acc, length=4.0):
    parts = [R((length, 0.7, 0.08), (0, 0, 0.86), "#1f2937", "rubber"), B((length, 0.08, 0.18), (0, -0.38, 0.84), "#facc15", "metal"),
             B((length, 0.08, 0.18), (0, 0.38, 0.84), "#facc15", "metal")]
    for x in (-length / 2 + 0.3, 0, length / 2 - 0.3):
        parts += [B((0.08, 0.08, 0.8), (x, -0.3, 0.4), "#475569", "metal"), B((0.08, 0.08, 0.8), (x, 0.3, 0.4), "#475569", "metal")]
    for x in (-1.2, 0.3):
        parts.append(B((0.5, 0.4, 0.35), (x, 0, 1.08), rnd.choice(["#c08a53", "#60a5fa"]), "matte"))
    return parts, (length, 0.8)


def machine(rnd, acc):
    col = rnd.choice(["#0f766e", "#1d4ed8", "#b45309", "#475569"])
    return [R((1.4, 1.1, 1.6), (0, 0, 0.8), col, "metal"), B((0.5, 0.02, 0.35), (-0.3, -0.56, 1.2), "#0f172a", "screen"),
            B((0.4, 0.02, 0.3), (-0.3, -0.565, 1.2), "#22d3ee", "screen"), C((0.12, 0.12, 0.04), (0.35, -0.57, 1.2), "#dc2626", "glow", (math.pi / 2, 0, 0)),
            C((0.1, 0.1, 0.04), (0.35, -0.57, 0.95), "#22c55e", "glow", (math.pi / 2, 0, 0)), B((1.2, 0.02, 0.06), (0, -0.56, 0.3), "#facc15")], (1.4, 1.1)


def barrels(rnd, acc):
    col = rnd.choice(["#1d4ed8", "#b91c1c", "#15803d"])
    return [C((0.58, 0.58, 0.88), (x, 0, 0.44), col, "metal") for x in (-0.32, 0.32)] + \
           [("torus", (0.6, 0.6, 0.03), (x, 0, z), "#111827", "metal") for x in (-0.32, 0.32) for z in (0.25, 0.65)], (1.2, 0.6)


def workbench(rnd, acc):
    return [R((2.0, 0.75, 0.08), (0, 0, 0.9), "#a16207"), B((0.08, 0.7, 0.86), (-0.9, 0, 0.43), "#334155", "metal"),
            B((0.08, 0.7, 0.86), (0.9, 0, 0.43), "#334155", "metal"), B((1.8, 0.65, 0.04), (0, 0, 0.25), "#334155", "metal"),
            R((0.4, 0.2, 0.18), (-0.5, 0, 1.03), "#dc2626", "metal"), C((0.05, 0.05, 0.3), (0.3, -0.1, 0.97), "#facc15", rot=(0, math.pi / 2, 0)),
            R((0.25, 0.25, 0.12), (0.6, 0.1, 1.0), "#1f2937", "metal")], (2.0, 0.78)


def tool_wall(rnd, acc):
    parts = [B((2.0, 0.03, 1.2), (0, 0, 1.6), "#d6b98c")]
    for k in range(7):
        x = -0.8 + k * 0.27
        parts.append(B((0.04, 0.03, rnd.uniform(0.25, 0.45)), (x, -0.03, 1.6 + rnd.uniform(-0.2, 0.2)),
                       rnd.choice(["#dc2626", "#1f2937", "#facc15", "#94a3b8"]), "metal"))
    return parts, (2.0, 0.05)


def tyre_stack(rnd, acc):
    return [("torus", (0.7, 0.7, 0.24), (0, 0, 0.12 + k * 0.24), "#111827", "rubber") for k in range(3)], (0.7, 0.7)


def blackboard(rnd, acc):
    return [B((3.0, 0.05, 1.2), (0, 0, 1.55), "#78350f"), B((2.9, 0.02, 1.1), (0, -0.03, 1.55), "#14532d", "matte"),
            B((1.2, 0.01, 0.04), (-0.6, -0.045, 1.8), "#f8fafc"), B((0.9, 0.01, 0.04), (-0.75, -0.045, 1.6), "#f8fafc"),
            B((1.4, 0.01, 0.04), (0.4, -0.045, 1.4), "#f8fafc"), B((2.0, 0.08, 0.03), (0, -0.06, 0.96), "#78350f")], (3.0, 0.08)


def school_desk(rnd, acc):
    return [R((0.7, 0.5, 0.04), (0, 0, 0.72), "#d6b98c"), B((0.04, 0.45, 0.7), (-0.32, 0, 0.36), "#475569", "metal"),
            B((0.04, 0.45, 0.7), (0.32, 0, 0.36), "#475569", "metal"), R((0.4, 0.38, 0.04), (0, 0.48, 0.44), "#1d4ed8"),
            R((0.4, 0.04, 0.35), (0, 0.66, 0.65), "#1d4ed8"), B((0.04, 0.04, 0.44), (0, 0.48, 0.22), "#475569", "metal")], (0.7, 0.9)


def store_shelf(rnd, acc):
    parts = [R((2.2, 0.6, 1.8), (0, 0.05, 0.9), "#e5e7eb", "metal")]
    for z in (0.35, 0.8, 1.25):
        parts.append(B((2.2, 0.5, 0.03), (0, -0.05, z), "#cbd5e1", "metal"))
        x = -1.0
        col = rnd.choice(["#dc2626", "#2563eb", "#16a34a", "#f59e0b", "#db2777", "#7c3aed"])
        while x < 1.0:
            h = rnd.uniform(0.18, 0.34)
            parts.append(R((0.16, 0.2, h), (x + 0.08, -0.12, z + 0.015 + h / 2), col, "plastic"))
            x += 0.19
            if rnd.random() < 0.25:
                col = rnd.choice(["#dc2626", "#2563eb", "#16a34a", "#f59e0b", "#db2777", "#7c3aed"])
    return parts, (2.2, 0.62)


def checkout(rnd, acc):
    return [R((1.8, 0.7, 1.0), (0, 0, 0.5), "#334155"), R((1.84, 0.74, 0.04), (0, 0, 1.02), "#e5e7eb"),
            R((0.4, 0.35, 0.12), (0.4, 0.05, 1.1), "#111827"), R((0.32, 0.04, 0.24), (0.4, 0.12, 1.3), "#111827"),
            B((0.28, 0.01, 0.2), (0.4, 0.095, 1.3), "#22d3ee", "screen"), B((1.6, 0.02, 0.1), (0, -0.36, 0.85), acc, "glow")], (1.8, 0.74)


def drinks_fridge(rnd, acc):
    parts = [R((1.0, 0.7, 2.0), (0, 0, 1.0), "#e5e7eb", "metal"), B((0.9, 0.02, 1.7), (0, -0.35, 1.05), "#e0f2fe", "glass")]
    for z in (0.45, 0.95, 1.45):
        for k in range(6):
            parts.append(C((0.1, 0.1, 0.24), (-0.38 + k * 0.15, -0.12, z), rnd.choice(["#dc2626", "#16a34a", "#f59e0b", "#2563eb"]), "glow"))
    return parts, (1.0, 0.72)


def cafe_counter(rnd, acc):
    return [R((2.6, 0.7, 1.05), (0, 0, 0.52), "#57534e"), R((2.64, 0.74, 0.05), (0, 0, 1.07), "#e7e5e4"),
            R((0.55, 0.45, 0.45), (-0.6, 0.05, 1.32), "#b91c1c", "metal"), C((0.06, 0.06, 0.12), (-0.68, -0.15, 1.2), "#111827", "metal"),
            C((0.09, 0.09, 0.1), (-0.68, -0.18, 1.14), "#f8fafc"), C((0.3, 0.3, 0.3), (0.6, 0, 1.24), "#e0f2fe", "glass"),
            S((0.22, 0.22, 0.12), (0.6, 0, 1.2), "#a16207", "matte")], (2.6, 0.74)


def cafe_table(rnd, acc):
    return [C((0.7, 0.7, 0.04), (0, 0, 0.74), "#e7e5e4"), C((0.06, 0.06, 0.72), (0, 0, 0.37), "#1f2937", "metal"),
            C((0.4, 0.4, 0.03), (0, 0, 0.015), "#1f2937", "metal"), C((0.09, 0.09, 0.1), (0.12, 0.05, 0.81), "#f8fafc"),
            C((0.4, 0.4, 0.04), (-0.62, 0, 0.46), "#a16207"), C((0.04, 0.04, 0.44), (-0.62, 0, 0.22), "#1f2937", "metal"),
            C((0.4, 0.4, 0.04), (0.62, 0, 0.46), "#a16207"), C((0.04, 0.04, 0.44), (0.62, 0, 0.22), "#1f2937", "metal")], (1.7, 0.7)


def menu_board(rnd, acc):
    parts = [B((1.6, 0.04, 0.9), (0, 0, 2.0), "#111827")]
    for k in range(4):
        parts.append(B((rnd.uniform(0.6, 1.1), 0.01, 0.05), (-0.15, -0.03, 2.25 - k * 0.17), "#f8fafc"))
        parts.append(B((0.16, 0.01, 0.05), (0.55, -0.03, 2.25 - k * 0.17), acc, "glow"))
    return parts, (1.6, 0.05)


def hospital_bed(rnd, acc):
    return [R((0.95, 2.1, 0.12), (0, 0, 0.62), "#cbd5e1", "metal"), R((0.9, 2.0, 0.16), (0, 0, 0.75), "#f8fafc", "matte"),
            R((0.94, 1.3, 0.06), (0, -0.32, 0.85), "#7dd3fc", "matte"), R((0.6, 0.35, 0.12), (0, 0.78, 0.88), "#f8fafc", "matte"),
            B((0.05, 2.0, 0.3), (-0.48, 0, 0.95), "#94a3b8", "chrome"), B((0.05, 2.0, 0.3), (0.48, 0, 0.95), "#94a3b8", "chrome")] + \
           [C((0.05, 0.05, 0.56), (x, y, 0.28), "#94a3b8", "metal") for x in (-0.4, 0.4) for y in (-0.95, 0.95)], (1.0, 2.1)


def monitor_stand(rnd, acc):
    return [C((0.4, 0.4, 0.04), (0, 0, 0.02), "#475569", "metal"), C((0.04, 0.04, 1.3), (0, 0, 0.67), "#94a3b8", "metal"),
            R((0.45, 0.1, 0.35), (0, 0, 1.42), "#1f2937"), B((0.4, 0.01, 0.3), (0, -0.055, 1.42), "#052e16", "screen"),
            B((0.32, 0.005, 0.02), (0, -0.062, 1.45), "#22c55e", "glow")], (0.45, 0.4)


def screen_wall(rnd, acc, width=5.0):
    parts = [B((width, 0.06, 2.2), (0, 0, 1.9), "#0b1120")]
    cols = max(3, int(width / 1.0))
    for i in range(cols):
        for j in range(3):
            parts.append(B((width / cols - 0.1, 0.02, 0.62), (-width / 2 + (i + 0.5) * width / cols, -0.04, 1.1 + j * 0.72),
                           rnd.choice(["#0ea5e9", "#22c55e", "#f59e0b", "#6366f1", acc]), "screen"))
    return parts, (width, 0.08)


def console(rnd, acc):
    parts = [R((2.2, 0.8, 0.08), (0, 0, 0.78), "#1e293b"), R((2.2, 0.7, 0.74), (0, 0.04, 0.37), "#0f172a")]
    for x in (-0.7, 0, 0.7):
        parts += [R((0.56, 0.05, 0.36), (x, 0.22, 1.05), "#111827"),
                  B((0.5, 0.02, 0.3), (x, 0.19, 1.05), rnd.choice(["#38bdf8", "#4ade80", acc]), "screen")]
    return parts, (2.2, 0.82)


def sink_mirror(rnd, acc):
    return [R((0.7, 0.5, 0.15), (0, 0.05, 0.85), "#f8fafc"), C((0.03, 0.03, 0.2), (0, 0.22, 1.0), "#cbd5e1", "chrome"),
            B((0.8, 0.03, 0.9), (0, 0.24, 1.6), "#e0f2fe", "chrome"), C((0.1, 0.1, 0.75), (0, 0.15, 0.4), "#f8fafc")], (0.8, 0.52)


def toilet(rnd, acc):
    return [R((0.4, 0.55, 0.4), (0, -0.05, 0.2), "#f8fafc"), R((0.42, 0.52, 0.05), (0, -0.05, 0.43), "#f1f5f9"),
            R((0.42, 0.2, 0.45), (0, 0.22, 0.62), "#f8fafc")], (0.45, 0.7)


def bathtub(rnd, acc):
    return [R((1.7, 0.8, 0.55), (0, 0, 0.28), "#f8fafc"), R((1.55, 0.65, 0.05), (0, 0, 0.5), "#7dd3fc", "glass"),
            C((0.03, 0.03, 0.25), (0.75, 0.25, 0.65), "#cbd5e1", "chrome")], (1.7, 0.8)


def vehicle_seat(rnd, acc, col="#1d4ed8"):
    return [R((0.95, 0.5, 0.12), (0, 0, 0.45), col, "matte"), R((0.95, 0.12, 0.6), (0, 0.24, 0.78), col, "matte"),
            B((0.06, 0.45, 0.4), (-0.45, 0, 0.2), "#94a3b8", "metal"), B((0.06, 0.45, 0.4), (0.45, 0, 0.2), "#94a3b8", "metal"),
            C((0.03, 0.03, 0.95), (0, 0.3, 1.08), "#cbd5e1", "chrome", (0, math.pi / 2, 0))], (0.95, 0.55)


FURNITURE = {f.__name__: f for f in (desk_pc, office_chair, bookshelf, plant, whiteboard, wall_clock, picture, water_cooler,
                                     sofa, tv_unit, coffee_table, rug, floor_lamp, bed, nightstand, wardrobe, counter_run,
                                     upper_cabinets, stove, sink, fridge_tall, dining_table, lab_bench, fume_hood, stool,
                                     server_rack, cooling_unit, pallet_rack, pallet_boxes, conveyor, machine, barrels,
                                     workbench, tool_wall, tyre_stack, blackboard, school_desk, store_shelf, checkout,
                                     drinks_fridge, cafe_counter, cafe_table, menu_board, hospital_bed, monitor_stand,
                                     screen_wall, console, sink_mirror, toilet, bathtub, vehicle_seat)}

# what furnishes each style: (item, wall, where along it -1..1). Walls: back, left, right; "floor" items take (x, y) as
# shares of the room's half width / depth. Wall-hung things (boards, clocks, pictures) go high on their wall.
LAYOUTS = {
    "office": [("desk_pc", "back", -0.65), ("office_chair", "floor", (-0.62, 0.42)), ("desk_pc", "back", 0.65),
               ("office_chair", "floor", (0.62, 0.42)), ("whiteboard", "back", 0.0), ("bookshelf", "left", 0.45),
               ("plant", "right", 0.75), ("water_cooler", "right", 0.35), ("wall_clock", "back", 0.0),
               ("desk_pc", "right", -0.1), ("picture", "left", -0.2)],
    "living_room": [("sofa", "back", -0.25), ("coffee_table", "floor", (-0.18, 0.45)), ("rug", "floor", (-0.18, 0.4)),
                    ("tv_unit", "right", 0.15), ("bookshelf", "back", 0.72), ("floor_lamp", "back", -0.82),
                    ("plant", "left", 0.6), ("picture", "back", -0.25), ("picture", "left", -0.1)],
    "kitchen": [("counter_run", "back", -0.25), ("upper_cabinets", "back", -0.25), ("stove", "back", -0.55),
                ("sink", "back", 0.05), ("fridge_tall", "back", 0.72), ("dining_table", "floor", (0.45, 0.05)),
                ("plant", "left", 0.6), ("wall_clock", "left", -0.1)],
    "bedroom": [("bed", "back", -0.25), ("nightstand", "back", 0.25), ("nightstand", "back", -0.75),
                ("wardrobe", "right", 0.45), ("rug", "floor", (-0.25, 0.05)), ("picture", "back", -0.25),
                ("plant", "left", 0.55), ("floor_lamp", "left", -0.1)],
    "bathroom": [("sink_mirror", "back", -0.45), ("toilet", "back", 0.2), ("bathtub", "right", 0.35),
                 ("plant", "left", 0.6)],
    "lab": [("lab_bench", "back", -0.45), ("lab_bench", "back", 0.45), ("fume_hood", "left", 0.45),
            ("whiteboard", "right", 0.3), ("stool", "floor", (-0.45, 0.5)), ("stool", "floor", (0.45, 0.5)),
            ("bookshelf", "right", -0.3), ("wall_clock", "back", 0.0)],
    "server_room": [("server_rack", "back", k / 4.0) for k in range(-4, 5)] +
                   [("server_rack", "left", k / 3.0) for k in (-1, 0, 1, 2)] +
                   [("server_rack", "right", k / 3.0) for k in (-1, 0, 1, 2)] + [("cooling_unit", "back", -0.97)],
    "control_room": [("screen_wall", "back", 0.0), ("console", "floor", (-0.42, 0.35)), ("console", "floor", (0.42, 0.35)),
                     ("office_chair", "floor", (-0.42, 0.18)), ("office_chair", "floor", (0.42, 0.18)),
                     ("plant", "left", 0.7), ("wall_clock", "right", 0.3)],
    "warehouse": [("pallet_rack", "back", k / 3.0) for k in (-2, -1, 0, 1, 2)] +
                 [("pallet_rack", "left", 0.4), ("pallet_rack", "right", 0.4), ("pallet_boxes", "floor", (-0.7, -0.1)),
                  ("pallet_boxes", "floor", (0.72, 0.0)), ("barrels", "right", -0.3)],
    "factory": [("conveyor", "back", -0.4), ("machine", "back", 0.55), ("machine", "left", 0.3), ("barrels", "right", 0.5),
                ("conveyor", "right", -0.1), ("pallet_boxes", "floor", (-0.75, -0.2)), ("tool_wall", "left", -0.3)],
    "garage": [("workbench", "back", -0.4), ("tool_wall", "back", -0.4), ("tyre_stack", "back", 0.55),
               ("tyre_stack", "right", 0.6), ("bookshelf", "left", 0.5), ("barrels", "right", 0.05)],
    "classroom": [("blackboard", "back", 0.0), ("school_desk", "floor", (-0.6, 0.12)), ("school_desk", "floor", (0.0, 0.12)),
                  ("school_desk", "floor", (0.6, 0.12)), ("school_desk", "floor", (-0.6, -0.25)),
                  ("school_desk", "floor", (0.6, -0.25)), ("bookshelf", "left", 0.5), ("wall_clock", "right", 0.3),
                  ("plant", "right", 0.7)],
    "shop": [("store_shelf", "back", -0.5), ("store_shelf", "back", 0.3), ("drinks_fridge", "back", 0.85),
             ("checkout", "left", 0.1), ("store_shelf", "right", 0.3), ("plant", "left", 0.75)],
    "cafe": [("cafe_counter", "back", -0.3), ("menu_board", "back", -0.3), ("cafe_table", "floor", (0.55, 0.1)),
             ("cafe_table", "floor", (-0.55, -0.2)), ("cafe_table", "floor", (0.5, -0.35)), ("plant", "back", 0.75),
             ("picture", "left", 0.2), ("bookshelf", "right", 0.5)],
    "hospital": [("hospital_bed", "back", -0.35), ("monitor_stand", "back", 0.05), ("wardrobe", "right", 0.45),
                 ("plant", "left", 0.6), ("picture", "back", 0.5), ("wall_clock", "left", -0.1)],
    "studio": [],
    "hall": [],
}
GAP = 0.06                                        # furniture stands this far off its wall
# the room's own furniture never doubles the story's: a kitchen whose story has a fridge gets no second fridge
SAME_THING = {"fridge_tall": ("fridge",), "counter_run": ("counter",), "upper_cabinets": ("counter", "cabinet"),
              "stove": ("stove", "hob", "oven", "cooker"), "sink": ("sink",), "sofa": ("sofa", "couch"),
              "tv_unit": ("tv", "television"), "bed": ("bed",), "desk_pc": ("desk", "computer", "laptop"),
              "dining_table": ("table",), "coffee_table": ("table",), "whiteboard": ("whiteboard", "board"),
              "blackboard": ("blackboard", "board"), "server_rack": ("rack", "server"), "console": ("console",),
              "screen_wall": ("screen", "monitor", "display"), "conveyor": ("conveyor", "belt"),
              "workbench": ("workbench", "bench"), "lab_bench": ("bench",), "checkout": ("checkout", "register"),
              "cafe_counter": ("counter", "espresso", "coffee_machine"), "hospital_bed": ("bed",),
              "toilet": ("toilet",), "bathtub": ("bath",), "office_chair": ("chair",), "bookshelf": ("shelf", "bookcase"),
              "store_shelf": ("shelf",), "drinks_fridge": ("fridge",), "pallet_rack": ("rack", "shelf"),
              "machine": ("machine",), "wardrobe": ("wardrobe", "closet")}


def _avoid_ok(spec, x, y, w, d):
    r = math.hypot(w, d) / 2
    return all((x - ax) ** 2 + (y - ay) ** 2 > (ar + r + 0.25) ** 2 for ax, ay, ar in spec.get("_avoid") or [])


def furnish(spec, o, dims, rnd):
    style, acc = spec["style"], spec.get("accent", "#38bdf8")
    hx, back, front, ceil = dims
    story = str(spec.get("_story", "")).lower()
    for k, (item, wall, where) in enumerate(LAYOUTS.get(style, [])):
        if any(w_ in story for w_ in SAME_THING.get(item, ())):
            continue
        parts, (w, d) = FURNITURE[item](rnd, acc)
        hung = d <= 0.1                                      # on the wall
        if wall == "back":
            x, y, turn = where * (hx - w / 2 - 0.3), back - d / 2 - GAP, 0.0
        elif wall in ("left", "right"):
            side = -1 if wall == "left" else 1
            depth = back - (front + 3.0)
            mid = (back + front + 3.0) / 2
            x, y, turn = side * (hx - d / 2 - GAP), mid + where * (depth / 2 - w / 2 - 0.3), math.radians(90 * -side)
        else:
            x, y, turn = where[0] * hx, where[1] * back, 0.0
        if not hung and not _avoid_ok(spec, x, y, w, d):
            continue
        if not hung and wall in ("left", "right") and y < 0.5:
            continue                                         # the camera's side of the room stays clear
        _put(f"room.{spec['id']}.{item}.{k}", parts, o + Vector((x, y, 0)), turn)


# --- the room's shell -------------------------------------------------------------------------------------------------
def _night(spec):
    r, g, b = rgb(spec.get("sky", "#0b1020"))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.12


def _pane_material(name, spec, moving=False, axis="y"):
    """A window's view: a soft day sky (or a deep night with city lights), scrolling past in a moving vehicle."""
    night = _night(spec)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n_ in list(nt.nodes):
        if n_.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n_)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 0.8 if night else 1.6
    top, low = ("#0b1736", "#1e3a8a") if night else ("#8ec5ff", "#e0f2fe")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Position"], sep.inputs[0])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*rgb(low), 1)
    ramp.color_ramp.elements[1].color = (*rgb(top), 1)
    mp = nt.nodes.new("ShaderNodeMapRange")
    mp.inputs["From Min"].default_value, mp.inputs["From Max"].default_value = 0.8, 2.6
    nt.links.new(sep.outputs["Z"], mp.inputs["Value"])
    nt.links.new(mp.outputs[0], ramp.inputs[0])
    col = ramp.outputs[0]
    # far buildings / trees as a dark band low in the view (its top line wanders), scrolling past when it moves
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    nt.links.new(sep.outputs["Y" if axis == "y" else "X"], add.inputs[0])
    add.inputs[1].default_value = 0.0
    if moving:                                       # the view slides by at ~8 m/s, for as long as the film runs
        add.inputs[1].keyframe_insert("default_value", frame=1)
        add.inputs[1].default_value = 8.0 / 30 * 20000
        add.inputs[1].keyframe_insert("default_value", frame=20001)
        for fc in m.node_tree.animation_data.action.fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(add.outputs[0], comb.inputs[0])
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.inputs["Scale"].default_value = 0.6
    wave.inputs["Distortion"].default_value = 6.0
    nt.links.new(comb.outputs[0], wave.inputs["Vector"])
    top_line = nt.nodes.new("ShaderNodeMath")
    top_line.operation = "MULTIPLY_ADD"                  # skyline height: 1.0 m to 1.7 m
    nt.links.new(wave.outputs["Fac"], top_line.inputs[0])
    top_line.inputs[1].default_value = 0.7
    top_line.inputs[2].default_value = 1.0
    sky_line = nt.nodes.new("ShaderNodeMath")
    sky_line.operation = "LESS_THAN"
    nt.links.new(sep.outputs["Z"], sky_line.inputs[0])
    nt.links.new(top_line.outputs[0], sky_line.inputs[1])
    mix = nt.nodes.new("ShaderNodeMixRGB")
    nt.links.new(sky_line.outputs[0], mix.inputs[0])
    nt.links.new(col, mix.inputs[1])
    mix.inputs[2].default_value = (*rgb("#1f2a44" if night else "#5b7a99"), 1)
    nt.links.new(mix.outputs[0], em.inputs["Color"])
    nt.links.new(em.outputs[0], next(n_ for n_ in nt.nodes if n_.type == "OUTPUT_MATERIAL").inputs["Surface"])
    return m


def _window(spec, o, wall, u, z0, w, h, dims, frame_col="#e5e7eb", moving=False):
    """A window in a wall: frame, sill, a cross bar, and the view (a pane of sky) just behind the wall line."""
    hx, back, front, _ = dims
    pid = spec["id"]
    if wall == "back":
        c, rot, axis, n = Vector((u, back - 0.02, z0 + h / 2)), (math.pi / 2, 0, 0), "x", Vector((0, -1, 0))
    else:
        side = -1 if wall == "left" else 1
        c, rot, axis, n = Vector((side * (hx - 0.02), u, z0 + h / 2)), (math.pi / 2, 0, math.pi / 2), "y", Vector((-side, 0, 0))
    pane = _plane(f"wall.{pid}.pane", w, h, o + c - n * -0.01, rot, _pane_material(f"pane.{pid}.{wall}", spec, moving, axis))
    _no_shadow(pane, pane.data.materials[0])
    fm = material(f"room.{pid}.frame", frame_col, "plastic")
    t = 0.07
    along = Vector((1, 0, 0)) if wall == "back" else Vector((0, 1, 0))
    for dz in (-h / 2, h / 2, 0):                      # bottom, top, the transom
        bar = shape("box", (w + t if wall == "back" else t * 1.2, t * 1.2 if wall == "back" else w + t,
                            t if dz else t * 0.6), f"room.{pid}.wframe")
        bar.location = o + c + n * 0.03 + Vector((0, 0, dz))
        bar.data.materials.append(fm)
    for da in (-w / 2, w / 2, 0):                      # sides and the middle bar
        bar = shape("box", (t if wall == "back" else t * 1.2, t * 1.2 if wall == "back" else t, h), f"room.{pid}.wframe")
        bar.location = o + c + n * 0.03 + along * da
        bar.data.materials.append(fm)
    sill = shape("box", (w + 0.2 if wall == "back" else 0.22, 0.22 if wall == "back" else w + 0.2, 0.05), f"room.{pid}.sill")
    sill.location = o + c + n * 0.1 + Vector((0, 0, -h / 2 - 0.03))
    sill.data.materials.append(fm)
    if not moving:                                      # daylight through it: a soft beam with dust in it
        try:
            import look
            look.beam(spec, o, c, n, w, h, seed=int(u * 10))
        except Exception as exc:
            print("BEAM FAILED", pid, exc)


def _door(spec, o, wall, dims, roller=False):
    hx, back, front, ceil = dims
    pid = spec["id"]
    if roller:                                          # a big roll-up door in the back wall: slats
        w, h = min(5.0, hx), min(4.5, ceil - 1.0)
        x = -hx * 0.55
        base = shape("box", (w, 0.08, h), f"room.{pid}.roller")
        base.location = o + Vector((x, back - 0.05, h / 2))
        base.data.materials.append(pattern(f"room.{pid}.slats", "corrugated", "#94a3b8", "#64748b", "xz", "metal"))
        rail = shape("box", (w + 0.3, 0.2, 0.3), f"room.{pid}.rail")
        rail.location = o + Vector((x, back - 0.1, h + 0.15))
        rail.data.materials.append(material(f"room.{pid}.rail", "#facc15", "metal"))
        return
    side = -1 if wall == "left" else 1
    y = back - 1.6 if wall in ("left", "right") else 0
    parts = [B((0.06, 1.0, 2.15), (0, 0, 1.075), "#7c5a3c"), B((0.1, 1.12, 0.08), (0, 0, 2.17), "#e5e7eb"),
             B((0.1, 0.06, 2.2), (0, -0.53, 1.1), "#e5e7eb"), B((0.1, 0.06, 2.2), (0, 0.53, 1.1), "#e5e7eb"),
             S((0.07, 0.07, 0.07), (-0.05 * side, -0.36, 1.0), "#cbd5e1", "chrome")]
    if wall == "front":                                 # the same door turned onto the front wall
        _put(f"room.{pid}.door", parts, o + Vector((hx * 0.5, front + 0.04, 0)), math.radians(90))
        return
    _put(f"room.{pid}.door", parts, o + Vector((side * (hx - 0.04), y, 0)))


def _ceiling_lights(spec, o, dims, kind):
    hx, back, front, ceil = dims
    pid = spec["id"]
    if kind in (None, "none"):
        return
    warm = _glow(f"room.{pid}.lamp", "#fff4e0", 2.4)
    if kind == "panels":
        for x in [v for v in (-hx * 0.5, 0, hx * 0.5)]:
            for y in (back * 0.15, back * 0.65, front * 0.3):
                b = shape("box", (1.2, 0.6, 0.04), f"room.{pid}.panel")
                b.location = o + Vector((x, y, ceil - 0.03))
                b.data.materials.append(warm)
    elif kind == "strips":
        for x in ((-hx * 0.5, hx * 0.5) if hx > 2.5 else (0,)):
            b = shape("box", (0.18, back - front - 2, 0.05), f"room.{pid}.strip")
            b.location = o + Vector((x, (back + front) / 2, ceil - 0.04))
            b.data.materials.append(_glow(f"room.{pid}.strip", "#e0f2fe", 3.0))
    elif kind == "spots":
        for x in (-hx * 0.6, -hx * 0.2, hx * 0.2, hx * 0.6):
            for y in (back * 0.2, back * 0.7):
                b = shape("cylinder", (0.16, 0.16, 0.03), f"room.{pid}.spot")
                b.location = o + Vector((x, y, ceil - 0.02))
                b.data.materials.append(warm)
    elif kind == "pendants":
        for x in (-hx * 0.4, hx * 0.4):
            y = back * 0.35
            cord = shape("cylinder", (0.015, 0.015, 0.8), f"room.{pid}.cord")
            cord.location = o + Vector((x, y, ceil - 0.4))
            cord.data.materials.append(material(f"room.{pid}.cord", "#111827", "plastic"))
            shade = shape("cone", (0.45, 0.45, 0.3), f"room.{pid}.shade")
            shade.location = o + Vector((x, y, ceil - 0.92))
            shade.data.materials.append(material(f"room.{pid}.shade", "#1f2937", "metal"))
            bulb = shape("sphere", (0.14, 0.14, 0.14), f"room.{pid}.bulb")
            bulb.location = o + Vector((x, y, ceil - 1.05))
            bulb.data.materials.append(_glow(f"room.{pid}.bulb", "#ffe4b5", 6.0))
    elif kind == "high_bay":
        for x in (-hx * 0.55, 0, hx * 0.55):
            for y in (back * 0.6, back * 0.05):
                shade = shape("cone", (0.9, 0.9, 0.5), f"room.{pid}.highbay")
                shade.location = o + Vector((x, y, ceil - 0.6))
                shade.data.materials.append(material(f"room.{pid}.highbay", "#475569", "metal"))
                bulb = shape("cylinder", (0.6, 0.6, 0.04), f"room.{pid}.bay")
                bulb.location = o + Vector((x, y, ceil - 0.86))
                bulb.data.materials.append(warm)


def _neon_infinity(spec, o, dims):
    """OMNI's corner: the channel's infinity in glowing tube on the back wall, two light bars, a lit round stage."""
    hx, back, front, ceil = dims
    pid = spec["id"]
    pts = []
    for k in range(65):
        t = 2 * math.pi * k / 64
        d = 1 + math.sin(t) ** 2
        pts.append((1.3 * math.cos(t) / d, 0, 1.75 + 1.3 * math.sin(t) * math.cos(t) / d))
    tube = shape("tube", (0.07, 0.07, 0.07), f"room.{pid}.neon", points=pts)
    tube.location = o + Vector((0, back - 0.12, 0))
    tube.data.materials.append(_glow(f"room.{pid}.neon", spec.get("accent", "#22d3ee"), 9.0))
    for x in (-hx * 0.7, hx * 0.7):
        bar = shape("box", (0.08, 0.08, ceil - 0.6), f"room.{pid}.bar")
        bar.location = o + Vector((x, back - 0.15, ceil / 2))
        bar.data.materials.append(_glow(f"room.{pid}.bar", "#a78bfa", 4.0))
    disc = shape("cylinder", (2.0, 2.0, 0.06), f"room.{pid}.stage")
    disc.location = o + Vector((0, 0.6, 0.03))
    disc.data.materials.append(material(f"room.{pid}.stage", "#1e293b", "plastic"))
    ring_ = shape("torus", (2.02, 2.02, 0.05), f"room.{pid}.stage_ring")
    ring_.location = o + Vector((0, 0.6, 0.06))
    ring_.data.materials.append(_glow(f"room.{pid}.ring", spec.get("accent", "#22d3ee"), 5.0))


def _vehicle_inside(spec, o, dims, rnd):
    """The inside of a bus, a train or a plane: an aisle down the middle, rows of seats both sides, windows along
    both walls (the view slides past when it is on the move), poles or luggage racks."""
    hx, back, front, ceil = dims
    pid = spec["id"]
    style = spec["style"]
    moving = bool(spec.get("moving"))
    col = {"bus_interior": "#1d4ed8", "train_interior": "#b91c1c", "plane_cabin": "#334155"}[style]
    y = front + 2.6
    row = 0
    while y < back - 0.6:
        for side in (-1, 1):
            parts, _ = vehicle_seat(rnd, spec.get("accent"), col)
            _put(f"room.{pid}.seat.{row}.{side}", parts, o + Vector((side * (hx - 0.55), y, 0)))
        y += 1.0 if style != "plane_cabin" else 0.85
        row += 1
    for side in ("left", "right"):
        u = front + 2.8
        while u < back - 0.8:
            if style == "plane_cabin":
                win = shape("capsule", (0.26, 0.05, 0.38), f"wall.{pid}.porthole")
                s_ = -1 if side == "left" else 1
                win.location = o + Vector((s_ * (hx - 0.03), u, 1.25))
                win.rotation_euler = (0, 0, math.pi / 2)
                win.data.materials.append(_pane_material(f"pane.{pid}.{side}.{u:.1f}", spec, moving, "y"))
                u += 0.85
            else:
                _window(spec, o, side, u + 0.8, 0.95, 1.5, 0.85, dims, "#94a3b8", moving)
                u += 1.8
    if style == "bus_interior":
        for y_ in (front + 3.0, (front + back) / 2, back - 1.5):
            for side in (-1, 1):
                pole = shape("cylinder", (0.04, 0.04, ceil), f"room.{pid}.pole")
                pole.location = o + Vector((side * 0.55, y_, ceil / 2))
                pole.data.materials.append(material(f"room.{pid}.pole", "#facc15", "metal"))
    else:
        for side in (-1, 1):
            rack = shape("box", (0.5, back - front - 3, 0.05), f"room.{pid}.rack")
            rack.location = o + Vector((side * (hx - 0.3), (back + front) / 2 + 1, ceil - 0.45))
            rack.data.materials.append(material(f"room.{pid}.rack", "#cbd5e1", "metal"))


def build(spec, o):
    """The room's shell, windows, door, lights and furniture. -> its dims (half width, back, front, ceiling)."""
    rnd = random.Random(spec["id"])
    style = spec["style"]
    st = STYLES.get(style, STYLES["hall"])
    dims = plan.room_dims(spec)
    hx, back, front, ceil = dims
    pid = spec["id"]
    wpat, wc1, wc2 = st["wall"]
    fpat, fc1, fc2 = st["floor"]
    if style in ("studio", "hall"):                  # these take the place's own colours
        wc1 = spec.get("wall", wc1)
        fc1 = spec.get("floor", fc1)
    depth, mid = back - front, (back + front) / 2
    _plane(f"floor.{pid}", 2 * hx, depth, o + Vector((0, mid, 0)), (0, 0, 0), pattern(f"floor.{pid}", fpat, fc1, fc2, "xy"))
    walls = (("back", (2 * hx, ceil), (0, back, ceil / 2), (math.pi / 2, 0, 0), "xz"),
             ("front", (2 * hx, ceil), (0, front, ceil / 2), (math.pi / 2, 0, 0), "xz"),
             ("left", (depth, ceil), (-hx, mid, ceil / 2), (math.pi / 2, 0, math.pi / 2), "yz"),
             ("right", (depth, ceil), (hx, mid, ceil / 2), (math.pi / 2, 0, math.pi / 2), "yz"))
    for name, (w, h), loc, rot, axes in walls:
        m = pattern(f"wall.{pid}.{name}", wpat, wc1, wc2, axes)
        wo = _plane(f"wall.{name}.{pid}", w, h, o + Vector(loc), rot, m)
        _no_shadow(wo, m)
        wo["room_lim"] = [hx - 0.8, back - 0.8]
    cm = material(f"ceiling.{pid}", "#f1f5f9" if style not in ("server_room", "control_room", "studio", "hall",
                                                                "warehouse", "factory") else "#1f2937", "matte")
    co = _plane(f"ceiling.{pid}", 2 * hx, depth, o + Vector((0, mid, ceil)), (0, 0, 0), cm)
    _no_shadow(co, cm)
    trim = material(f"room.{pid}.trim", "#f8fafc" if wpat == "paint" else "#1f2937", "plastic")
    for name, size, loc in (("back", (2 * hx, 0.03, 0.12), (0, back - 0.02, 0.06)),
                            ("left", (0.03, depth, 0.12), (-hx + 0.02, mid, 0.06)),
                            ("right", (0.03, depth, 0.12), (hx - 0.02, mid, 0.06))):
        b = shape("box", size, f"room.{pid}.skirting")
        b.location = o + Vector(loc)
        b.data.materials.append(trim)
    win = st.get("windows")
    if style in plan.VEHICLE_ROOMS:
        _vehicle_inside(spec, o, dims, rnd)
    elif win == "band":
        for u in (-0.55, 0.0, 0.55):
            _window(spec, o, "left", mid + u * (depth / 2 - 2.0) + 1.0, 1.0, 1.6, 1.3, dims)
    elif win == "tall":
        _window(spec, o, "left", back - 2.2, 0.5, 1.3, 2.0, dims)
        if hx > 5:
            _window(spec, o, "left", back - 4.6, 0.5, 1.3, 2.0, dims)
    elif win == "small":
        _window(spec, o, "back", hx * 0.1, 1.25, 1.0, 0.9, dims)
    elif win == "high":
        for u in (-0.6, -0.2, 0.2, 0.6):
            _window(spec, o, "back", u * hx, ceil - 2.6, 1.8, 1.2, dims, "#334155")
    elif win == "shopfront":
        for u in (-0.5, 0.5):
            _window(spec, o, "left", mid + u * (depth / 2 - 2.0), 0.4, 2.4, 2.4, dims, "#1f2937")
    door = st.get("door")
    if door == "roller":
        _door(spec, o, "back", dims, roller=True)
    elif door in ("left", "right", "front"):
        _door(spec, o, door, dims)
    _ceiling_lights(spec, o, dims, st.get("lights"))
    if style == "studio":
        _neon_infinity(spec, o, dims)
    furnish(spec, o, dims, rnd)
    return dims
