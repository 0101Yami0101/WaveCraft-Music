"""The look of a film (brainstorm F, owner 2026-12-23): a colour grade from the film's mood, each place's time of day
and weather, and light beams with floating dust through windows. All cheap: the grade is a few compositor nodes,
rain and snow are one mesh each falling on a loop, beams are two soft see-through planes.

Nothing here is a fixed stamp (GOLDEN LINE): the grade comes from the film's own mood, time and weather from each
place, and the beams only where a room has windows and daylight."""
import math
import random

import bpy
from mathutils import Vector

from kit import material, principled, rgb, shape

MOODS = ("hopeful", "scary", "funny", "serious", "mysterious", "epic", "calm")
TIMES = ("day", "golden", "dusk", "night", "overcast")
WEATHERS = ("clear", "rain", "snow", "fog")

# mood -> (lift, gamma, gain, saturation, vignette strength)
GRADES = {
    "hopeful": ((1.0, 1.0, 1.01), (1.0, 1.0, 0.99), (1.06, 1.03, 0.95), 1.10, 0.25),
    "scary": ((0.97, 1.0, 1.04), (0.98, 1.0, 1.03), (0.93, 1.0, 1.07), 0.82, 0.55),
    "funny": ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0), (1.04, 1.03, 1.0), 1.22, 0.15),
    "serious": ((0.99, 1.0, 1.02), (0.97, 0.98, 1.0), (1.0, 1.0, 1.02), 0.90, 0.35),
    "mysterious": ((1.02, 0.98, 1.05), (0.98, 0.97, 1.02), (0.98, 0.98, 1.04), 0.88, 0.5),
    "epic": ((0.97, 1.0, 1.04), (1.0, 1.0, 1.0), (1.08, 1.02, 0.94), 1.12, 0.4),
    "calm": ((1.0, 1.0, 1.0), (1.0, 1.0, 1.0), (1.02, 1.01, 0.99), 0.96, 0.2),
}
MOOD_WORDS = {"scary": r"scar|dark|danger|threat|creep|fear|horror|doom|warn",
              "funny": r"funny|silly|absurd|joke|comic|playful|ridiculous|goofy",
              "hopeful": r"hope|bright|good news|win|future|better|solv|cure",
              "mysterious": r"myster|secret|strange|weird|unknown|hidden|puzzl",
              "epic": r"epic|huge|massive|giant|grand|race|battle|power",
              "calm": r"calm|gentle|quiet|peace|slow",
              "serious": r"serious|grim|cost|risk|problem|crisis"}

# time of day -> (key light tint, sky colour, light strength)
TIME_LOOK = {"golden": ("#ffb066", "#e9925a", 1.0), "dusk": ("#ff8a65", "#4c3a6e", 0.7),
             "night": ("#8fb3ff", "#060a1a", 0.42), "overcast": ("#dfe6ee", "#8c97a4", 0.8)}


def mood_of(plan):
    """The film's mood: what it says, else the one its lines' feels point to most, else 'funny' (the channel)."""
    import re
    m = plan.get("mood")
    if m in MOODS:
        return m
    text = " ".join(str(s.get("feel", "")) for s in plan.get("sentences", [])).lower()
    best, hits = "funny", 0
    for mood, words in MOOD_WORDS.items():
        n = len(re.findall(words, text))
        if n > hits:
            best, hits = mood, n
    return best


def apply_time(spec):
    """Re-tints a place for its time of day and weather before it is built. -> light strength factor."""
    if spec.get("kind") == "space":
        return 1.0
    t = spec.get("time")
    k = 1.0
    if t == "day" and spec.get("kind") == "room":            # a room by day: its windows show a day sky
        spec["sky"] = "#7fb2e6"
    if t in TIME_LOOK:
        tint, sky, k = TIME_LOOK[t]
        if spec.get("kind") != "room":
            spec["light"] = tint
        else:      # a room at night has its lights ON: only its windows go dark (owner, 2026-12-24: "Why is it so
            k = max(k, 0.95)                     # dark?" - a night office was lit at 42% and read as black)
        spec["sky"] = sky
    w = spec.get("weather")
    if w in ("rain", "fog"):
        spec["sky"] = _mix(spec.get("sky", "#0b1020"), "#7d8794", 0.45)
        k *= 0.8
    if w == "fog":
        spec["fog"] = max(float(spec.get("fog", 0.4)), 0.85)
    if w == "snow":
        spec["sky"] = _mix(spec.get("sky", "#0b1020"), "#c9d3de", 0.35)
    return k


def _mix(a, b, t):
    ca, cb = rgb(a), rgb(b)
    c = [((1 - t) * x ** (1 / 2.2) + t * y ** (1 / 2.2)) for x, y in zip(ca, cb)]
    return "#" + "".join(f"{max(0, min(255, round(v * 255))):02x}" for v in c)


def weather(spec, o, seed=0):
    """Rain or snow over an open place: one mesh of drops falling on an endless loop (an F-curve Cycles modifier),
    so it costs one object whatever its length. Rain also makes the ground wet (glossy)."""
    w = spec.get("weather")
    if w not in ("rain", "snow") or spec.get("kind") in ("room", "inside", "space"):
        return None
    import bmesh
    rr = random.Random(f"{spec['id']}|{seed}")
    H, W, D = 9.0, 26.0, 16.0
    bm = bmesh.new()
    n = 700 if w == "rain" else 420
    for _ in range(n):
        x, y, z = rr.uniform(-W / 2, W / 2), rr.uniform(-6, D - 6), rr.uniform(0, H)
        for dz in (0.0, H):                               # two stacked copies: the loop never shows a seam
            if w == "rain":
                sx, sy, sz = 0.012, 0.012, rr.uniform(0.25, 0.45)
            else:
                sx = sy = sz = rr.uniform(0.025, 0.05)
            mat = __import__("mathutils").Matrix.Translation((x, y, z + dz)) @ \
                __import__("mathutils").Matrix.Diagonal((sx, sy, sz, 1))
            bmesh.ops.create_cube(bm, size=1.0, matrix=mat)
    me = bpy.data.meshes.new(f"weather.{spec['id']}")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(me.name, me)
    bpy.context.collection.objects.link(ob)
    ob.location = o + Vector((0, 0, 0))
    m = material(me.name, "#dbe4ee" if w == "rain" else "#ffffff", "glow")
    principled(m).inputs["Emission Strength"].default_value = 0.35 if w == "rain" else 0.8
    try:
        principled(m).inputs["Alpha"].default_value = 0.45 if w == "rain" else 0.9
        m.blend_method = "BLEND"
    except Exception:
        pass
    me.materials.append(m)
    try:
        ob.visible_shadow = False
    except Exception:
        pass
    fall = 24 if w == "rain" else 260                     # frames to fall one layer
    ob.location.z = 0.0
    ob.keyframe_insert("location", index=2, frame=1)
    ob.location.z = -H
    ob.keyframe_insert("location", index=2, frame=1 + fall)
    fc = ob.animation_data.action.fcurves.find("location", index=2)
    for kp in fc.keyframe_points:
        kp.interpolation = "LINEAR"
    fc.modifiers.new("CYCLES")
    if w == "snow":                                       # a lazy sideways drift
        ob.keyframe_insert("location", index=0, frame=1)
        fx = ob.animation_data.action.fcurves.find("location", index=0)
        nm = fx.modifiers.new("NOISE")
        nm.scale, nm.strength = 120, 0.8
    ob.location = o
    if w == "rain":                                       # the ground goes wet and glossy
        fl = bpy.data.objects.get(f"floor.{spec['id']}")
        for mat in (fl.data.materials if fl else []):
            p = principled(mat)
            if p:
                p.inputs["Roughness"].default_value = 0.18
    return ob.name


def beam(spec, o, c, n, w, h, seed=0):
    """Sunlight through a window: two soft crossed planes slanting down into the room that fade along their length,
    with dust drifting in them. Only by day (not at night or dusk), at most two per room."""
    if spec.get("time") in ("night", "dusk") or spec.get("weather") in ("rain", "fog"):
        return False
    r, g, b = rgb(spec.get("sky", "#0b1020"))
    if 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.12:          # a night view through the window: no sunbeams
        return False
    cnt = spec.setdefault("_beams", 0)
    if cnt >= 2:
        return False
    spec["_beams"] = cnt + 1
    rr = random.Random(f"{spec['id']}|{seed}|{cnt}")
    col = spec.get("light", "#ffe2c0") if spec.get("time") != "golden" else "#ffb066"
    length = 5.5
    down = math.radians(rr.uniform(28, 40))
    d = Vector((n.x * math.cos(down), n.y * math.cos(down), -math.sin(down))).normalized()
    m = bpy.data.materials.new(f"beam.{spec['id']}")
    m.use_nodes = True
    nt = m.node_tree
    for nd in list(nt.nodes):
        if nd.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(nd)
    out = next(nd for nd in nt.nodes if nd.type == "OUTPUT_MATERIAL")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    edge = nt.nodes.new("ShaderNodeMath")                    # soft sides: 1 - |2x - 1|
    edge.operation = "PINGPONG"
    edge.inputs[1].default_value = 0.5
    nt.links.new(sep.outputs["X"], edge.inputs[0])
    fade = nt.nodes.new("ShaderNodeMath")                    # fades along its length
    fade.operation = "SUBTRACT"
    fade.inputs[0].default_value = 1.0
    nt.links.new(sep.outputs["Y"], fade.inputs[1])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(edge.outputs[0], mul.inputs[0])
    nt.links.new(fade.outputs[0], mul.inputs[1])
    amt = nt.nodes.new("ShaderNodeMath")
    amt.operation = "MULTIPLY"
    amt.inputs[1].default_value = 0.8
    nt.links.new(mul.outputs[0], amt.inputs[0])
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*rgb(col), 1)
    em.inputs["Strength"].default_value = 1.2
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(amt.outputs[0], mix.inputs[0])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    try:
        m.blend_method, m.shadow_method = "BLEND", "NONE"
    except Exception:
        pass
    start = o + c
    for k, roll in enumerate((0.0, math.pi / 2)):
        p = shape("plane", (w * 0.9, length, 1), f"beam.{spec['id']}")
        p.location = start + d * (length / 2)
        p.rotation_mode = "QUATERNION"
        q = Vector((0, 1, 0)).rotation_difference(d)        # its length runs along the light
        from mathutils import Quaternion
        p.rotation_quaternion = q @ Quaternion((0, 1, 0), roll)
        p.data.materials.append(m)
        try:
            p.visible_shadow = False
        except Exception:
            pass
    dust(spec, start + d * (length * 0.45), length * 0.8, col, rr)
    return True


def dust(spec, centre, size, col, rr):
    """A few dozen motes catching the light, drifting slowly (one mesh, noise-driven)."""
    import bmesh
    from mathutils import Matrix
    bm = bmesh.new()
    for _ in range(40):
        p = Vector((rr.uniform(-1, 1), rr.uniform(-1, 1), rr.uniform(-1, 1))) * size * 0.35
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=rr.uniform(0.006, 0.014), matrix=Matrix.Translation(p))
    me = bpy.data.meshes.new(f"dust.{spec['id']}")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(me.name, me)
    bpy.context.collection.objects.link(ob)
    ob.location = centre
    m = material(me.name, col, "glow")
    principled(m).inputs["Emission Strength"].default_value = 3.0
    me.materials.append(m)
    try:
        ob.visible_shadow = False
    except Exception:
        pass
    for i in range(3):
        ob.keyframe_insert("location", index=i, frame=1)
        fc = ob.animation_data.action.fcurves.find("location", index=i)
        nm = fc.modifiers.new("NOISE")
        nm.scale, nm.strength, nm.phase = 160 + 40 * i, 0.35, rr.uniform(0, 50)


def exposure(scene, plan, sentences):
    """Bright rooms are brought down a little (2026-12-23: a white lab by day washed everything out, and a pink
    stream vanished in it): each shot's exposure from how light its place's walls are. -> keys made"""
    try:
        import rooms
        styles = rooms.STYLES
    except Exception:
        styles = {}
    places = {p["id"]: p for p in plan.get("places", [])}
    vs = scene.view_settings
    n = 0
    for s in sentences:
        p = places.get(s.get("place")) or {}
        wall = (styles.get(p.get("style") or "") or {}).get("wall", (None, p.get("wall", "#2e3440")))[1] \
            or p.get("wall", "#2e3440")
        r_, g_, b_ = rgb(wall)
        lum = 0.2126 * r_ + 0.7152 * g_ + 0.0722 * b_
        day = p.get("time") in (None, "day", "golden", "overcast")
        ev = (-0.5 if lum > 0.6 else -0.25 if lum > 0.4 else 0.0) if day else 0.0
        if lum < 0.05 and p.get("kind") in ("room", "inside"):   # dark walls soak up the light: lift the shot so
            ev += 0.35                                            # what's in it reads on a phone (2026-12-24)
        vs.exposure = ev
        vs.keyframe_insert("exposure", frame=max(1, s["start"] + 1))
        n += 1
    if scene.animation_data and scene.animation_data.action:
        for fc in scene.animation_data.action.fcurves:
            if fc.data_path.endswith("exposure"):
                for kp in fc.keyframe_points:
                    kp.interpolation = "CONSTANT"
    return n


def grade(scene, mood):
    """The film's colour grade in the compositor: lift / gamma / gain, saturation and a soft vignette, from its
    mood. Goes last, just before the output."""
    lift, gamma, gain, sat, vig = GRADES.get(mood, GRADES["funny"])
    scene.use_nodes = True
    nt = scene.node_tree
    comp = next((n for n in nt.nodes if n.type == "COMPOSITE"), None)
    rl = next((n for n in nt.nodes if n.type == "R_LAYERS"), None)
    if comp is None or rl is None:
        return None
    src = comp.inputs["Image"].links[0].from_socket if comp.inputs["Image"].links else rl.outputs["Image"]
    cb = nt.nodes.new("CompositorNodeColorBalance")
    cb.correction_method = "LIFT_GAMMA_GAIN"
    for prop, v in (("lift", lift), ("gamma", gamma), ("gain", gain)):
        try:
            setattr(cb, prop, v)
        except Exception:
            setattr(cb, prop, (*v, 1.0))
    hs = nt.nodes.new("CompositorNodeHueSat")
    try:
        hs.inputs["Saturation"].default_value = sat
    except Exception:
        hs.color_saturation = sat
    nt.links.new(src, cb.inputs["Image"])
    nt.links.new(cb.outputs["Image"], hs.inputs["Image"])
    last = hs.outputs["Image"]
    if vig > 0.01:                                          # darker corners pull the eye to the middle
        # the mask must be drawn at the frame's own size: with nothing plugged in it came out as a hard pale disc
        # in the middle of every shot (owner saw it on the lake, 2026-12-24). A zeroed copy of the frame sets the size.
        zero = nt.nodes.new("CompositorNodeMath")
        zero.operation = "MULTIPLY"
        zero.inputs[1].default_value = 0.0
        nt.links.new(last, zero.inputs[0])
        el = nt.nodes.new("CompositorNodeEllipseMask")
        r_ = bpy.context.scene.render                     # both sizes count in frame WIDTHS: a portrait frame's
        el.width, el.height = 1.25, 1.1 * r_.resolution_y / max(1, r_.resolution_x)    # oval was a circle
        nt.links.new(zero.outputs[0], el.inputs["Mask"])
        bl = nt.nodes.new("CompositorNodeBlur")            # a wide, soft falloff in pixels (the relative blur left
        px = int(r_.resolution_x * r_.resolution_percentage / 100 * 0.45)     # a visible arc in a plain sky)
        bl.use_relative, bl.size_x, bl.size_y = False, px, px
        bl.filter_type = "GAUSS"
        nt.links.new(el.outputs["Mask"], bl.inputs["Image"])
        mx = nt.nodes.new("CompositorNodeMixRGB")
        mx.blend_type = "MULTIPLY"
        mx.inputs[0].default_value = vig
        nt.links.new(last, mx.inputs[1])
        nt.links.new(bl.outputs["Image"], mx.inputs[2])
        last = mx.outputs["Image"]
    nt.links.new(last, comp.inputs["Image"])
    return mood
