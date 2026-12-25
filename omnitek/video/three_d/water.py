"""Water places and what happens on them (owner, 2026-12-24: the "lake" was a grey floor, the race boat drove on
concrete, and the targets it was meant to be farming never reacted, so "chasing points" wasn't visible).

- build():     a real, moving water surface for an open place whose plan "ground" is water or shore
- floaters():  things resting on the water sit IN it a little and bob and rock
- wakes():     anything moving across the water leaves rings of foam behind it
- pickups():   targets, coins and rings marked "pickup" pop with their "+N" and a ding when something passes
               through them, come back a moment later, and add to their "counter" (a score that SHOWS being earned)
"""
import math
import random
import re

import bpy
from mathutils import Vector

import kit

SHORE_Y = 2.2          # a "shore" place: land in front of this (where people stand), water beyond
WATER_Z = 0.015        # the surface sits just above the land under it
WATER_COL = "#1d6fa3"
DEEP_COL = "#0c3d63"
FOAM_COL = "#e0f2fe"


def mode(spec):
    """'water', 'shore' or None for a place."""
    g = spec.get("ground")
    return g if g in ("water", "shore") and spec.get("kind") == "outdoor" else None


def build(spec, o, width, depth, front):
    """The surface: low roughness so it mirrors the sky, two layers of slowly moving ripples in its normal, deep
    and shallow colours mixed by a large noise. A shore gets a sand strip where land meets water."""
    m = mode(spec)
    if not m:
        return None
    y0 = -front if m == "water" else SHORE_Y
    pl = kit.shape("plane", (width, depth - y0, 1), f"water.{spec['id']}")
    pl.location = o + Vector((0, (y0 + depth) / 2, WATER_Z))
    mat = bpy.data.materials.new(pl.name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = kit.principled(mat)
    bsdf.inputs["Roughness"].default_value = 0.2
    try:                        # less mirror: at a low angle a golden sky turned the whole lake yellow-green
        bsdf.inputs["Specular IOR Level"].default_value = 0.12
    except KeyError:
        pass
    tc = nt.nodes.new("ShaderNodeTexCoord")
    big = nt.nodes.new("ShaderNodeTexNoise")              # patches of deeper and lighter water
    big.inputs["Scale"].default_value = 0.08
    nt.links.new(tc.outputs["Object"], big.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*kit.rgb(DEEP_COL), 1)
    ramp.color_ramp.elements[1].color = (*kit.rgb(WATER_COL), 1)
    nt.links.new(big.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bump_in = None
    for k, (scale, speed, strength) in enumerate(((1.6, 40.0, 0.22), (5.0, 18.0, 0.08))):
        nz = nt.nodes.new("ShaderNodeTexNoise")            # ripples that keep moving, never loop
        nz.noise_dimensions = "4D"
        nz.inputs["Scale"].default_value = scale
        nz.inputs["Detail"].default_value = 3.0
        nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
        drv = nz.inputs["W"].driver_add("default_value").driver
        drv.expression = f"frame / {speed} + {k * 7.3}"
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = strength
        nt.links.new(nz.outputs["Fac"], bump.inputs["Height"])
        if bump_in is not None:
            nt.links.new(bump_in.outputs["Normal"], bump.inputs["Normal"])
        bump_in = bump
    nt.links.new(bump_in.outputs["Normal"], bsdf.inputs["Normal"])
    pl.data.materials.append(mat)
    pl["water"] = True
    pl["no_outline"] = True
    if m == "shore":                                       # wet sand where the land meets the water
        sand = kit.shape("plane", (width, 1.0, 1), f"sand.{spec['id']}")
        sand.location = o + Vector((0, SHORE_Y - 0.35, WATER_Z * 0.6))
        sm = kit.material(sand.name, "#cdb88a", "matte")
        sand.data.materials.append(sm)
        sand["no_outline"] = True
    return pl


def _water_places(plan):
    return {p["id"] for p in plan.get("places", []) if mode(p)}


def _on_water(plan, place_id, xy):
    """Is this spot of that place water (not the land of a shore)?"""
    p = next((q for q in plan.get("places", []) if q["id"] == place_id), None)
    m = mode(p or {})
    return m == "water" or (m == "shore" and xy[1] > SHORE_Y - 0.1)


FLOATS = re.compile(r"boat|ship|yacht|kayak|canoe|ferry|vessel|raft|jet_?ski|tanker|buoy|float|duck|barrel|"
                    r"ball|ring|hoop|bottle|log|crate|lily|swan|surfboard|board")


def floaters(plan, reg, places):
    """Things resting on the water float: sunk a fifth of their height, bobbing and rocking gently, each at its
    own pace. It rides on the delta transform, so every move a beat keys still applies. -> how many"""
    import verbs
    n = 0
    wp = _water_places(plan)
    for o in plan.get("objects", []):
        if o.get("place") not in wp or o["id"] not in reg or o.get("parent") in reg or o.get("held_by"):
            continue
        if not o.get("pickup") and not FLOATS.search(f"{o['id']} {o.get('search', '')}".lower()):
            continue                                   # posts, arches, piers and signs stand still in the water
        e = reg[o["id"]]
        root = e["root"]
        org = places.get(o["place"])
        if org is None:
            continue
        lo, hi = verbs.bounds(e)
        if not _on_water(plan, o["place"], (lo.x - org.x, (lo.y + hi.y) / 2 - org.y)):
            continue
        if lo.z - org.z > 0.35:                            # flying over the water, not on it
            continue
        h = max(0.05, hi.z - lo.z)
        sink = 0.0 if o.get("pickup") else min(0.12 * h, 0.08)     # low in the water, hull still showing
        rr = random.Random(o["id"])
        per, ph = rr.uniform(10, 15), rr.uniform(0, 6.3)
        amp = min(0.05, 0.04 * h + 0.01)
        d = root.driver_add("delta_location", 2).driver
        d.expression = f"{-sink:.3f} + {amp:.3f} * sin(frame / {per:.2f} + {ph:.2f})"
        for axis, k in ((0, 1.3), (1, 0.8)):              # rock side to side and nose to tail, out of step
            d = root.driver_add("delta_rotation_euler", axis).driver
            d.expression = f"{0.035 / k:.3f} * sin(frame / {per * k:.2f} + {ph + axis:.2f})"
        n += 1
    return n


def _loc_at(root, f):
    """A root's own location at frame f, read off its curves (no scene update)."""
    ad = root.animation_data
    loc = Vector(root.location)
    if ad and ad.action:
        for fc in ad.action.fcurves:
            if fc.data_path == "location":
                loc[fc.array_index] = fc.evaluate(f)
    return loc


def _ring_mesh():
    me = bpy.data.meshes.get("wake.ring")
    if me:
        return me
    bpy.ops.mesh.primitive_torus_add(major_radius=1.0, minor_radius=0.05, major_segments=32, minor_segments=4)
    ob = bpy.context.object
    me = ob.data
    me.name = "wake.ring"
    mat = kit.material("wake.foam", FOAM_COL, "matte")
    kit.principled(mat).inputs["Emission Color"].default_value = (*kit.rgb(FOAM_COL), 1)
    kit.principled(mat).inputs["Emission Strength"].default_value = 0.4
    me.materials.append(mat)
    bpy.data.objects.remove(ob, do_unlink=True)
    return me


def wakes(plan, reg, places, spans, cap=180):
    """Foam rings behind anything that moves across the water: each one spreads out and sinks away, so the path
    stays visible for a moment and is gone (no transparency needed: the water hides what sinks). -> rings made"""
    import verbs
    wp = _water_places(plan)
    if not wp:
        return 0
    me = _ring_mesh()
    col = bpy.context.scene.collection
    made = 0
    for o in plan.get("objects", []):
        if o.get("place") not in wp or o["id"] not in reg or o.get("pickup") or o.get("parent") in reg:
            continue
        root = reg[o["id"]]["root"]
        span = spans.get(o["place"])
        if not span or not (root.animation_data and root.animation_data.action):
            continue
        org = places[o["place"]]
        r = verbs.radius(reg[o["id"]])
        if verbs.bounds(reg[o["id"]])[0].z - org.z > 0.35:
            continue
        last = -99
        for f in range(span[0], span[1], 2):
            p0, p1 = _loc_at(root, f - 2), _loc_at(root, f)
            v = p1 - p0
            v.z = 0
            if v.length < 0.03 or f - last < 4 or made >= cap:
                continue
            if not _on_water(plan, o["place"], (p1.x - org.x, p1.y - org.y)):
                continue
            last = f
            ring = bpy.data.objects.new(f"wake.{made}", me)
            col.objects.link(ring)
            ring["no_outline"] = True
            behind = p1 - v.normalized() * r * 0.6
            s0 = max(0.15, r * 0.45)
            ring.location = (behind.x, behind.y, org.z - 0.5)
            ring.keyframe_insert("location", frame=max(1, f - 1))
            ring.location = (behind.x, behind.y, org.z + WATER_Z + 0.02)
            ring.scale = (s0, s0, 0.5)
            ring.keyframe_insert("location", frame=f)
            ring.keyframe_insert("scale", frame=f)
            ring.location = (behind.x, behind.y, org.z - 0.08)
            ring.scale = (s0 * 3.2, s0 * 3.2, 0.5)
            ring.keyframe_insert("location", frame=f + 26)
            ring.keyframe_insert("scale", frame=f + 26)
            for fc in ring.animation_data.action.fcurves:
                if fc.data_path == "location":
                    fc.keyframe_points[0].interpolation = "CONSTANT"
                for kp in fc.keyframe_points[1:]:
                    kp.interpolation = "SINE"
                    kp.easing = "EASE_OUT"
            made += 1
    return made


def _popup(text, at, f, size, idx):
    """'+100' rising from where the pickup was, gold and glowing, gone after ~0.7 s. Named popup.* so it turns
    to face the camera with the stream digits."""
    cu = bpy.data.curves.new(f"popup.{idx}", "FONT")
    cu.body, cu.align_x, cu.align_y, cu.size = text, "CENTER", "CENTER", size
    cu.extrude = size * 0.06
    ob = bpy.data.objects.new(f"popup.{idx}", cu)
    bpy.context.scene.collection.objects.link(ob)
    mat = bpy.data.materials.get("popup.gold") or kit.material("popup.gold", "#facc15", "glow")
    cu.materials.append(mat)
    ob["no_outline"] = True
    ob.location = at
    ob.scale = (0, 0, 0)
    ob.keyframe_insert("scale", frame=max(1, f - 1))
    ob.keyframe_insert("location", frame=f)
    ob.scale = (1.2, 1.2, 1.2)
    ob.keyframe_insert("scale", frame=f + 3)
    ob.scale = (1, 1, 1)
    ob.keyframe_insert("scale", frame=f + 6)
    ob.keyframe_insert("scale", frame=f + 17)
    ob.location = at + Vector((0, 0, size * 2.6))
    ob.keyframe_insert("location", frame=f + 22)
    ob.scale = (0, 0, 0)
    ob.keyframe_insert("scale", frame=f + 22)
    return ob


def _sparks(at, f, r, idx, rr):
    """A few bright chips bursting out of a popped pickup."""
    mat = bpy.data.materials.get("popup.spark") or kit.material("popup.spark", "#fde68a", "glow")
    for k in range(6):
        sp = kit.shape("cube", (r * 0.12,) * 3, f"spark.{idx}.{k}")
        sp.data.materials.append(mat)
        sp["no_outline"] = True
        a = k / 6 * 2 * math.pi + rr.uniform(-0.3, 0.3)
        out = Vector((math.cos(a), math.sin(a), rr.uniform(0.3, 1.0))) * r * rr.uniform(1.2, 1.9)
        sp.location, sp.scale = at, (0, 0, 0)
        sp.keyframe_insert("scale", frame=max(1, f - 1))
        sp.keyframe_insert("location", frame=f)
        sp.scale = (1, 1, 1)
        sp.keyframe_insert("scale", frame=f + 1)
        sp.location = at + out
        sp.rotation_euler = (rr.uniform(0, 6), rr.uniform(0, 6), 0)
        sp.keyframe_insert("location", frame=f + 10)
        sp.keyframe_insert("rotation_euler", frame=f + 10)
        sp.scale = (0, 0, 0)
        sp.keyframe_insert("scale", frame=f + 11)


def _count_on(entry, pops, step):
    """The counter's number goes up by `step` at each pop: a new copy of its text pops in, the old one out."""
    import verbs
    texts = [o for o in entry["parts"] if o.type == "FONT" and re.search(r"\d", o.data.body)]
    if not texts or not pops:
        return 0
    cur = texts[0]
    m = re.search(r"[\d,]+", cur.data.body)
    val = int(m.group().replace(",", "")) if m else 0
    sc0 = tuple(cur.scale)
    every = max(1, len(pops) // 24)                      # at most ~24 swaps: big runs count in bigger jumps
    changed = 0
    for k, f in enumerate(pops):
        val += step
        if (k + 1) % every and k != len(pops) - 1:
            continue
        body = re.sub(r"[\d,]+", f"{val:,}" if "," in (m.group() if m else "") or val >= 10000 else str(val),
                      cur.data.body, count=1) if m else str(val)
        nxt = cur.copy()
        nxt.data = cur.data.copy()
        nxt.data.body = body
        nxt.animation_data_clear()
        for c in cur.users_collection:
            c.objects.link(nxt)
        entry["parts"].append(nxt)
        g = f + 3
        verbs.key(nxt, "scale", 1, (0, 0, 0))
        verbs.key(nxt, "scale", g - 1, (0, 0, 0))
        verbs.key(nxt, "scale", g + 2, tuple(v * 1.3 for v in sc0))
        verbs.key(nxt, "scale", g + 5, sc0)
        verbs.key(cur, "scale", g - 1, sc0)
        verbs.key(cur, "scale", g, (0, 0, 0))
        cur = nxt
        changed += 1
    return changed


def pickups(plan, reg, places, spans, cues, respawn=18, cap=40):
    """Targets that react: whatever passes through a pickup (a boat looping through rings, a runner grabbing
    coins) makes it pop with its text and a ding; it comes back `respawn` frames later. Each pop adds to the
    pickup's counter. -> pops made"""
    import verbs
    sc = bpy.context.scene
    items = [o for o in plan.get("objects", []) if o.get("pickup") and o["id"] in reg]
    if not items:
        return 0
    pops_total, counts = 0, {}
    for pid in {o.get("place") for o in items}:
        span = spans.get(pid)
        if not span:
            continue
        here = [o for o in items if o.get("place") == pid]
        skip = {o["id"] for o in here} | {o.get("counter") for o in here}
        movers = [m for m in [o["id"] for o in plan.get("objects", []) if o.get("place") == pid] +
                  [c["id"] for c in plan.get("cast", []) if c.get("place") == pid]
                  if m in reg and m not in skip]
        sc.frame_set(span[0])
        geo = {}
        for i in [o["id"] for o in here] + movers:
            e = reg[i]
            root = e["root"]
            geo[i] = (verbs.center(e) - root.matrix_world.translation, verbs.radius(e))
        ready = {o["id"]: span[0] for o in here}
        for f in range(span[0], span[1], 2):
            sc.frame_set(f)
            mpos = {m: reg[m]["root"].matrix_world.translation + geo[m][0] for m in movers}
            for o in here:
                if f < ready[o["id"]] or pops_total >= cap:
                    continue
                root = reg[o["id"]]["root"]
                pc = root.matrix_world.translation + geo[o["id"]][0]
                rp = geo[o["id"]][1]
                hit = next((m for m in movers if (mpos[m] - pc).length < rp + geo[m][1] * 0.55), None)
                if not hit:
                    continue
                s = Vector(root.scale)
                verbs.key(root, "scale", f, tuple(s))
                verbs.key(root, "scale", f + 3, tuple(s * 1.35))
                verbs.key(root, "scale", f + 6, (0, 0, 0))
                verbs.key(root, "scale", f + 6 + respawn, (0, 0, 0))
                verbs.key(root, "scale", f + 12 + respawn, tuple(s * 1.15))
                verbs.key(root, "scale", f + 15 + respawn, tuple(s))
                _popup(o["pickup"], pc + Vector((0, 0, rp)), f, max(0.25, rp * 0.7), pops_total)
                _sparks(pc, f, rp, pops_total, random.Random(f"{o['id']}{f}"))
                cues.append((f, {"kind": "ding", "seed": f * 7 % 100000}))
                if o.get("counter") in reg:
                    m_ = re.search(r"\d+", o["pickup"])
                    counts.setdefault(o["counter"], []).append((f, int(m_.group()) if m_ else 1))
                ready[o["id"]] = f + 16 + respawn
                pops_total += 1
    for cid in {o.get("counter") for o in items if o.get("counter") in reg}:
        for ob in reg[cid]["parts"]:                   # a score riding on a boat turns to the camera to be read
            if ob.type == "FONT":
                ob["face_camera"] = True
    for cid, pops in counts.items():
        pops.sort()
        step = pops[0][1]
        print("COUNTER", cid, _count_on(reg[cid], [f for f, _ in pops], step), "changes")
    return pops_total
