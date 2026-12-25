"""Actions: every verb a plan can use, for objects and characters, plus effects (sparks, smoke, packets, rings,
wires, labels). Each verb keys the animation for one beat and returns sound cues [(frame, sound)].

General by design: verbs read sizes and positions from the scene itself, never from what a thing 'is'."""
import math
import random
import re

import bpy
from mathutils import Matrix, Quaternion, Vector

import rig
from kit import material, principled, rgb, shape

FLOOR = 0.0
ENTRY = {"appear", "drop_in", "slide_in", "rise_up", "assemble", "fade_in", "grow_in"}
_rnd = random.Random(7)


# --- scene queries ------------------------------------------------------------------------------------------------
def _frame(f):
    bpy.context.scene.frame_set(int(f))


def _corners(o, ev, mw):
    """World points that bound one object. Curves (tubes, wires) and text report a default 2 m box in Blender, so
    they are measured from their own points instead."""
    if o.type == "CURVE":
        pad = o.data.bevel_depth + o.data.extrude
        pts = [Vector(p.co[:3]) for sp in o.data.splines for p in (sp.bezier_points if sp.type == "BEZIER" else sp.points)]
        return [mw @ (q + Vector((dx, dy, dz))) for q in pts for dx in (-pad, pad) for dy in (-pad, pad)
                for dz in (-pad, pad)] if pts else []
    if o.type == "FONT":
        me = ev.to_mesh()
        out = [mw @ v.co for v in me.vertices]
        ev.to_mesh_clear()
        return out
    return [mw @ Vector(c) for c in ev.bound_box]


def bounds(entry, f=None, framing=False):
    """World bbox (lo, hi) of an actor's visible parts at frame f. framing: what the camera frames, so a thing's
    thin cables, power lines and wires don't count when it has a body (a pylon's 9 m of line made every shot of it
    far too wide, 2026-12-18); collisions still count them."""
    if f is not None:
        _frame(f)
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    dg = bpy.context.evaluated_depsgraph_get()
    parts = entry["parts"]
    if framing:
        body = [o for o in parts if o.type != "CURVE"]
        parts = body or parts
    for o in parts:
        ev = o.evaluated_get(dg)
        mw = ev.matrix_world
        if mw.to_scale().length < 1e-3:
            continue
        for w in _corners(o, ev, mw):
            lo, hi = Vector(map(min, lo, w)), Vector(map(max, hi, w))
    if lo.x > hi.x:
        p = entry["root"].matrix_world.translation
        return p - Vector((0.05,) * 3), p + Vector((0.05,) * 3)
    return lo, hi


def center(entry, f=None):
    lo, hi = bounds(entry, f)
    return (lo + hi) / 2


def radius(entry, f=None):
    lo, hi = bounds(entry, f)
    return max(0.05, (hi - lo).length / 2)


# --- collisions: things touch, they never pass through each other -----------------------------------------------
def half_along(entry, d, f=None):
    """Half the thing's footprint along the flat direction d (its box, seen from that side)."""
    lo, hi = bounds(entry, f)
    d = Vector((d.x, d.y, 0))
    d = d.normalized() if d.length > 1e-6 else Vector((1, 0, 0))
    return abs(d.x) * (hi.x - lo.x) / 2 + abs(d.y) * (hi.y - lo.y) / 2


def obstacles(reg, f, skip=(), z_band=(0.05, 1.6)):
    """Standing things a walker must go round at frame f: [(centre xy, radius)] (visible, on the ground)."""
    out = []
    _frame(f)
    for k, e in reg.items():
        if k in skip or e.get("kind") != "object":
            continue
        lo, hi = bounds(e)
        if (hi - lo).length < 0.06 or hi.z < z_band[0] or lo.z > z_band[1]:
            continue                                   # hidden, flat on the floor, or overhead
        disc = (Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 0)), max(hi.x - lo.x, hi.y - lo.y) / 2)
        out += [d for piece in _open_footprint(e, z_band, disc) for d in _long_discs(piece, lo, hi)]
    return out


def _long_discs(piece, lo, hi):
    """A long thing (a 1.3 x 0.7 m table, a counter, a bench) is a row of discs along its length, not one disc as
    wide as it is long: as one 0.65 m disc it kept anyone 30 cm short of the table's front edge, so a robot
    couldn't reach the laptop on it (2026-12-24). Only for the whole thing's own disc; posts stay as they are."""
    c, r = piece
    hx, hy = (hi.x - lo.x) / 2, (hi.y - lo.y) / 2
    if abs(r - max(hx, hy)) > 1e-3 or min(hx, hy) <= 0 or max(hx, hy) < 1.3 * min(hx, hy):
        return [piece]
    short = min(hx, hy)
    n = max(2, math.ceil(max(hx, hy) / short))
    axis = Vector((1, 0, 0)) if hx >= hy else Vector((0, 1, 0))
    span = max(hx, hy) - short
    return [(c + axis * (-span + 2 * span * k / (n - 1)), short * 1.05) for k in range(n)]


def _open_footprint(e, z_band, disc):
    """What of a thing blocks the way at walking height: one disc for a solid thing, but a thing with an opening
    (an arch, a gate, a goal, a doorway frame: its middle is clear at that height) is only its posts. The rival
    boats went round a finish arch instead of through it, because it counted as one solid 3.4 m disc (2026-12-24).
    -> [(centre, radius)]"""
    if disc[1] < 0.8 or len(e["parts"]) < 2:
        return [disc]
    dg = bpy.context.evaluated_depsgraph_get()
    pieces = []
    for o in e["parts"]:
        if o.type not in ("MESH", "CURVE", "FONT"):
            continue
        ev = o.evaluated_get(dg)
        mw = ev.matrix_world
        if mw.to_scale().length < 1e-3:
            continue
        ws = list(_corners(o, ev, mw))
        zl, zh = min(w.z for w in ws), max(w.z for w in ws)
        if zh < z_band[0] or zl > z_band[1]:
            continue                                   # lies flat on the floor, or hangs overhead
        xl, xh = min(w.x for w in ws), max(w.x for w in ws)
        yl, yh = min(w.y for w in ws), max(w.y for w in ws)
        pieces.append((xl, xh, yl, yh))
    if not pieces:
        return []
    c = disc[0]
    # the middle is open when no piece at walking height covers the thing's centre (with a hand's width spare)
    if any(xl - 0.1 < c.x < xh + 0.1 and yl - 0.1 < c.y < yh + 0.1 for xl, xh, yl, yh in pieces):
        return [disc]
    return [(Vector(((xl + xh) / 2, (yl + yh) / 2, 0)), max(xh - xl, yh - yl) / 2) for xl, xh, yl, yh in pieces]


def route(reg, me, start, dest, f, skip=()):
    """Waypoints from start to dest that go round whatever stands in the way (and a dest moved out of anything it
    landed inside). -> (dest, [waypoints])"""
    pad = 0.35
    obs = obstacles(reg, f, skip=set(skip) | {me})
    start, dest = Vector((start.x, start.y, 0)), Vector((dest.x, dest.y, 0))
    for c, r in obs:                                   # never end up standing inside something
        v = dest - c
        if v.length < r + pad:
            dest = c + (v.normalized() if v.length > 1e-3 else (start - c).normalized()) * (r + pad + 0.05)
    way, here = [], start
    for _ in range(4):
        seg = dest - here
        L = seg.length
        if L < 1e-3:
            break
        u = seg / L
        hit = None
        for c, r in obs:
            t = (c - here).dot(u)
            if 0.05 < t < L - 0.05:
                near = here + u * t
                if (near - c).length < r + pad and (here - c).length > r + pad * 0.5:
                    if hit is None or t < hit[0]:
                        hit = (t, c, r, near)
        if not hit:
            break
        _, c, r, near = hit
        side = near - c
        if side.length < 1e-3:
            side = Vector((-u.y, u.x, 0))
        wp = c + side.normalized() * (r + pad + 0.1)
        way.append(wp)
        here = wp
    return dest, way


def to_local(root, world):
    return root.parent.matrix_world.inverted_safe() @ world if root.parent else world


PUSH_REACH = 0.42        # a pusher's body stands this far out from the face it pushes (arms out, hands on it)
KICK_REACH = 0.55        # a kicker stands a leg's length out from the face it kicks
ROOM_HALF = 8.2          # a room's walls stand 9 m out (kit.build_place): flung things stop short of them


def _square(dirv):
    """A flat direction snapped square on to one face: along x (side-on to the camera) unless clearly front/back."""
    if abs(dirv.x) >= abs(dirv.y) * 0.5 or dirv.length < 1e-3:
        return Vector((1 if dirv.x >= 0 else -1, 0, 0))
    return Vector((0, 1 if dirv.y >= 0 else -1, 0))


def _keys_mode(o, path, f_a, f_b, mode):
    ad = o.animation_data
    if ad and ad.action:
        for fc in ad.action.fcurves:
            if fc.data_path == path:
                for kp in fc.keyframe_points:
                    if f_a - 0.5 <= kp.co.x <= f_b + 0.5:
                        kp.interpolation = mode


def _room_at(x):
    """Is the place at world x walled (a room)? -> (walled, its x origin, how far things go to the side walls, how far
    back to the back wall): a styled room's own walls (rooms.py), else the old 9 m hall's."""
    import kit
    gap = kit.PLACE_GAP
    ox = round(x / gap) * gap
    walls = [o for o in bpy.data.objects if o.name.startswith("wall.") and abs(o.location.x - ox) < gap / 2]
    lim = next((list(o["room_lim"]) for o in walls if "room_lim" in o), [ROOM_HALF, ROOM_HALF])
    return bool(walls), ox, lim[0], lim[1]


def clearance(reg, te, dirv, f, me=None, cap=6.0):
    """How far a thing can travel along the flat direction dirv before it meets something or a room wall (m)."""
    lo, hi = bounds(te, f)
    c0 = (lo + hi) / 2
    flat0 = Vector((c0.x, c0.y, 0))
    half = half_along(te, dirv, f)
    best = cap
    me_ids = {k for k, v in reg.items() if v is te or (me is not None and v is me)}
    for c, r in obstacles(reg, f, skip=me_ids, z_band=(0.05, 3.0)):
        t = (c - flat0).dot(dirv)
        if t > 0 and ((flat0 + dirv * t) - c).length < r + half * 0.8:
            best = min(best, t - r - half - 0.05)
    walled, ox, side_lim, back_lim = _room_at(c0.x)
    if walled:
        if dirv.x > 0.5:
            best = min(best, ox + side_lim - half - c0.x)
        elif dirv.x < -0.5:
            best = min(best, c0.x - (ox - side_lim + half))
        elif dirv.y > 0.5:
            best = min(best, back_lim - half - c0.y)
    return max(0.0, best)


def open_side(reg, te, kicker, f, want):
    """The direction to send a thing (a kick): of sideways (left/right, as the camera sees it) and away from the
    camera, the one with the most clear floor (so it really flies, never straight into the counter beside it),
    preferring sideways (it flies across the frame, the most readable kick), then away from the kicker. Never
    toward the camera."""
    tc = center(te, f)
    away = _square(Vector((tc.x - kicker["root"].location.x, tc.y - kicker["root"].location.y, 0)))
    best, best_d = (away if away.y > -0.5 else Vector((0, 1, 0))), -1.0
    for d in (away, Vector((-away.x, -away.y, 0)), Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0))):
        room = clearance(reg, te, d, f, me=kicker)
        if clearance(reg, te, Vector((-d.x, -d.y, 0)), f, me=kicker) < KICK_REACH + 0.35:
            continue                                     # no room for the kicker to stand on the far face
        # sideways across the frame wins whenever there's room to fly at all (2026-12-23: kicked away from the
        # camera, the kicker stood between the lens and the fridge, back to us); with real physics a wall on that
        # side is fine: it slams into it and bounces
        score = min(room, want) + (2.0 if abs(d.x) > 0.9 and room > 1.5 else 0.0) + (0.3 if d == away else 0.0)
        if d.y < -0.5:                                   # never kicked into the lens
            continue
        if score > best_d:
            best, best_d = d, score
    return best


PHYSICS = True              # real rigid-body flights (physics.py); False: the keyed arcs below


def _physics_fling(reg, te, dirv, want, f, frames, me, out, energy, walled, ox, side_lim, back_lim, launch=None):
    """The flight simulated for real (physics.py): pushed off, it tumbles, bounces off the floor, the walls and what
    stands near it, and lands however it lands. Written onto the thing as keys. -> (land frame, point) or None."""
    import physics
    root = te["root"]
    _frame(f)
    lo, hi = bounds(te, f)
    c0 = (lo + hi) / 2
    size = hi - lo
    tr = Traits(te, f, "fling")
    mine = {k for k, v in reg.items() if v is te or (me is not None and v is me)}
    obstacles = []
    for k, v in reg.items():
        if k in mine or v.get("kind") != "object" or v.get("far"):
            continue
        a, z = bounds(v, f)
        mid = (a + z) / 2
        if (Vector((mid.x - c0.x, mid.y - c0.y, 0))).length > 9 or (z - a).length < 0.05 or z.z < 0.03:
            continue
        obstacles.append(((max(0.05, z.x - a.x), max(0.05, z.y - a.y), max(0.05, z.z - a.z)), Matrix.Translation(mid)))
    walls, gone = [], None
    if walled and not out:          # the room's walls: it bounces off them (a hurl goes out through them instead)
        for x in (ox - side_lim - 0.8 - 0.2, ox + side_lim + 0.8 + 0.2):
            walls.append(((0.4, 60, 12), Matrix.Translation(Vector((x, 0, 6)))))
        walls.append(((60, 0.4, 12), Matrix.Translation(Vector((ox, back_lim + 0.8 + 0.2, 6)))))
    if out:
        if walled:
            gone = lambda p: abs(p.x - ox) > side_lim + 0.6 or p.y > back_lim + 0.6
        else:
            gone = lambda p: (Vector((p.x - c0.x, p.y - c0.y, 0))).length > 7.0
    launch = launch or physics.launch_for(dirv, want, energy, tr.rnd)
    mats = physics.simulate({"center": c0, "size": tuple(size), "mass": tr.mass, "kind": tr.kind, "bounce": tr.bounce},
                            launch, frames, FLOOR, walls=walls, obstacles=obstacles[:24], gone=gone)
    if not mats or len(mats) < 6:
        return None
    r0 = root.matrix_world.copy()
    inv0 = Matrix.Translation(c0).inverted()
    key(root, "location", f)
    key(root, "rotation_euler", f)
    prev = root.rotation_euler.copy()
    last = f
    for i, m in enumerate(mats):
        fr = f + 2 + i
        if i % 2 and i != len(mats) - 1:
            continue
        root.matrix_world = m @ inv0 @ r0
        root.rotation_euler = root.matrix_world.to_euler("XYZ", prev)
        prev = root.rotation_euler.copy()
        root.keyframe_insert("location", frame=fr)
        root.keyframe_insert("rotation_euler", frame=fr)
        last = fr
    _keys_mode(root, "location", f, last, "LINEAR")
    _keys_mode(root, "rotation_euler", f, last, "LINEAR")
    if out:
        at = (last, mats[-1].translation.copy())
        print(f"PHYSICS {root.name}: thrown out, gone after {len(mats)} frames at {tuple(round(v, 2) for v in at[1])}")
        sparks(at[1], at[0], color="#e5f4ff", n=22, size=0.6)
        ring(at[1], at[0], 1.0, color="#dbeafe")
        impact_star(at[1], at[0], 0.9)
        key(root, "scale", at[0])
        key(root, "scale", at[0] + 1, (0, 0, 0))
        _keys_mode(root, "scale", at[0], at[0] + 1, "CONSTANT")
        return at
    i_land = physics.landing(mats, FLOOR, size.z / 2)
    land, end = f + 2 + i_land, mats[i_land].translation.copy()
    floor_pt = Vector((end.x, end.y, FLOOR))
    smoke(floor_pt, land, n=5, size=max(0.3, size.length * 0.2), color="#a8a29e", dur=30, rise=False)
    ring(floor_pt + Vector((0, 0, 0.03)), land, max(0.5, size.length * 0.35), color="#e7e5e4")
    if energy >= 0.5:
        impact_star(floor_pt + Vector((0, 0, size.z * 0.4)), land, min(1.0, size.length * 0.4))
    squash_stretch(root, f, land, 0.5 + 0.5 * energy)
    try:
        speed_lines(lambda ff: mats[max(0, min(len(mats) - 1, ff - f - 2))].translation.copy(), f + 3, land - 1)
    except Exception:
        pass
    print(f"PHYSICS {root.name}: flew {len(mats)} frames, landed f{land} at {tuple(round(v, 2) for v in end)}")
    return land, end


def _physics_topple(reg, e, b, f0, n, cues):
    """Knocked over for real: a nudge at its top toward the side with room, then it falls, rolls and settles however it
    does. -> True when the simulation ran."""
    try:
        c0 = center(e, f0)
        walled, ox, sl, bl = _room_at(c0.x)
        tr = Traits(e, f0, "topple")
        en = float(b.get("energy", 0.6))
        lo, hi = bounds(e, f0)
        # it tips over its thin side (a banner gate falls backward, a bookcase forward or back): the way with room
        # first, away from the camera when both have it; only a gentle nudge, gravity does the rest (a hard spin
        # made a finish line cartwheel through the air and land upside down, 2026-12-23)
        if (hi.y - lo.y) <= (hi.x - lo.x):
            sides = [Vector((0, 1, 0)), Vector((0, -1, 0))]
        else:
            sides = [Vector((1, 0, 0)), Vector((-1, 0, 0))]
            tr.rnd.shuffle(sides)
        flat = max(sides, key=lambda d: clearance(reg, e, d, f0) + (0.6 if d.y > 0.5 else 0.0))
        across = Vector((-flat.y, flat.x, 0))
        launch = (flat * (0.15 + 0.25 * en) + Vector((0, 0, 0.04)), across * (0.9 + 0.8 * en))
        res = _physics_fling(reg, e, flat, 0.5, f0, n, None, False, en, walled, ox, sl, bl, launch=launch)
    except Exception as exc:
        print("PHYSICS TOPPLE FAILED", type(exc).__name__, exc)
        return False
    if not res:
        return False
    cues.append((res[0], "thud"))
    b["_shake"] = (res[0], 0.3 + 0.4 * en)
    return True


def fling(reg, te, dirv, want, f, frames, me=None, turns=1, out=False, energy=0.6):
    """A thing sent flying along the floor direction dirv (a kick, a hurl): a real ballistic arc high enough that
    it never scrapes the floor while it tumbles, whole turns only (it lands the right way up), a squash and a small
    bounce on landing (by what it's made of), and never through anything: it stops against the first thing in its
    path (an impact on both), and inside a room's walls. out=True: it leaves the scene instead (through the wall,
    like out of a window, with a smash), hidden once gone. -> (landing frame, landing point)"""
    root = te["root"]
    _frame(f)
    lo, hi = bounds(te, f)
    c0 = (lo + hi) / 2
    flat0 = Vector((c0.x, c0.y, 0))
    half = half_along(te, dirv, f)
    tall = hi.z - lo.z
    dist, hit = max(0.4, want), None
    me_ids = {k for k, v in reg.items() if v is te or (me is not None and v is me)}
    walled, ox, side_lim, back_lim = _room_at(c0.x)
    if PHYSICS:                                     # real physics first; the keyed arc only if it can't run
        try:
            res = _physics_fling(reg, te, dirv, dist, f, frames, me, out, energy, walled, ox, side_lim, back_lim)
        except Exception as exc:
            print("PHYSICS FLING FAILED", type(exc).__name__, exc)
            res = None
        if res:
            if out:
                te["root"]["thrown_at"] = int(f)
            return res
    if not out:
        for c, r in obstacles(reg, f, skip=me_ids, z_band=(0.05, 3.0)):
            t = (c - flat0).dot(dirv)
            if t <= 0:
                continue
            if ((flat0 + dirv * t) - c).length < r + half * 0.8:
                stop = t - r - half - 0.05
                if stop < dist:
                    dist, hit = max(0.3, stop), c
        if walled:                                   # stop short of the walls (back at +y, sides at +-x)
            end = flat0 + dirv * dist
            lim_x, lim_y = side_lim - half, back_lim - half
            if abs(end.x - ox) > lim_x or end.y > lim_y:
                ex = max(ox - lim_x, min(ox + lim_x, end.x))
                ey = min(lim_y, end.y)
                dist = max(0.3, (Vector((ex, ey, 0)) - flat0).dot(dirv))
                hit = hit or Vector((ex, ey, 0)) + dirv * (half + 0.1)
    height = max(tall + 0.4, min(3.0, 0.5 + 0.3 * dist)) if not out else max(tall + 1.0, 2.2)
    loc0, rot0, scl0 = root.location.copy(), root.rotation_euler.copy(), root.scale.copy()
    if out:
        root["thrown_at"] = int(f)                    # camera.py stops framing it from here
    key(root, "location", f, loc0)
    key(root, "rotation_euler", f, rot0)
    steps = 12
    gone = None
    for i in range(1, steps + 1):
        t = i / steps
        p = c0 + dirv * dist * t
        p.z = c0.z + 4 * height * t * (1 - t)
        fr = f + max(1, round(frames * t))
        key(root, "location", fr, loc0 + (to_local(root, p) - to_local(root, c0)))
        if out and walled and gone is None and (abs(p.x - ox) > side_lim + 0.6 or p.y > back_lim + 0.6):
            gone = (fr, p.copy())
    axis = Vector((-dirv.y, dirv.x, 0))              # tumbles end over end, away from whoever sent it
    spin = 2 * math.pi * max(1, int(turns))
    key(root, "rotation_euler", f + frames, (rot0.x + axis.x * spin, rot0.y + axis.y * spin, rot0.z))
    _keys_mode(root, "location", f, f + frames, "LINEAR")
    _keys_mode(root, "rotation_euler", f, f + frames, "LINEAR")
    land = f + frames
    end = c0 + dirv * dist
    if out:
        at = gone or (land, end)
        if gone:                                       # smashes out through the wall, like a window
            sparks(at[1], at[0], color="#e5f4ff", n=22, size=0.6)
            ring(at[1], at[0], 1.0, color="#dbeafe")
            impact_star(at[1], at[0], 0.9)
        key(root, "scale", at[0], scl0)
        key(root, "scale", at[0] + 1, (0, 0, 0))
        _keys_mode(root, "scale", at[0], at[0] + 1, "CONSTANT")
        return at[0], at[1]
    tr = Traits(te, f, "fling")
    key(root, "scale", land - 1, scl0)
    key(root, "scale", land + 2, (scl0.x * 1.12, scl0.y * 1.12, scl0.z * 0.82))
    hop = min(0.5, height * 0.18 * (0.5 + tr.bounce))
    base = loc0 + (to_local(root, end) - to_local(root, c0))
    key(root, "location", land + 6, base + Vector((0, 0, hop)) + to_local(root, dirv * 0.15) - to_local(root, Vector()))
    key(root, "scale", land + 6, scl0)
    key(root, "location", land + 11, base + to_local(root, dirv * 0.25) - to_local(root, Vector()))
    key(root, "scale", land + 12, (scl0.x * 1.05, scl0.y * 1.05, scl0.z * 0.94))
    key(root, "scale", land + 16, scl0)
    floor_pt = Vector((end.x, end.y, FLOOR))
    smoke(floor_pt, land, n=5, size=max(0.3, half * 0.7), color="#a8a29e", dur=30, rise=False)
    ring(floor_pt + Vector((0, 0, 0.03)), land, max(0.5, half * 1.4), color="#e7e5e4")
    if hit is not None:
        sparks(Vector((hit.x, hit.y, c0.z)), land, size=0.5)
    return land, end


def key(o, path, f, value=None):
    if value is not None:
        setattr(o, path, value)
    o.keyframe_insert(path, frame=int(f))


def interp(o, path, mode="LINEAR"):
    ad = o.animation_data
    if ad and ad.action:
        for fc in ad.action.fcurves:
            if fc.data_path == path:
                for kp in fc.keyframe_points:
                    kp.interpolation = mode


def mats(entry, shell_only=False):
    out = []
    for o in entry["parts"]:
        if shell_only and not o.get("shell"):
            continue
        for m in getattr(o.data, "materials", []):
            if m and m.use_nodes:
                out.append(principled(m))
    return out


def emit(entry, pts, color=None, shell_only=False):
    for p in mats(entry, shell_only):
        s = p.inputs["Emission Strength"]
        for f, v in pts:
            if color is not None:
                p.inputs["Emission Color"].default_value = (*color, 1)
                p.inputs["Emission Color"].keyframe_insert("default_value", frame=int(f))
            s.default_value = v
            s.keyframe_insert("default_value", frame=int(f))


def flash(entry, f, peak=3.0, hold=14):
    """A reaction glow: lights up in its own colours, then returns exactly to how it looked before (whatever other
    actions had set). Never leaves a glow, or a colour from an earlier action, behind. Kept low enough that the
    thing's shape and shading still read (a whited-out blob explains nothing)."""
    peak = min(peak, 1.4)
    _frame(f)
    for p in mats(entry):
        es, ec = p.inputs["Emission Strength"], p.inputs["Emission Color"]
        base_s, base_c = es.default_value, tuple(ec.default_value)
        own = tuple(p.inputs["Base Color"].default_value)
        for ff, sv, cv in ((f, base_s, base_c), (f + 3, max(peak, base_s), own), (f + hold, base_s, base_c)):
            es.default_value, ec.default_value = sv, cv
            es.keyframe_insert("default_value", frame=int(ff))
            ec.keyframe_insert("default_value", frame=int(ff))


def alpha(entry, pts, shell_only=False):
    """Fades the parts (1 solid .. 0 gone). Their materials switch to see-through blending (a principled node's
    id_data is its node tree, not the material: that once left every fade and x-ray opaque), and faded things get no
    ink outline (kit.outline skips see-through materials), so nothing dark is left round what's inside."""
    for o in entry["parts"]:
        if shell_only and not o.get("shell"):
            continue
        for m in getattr(o.data, "materials", []):
            if m and m.use_nodes and m.blend_method == "OPAQUE":      # only materials that fade pay for it
                m.blend_method, m.shadow_method = "BLEND", "HASHED"
                m.show_transparent_back = False
    for p in mats(entry, shell_only):
        a = p.inputs["Alpha"]
        for f, v in pts:
            a.default_value = v
            a.keyframe_insert("default_value", frame=int(f))


def fade(objs, f0, f1, target, back=None):
    """Fades parts down to `target` from however see-through they already are (an x-ray stays an x-ray), and if
    `back` = (start, end) brings each back to that same earlier value."""
    alpha({"parts": objs}, [])
    sockets = [principled(m).inputs["Alpha"] for o in objs for m in getattr(o.data, "materials", [])
               if m and m.use_nodes]
    _frame(f0)
    start = [a.default_value for a in sockets]
    _frame(f1)                      # where a fade already running (an x-ray) will have got to by then
    then = [a.default_value for a in sockets]
    for a, cur, later in zip(sockets, start, then):
        goal = min(later, target)
        pts = [(f0, cur), (f1, goal)] + ([(back[0], goal), (back[1], later)] if back else [])
        for f, val in pts:
            a.default_value = val
            a.keyframe_insert("default_value", frame=int(f))


# --- effect pieces ------------------------------------------------------------------------------------------------
def _piece(kind, size, color, finish, loc, name="fx"):
    o = shape(kind, size, name)
    o.data.materials.append(material(name, color, finish))
    o.location = loc
    return o


def _hidden_until(o, f_on, f_off=None):
    s = tuple(o.scale)
    key(o, "scale", 1, (0, 0, 0))
    key(o, "scale", f_on - 1, (0, 0, 0))
    key(o, "scale", f_on, s)
    if f_off:
        key(o, "scale", f_off - 1, s)
        key(o, "scale", f_off, (0, 0, 0))


SPARK_LOOK = {"metal": ("#ffd166", 18), "glass": ("#e0f2fe", 22), "plastic": (None, 12), "organic": ("#a16207", 9)}
_BITS = ("#f472b6", "#60a5fa", "#facc15", "#34d399", "#f97316")


def _spark_look(e, f, energy=0.6):
    """Sparks that suit what was hit and how hard: hot yellow off metal, glass glints, coloured chips off plastic,
    brown splinters off wood or food, more of them the harder it was hit. -> sparks() keywords"""
    try:
        tr = Traits(e, f, "sparks")
        col, n = SPARK_LOOK.get(tr.kind, ("#ffd166", 14))
        col = col or tr.rnd.choice(_BITS)
    except Exception:
        col, n = "#ffd166", 14
    return {"color": col, "n": max(6, round(n * (0.5 + energy)))}


def sparks(at, f, color="#ffd166", n=14, size=0.35):
    for i in range(n):
        d = Vector((_rnd.uniform(-1, 1), _rnd.uniform(-1, 1), _rnd.uniform(0.3, 1.2))).normalized() * size * _rnd.uniform(0.6, 1.4)
        o = _piece("box", (0.025, 0.025, 0.06), color, "glow", at, "spark")
        principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 12
        _hidden_until(o, f, f + 16)
        for k in range(0, 15, 3):
            t = k / 14
            key(o, "location", f + k, at + d * t * 1.6 + Vector((0, 0, -1.2 * size * t * t)))
        key(o, "scale", f + 14, (0.3, 0.3, 0.3))


def impact_star(at, f, size=0.5, color="#fff7c2", seed=0):
    """A cartoon hit flash: a white-hot core that pops and a burst of spikes, over in a few frames. Its spike count,
    tilt and size come from the hit itself, so no two are drawn alike (owner, 2026-12-23: cartoon effects)."""
    rr = random.Random(hash((round(at.x, 2), round(at.y, 2), f, seed)))
    size = max(0.25, min(size, 1.4))
    core = _piece("sphere", (size * 0.3,) * 3, color, "glow", at, "hitcore")
    principled(core.data.materials[0]).inputs["Emission Strength"].default_value = 14
    _hidden_until(core, f, f + 7)
    key(core, "scale", f + 2, (1.25, 1.25, 1.25))
    key(core, "scale", f + 6, (0.1, 0.1, 0.1))
    n = rr.randint(6, 10)
    tilt = rr.uniform(0, math.pi)
    for i in range(n):
        a = tilt + 2 * math.pi * i / n + rr.uniform(-0.15, 0.15)
        ln = size * rr.uniform(0.7, 1.25)
        sp = _piece("box", (0.05 * size + 0.02, 0.02, ln), color, "glow", at, "hitspike")
        principled(sp.data.materials[0]).inputs["Emission Strength"].default_value = 10
        out = Vector((math.cos(a), -0.15, math.sin(a))).normalized()
        sp.rotation_euler = (0, -a + math.pi / 2, 0)                      # spikes point outward, facing the camera
        _hidden_until(sp, f, f + 8)
        key(sp, "location", f, at + out * ln * 0.4)
        key(sp, "location", f + 7, at + out * ln * 1.1)
        key(sp, "scale", f + 2, (1, 1, 1.2))
        key(sp, "scale", f + 7, (0.2, 1, 0.1))


def squash_stretch(root, launch, land, amount=0.8):
    """Cartoon physics: a thing squashes as it's hit, stretches as it flies off, and squashes flat for an instant
    when it lands before springing back (on delta_scale, so it never fights the motion's own keys)."""
    a = max(0.0, min(1.0, amount))
    for fr, sc in ((launch - 1, (1, 1, 1)), (launch, (1 + 0.25 * a, 1 + 0.25 * a, 1 - 0.3 * a)),
                   (launch + 3, (1 - 0.12 * a, 1 - 0.12 * a, 1 + 0.2 * a)), (launch + 8, (1, 1, 1))):
        root.delta_scale = sc
        root.keyframe_insert("delta_scale", frame=max(1, fr))
    if land and land > launch + 9:
        for fr, sc in ((land - 1, (1, 1, 1)), (land + 1, (1 + 0.22 * a, 1 + 0.22 * a, 1 - 0.28 * a)),
                       (land + 4, (1 - 0.08 * a, 1 - 0.08 * a, 1 + 0.12 * a)), (land + 8, (1, 1, 1))):
            root.delta_scale = sc
            root.keyframe_insert("delta_scale", frame=fr)
    root.delta_scale = (1, 1, 1)


def speed_lines(item_center, f0, f1, color="#f8fafc", every=2):
    """Short streaks left behind a flying thing: each appears where it just was and fades fast (cartoon motion)."""
    prev = None
    for f in range(f0, f1, every):
        p = item_center(f)
        if prev is not None and (p - prev).length > 0.12:
            d = p - prev
            st = _piece("box", (0.03, 0.03, max(0.2, d.length * 1.6)), color, "glow", (p + prev) / 2, "streak")
            st.rotation_euler = Vector((0, 0, 1)).rotation_difference(d.normalized()).to_euler()
            principled(st.data.materials[0]).inputs["Emission Strength"].default_value = 4
            _hidden_until(st, f, f + 6)
            key(st, "scale", f + 5, (0.2, 0.2, 0.4))
        prev = p


def _pop_in(o, f, over=1.2):
    sc = tuple(o.scale)
    key(o, "scale", 1, (0, 0, 0))
    key(o, "scale", max(1, f - 1), (0, 0, 0))
    key(o, "scale", f + 3, tuple(v * over for v in sc))
    key(o, "scale", f + 6, sc)


def stack(e, b, f0, n):
    """A pile builds itself up (2026-12-23: "tiny errors pile up" showed a pile that only shook): its pieces drop
    in one at a time from the bottom up, each landing with a little squash, faster as the pile grows."""
    pieces = sorted([o for o in e["parts"] if o.type in ("MESH", "FONT", "CURVE")],
                    key=lambda o: (o.matrix_world.translation.z, o.name))
    if not pieces:
        return []
    out = []
    en = float(b.get("energy", 0.6))
    f = f0
    for k, o in enumerate(pieces):
        sc, loc = tuple(o.scale), o.location.copy()
        gap = max(2, round((n - 10) / len(pieces) * (1.3 - 0.6 * k / max(1, len(pieces) - 1))))
        key(o, "scale", 1, (0, 0, 0))
        key(o, "scale", max(1, f - 1), (0, 0, 0))
        key(o, "scale", f, sc)
        key(o, "location", 1, loc + Vector((0, 0, 0.9)))
        key(o, "location", f, loc + Vector((0, 0, 0.9)))
        key(o, "location", f + 5, loc)
        key(o, "scale", f + 6, (sc[0] * 1.12, sc[1] * 1.12, sc[2] * 0.85))
        key(o, "scale", f + 9, sc)
        if k % 2 == 0 or k == len(pieces) - 1:
            out.append((f + 5, "thud" if en > 0.5 else "pop"))
        f += gap
    return out


def accumulate(e, b, f0, n, reg):
    """Small errors piling up, SHOWN (owner, 2026-12-24: the "twenty-step jobs fail" scene was a board of lamps and
    a tower that built itself and burst into a blob). The thing's pieces (part: the repeated part, else its most
    repeated one) are placed one at a time, bottom up, each brought from whoever does the job ("by": a robot arm,
    a character, a crane: from its gripper/hand) and each landing a little off ("error": share of a piece's width,
    default 0.06) - always the same way, so the pile leans more with every piece. At piece "fail_at" (default: all
    of them) it wobbles and comes down: every placed piece tumbles out the way it leaned and lands on the floor.
    "counter": an object whose number goes up by one per piece (a STEP 0/20 tag riding on the arm).
    -> sound cues"""
    named = e["named"]
    part = b.get("part")
    if not part or not named.get(part):
        counts = {k: len(v) for k, v in named.items() if len(v) > 1}
        part = max(counts, key=counts.get) if counts else None
    pieces = sorted(named.get(part) or [], key=lambda o: (round(o.matrix_world.translation.z, 2), o.name))
    if len(pieces) < 2:
        return stack(e, b, f0, n)
    root = e["root"]
    err = max(0.0, min(0.3, float(b.get("error", 0.06) or 0.06)))
    fail_at = int(b.get("fail_at") or 0) or len(pieces)
    fail_at = max(2, min(fail_at, len(pieces)))
    rr = random.Random(f"{root.name}{f0}")
    lean = Vector((rr.choice((-1, 1)), 0, 0))           # one way, so it adds up
    # whatever sits on a piece (its bands, labels, handles) goes where the piece goes
    others = [o for o in e["parts"] if o not in pieces and o.type in ("MESH", "FONT", "CURVE")]
    boxes = []
    for o in pieces:
        lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo, hi = Vector(map(min, lo, w)), Vector(map(max, hi, w))
        boxes.append((lo, hi))
    for o in others:
        c = o.matrix_world.translation
        for p_, (lo, hi) in zip(pieces, boxes):
            if all(lo[i] - 0.03 <= c[i] <= hi[i] + 0.03 for i in range(3)):
                mw = o.matrix_world.copy()
                o.parent = p_
                o.matrix_parent_inverse = p_.matrix_world.inverted()
                o.matrix_world = mw
                break
    w = max(0.1, boxes[0][1].x - boxes[0][0].x)
    src = None                                          # where each piece comes from: the doer's gripper or hand
    doer = reg.get(b.get("by")) if isinstance(b.get("by"), str) else None
    if doer:                                            # it leans (and falls) away from whoever builds it
        dx = root.matrix_world.translation.x - doer["root"].matrix_world.translation.x
        if abs(dx) > 0.05:
            lean = Vector((1 if dx > 0 else -1, 0, 0))
        grip = next((o for o in doer["parts"] if re.search(r"grip|claw|hand|hook|magnet", o.name)), None)
        grip = grip or bpy.data.objects.get(f"{doer['root'].name}.gripA")
        src = (grip.matrix_world.translation.copy() if grip else center(doer, f0) + Vector((0, 0, 0.6)))
    inv = root.matrix_world.inverted()
    out = []
    span = max(10, n - 24)
    f = f0
    drift = 0.0
    for k, o in enumerate(pieces):
        sc, loc, rot = tuple(o.scale), o.location.copy(), o.rotation_euler.copy()
        key(o, "scale", 1, (0, 0, 0))
        if k >= fail_at:                               # never placed: the job failed before it got there
            continue
        drift += err * w * (1.0 + 0.8 * k / max(1, fail_at - 1)) * rr.uniform(0.7, 1.3)
        slot = loc + lean * drift
        tilt = math.atan2(drift, max(0.2, (boxes[k][0].z - boxes[0][0].z) + 0.3)) * 0.6
        gap = max(3, round(span / fail_at * (1.25 - 0.5 * k / max(1, fail_at - 1))))
        start = (inv @ src) if src is not None else loc + Vector((0, 0, 0.9))
        mid = (start + slot) / 2 + Vector((0, 0, 0.35 + 0.1 * k * w))
        key(o, "scale", max(1, f - 1), (0, 0, 0))
        key(o, "scale", f, sc)
        key(o, "location", max(1, f - 1), start)
        key(o, "location", f, start)
        key(o, "location", f + 4, mid)
        key(o, "location", f + 8, slot)
        key(o, "rotation_euler", f + 8, (rot.x, rot.y + tilt * lean.x, rot.z + rr.uniform(-1, 1) * err * 2.5))
        key(o, "scale", f + 9, (sc[0] * 1.1, sc[1] * 1.1, sc[2] * 0.88))
        key(o, "scale", f + 12, sc)
        o["_slot"] = (slot.x, slot.y, slot.z)
        out.append((f + 8, "thud" if k % 2 == 0 else "pop"))
        if doer and doer.get("kind") == "object":      # a machine swings each piece over on its base
            dr = doer["root"]
            r0 = dr.rotation_euler.copy()
            key(dr, "rotation_euler", max(1, f - 3), r0)
            key(dr, "rotation_euler", f + 1, (r0.x, r0.y, r0.z - 0.45 * lean.x))
            key(dr, "rotation_euler", f + 7, r0)
        b.setdefault("_placed", []).append(f + 8)
        f += gap
    if fail_at < len(pieces) or b.get("fail_at"):
        # it sways, then comes down at the END of its beat: the crash lands on the next shot (a cut on the fall),
        # and the shot that builds it is framed on the standing tower, not on crates already flying (2026-12-24)
        ft = max(f + 4, f0 + n - 6)
        placed = pieces[:fail_at]
        top_z = max(o.location.z for o in placed)
        for j, o in enumerate(placed):
            rot = o.rotation_euler.copy()
            sl = Vector(o["_slot"])
            h = max(0.0, o.location.z - placed[0].location.z)
            sway = 0.05 * (h / max(0.2, top_z - placed[0].location.z + 0.01))
            key(o, "location", ft, sl)
            key(o, "location", ft + 3, sl + lean * sway * 2)
            key(o, "location", ft + 6, sl - lean * sway)
            key(o, "location", ft + 9, sl + lean * sway * 3)
            delay = round((1 - h / max(0.2, top_z + 0.01)) * 5)       # the top goes first
            t0, t1 = ft + 9 + delay, ft + 23 + delay
            land = sl + lean * (h * 1.05 + rr.uniform(0.1, 0.5)) + Vector((0, rr.uniform(-0.5, 0.5), 0))
            land.z = loc0z = placed[0].location.z
            key(o, "location", t0, sl + lean * sway * 3)
            key(o, "location", t1, land)
            key(o, "location", t1 + 3, land + Vector((0, 0, 0.08 * w)))
            key(o, "location", t1 + 6, land)
            key(o, "rotation_euler", ft + 9 + delay, rot)
            key(o, "rotation_euler", t1, (rot.x + rr.uniform(-0.6, 0.6), rot.y + lean.x * rr.uniform(1.2, 1.9),
                                          rot.z + rr.uniform(-0.8, 0.8)))
            ad = o.animation_data
            for fc in (ad.action.fcurves if ad and ad.action else []):
                for kp in fc.keyframe_points:
                    if abs(kp.co.x - t0) < 0.5 and fc.data_path in ("location", "rotation_euler"):
                        kp.interpolation, kp.easing = "QUAD", "EASE_IN"      # gravity: slow, then fast
        out += [(ft + 9, "wobble"), (ft + 20, "impact"), (ft + 24, "thud"), (ft + 28, "thud")]
        b["_shake"] = (ft + 20, 0.6)
    if isinstance(b.get("counter"), str) and b["counter"] in reg and b.get("_placed"):
        import water
        for ob in reg[b["counter"]]["parts"]:
            if ob.type == "FONT":
                ob["face_camera"] = True
        water._count_on(reg[b["counter"]], [x - 3 for x in b["_placed"]], 1)
    return out


def chart_up(e, b, f0, n):
    """A chart builds itself (brainstorm #27): bar by bar out of the floor (or dot by dot along a line that draws
    itself), each number popping up over its bar as the bar arrives."""
    named = e["named"]
    i = 0
    items = []
    while named.get(f"bar{i}") or named.get(f"dot{i}"):
        items.append((named.get(f"bar{i}") or named.get(f"dot{i}"))[0])
        i += 1
    if not items:
        return []
    en = float(b.get("energy", 0.6))
    step = max(8, min(20, (n - 16) // max(1, len(items))))
    grow = max(8, round(14 - 5 * en))
    out = []
    line = (named.get("line") or [None])[0]
    if line is not None and line.type == "CURVE":       # the line draws itself from left to right
        cu = line.data
        cu.bevel_factor_end = 0.0
        cu.keyframe_insert("bevel_factor_end", frame=1)
        cu.keyframe_insert("bevel_factor_end", frame=f0)
        cu.bevel_factor_end = 1.0
        cu.keyframe_insert("bevel_factor_end", frame=f0 + step * len(items))
        key(line, "scale", 1, tuple(line.scale))
    for k, o in enumerate(items):
        f = f0 + k * step
        if o.name.split(".")[-1].startswith("bar"):
            h = o.dimensions.z / max(o.scale.z, 1e-6)
            z_mid, sc = o.location.z, o.scale.copy()
            z0 = z_mid - h * sc.z / 2
            for fr, s_ in ((1, 0.0), (f, 0.0), (f + grow, 1.08), (f + grow + 4, 1.0)):
                o.scale = (sc.x, sc.y, max(0.001, sc.z * s_))
                o.location.z = z0 + h * sc.z * s_ / 2
                key(o, "scale", fr)
                key(o, "location", fr)
            o.scale, o.location.z = sc, z_mid
        else:
            _pop_in(o, f + grow // 2)
        for nm in (f"val{k}",):
            for t in named.get(nm, []):
                _pop_in(t, f + grow, 1.3)
        out.append((f + grow, "pop"))
    out.append((f0 + step * len(items) + grow, "ding"))
    return out


def pin_drop(e, b, f0, n):
    """Pins drop onto real places on the globe (brainstorm #28): the globe turns to bring each place round to the
    front, then its pin falls in, bounces, and its name pops up. "label": one place, else every pin in turn."""
    named = e["named"]
    root = e["root"]
    want = re.sub(r"[^a-z0-9]+", "_", str(b.get("label") or "").lower()).strip("_")
    pins = sorted(k[6:] for k in named if k.startswith("pinlab"))
    order = [p for p in pins if not want or p == want] or pins
    heads = {k[7:]: v[0] for k, v in named.items() if k.startswith("pinhead")}
    globe = (named.get("globe") or [None])[0]
    if globe is None or not order:
        return []
    every = sorted(set(pins) - set(order))
    out = []
    step = max(24, min(60, (n - 6) // max(1, len(order))))
    rz = root.rotation_euler.z
    for k, name in enumerate(order):
        idx = pins.index(name)
        f = f0 + k * step
        head = heads.get(str(idx))
        stick = (named.get(f"pin{idx}") or [None])[0]
        lab = (named.get(f"pinlab{name}") or [None])[0]
        if head is None:
            continue
        d = head.location - globe.location
        phi = math.atan2(d.x, -d.y)                       # how far round from the front this place is
        root.rotation_euler.z = rz
        key(root, "rotation_euler", f)
        tgt = -phi                                        # the turn that faces this place to the camera
        tgt += 2 * math.pi * round((rz - tgt) / (2 * math.pi))      # the short way round
        root.rotation_euler.z = rz = tgt
        key(root, "rotation_euler", f + step // 2)
        land = f + step // 2 + 2
        p1 = head.location.copy()
        key(head, "location", 1, p1 + d.normalized() * 1.2)
        key(head, "location", land - 6, p1 + d.normalized() * 1.2)
        key(head, "location", land, p1)
        key(head, "location", land + 3, p1 + d.normalized() * 0.06)
        key(head, "location", land + 6, p1)
        _hidden_until(head, land - 6)
        if stick is not None:
            _pop_in(stick, land)
        if lab is not None:
            _pop_in(lab, land + 4, 1.3)
        ring(head.matrix_world.translation, land, 0.3, color="#ef4444", dur=14)
        out += [(land - 6, "whoosh"), (land, "pop")]
    return out


def measure(e, b, f0, n):
    """A ruler grows up beside a thing to its full height, with its size on top (brainstorm #29: a fridge next to a
    server, a person next to a data centre). "text": what to write, else its real height in metres."""
    lo, hi = bounds(e, f0)
    hgt = max(0.05, hi.z - lo.z)
    x = hi.x + 0.3
    y = (lo.y + hi.y) / 2
    col = b.get("color") or "#facc15"
    bar = _piece("box", (0.04, 0.04, hgt), col, "glow", Vector((x, y, lo.z + hgt / 2)), "ruler")
    caps = [_piece("box", (0.24, 0.04, 0.035), col, "glow", Vector((x, y, z)), "ruler") for z in (lo.z, hi.z)]
    grow = 14
    for fr, s_ in ((1, 0.0), (f0, 0.0), (f0 + grow, 1.0)):
        bar.scale = (1, 1, max(0.001, s_))
        bar.location.z = lo.z + hgt * s_ / 2
        key(bar, "scale", fr)
        key(bar, "location", fr)
    _pop_in(caps[0], f0)
    _pop_in(caps[1], f0 + grow)
    txt = str(b.get("text") or (f"{hgt:.1f} m" if hgt >= 1 else f"{hgt * 100:.0f} cm"))[:14]
    label(txt, Vector((x, y, hi.z + 0.3)), f0 + grow + 2, max(f0 + n + 20, b.get("_end", 0) + 8), size=0.18,
          color="#0f172a", bg=col)
    return [(f0, "rise"), (f0 + grow, "ding")]


def change_text(e, b, f0, n):
    """A sign, screen or scoreboard changes what it says (brainstorm #12). The words are a new copy of the text part
    swapped in by a flip, a pop, a glitch, or (numbers) a roll through the values in between."""
    new = str(b.get("text") or "").strip()[:20]
    pool = e["named"].get(b.get("part"), []) if b.get("part") else []
    texts = [o for o in (pool or e["parts"]) if o.type == "FONT"]
    if not new or not texts:
        return []
    old_o = texts[0]
    old = old_o.data.body
    st = b.get("style")
    nums = re.findall(r"\d+", old.replace(",", "")), re.findall(r"\d+", new.replace(",", ""))
    if st not in ("flip", "pop", "glitch", "roll"):
        st = "roll" if nums[0] and nums[1] else random.Random(f"{new}{f0}").choice(("flip", "pop", "glitch"))
    if st == "roll" and not (nums[0] and nums[1]):
        st = "pop"
    f = f0 + 2

    def copy_with(body):
        o = old_o.copy()
        o.data = old_o.data.copy()
        o.data.body = body
        o.animation_data_clear()
        for col in old_o.users_collection:
            col.objects.link(o)
        e["parts"].append(o)                     # later passes (visibility per place) treat it as the sign's own
        return o
    sc0 = tuple(old_o.scale)
    out = [(f, "pop")]
    if st == "roll":                             # 12 -> 37 -> 214 -> ... -> 9999, quick ticks, then a pop
        a, z = int(nums[0][0]), int(nums[1][0])
        steps = 6
        frames = max(8, min(n - 4, 24))
        shown = [old_o]
        for k in range(1, steps + 1):
            val = round(a + (z - a) * (k / steps) ** 2)
            body = new if k == steps else re.sub(r"[\d,]+", f"{val:,}" if "," in new else str(val), new, count=1)
            shown.append(copy_with(body))
        for k, o in enumerate(shown):
            on, off = f + (k * frames) // steps if k else 1, (f + ((k + 1) * frames) // steps) if k < steps else None
            key(o, "scale", max(1, on - 1), (0, 0, 0) if k else sc0)
            key(o, "scale", on, sc0)
            if off:
                key(o, "scale", off - 1, sc0)
                key(o, "scale", off, (0, 0, 0))
        top = shown[-1]
        key(top, "scale", f + frames + 3, tuple(v * 1.25 for v in sc0))
        key(top, "scale", f + frames + 7, sc0)
        out.append((f + frames, "ding"))
        return out
    o2 = copy_with(new)
    key(o2, "scale", 1, (0, 0, 0))
    if st == "flip":                             # the old words turn away on their edge, the new ones turn in
        r0 = old_o.rotation_euler.copy()
        key(old_o, "rotation_euler", f, r0)
        key(old_o, "rotation_euler", f + 4, (r0.x + math.radians(90), r0.y, r0.z))
        key(old_o, "scale", f + 4, sc0)
        key(old_o, "scale", f + 5, (0, 0, 0))
        o2.rotation_euler = (r0.x - math.radians(90), r0.y, r0.z)
        key(o2, "rotation_euler", f + 4)
        key(o2, "scale", f + 4, (0, 0, 0))
        key(o2, "scale", f + 5, sc0)
        o2.rotation_euler = r0
        key(o2, "rotation_euler", f + 9)
    elif st == "glitch":                         # flickers between the two, then settles on the new
        for k, show_new in enumerate((True, False, True, False, True, True)):
            key(old_o, "scale", f + k * 2, (0, 0, 0) if show_new else sc0)
            key(o2, "scale", f + k * 2, sc0 if show_new else (0, 0, 0))
        out.append((f, "buzz"))
    else:                                        # pop: out with a squeeze, in with an overshoot
        key(old_o, "scale", f, sc0)
        key(old_o, "scale", f + 3, (0, 0, 0))
        key(o2, "scale", f + 2, (0, 0, 0))
        key(o2, "scale", f + 6, tuple(v * 1.3 for v in sc0))
        key(o2, "scale", f + 9, sc0)
    return out


# emotion symbols over a head: what it is, which reactions bring it (with alternatives, so it is not always the same)
EMOTES = {"surprised": ("!", "!?"), "scared": ("sweat", "!"), "hot": ("sweat",), "wipe_sweat": ("sweat",),
          "think": ("?", "bulb"), "facepalm": ("anger", "sweat"), "angry": ("anger",), "cheer": ("sparkle", "heart"),
          "celebrate": ("sparkle",), "tired": ("zz",), "sleep": ("zz",), "dizzy": ("stars",), "laugh": ("sparkle",),
          "cry": ("sweat",)}
EMOTE_KINDS = ("!", "?", "!?", "anger", "sweat", "bulb", "heart", "sparkle", "stars", "zz")
# each symbol's little sound (must match voice/sfx.EMOTE_SOUNDS)
EMOTE_SOUNDS = {"!": "blip_up", "!?": "blip_up", "?": "question", "anger": "grumble", "sweat": "fall", "bulb": "ding",
                "heart": "shimmer", "sparkle": "shimmer", "stars": "boing", "zz": "snore"}


def emote(c, kind, f, dur=26, energy=0.6, side=1):
    """A symbol pops over a character's head (💢 ❓ ❗ 💡 💦 ✨ 💫 Zz), rides with the head, and pops away."""
    if kind not in EMOTE_KINDS or c.get("mascot") or "head" not in c.get("joints", {}):
        return
    s = c.get("s", 1.0)
    head = c["joints"]["head"]
    top = c.get("head_top", 0.45 * s)
    big = 0.75 + 0.5 * max(0.0, min(1.0, energy))
    at = Vector((side * 0.2 * s, -0.05 * s, top + 0.16 * s))
    made = []

    def piece(kind_, size, color, loc, rot=(0, 0, 0), text=None):
        o = shape(kind_, size, "emote", text=text)
        o.data.materials.append(material("emote", color, "glow"))
        try:
            principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 5
        except Exception:
            pass
        o.parent, o.location, o.rotation_euler = head, loc, rot
        made.append(o)
        return o

    up = (math.pi / 2, 0, 0)                                # text faces the camera, like the character
    if kind in ("!", "?", "!?"):
        piece("text", (1, 1, 0.34 * s * big), {"!": "#facc15", "?": "#7dd3fc", "!?": "#fb923c"}[kind], at, up, text=kind)
    elif kind == "zz":
        piece("text", (1, 1, 0.22 * s * big), "#c4b5fd", at, up, text="Zz")
    elif kind == "anger":                                    # the four-cornered vein
        for k in range(4):
            a = math.pi / 4 + k * math.pi / 2
            piece("round_box", (0.11 * s * big, 0.03, 0.035 * s * big), "#ef4444",
                  at + Vector((math.cos(a) * 0.07 * s, 0, math.sin(a) * 0.07 * s)), (0, -a + math.pi / 4, 0))
    elif kind == "sweat":
        d = piece("sphere", (0.07 * s * big, 0.05 * s, 0.11 * s * big), "#60a5fa", at + Vector((0.05 * s * side, 0, -0.1 * s)))
        key(d, "location", f + 2, d.location.copy())
        key(d, "location", f + dur - 2, d.location + Vector((0, 0, -0.18 * s)))
    elif kind == "bulb":
        piece("sphere", (0.16 * s * big,) * 3, "#fde047", at)
        piece("cylinder", (0.08 * s * big, 0.08 * s * big, 0.07 * s * big), "#cbd5e1", at + Vector((0, 0, -0.11 * s * big)))
    elif kind == "heart":
        for x in (-1, 1):
            piece("sphere", (0.1 * s * big,) * 3, "#f472b6", at + Vector((x * 0.045 * s * big, 0, 0.03 * s * big)))
        piece("box", (0.1 * s * big, 0.05 * s, 0.1 * s * big), "#f472b6", at + Vector((0, 0, -0.03 * s * big)),
              (0, math.pi / 4, 0))
    elif kind in ("sparkle", "stars"):
        n = 3
        for k in range(n):
            a = 2 * math.pi * k / n
            p = Vector((math.cos(a) * 0.2 * s, 0, math.sin(a) * 0.08 * s)) + at - Vector((side * 0.2 * s, 0, 0.05 * s))
            st = piece("box", (0.07 * s * big, 0.02, 0.07 * s * big), "#fff7ae" if kind == "sparkle" else "#fde047", p,
                       (0, math.pi / 4, 0))
            if kind == "stars":                              # circle round the head
                for kk in range(0, dur, 4):
                    b_ = a + kk / 6
                    key(st, "location", f + kk, Vector((math.cos(b_) * 0.22 * s, math.sin(b_) * 0.22 * s, top + 0.12 * s)))
    for o in made:                                           # pop in with an overshoot, hold, pop out
        sc = tuple(o.scale)
        key(o, "scale", 1, (0, 0, 0))
        key(o, "scale", f - 1, (0, 0, 0))
        key(o, "scale", f + 3, tuple(v * 1.35 for v in sc))
        key(o, "scale", f + 6, sc)
        key(o, "scale", f + dur - 4, sc)
        key(o, "scale", f + dur, (0, 0, 0))


def smoke(at, f, n=6, size=0.4, color="#8b8f99", dur=50, rise=True, seed=None):
    """Soft smoke puffs: they rise and spread where there is air (rise), and only spread out in space."""
    size = min(size, 0.35)
    rr = random.Random(seed if seed is not None else hash((round(at.x, 2), f)))
    for i in range(n):
        f0 = f + i * dur // (n + 1)
        o = shape("blob", (size * 0.5,) * 3, "smoke", lumpy=0.5)
        o.location = at
        m = soft_material("smoke", color)
        o.data.materials.append(m)
        a = m.node_tree.nodes[m["alpha_amount"]].inputs[1]          # fades through the soft-alpha amount
        _hidden_until(o, f0, f0 + dur)
        drift = Vector((rr.uniform(-0.3, 0.3), rr.uniform(-0.3, 0.3), 1.0 if rise else rr.uniform(-0.3, 0.3))) * size * 3
        key(o, "location", f0, at)
        key(o, "location", f0 + dur, at + drift)
        key(o, "scale", f0 + dur - 1, (2.4, 2.4, 2.4))
        for ff, v in ((f0, 0.0), (f0 + 6, 1.0), (f0 + dur, 0.0)):
            a.default_value = v
            a.keyframe_insert("default_value", frame=ff)


def ring(at, f, r, color="#7dd3fc", dur=18):
    r = min(r, 1.0)
    o = _piece("torus", (1, 1, 0.06), color, "glow", at, "ring")
    o.data.materials[0].blend_method, o.data.materials[0].shadow_method = "BLEND", "NONE"
    principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 6
    _hidden_until(o, f, f + dur)
    key(o, "scale", f, (0.2 * r, 0.2 * r, 0.2 * r))
    key(o, "scale", f + dur - 1, (2.6 * r, 2.6 * r, 2.6 * r))
    a = principled(o.data.materials[0]).inputs["Alpha"]
    for ff, v in ((f, 1.0), (f + dur, 0.0)):
        a.default_value = v
        a.keyframe_insert("default_value", frame=ff)


def arc(a, b, lift=0.25, n=6):
    h = (b - a).length * lift + 0.1
    return [a.lerp(b, i / (n - 1)) + Vector((0, 0, h * math.sin(math.pi * i / (n - 1)))) for i in range(n)]


def wire(points, f_on, color, thick=0.03, grow=12, name="wire"):
    o = shape("tube", (thick, thick, thick), name, points=[tuple(p) for p in points])
    o.data.materials.append(material(name, color, "glow"))
    principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 2.5
    cu = o.data
    cu.bevel_factor_end = 0.0
    cu.keyframe_insert("bevel_factor_end", frame=1)
    cu.keyframe_insert("bevel_factor_end", frame=f_on)
    cu.bevel_factor_end = 1.0
    cu.keyframe_insert("bevel_factor_end", frame=f_on + grow)
    return o


def _vivid(color, sat=0.65):
    """A packet's colour, saturated enough that it never reads as a white star or spark."""
    import colorsys
    hx = color if isinstance(color, str) and color.startswith("#") and len(color) == 7 else "#38bdf8"
    r_, g_, b_ = (int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s_ = colorsys.rgb_to_hls(r_, g_, b_)
    if s_ >= sat:
        return color
    r_, g_, b_ = colorsys.hls_to_rgb(h if s_ > 0.05 else 0.55, min(l, 0.6), sat)
    return "#%02x%02x%02x" % tuple(int(max(0, min(1, c)) * 255) for c in (r_, g_, b_))


def travel(path, f0, n, color, size=0.09, name="packet", trail=True):
    o = _piece("round_box", (size * 1.5, size, size), _vivid(color), "glow", path[0], name)
    principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 7
    _hidden_until(o, f0, f0 + n + 1)
    for i, p in enumerate(path):
        key(o, "location", f0 + round(n * i / (len(path) - 1)), p)
    interp(o, "location", "LINEAR")
    return o


def label(text, at, f_on, f_off, size=0.16, color="#ffffff", bg="#0f172a", bubble=False):
    holder = bpy.data.objects.new("label", None)
    bpy.context.collection.objects.link(holder)
    holder.location = at
    holder["is_label"] = 1          # turned to face the camera once the camera exists (build.face_labels)
    if bubble:                      # a speech bubble stays IN the 3D scene, kept the same size on screen
        holder["bubble"] = 1        # (build: drivers on its distance to the camera) - owner 2026-12-24
    t = shape("text", (1, 1, size), "label.text", text=text)
    t.data.materials.append(material("label.text", color, "glow"))
    principled(t.data.materials[0]).inputs["Emission Strength"].default_value = 1.6
    t.parent, t.location = holder, (0, 0, 0.012)
    w = max(0.3, len(str(text)) * size * 0.62 + size)
    pill = shape("round_box", (w, size * 1.7, size * 0.25), "label.pill")
    pill.data.materials.append(material("label.pill", bg, "plastic"))
    principled(pill.data.materials[0]).inputs["Emission Strength"].default_value = 0.35   # readable in any light
    pill.parent, pill.location = holder, (0, 0, -size * 0.12)
    if bubble:                      # a tail pointing down at the speaker, and a dark rim so it reads on white walls
        tail = shape("cone", (size * 0.5, size * 0.5, size * 0.6), "label.tail")
        tail.data.materials.append(pill.data.materials[0])
        # the bubble's face is its XY plane (it faces the camera along +Z): the tail hangs below it, tip down
        tail.parent, tail.location, tail.rotation_euler = holder, (-w * 0.22, -size * 1.05, -size * 0.12), \
            (math.pi / 2, 0, -0.3)
        rim = shape("round_box", (w + size * 0.18, size * 1.9, size * 0.2), "label.rim")
        rim.data.materials.append(material("label.rim", "#0f172a", "matte"))
        rim.parent, rim.location = holder, (0, 0, -size * 0.2)
        # anchored by the TAIL's tip: the holder sits just over the speaker's head, the bubble above it (centred,
        # it floated near the ceiling, well clear of the robot it belonged to, 2026-12-24)
        for ch in (t, pill, tail, rim):
            ch.location.y += size * 1.45
    key(holder, "scale", 1, (0, 0, 0))
    key(holder, "scale", f_on - 1, (0, 0, 0))
    key(holder, "scale", f_on + 5, (1.15, 1.15, 1.15))
    key(holder, "scale", f_on + 9, (1, 1, 1))
    key(holder, "scale", f_off - 5, (1, 1, 1))
    key(holder, "scale", f_off, (0, 0, 0))
    return holder


# --- object verbs ----------------------------------------------------------------------------------------------------
def _target_point(reg, b, a_entry, f):
    """Where a beat points: an actor (its centre / top), a named spot or an [x,y,(z)] in its place."""
    to = b.get("to")
    if isinstance(to, str) and to in reg:
        return center(reg[to], f), reg[to]
    if isinstance(to, (list, tuple)) and len(to) >= 2:
        o = Vector(b.get("_origin", (0, 0, 0)))
        return o + Vector((float(to[0]), float(to[1]), float(to[2]) if len(to) > 2 else 0.0)), None
    return None, None


WHEELS = ("wheel", "tire", "tyre", "rotor", "propeller", "prop", "fan", "turbine", "rim")


def _cruise(u, a=0.2):
    """Share of the way done at time share u: speeds up over the first a, then a steady cruise (no slow stop)."""
    u = min(1.0, max(0.0, u))
    return u * u / (2 * a) / (1 - a / 2) if u < a else (u - a / 2) / (1 - a / 2)


def spin_wheels(e, f0, n, dist):
    """Wheels, rotors and fans turn while the thing travels: about their own axis, as far as the ground went by."""
    for o in e["parts"]:
        tail = o.name.split(".", 1)[-1].lower()
        if not any(w in tail for w in WHEELS):
            continue
        rad = max(0.02, max(o.dimensions) / 2)
        turns = min(18.0, dist / (2 * math.pi * rad) if "wheel" in tail or "tire" in tail or "tyre" in tail or "rim" in tail \
            else n / 30 * 6)                          # rotors and fans just spin fast
        q0 = o.rotation_euler.to_quaternion()
        o.rotation_mode = "QUATERNION"
        steps = max(4, min(60, int(turns * 4)))
        for k in range(steps + 1):
            o.rotation_quaternion = q0 @ Quaternion((0, 0, 1), 2 * math.pi * turns * _cruise(k / steps))
            o.keyframe_insert("rotation_quaternion", frame=int(f0 + n * k / steps))


def _out_dir(root, b):
    """Which way a thing comes out to be shown: towards the viewer and towards the middle of the place, so what it
    came out of stays in view beside it."""
    o = Vector(b.get("_origin", (0, 0, 0)))
    x = root.matrix_world.translation.x - o.x
    side = -1.0 if x > 0.3 else (1.0 if x < -0.3 else 0.6)
    return Vector((0.75 * side, -1.0, 0.12)).normalized()


def _hinge_open(e, pieces, f0, n, deg=75.0):
    """A lid, door or hood swings open on its hinge: the edge nearest the middle of the thing stays put and the far
    edge lifts (a lid on top hinges at its back edge, so it opens away from the viewer)."""
    _frame(f0)
    c = center(e, f0)
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in pieces:
        for w in _corners(o, o, o.matrix_world):
            lo, hi = Vector(map(min, lo, w)), Vector(map(max, hi, w))
    pc = (lo + hi) / 2
    dv = Vector((pc.x - c.x, pc.y - c.y, 0))
    if dv.length < 0.15 * max(0.05, (hi - lo).length):
        dv = Vector((0, -1, 0))                       # on top in the middle: the hinge is at the back
    dv = Vector((1 if dv.x > 0 else -1, 0, 0)) if abs(dv.x) >= abs(dv.y) else Vector((0, 1 if dv.y > 0 else -1, 0))
    pivot = Vector((lo.x if dv.x > 0 else hi.x if dv.x < 0 else pc.x,
                    lo.y if dv.y > 0 else hi.y if dv.y < 0 else pc.y, hi.z))
    axis = Vector((-dv.y, dv.x, 0))
    far = pc + dv * 0.5
    best = None
    for sgn in (1, -1):
        rot = Matrix.Rotation(sgn * math.radians(deg), 4, axis)
        z = (Matrix.Translation(pivot) @ rot @ Matrix.Translation(-pivot) @ far).z
        if best is None or z > best[0]:
            best = (z, rot)
    swing = Matrix.Translation(pivot) @ best[1] @ Matrix.Translation(-pivot)
    along = Vector((-dv.y, dv.x, 0))
    wide = abs(along.x) * (hi.x - lo.x) + abs(along.y) * (hi.y - lo.y)
    if hi.z - lo.z > wide * 1.2:
        # a tall door on a side (a cabinet's, a car's, a fridge's) swings sideways on a vertical hinge at one edge,
        # out away from the thing; it never lifts up into the camera like a bonnet (2026-12-22)
        edge = pc + along * (wide / 2)
        hinge = Vector((edge.x, edge.y, 0))
        far_ = pc - along * (wide / 2)
        best = None
        for sgn in (1, -1):
            rot = Matrix.Rotation(sgn * math.radians(max(deg, 95.0)), 4, Vector((0, 0, 1)))
            out_ = ((Matrix.Translation(hinge) @ rot @ Matrix.Translation(-hinge)) @ far_ - c).dot(dv)
            if best is None or out_ > best[0]:
                best = (out_, rot)
        swing = Matrix.Translation(hinge) @ best[1] @ Matrix.Translation(-hinge)
    for o in pieces:
        key(o, "location", f0)
        key(o, "rotation_euler", f0)
        m0 = o.matrix_world.copy()
        o.matrix_world = swing @ m0
        key(o, "location", f0 + n)
        key(o, "rotation_euler", f0 + n)
        o.matrix_world = m0


# --- moving things: which way they point, one motion at a time, smooth shakes ---------------------------------------
FRONT_PARTS = ("nose", "intake", "scoop", "inlet", "front", "hood", "headlight", "cockpit", "windshield", "bumper",
               "bow", "grille", "beak", "mouth", "cab", "bonnet")
BACK_PARTS = ("thruster", "nozzle", "exhaust", "tail", "plume", "rudder", "stern", "engine_bell", "booster", "taillight",
              "trunk", "boot", "jet")
AXES = {"+x": Vector((1, 0, 0)), "-x": Vector((-1, 0, 0)), "+y": Vector((0, 1, 0)), "-y": Vector((0, -1, 0))}


VEHICLE = re.compile(r"(?:^|_)(?:car|cars|truck|bus|van|taxi|satellite|sat|cubesat|plane|airplane|aircraft|jet|"
                     r"rocket|ship|boat|ferry|submarine|sub|drone|train|tram|craft|spacecraft|shuttle|probe|"
                     r"rover|bike|motorbike|scooter|helicopter|missile|capsule|lander|vehicle|airliner|yacht)(?:_|$|s?\d*$)",
                     re.I)


def is_vehicle(e, oid=""):
    """Things that must travel nose first (owner, 2026-12-17: a satellite, a car, a plane face where they go; a
    character may look around while it moves, and a ball or a crate keeps its own pose): named like a vehicle, or
    built with a nose (intake, cockpit...) and a tail (thruster, exhaust...), or given a "front" by the director."""
    root = e["root"]
    return bool(root.get("front") or VEHICLE.search(oid or root.name) or
                _named_like(e, BACK_PARTS) or                 # it has a thruster, nozzle or exhaust: it is propelled
                _named_like(e, ("cockpit", "windshield", "bonnet", "headlight", "bumper", "grille", "bow")))


def _named_like(e, words):
    return [o for o in e["parts"] if any(w in o.name.split(".", 1)[-1].lower() for w in words)]


def front_axis(e):
    """Which way the thing's nose points in its own design (a unit vector in its own frame): the director's
    "front" if given, else from where its nose-type parts (intake, hood, cockpit...) sit against its tail-type parts
    (thruster, exhaust, tail...), else along its longest side."""
    root = e["root"]
    if root.get("front") in AXES:
        return AXES[root["front"]].copy()
    inv = root.matrix_world.inverted_safe()

    def mid(objs):
        if not objs:
            return None
        return sum((inv @ o.matrix_world.translation for o in objs), Vector()) / len(objs)
    f, t = mid(_named_like(e, FRONT_PARTS)), mid(_named_like(e, BACK_PARTS))
    d = (f if f is not None else Vector()) - (t if t is not None else Vector())
    if (f is not None or t is not None) and Vector((d.x, d.y)).length > 1e-3:
        return Vector((1 if d.x > 0 else -1, 0, 0)) if abs(d.x) >= abs(d.y) else Vector((0, 1 if d.y > 0 else -1, 0))
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in e["parts"]:
        p = inv @ o.matrix_world.translation
        lo, hi = Vector(map(min, lo, p)), Vector(map(max, hi, p))
    return Vector((1, 0, 0)) if (hi.x - lo.x) >= (hi.y - lo.y) else Vector((0, 1, 0))


def face_along(root, front, dirv, f, prev=None, pitch_max=35.0, sym=False):
    """Keys the thing turned so its nose (front, in its own frame) points along dirv, upright (yaw), nose tipped up or
    down with the path (pitch, limited). sym: a thing with no real nose (a plain box) may go either way round, so it
    never spins half a turn to start. Returns the euler set."""
    flat = Vector((dirv.x, dirv.y, 0))
    if flat.length < 1e-4:
        return prev
    yaw = math.atan2(flat.y, flat.x) - math.atan2(front.y, front.x)
    pitch = math.atan2(dirv.z, flat.length)
    pitch = max(-math.radians(pitch_max), min(math.radians(pitch_max), pitch))
    ref = prev.z if prev is not None else root.rotation_euler.z
    while yaw - ref > math.pi:
        yaw -= 2 * math.pi
    while yaw - ref < -math.pi:
        yaw += 2 * math.pi
    if sym and abs(yaw - ref) > math.pi / 2:
        yaw -= math.pi if yaw > ref else -math.pi
        pitch = -pitch
    # pitch about the thing's own sideways axis: its front axis rotated a quarter turn
    side = Vector((-front.y, front.x, 0))
    q = Quaternion((0, 0, 1), yaw) @ Quaternion(side, -pitch if front.x or front.y else 0)
    eu = q.to_euler("XYZ", prev if prev is not None else root.rotation_euler)
    root.rotation_euler = eu
    root.keyframe_insert("rotation_euler", frame=int(f))
    return eu.copy()


def take_over(root, path, f0):
    """A new motion takes over from f0: whatever an earlier action keyed on this property after that moment is
    dropped, so two moves never fight frame by frame (that looked like violent, choppy shaking)."""
    _frame(f0)
    cur = getattr(root, path).copy()
    ad = root.animation_data
    if ad and ad.action:
        for fc in ad.action.fcurves:
            if fc.data_path != path:
                continue
            for kp in sorted([k for k in fc.keyframe_points if k.co.x > f0 + 0.5], key=lambda k: -k.co.x):
                fc.keyframe_points.remove(kp)
    setattr(root, path, cur)
    root.keyframe_insert(path, frame=int(f0))


def add_delta(root, offsets):
    """Adds {frame: Vector} on top of the thing's own motion (delta_location), so a shake or a nudge never replaces
    where it is going."""
    ad = root.animation_data
    old = {fc.array_index: fc for fc in (ad.action.fcurves if ad and ad.action else []) if fc.data_path == "delta_location"}
    base = {f: Vector([old[i].evaluate(f) if i in old else 0.0 for i in range(3)]) for f in offsets}
    for f in sorted(offsets):
        root.delta_location = base[f] + offsets[f]
        root.keyframe_insert("delta_location", frame=int(f))


def smooth_shake(root, f0, n, amp, hz=5.0):
    """A shudder that reads as one: a few smooth swings that build and settle (not random jumps every 2 frames)."""
    amp = min(amp, 0.06)
    offs = {}
    for k in list(range(0, n, 2)) + [n]:
        env = math.sin(math.pi * k / max(1, n))
        t = k / 30.0
        offs[f0 + k] = Vector((amp * env * math.sin(2 * math.pi * hz * t),
                               0.5 * amp * env * math.sin(2 * math.pi * hz * 0.77 * t + 1.3),
                               0.35 * amp * env * math.sin(2 * math.pi * hz * 1.3 * t + 0.4)))
    add_delta(root, offs)


def _stream_path(e, te, tgt, f, b, k=0):
    """Where a stream's packets go: into the target's intake from in front of it, if it has one (an air scoop, a
    mouth), else to its middle; from all over the source (a cloud), never along its top."""
    _frame(f)
    lo, hi = bounds(e, f)
    a = (lo + hi) / 2
    if k:                                             # packets start from all over the source, not one point
        rr = _rnd
        a = Vector((rr.uniform(lo.x, hi.x), rr.uniform(lo.y, hi.y), rr.uniform(lo.z, hi.z)))
    if te is None:
        return arc(a, tgt, float(b.get("arc", 0.15)), 8)
    mouth = _named_like(te, ("intake", "scoop", "inlet", "mouth"))
    if mouth:
        end = sum((o.matrix_world.translation for o in mouth), Vector()) / len(mouth)
        fw = (te["root"].matrix_world.to_3x3() @ front_axis(te)).normalized()
        ahead = end + fw * max(0.5, radius(te, f) * 0.8)
        return [a.lerp(ahead, i / 5) for i in range(6)] + [ahead.lerp(end, 0.5), end]
    tlo, thi = bounds(te, f)
    return arc(a, (tlo + thi) / 2, float(b.get("arc", 0.15)), 8)


def _exhaust_path(te, f, b):
    """Out of the target's exhaust (thruster, nozzle, jet) and away behind it; None if it has none."""
    jets = _named_like(te, ("thruster", "nozzle", "exhaust", "jet", "plume"))
    if not jets or b.get("through") is False:
        return None
    _frame(f)
    p = sum((o.matrix_world.translation for o in jets), Vector()) / len(jets)
    back = -(te["root"].matrix_world.to_3x3() @ front_axis(te)).normalized()
    reach = max(1.0, radius(te, f) * 1.5)
    return [p, p + back * reach * 0.5, p + back * reach]


# --- physics and real-looking effects (owner, 2026-12-17: "physics and rules of physics are maintained nicely";
# fire, air, smoke that look real instead of cubes and circles) ------------------------------------------------------
# One rule per kind of place: things fall and land in rooms and outdoors, drift forever in space. Burning in the upper
# air is a state (verb "burn"), not a place: drag slows the thing while it heats, trails fire and burns away.
PHYSICS = {"space": (0.0, 0.0), "room": (9.8, 0.4), "outdoor": (9.8, 0.25), "inside": (6.0, 0.8), "void": (9.8, 0.4)}


class Traits:
    """What a thing physically is, read from the scene (owner, 2026-12-17: every effect adapts to the object, for all
    physics): size, mass, speed, what it's made of, how bouncy it is, and a random seed of its own for each event so
    no two fires, break-ups or puffs of smoke look the same."""
    DENSITY = {"metal": 7.0, "chrome": 7.0, "glass": 2.5, "screen": 2.4, "plastic": 1.2, "rubber": 1.1, "organic": 1.0,
               "glow": 1.2, "blink": 1.2, "matte": 1.6}
    BOUNCE = {"rubber": 0.75, "plastic": 0.35, "metal": 0.25, "chrome": 0.25, "glass": 0.2, "screen": 0.2,
              "organic": 0.12, "matte": 0.3, "glow": 0.3, "blink": 0.3}
    KIND = {"metal": "metal", "chrome": "metal", "glass": "glass", "screen": "glass", "plastic": "plastic",
            "rubber": "plastic", "glow": "plastic", "blink": "plastic", "organic": "organic", "matte": "plastic"}

    def __init__(self, e, f, event=""):
        self.r = radius(e, f)
        vol, by = 0.0, {}
        for o in e["parts"]:
            d = o.dimensions
            v = max(1e-6, d.x * d.y * d.z) * 0.6
            fin = None
            for m in getattr(o.data, "materials", []) if o.data else []:
                if m and m.name != "ink":
                    fin = m.get("finish") or ("metal" if m.use_nodes and next(
                        (n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) is not None and next(
                        n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Metallic"].default_value > 0.5
                        else "plastic")
                    break
            fin = fin or "matte"
            by[fin] = by.get(fin, 0.0) + v
            vol += v
        self.finish = max(by, key=by.get) if by else "matte"
        self.kind = self.KIND.get(self.finish, "plastic")           # metal | plastic | glass | organic
        self.mass = sum(v * self.DENSITY.get(k, 1.5) for k, v in by.items()) * 1000      # kg, roughly
        self.bounce = self.BOUNCE.get(self.finish, 0.3)
        self.speed = _velocity(e, f).length
        self.rnd = random.Random(hash((e["root"].name, int(f), event)) & 0xFFFFFFFF)
        self.big = self.r > 1.2
        self.small = self.r < 0.3


# what burning looks like for each kind of stuff: (white-hot, middle, cool edge), glow, smoke colour, embers colour
FIRE = {"metal": ("#ffffff", "#ffd9a0", "#ff7a1a", 14.0, "#9ca3af", "#fff3c4"),
        "plastic": ("#ffe08a", "#ff7b1c", "#7c2d12", 7.0, "#27272a", "#ff9a3c"),
        "organic": ("#ffcf70", "#ff5a1f", "#5a1a0a", 6.0, "#57534e", "#d6d3d1"),
        "glass": ("#f0f9ff", "#bae6fd", "#f97316", 10.0, "#a1a1aa", "#e0f2fe")}


def _physics(b):
    g, drag = PHYSICS.get(b.get("_kind") or "room", PHYSICS["room"])
    floor = None if (b.get("_kind") == "space") else Vector(b.get("_origin", (0, 0, 0))).z + FLOOR
    return g, drag, floor


def ballistic(p0, v0, f0, n, g, drag, floor=None, rad=0.03, bounce=0.3, step=2):
    """[(frame, point)] of a thing thrown from p0 with velocity v0 (m/s): gravity, air drag, and a floor it lands on,
    bounces a little and settles on (None: no floor, e.g. space)."""
    out, pos, vel, dt = [], p0.copy(), v0.copy(), step / 30.0
    for k in range(0, n + 1, step):
        out.append((f0 + k, pos.copy()))
        vel.z -= g * dt
        vel *= max(0.0, 1.0 - drag * dt)
        pos += vel * dt
        if floor is not None and pos.z < floor + rad:
            pos.z = floor + rad
            vel = Vector((vel.x * 0.6, vel.y * 0.6, -vel.z * bounce if abs(vel.z) > 0.4 else 0.0))
    return out


def _velocity(e, f, span=4):
    """How fast and which way the thing is moving at frame f (m/s), from where it is just before and after."""
    a, b_ = center(e, max(1, f - span)), center(e, f + span)
    return (b_ - a) * (30.0 / (2 * span))


def fire_material(name, hot="#fff1b8", mid="#ff8a1f", cool="#c2410c", strength=9.0, alpha=0.9, seed=0.0, scale=3.5):
    """Flames that look like flames: a moving noise pattern mapped from white-hot through orange to dark red, glowing,
    fading out at its thin edges, see-through and casting no shadow. Cheap in Eevee (no simulation)."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.blend_method, m.shadow_method = "BLEND", "NONE"
    m["see_through"] = True
    nt = m.node_tree
    pr = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = scale, 6.0
    w = noise.inputs["W"]
    drv = w.driver_add("default_value").driver                   # the pattern boils, never repeats, its own per fire
    drv.expression = f"frame / 9 + {seed:.3f}"
    nt.links.new(tc.outputs["Generated"], noise.inputs["Vector"])
    grad = nt.nodes.new("ShaderNodeSeparateXYZ")                 # fades towards the flame's tip (+Z)
    nt.links.new(tc.outputs["Generated"], grad.inputs["Vector"])
    tip = nt.nodes.new("ShaderNodeMath")
    tip.operation = "SUBTRACT"
    tip.inputs[0].default_value = 1.0
    nt.links.new(grad.outputs["Z"], tip.inputs[1])
    mix = nt.nodes.new("ShaderNodeMath")
    mix.operation = "MULTIPLY"
    nt.links.new(noise.outputs["Fac"], mix.inputs[0])
    nt.links.new(tip.outputs[0], mix.inputs[1])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.08, (*rgb(cool), 1)
    els[1].position, els[1].color = 0.55, (*rgb(hot), 1)
    mid_el = els.new(0.3)
    mid_el.color = (*rgb(mid), 1)
    nt.links.new(mix.outputs[0], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], pr.inputs["Emission Color"])
    nt.links.new(ramp.outputs["Color"], pr.inputs["Base Color"])
    pr.inputs["Emission Strength"].default_value = strength
    a = nt.nodes.new("ShaderNodeMath")
    a.operation = "MULTIPLY"
    a.inputs[1].default_value = alpha * 1.8
    nt.links.new(mix.outputs[0], a.inputs[0])
    clamp = nt.nodes.new("ShaderNodeClamp")
    nt.links.new(a.outputs[0], clamp.inputs["Value"])
    nt.links.new(clamp.outputs["Result"], pr.inputs["Alpha"])
    return m


def soft_material(name, color, alpha=0.45):
    """Smoke, mist, fog puffs: soft cloudy see-through, never a solid ball."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.blend_method, m.shadow_method = "BLEND", "NONE"
    m["see_through"] = True
    nt = m.node_tree
    pr = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    pr.inputs["Base Color"].default_value = (*rgb(color), 1)
    pr.inputs["Roughness"].default_value = 1.0
    lw = nt.nodes.new("ShaderNodeLayerWeight")                    # thin at its edges, like a puff of smoke
    lw.inputs["Blend"].default_value = 0.6
    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    nt.links.new(lw.outputs["Facing"], inv.inputs[1])
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 4.0
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(inv.outputs[0], mul.inputs[0])
    nt.links.new(noise.outputs["Fac"], mul.inputs[1])
    amt = nt.nodes.new("ShaderNodeMath")
    amt.operation = "MULTIPLY"
    amt.inputs[1].default_value = alpha * 2.2
    nt.links.new(mul.outputs[0], amt.inputs[0])
    nt.links.new(amt.outputs[0], pr.inputs["Alpha"])
    m["alpha_amount"] = amt.name                                   # smoke() fades it through this node
    return m


def flame_material(name, strength=8.0):
    """One material for a whole fire: each flame puff carries its own colour and opacity (object colour, keyed over
    its life: white-hot -> orange -> deep red -> smoke), with soft, boiling edges. No hard shapes."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.blend_method, m.shadow_method = "BLEND", "NONE"
    m.show_transparent_back = False
    m["see_through"] = True
    nt = m.node_tree
    pr = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    info = nt.nodes.new("ShaderNodeObjectInfo")
    nt.links.new(info.outputs["Color"], pr.inputs["Emission Color"])
    nt.links.new(info.outputs["Color"], pr.inputs["Base Color"])
    pr.inputs["Emission Strength"].default_value = strength
    lw = nt.nodes.new("ShaderNodeLayerWeight")                 # thin and soft at its edges, dense in its heart
    lw.inputs["Blend"].default_value = 0.55
    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    nt.links.new(lw.outputs["Facing"], inv.inputs[1])
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = 5.0, 4.0
    noise.inputs["W"].driver_add("default_value").driver.expression = "frame / 6"
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    soft = nt.nodes.new("ShaderNodeMath")
    soft.operation = "MULTIPLY"
    nt.links.new(inv.outputs[0], soft.inputs[0])
    nt.links.new(noise.outputs["Fac"], soft.inputs[1])
    amt = nt.nodes.new("ShaderNodeMath")
    amt.operation = "MULTIPLY"
    nt.links.new(soft.outputs[0], amt.inputs[0])
    nt.links.new(info.outputs["Alpha"], amt.inputs[1])
    boost = nt.nodes.new("ShaderNodeMath")
    boost.operation, boost.use_clamp = "MULTIPLY", True
    boost.inputs[1].default_value = 2.6
    nt.links.new(amt.outputs[0], boost.inputs[0])
    nt.links.new(boost.outputs[0], pr.inputs["Alpha"])
    return m


def fire_trail(e, f0, f1, size=1.0, up=Vector((0, 0, 1)), t=None):
    """Real-looking flames streaming off a burning thing: a stream of soft, boiling flame puffs born at its trailing
    side, each glowing white-hot, then orange, deep red, and fading into smoke as it falls behind (or rises, if it
    stands still). Adapts to the thing: its stuff sets the colours (metal white-hot, plastic orange with dark smoke,
    organic red), its size sets how big and how many puffs, its speed how long the trail streams out, and each fire
    has its own random pattern."""
    t = t or Traits(e, f0, "fire")
    hot, mid, cool, glow, smoke_c = FIRE[t.kind][:5]
    rr = t.rnd
    mat = flame_material("fire.flame", strength=glow * 0.7)
    r = radius(e, f0) * size
    stages = [(0.0, "#ffffff", 0.0), (0.12, hot, 0.95), (0.4, mid, 0.85), (0.72, cool, 0.5), (1.0, smoke_c, 0.0)]
    per = 2 if t.big else 1
    puffs = []
    for f in range(f0, f1, 2):
        v = _velocity(e, f)
        trail = (-v).normalized() if v.length > 0.25 else up
        c = center(e, f)
        ramp = min(1.0, (f - f0 + 2) / 12.0)                       # catches, then roars
        for _ in range(per):
            life = rr.randint(10, 18) + (6 if t.big else 0)
            jitter = Vector((rr.uniform(-1, 1), rr.uniform(-1, 1), rr.uniform(-1, 1))) * r * 0.35
            p0 = c + trail * r * 0.55 + jitter
            drift = v * 0.35 + trail * (r * 1.6 + min(4.0, v.length) * 0.6) + (up * r * 0.6 if v.length < 0.25 else Vector())
            o = shape("sphere", (r * 0.7,) * 3, "fire.puff")      # light: the shader makes it soft and boiling
            o.data.materials.append(mat)
            s0 = rr.uniform(0.35, 0.6) * ramp
            _hidden_until(o, f, f + life + 1)
            for k in range(0, life + 1, 2):
                u = k / life
                o.location = p0 + drift * (k / 30.0)
                o.keyframe_insert("location", frame=f + k)
                grow = s0 * (1.0 + 1.6 * u)
                o.scale = (grow, grow, grow * (1.0 + 0.6 * u))
                o.keyframe_insert("scale", frame=f + k)
                for (u0, c0, a0), (u1, c1, a1) in zip(stages, stages[1:]):
                    if u0 <= u <= u1:
                        w = (u - u0) / max(1e-6, u1 - u0)
                        col = Vector(rgb(c0)).lerp(Vector(rgb(c1)), w)
                        o.color = (*col, (a0 + (a1 - a0) * w) * ramp)
                        o.keyframe_insert("color", frame=f + k)
                        break
            puffs.append(o)
    return puffs


def embers(e, f0, f1, b, count=None, color=None, size=0.03, t=None):
    """Glowing bits thrown off a burning or breaking thing, each flying under the place's physics (they fall in a
    room, drift in space) and burning out. Adapts: more and brighter sparks from metal, orange drips from plastic,
    grey ash from organic stuff; bigger things shed more, faster things throw them further."""
    t = t or Traits(e, f0, "embers")
    g, drag, floor = _physics(b)
    r = radius(e, f0)
    if count is None:
        count = int(min(30, max(6, 6 + r * 12) * (1.6 if t.kind == "metal" else 1.0)))
    color = color or FIRE[t.kind][5]
    _rnd.seed(t.rnd.random())
    for i in range(count):
        t0 = f0 + int((f1 - f0) * i / max(1, count))
        life = _rnd.randint(14, 30)
        c = center(e, t0)
        v = _velocity(e, t0)
        back = (-v).normalized() if v.length > 0.25 else Vector((0, 0, 1))
        jitter = Vector((_rnd.uniform(-1, 1), _rnd.uniform(-1, 1), _rnd.uniform(-1, 1))).normalized()
        v0 = v * 0.6 + (back * 0.8 + jitter * 0.6).normalized() * max(0.6, r * 1.8)
        o = _piece("sphere", (size * max(0.6, min(r, 2.0)),) * 3, color, "glow", c, "ember")
        principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 10
        _hidden_until(o, t0, t0 + life + 1)
        for f, pt in ballistic(c + jitter * r * 0.3, v0, t0, life, g * 0.3, max(drag, 1.2), floor):
            key(o, "location", f, pt)
        key(o, "scale", t0 + life - 1, (0.2, 0.2, 0.2))


def drag_streaks(e, f0, f1, flow=None, count=None, color="#a5f3fc", strength=None):
    """Air rushing past a moving thing (relative wind): thin bright streaks that come at it from ahead and slide off
    behind, bending round it. Shows drag and thin atmosphere as air, not as dots."""
    r = radius(e, f0)
    sp = _velocity(e, f0).length
    if strength is None:                       # faster things meet more air, harder: more, quicker streaks
        strength = max(0.5, min(2.0, 0.6 + sp / 2.5))
    if count is None:
        count = int(max(8, min(28, 8 + sp * 4 + r * 4)))
    for i in range(count):
        t0 = f0 + int((f1 - f0) * i / max(1, count))
        dur = max(8, int(14 / max(0.4, strength)))
        if t0 + dur > f1 + 6:
            break
        v = _velocity(e, t0)
        d = flow.normalized() if flow is not None else ((-v).normalized() if v.length > 0.2 else Vector((-1, 0, 0)))
        side = d.cross(Vector((0, 0, 1)))
        side = side.normalized() if side.length > 1e-3 else Vector((0, 1, 0))
        upv = d.cross(side).normalized()
        a, h = _rnd.uniform(0, 2 * math.pi), _rnd.uniform(0.6, 1.4) * r
        off = side * math.cos(a) * h + upv * math.sin(a) * h
        o = _piece("capsule", (0.012 * max(1, r), 0.012 * max(1, r), r * 0.9), color, "glow", center(e, t0), "streak")
        m = o.data.materials[0]
        principled(m).inputs["Emission Strength"].default_value = 3.0
        m.blend_method, m.shadow_method = "BLEND", "NONE"
        principled(m).inputs["Alpha"].default_value = 0.7
        o.rotation_mode = "QUATERNION"
        o.rotation_quaternion = d.to_track_quat("Z", "Y")
        _hidden_until(o, t0, t0 + dur + 1)
        for k in range(0, dur + 1, 2):
            u = k / dur
            c = center(e, t0 + k)
            bend = off * (1.0 + 0.35 * math.sin(math.pi * u))          # parts round the thing as it passes
            key(o, "location", t0 + k, c - d * r * 2.2 + d * r * 4.4 * u + bend)




# --- what flows between two things, drawn as itself (owner, 2026-12-22: "electricity or water or air shouldn't move
# same way") -------------------------------------------------------------------------------------------------------
def _moving_piece(points, f0, n, color, thick, length=0.18, name="pulse", soft=False, alpha=0.5, strength=8.0):
    """A short piece that runs along a path from start to end in n frames (an electric pulse in a cable, a wisp of
    wind): a tube whose visible stretch slides along it, invisible before and after."""
    o = shape("tube", (thick, thick, thick), name, points=[tuple(p) for p in points])
    m = soft_material(name, color, alpha) if soft else material(name, color, "glow")
    if not soft:
        principled(m).inputs["Emission Strength"].default_value = strength
    o.data.materials.append(m)
    cu = o.data
    for attr in ("bevel_factor_mapping_start", "bevel_factor_mapping_end"):
        try:
            setattr(cu, attr, "SPLINE")
        except Exception:
            pass
    for f, a, z in ((max(1, f0 - 1), 0.0, 0.0), (f0, 0.0, 0.0), (f0 + max(1, round(n * (1 - length))), 1.0 - length, 1.0),
                    (f0 + n, 1.0, 1.0)):
        cu.bevel_factor_start, cu.bevel_factor_end = a, z
        cu.keyframe_insert("bevel_factor_start", frame=f)
        cu.keyframe_insert("bevel_factor_end", frame=f)
    # the head leads: the end runs ahead first, the tail follows
    for fc in (cu.animation_data.action.fcurves if cu.animation_data and cu.animation_data.action else []):
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
    return o


def _floor_path(a_e, b_e, f, tgt=None, n=10):
    """A cable's way from one thing to another: down from the first, along the floor, up into the second (things in
    the air or in space get a hanging curve between them instead)."""
    alo, ahi = bounds(a_e, f)
    if b_e is not None:
        blo, bhi = bounds(b_e, f)
    else:
        blo = bhi = tgt
    a = Vector(((alo.x + ahi.x) / 2, (alo.y + ahi.y) / 2, alo.z + min(0.35, (ahi.z - alo.z) * 0.3)))
    b = Vector(((blo.x + bhi.x) / 2, (blo.y + bhi.y) / 2, blo.z + min(0.35, (bhi.z - blo.z) * 0.3)))
    if alo.z > FLOOR + 0.6 or blo.z > FLOOR + 0.6:
        sag = max(0.3, (b - a).length * 0.12)
        return [a.lerp(b, i / n) - Vector((0, 0, sag * 4 * (i / n) * (1 - i / n))) for i in range(n + 1)]
    lift = 0.04
    a0, b0 = Vector((a.x, a.y, lift)), Vector((b.x, b.y, lift))
    flat = [a0.lerp(b0, i / (n - 2)) for i in range(n - 1)]
    return [a] + flat + [b]


def _zigzag(p, q, k, rr, amp=0.12):
    """A jagged lightning line from p to q (k kinks)."""
    d = q - p
    side = d.cross(Vector((0, 0, 1)))
    side = side.normalized() if side.length > 1e-4 else Vector((1, 0, 0))
    up = d.cross(side).normalized() if d.length > 1e-4 else Vector((0, 0, 1))
    pts = [p]
    for i in range(1, k):
        t = i / k
        pts.append(p + d * t + side * rr.uniform(-amp, amp) + up * rr.uniform(-amp, amp))
    return pts + [q]


def _flow_electricity(e, te, tgt, b, f0, n, r):
    """Power runs along a cable: a dark cable (the one "connect" laid, or a new one along the floor), bright pulses
    racing through it, and the arrival crackling with little lightning bolts into the thing it powers."""
    to = b.get("to") if isinstance(b.get("to"), str) else "x"
    path = (e.get("wire_paths") or {}).get(to)
    if not path:
        path = _floor_path(e, te, f0, tgt)
        cable = wire(path, f0, "#1f2937", thick=0.045, grow=8, name="cable")
        principled(cable.data.materials[0]).inputs["Emission Strength"].default_value = 0.0
    count = max(3, min(int(b.get("count", 6)), 14))
    col = b.get("color") or "#fde68a"
    trip = max(8, min(16, n // 3))
    gap = max(2, (n - trip - 8) // count)
    for k in range(count):
        _moving_piece(path, f0 + 8 + k * gap, trip, "#fffbeb", 0.06, length=0.16, name="pulse", strength=16)
        _moving_piece(path, f0 + 8 + k * gap, trip, col, 0.11, length=0.22, name="pulse_glow", soft=True, alpha=0.35)
    end = path[-1]
    rr = random.Random(hash((round(end.x, 2), f0)))
    hit = center(te, f0) if te is not None else tgt
    for t in range(f0 + 8 + trip, f0 + n, 5):            # crackle: a fresh bolt every few frames, each on for 2
        bolt = shape("tube", (0.02, 0.02, 0.02), "bolt", points=[tuple(p) for p in _zigzag(end, end.lerp(hit, 0.5), 5, rr)])
        bolt.data.materials.append(_bolt_mat())
        _hidden_until(bolt, t, t + 2)
    if te is not None:
        flash(te, f0 + 8 + trip, 2.4, 12)
    return [(f0 + 8, "zap"), (f0 + 8 + trip, "zap")]


_BOLT = {}


def _bolt_mat():
    if "m" not in _BOLT:
        m = material("bolt", "#e0f2fe", "glow")
        principled(m).inputs["Emission Strength"].default_value = 20
        _BOLT["m"] = m
    return _BOLT["m"]


def _flow_liquid(e, te, tgt, b, f0, n, r):
    """Liquid flows in a pipe: a clear pipe, the liquid filling it from the source to the target, bubbles drifting
    along inside, and a ripple where it arrives."""
    path = _floor_path(e, te, f0, tgt)
    col = b.get("color") or "#38bdf8"
    pipe = shape("tube", (0.14, 0.14, 0.14), "pipe", points=[tuple(p) for p in path])
    pipe.data.materials.append(material("pipe", "#e0f2fe", "glass"))
    _hidden_until(pipe, f0)
    fill = max(10, int(n * 0.45))
    liquid = wire(path, f0 + 2, col, thick=0.1, grow=fill, name="liquid")
    principled(liquid.data.materials[0]).inputs["Emission Strength"].default_value = 1.2
    count = max(4, min(int(b.get("count", 8)), 16))
    trip = max(16, int(n * 0.6))
    for k in range(count):
        start = f0 + 4 + k * max(2, (n - trip) // count)
        travel(path, start, trip, "#f0f9ff", size=0.03, name="bubble")
    if te is not None:
        ring(path[-1], f0 + 2 + fill, max(0.3, radius(te, f0) * 0.5), color=col)
    return [(f0, "swish")]


def _flow_air(e, te, tgt, b, f0, n, r, color="#e0f2fe", alpha=0.35, name="wisp"):
    """Air blows in soft streaks: thin see-through wisps, each on a slightly different line, drifting along."""
    lo, hi = bounds(e, f0)
    rr = random.Random(hash((e["root"].name, f0)))
    base = _stream_path(e, te, tgt, f0, b)
    count = max(5, min(int(b.get("count", 10)), 18))
    trip = max(14, min(36, n // 2))
    for k in range(count):
        off = Vector((rr.uniform(-1, 1), rr.uniform(-1, 1), rr.uniform(-0.6, 0.6))) * max(0.15, radius(e, f0) * 0.4)
        pts = [p + off * (1 - abs(2 * i / (len(base) - 1) - 1) * 0.5) for i, p in enumerate(base)]
        _moving_piece(pts, f0 + k * max(1, (n - trip) // count), trip, color, 0.025, length=0.35, name=name,
                      soft=True, alpha=alpha)
    return [(f0, "whoosh")]


def _flow_gas(e, te, tgt, b, f0, n, r):
    """Steam or smoke drifts along in puffs, rising and spreading as it goes."""
    path = _stream_path(e, te, tgt, f0, b)
    col = b.get("color") or "#e5e7eb"
    step = max(2, n // (len(path) * 2))
    for k in range(2):
        for i, p in enumerate(path):
            smoke(p, f0 + k * n // 3 + i * step, n=1, size=0.25 + 0.05 * i, color=col, dur=30, rise=True)
    return [(f0, "hiss")]


def _flow_heat(e, te, tgt, b, f0, n, r):
    """Heat shimmers across in warm, wavering streaks, and the target warms up."""
    cues = _flow_air(e, te, tgt, b, f0, n, r, color=b.get("color") or "#fb923c", alpha=0.3, name="shimmer")
    if te is not None:
        emit(te, [(f0 + n // 2, 0.0), (f0 + n, 1.6)], color=rgb("#f97316"))
    return cues


# each kind of stream owns a colour family; a script's colour only picks a shade inside it (2026-12-24: code
# streamed as pink dots - barely visible and nothing like a program running)
KIND_COLORS = {"data": ("#22c55e", "#4ade80", "#16a34a", "#86efac"),          # terminal green
               "signal": ("#cbd5e1", "#94a3b8", "#e2e8f0")}                   # grey waves


def _kind_color(kind, given, rr):
    import colorsys
    fam = KIND_COLORS.get(kind)
    if not fam:
        return given
    if given:
        try:
            h = given.lstrip("#")
            r_, g_, b_ = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
            hue, lig, sat = colorsys.rgb_to_hls(r_, g_, b_)
            if (kind == "data" and 0.22 <= hue <= 0.45 and sat > 0.3) or (kind == "signal" and sat < 0.2):
                return given
        except (ValueError, IndexError):
            pass
    return rr.choice(fam)


def _flow_signal(e, te, tgt, b, f0, n, r):
    """Signals (radio, wifi, frequency) ripple across in soft grey waves."""
    rr = random.Random(hash((e["root"].name, f0, "sig")))
    return _flow_air(e, te, tgt, b, f0, n, r, color=_kind_color("signal", b.get("color"), rr), alpha=0.55,
                     name="wave")


def _flow_data(e, te, tgt, b, f0, n, r):
    """Data, drawn as data (2026-12-23: it still flowed as tiny pink dots on a thread, nearly invisible on a white
    lab): big glowing 0s and 1s, code blocks or bright packets with streaks, one style per stream (from its own
    seed), each piece inked dark round its edge so it reads on a light wall as well as a dark one, sized to the
    distance it crosses."""
    rr = random.Random(f"{e['root'].name}|{f0}|{b.get('to')}")
    style = b.get("style") if b.get("style") in ("bits", "blocks", "packets") else rr.choice(("bits", "blocks", "packets"))
    col = _kind_color("data", b.get("color"), rr)
    span = (center(e, f0) - tgt).length
    size = max(0.07, min(0.35, span * 0.05))
    count = max(4, min(int(b.get("count", 8)), 16))
    trip = max(12, int(min(n, 2.0 * 30) * 0.55))
    ink = material("data.ink", "#060912", "matte")
    for k in range(count):
        start = f0 + k * max(1, (n - trip) // max(1, count - 1))
        path = _stream_path(e, te, tgt, start + trip, b, k)
        if style == "bits":
            o = shape("text", (1, 1, size * 1.6), "packet", text=rr.choice(("0", "1", "1", "0", "01", "10")))
            o.data.materials.append(material("data.bit", _vivid(col), "glow"))
            principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 6
            o.data.extrude, o.data.bevel_depth = size * 0.12, size * 0.04
            o.rotation_euler = (math.pi / 2, 0, 0)
        elif style == "blocks":                      # a little card of code: a dark tile with bright lines on it
            o = _piece("round_box", (size * 2.2, size * 0.35, size * 1.5), "#0f172a", "plastic", path[0], "packet")
            for j in range(3):
                ln = _piece("box", (size * rr.uniform(0.9, 1.8), size * 0.05, size * 0.18), col, "glow",
                            Vector((-size * 0.2, -size * 0.2, size * (0.45 - 0.42 * j))), "packet")
                ln.parent = o
        else:
            o = _piece("round_box", (size * 1.4, size, size), _vivid(col), "glow", path[0], "packet")
            principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 8
        if o.type == "MESH" and style != "blocks":     # a dark rim: it reads on light and dark backgrounds
            m = o.modifiers.new("ink", "SOLIDIFY")
            m.thickness, m.offset, m.use_flip_normals, m.material_offset = -size * 0.08, 1, True, 1
            o.data.materials.append(ink)
        o.location = path[0]
        _hidden_until(o, start, start + trip + 1)
        for i, q in enumerate(path):
            key(o, "location", start + round(trip * i / (len(path) - 1)), q)
        interp(o, "location", "LINEAR")
        if style == "bits":                          # tumbling a little as it goes
            key(o, "rotation_euler", start, (math.pi / 2, 0, rr.uniform(-0.4, 0.4)))
            key(o, "rotation_euler", start + trip, (math.pi / 2, 0, rr.uniform(-0.4, 0.4)))
        if k % 2 == 0:
            def at(ff, path=path, start=start):            # where it is at frame ff, along its path
                u = max(0.0, min(1.0, (ff - start) / trip)) * (len(path) - 1)
                i = min(int(u), len(path) - 2)
                return path[i].lerp(path[i + 1], u - i)
            speed_lines(at, start + 2, start + trip - 2, color=col, every=3)
    if te is not None:
        flash(te, f0 + trip, 2.0, 10)
    return [(f0, "whoosh"), (f0 + trip, "blip_up")] + ([(f0 + n // 2, "zap")] if n > 40 else [])


WORD_STYLES = ("crawl", "hop", "swarm", "march", "drip")


def _flow_words(e, te, tgt, b, f0, n, r):
    """Words leaving one thing and getting into another, letter by letter (a building block, owner 2026-12-24:
    pictures must be invented per film, never one canned action): text hidden on a page crawling into a robot's
    head, a rumour hopping from ear to ear, spam marching into an inbox. The letters are the source's own words
    ("text", else its first text part, which empties as they leave); HOW they travel is picked per stream from its
    own seed unless "style" says: crawl (down onto the surface, wriggling along, climbing up the target), hop (in
    little bounces), swarm (a buzzing cloud that funnels in), march (single file, bobbing), drip (falling off the
    edge first). Each letter shrinks into the target as it arrives."""
    rr = random.Random(f"{e['root'].name}|{f0}|{b.get('to')}|words")
    src_txt = next((o for o in e["parts"] if o.type == "FONT" and o.data.body.strip()), None)
    text = str(b.get("text") or (src_txt.data.body if src_txt else "") or "WORDS")[:24]
    letters = [ch for ch in text if not ch.isspace()][:18]
    style = b.get("style") if b.get("style") in WORD_STYLES else rr.choice(WORD_STYLES)
    _frame(f0)
    lo, hi = bounds(e, f0)
    if src_txt is not None:                          # they leave from where the words are written
        s0 = src_txt.matrix_world.translation.copy()
        size = max(0.04, min(0.18, src_txt.matrix_world.to_scale().z * src_txt.data.size * 0.9))
    else:
        s0 = (lo + hi) / 2
        size = max(0.05, min(0.2, (hi - lo).length * 0.08))
    col = b.get("color")
    if not col and src_txt is not None and src_txt.data.materials:   # the words keep the colour they're written in
        m_ = src_txt.data.materials[0]
        bs = principled(m_) if m_.use_nodes else None
        rgb_ = None
        if bs is not None:
            em = bs.inputs.get("Emission Color")
            rgb_ = em.default_value[:3] if em is not None and bs.inputs["Emission Strength"].default_value > 0 \
                else bs.inputs["Base Color"].default_value[:3]
        rgb_ = rgb_ or m_.diffuse_color[:3]
        col = "#%02x%02x%02x" % tuple(int(max(0.0, min(1.0, v)) ** (1 / 2.2) * 255) for v in rgb_)
    col = col or "#ef4444"
    mat = material(f"words.{e['root'].name}.{f0}", _vivid(col), "glow")
    principled(mat).inputs["Emission Strength"].default_value = 4
    entry = tgt
    if te is not None:                               # INTO its head: one entry point on the head's surface, facing
        head = next((o for o in te["parts"] if re.search(r"(^|\\.)head", o.name) and o.type == "MESH"), None)
        if head is not None:                         # where the words come from (2026-12-24: aimed at the middle
            hl, hh = Vector((1e9,) * 3), Vector((-1e9,) * 3)    # of the head, they flew straight through it)
            for v in head.bound_box:
                w = head.matrix_world @ Vector(v)
                hl, hh = Vector(map(min, hl, w)), Vector(map(max, hh, w))
        else:
            tlo, thi = bounds(te, f0)
            hl, hh = Vector((tlo.x, tlo.y, thi.z - (thi.z - tlo.z) * 0.3)), thi
        hc, hr = (hl + hh) / 2, min(hh.x - hl.x, hh.y - hl.y, hh.z - hl.z) / 2
        toward = s0 - hc
        toward = toward.normalized() if toward.length > 1e-4 else Vector((0, -1, 0))
        entry = hc + toward * hr * 0.92
        tgt = entry
    # big enough to read in the shot that shows them travelling: the words on a laptop screen are 3 cm tall,
    # which vanished at medium distance (2026-12-24)
    small = size
    size = max(size, min(0.16, max(0.07, (tgt - s0).length * 0.07)))
    # they peel off the FRONT of the screen, along the line they were written on (from a fixed offset they started
    # behind the lid and came through it)
    if src_txt is not None:
        m3 = src_txt.matrix_world.to_3x3()
        normal, xaxis = (m3 @ Vector((0, 0, 1))).normalized(), (m3 @ Vector((1, 0, 0))).normalized()
    else:
        normal, xaxis = (tgt - s0).normalized(), Vector((1, 0, 0))
    # ...and never from behind it: the hidden words sat 1 cm BEHIND the laptop's screen, so the letters still came
    # out through it (owner, 2026-12-24). If the thing (or what it sits on) has a screen, they start just in front
    # of the screen's face, on the side facing where they are going.
    holder_root = e["root"]
    while holder_root.parent is not None:
        holder_root = holder_root.parent
    scr = next((o for o in [holder_root, *holder_root.children_recursive] if o.type == "MESH"
                and re.search(r"\.(screen|display|monitor|page)", o.name)), None)
    if scr is not None:
        sm = scr.matrix_world
        pts_ = [sm @ Vector(v) for v in scr.bound_box]
        sc_ = sum(pts_, Vector()) / 8
        dims = [(sm.to_3x3() @ Vector(ax)).length * (max(v[i] for v in scr.bound_box) - min(v[i] for v in scr.bound_box))
                for i, ax in enumerate(((1, 0, 0), (0, 1, 0), (0, 0, 1)))]
        thin = dims.index(min(dims))
        nrm = (sm.to_3x3() @ Vector([1.0 if i == thin else 0.0 for i in range(3)])).normalized()
        if nrm.dot(tgt - sc_) < 0:
            nrm = -nrm
        s0 = sc_ + nrm * (dims[thin] / 2 + 0.03)
        normal = nrm
    ground = lo.z if style in ("crawl", "march", "drip") else None
    m = len(letters)
    trip = max(16, int(n * 0.55))
    gap = max(1, (n - trip - 4) // max(1, m))
    span = (tgt - s0).length
    out = [(f0, "words")]
    if src_txt is not None:                          # the page empties as its words leave it
        sc0 = tuple(src_txt.scale)
        key(src_txt, "scale", f0, sc0)
        key(src_txt, "scale", f0 + gap * m, (0, 0, 0))
    glow = None
    if te is not None:                               # the entry point glows a little as each letter goes in
        glow = _piece("sphere", (size * 0.9,) * 3, col, "glow", entry, "packet")
        glow.scale = (0, 0, 0)
        key(glow, "scale", 1, (0, 0, 0))
    for k, ch in enumerate(letters):
        o = shape("text", (1, 1, size * 1.3), "packet", text=ch)
        o.data.materials.append(mat)
        o.data.extrude = size * 0.1
        start = s0 + xaxis * ((k - (m - 1) / 2) * small * 0.75) + normal * 0.03
        f_go = f0 + k * gap
        pts = []
        steps = 10
        side = Vector((-(tgt - start).y, (tgt - start).x, 0))
        side = side.normalized() if side.length > 1e-4 else Vector((1, 0, 0))
        lift = start + normal * max(0.08, span * 0.12)          # first straight out of the screen
        for i in range(steps + 1):
            u = i / steps
            if i == 0:
                pts.append(start)
                continue
            if i == 1:
                pts.append(lift)
                continue
            uu = (i - 1) / (steps - 1)
            p = lift.lerp(tgt, uu)
            fade = 1 - max(0.0, (uu - 0.75) / 0.25)          # every style straightens out onto the entry point
            if style == "crawl" and ground is not None:      # down to the surface, along it wriggling, then up
                down = min(1.0, uu * 4)
                climb = max(0.0, (uu - 0.65) / 0.35)
                z0 = lift.z * (1 - down) + ground * down
                p.z = z0 + (tgt.z - z0) * climb if climb else z0
                p += side * math.sin(uu * 14 + k) * size * 0.6 * fade
            elif style == "march" and ground is not None:
                p.z = (ground + abs(math.sin(uu * 22 + k * 0.7)) * size * 0.8) if uu < 0.7 else \
                    ground + (tgt.z - ground) * (uu - 0.7) / 0.3
            elif style == "hop":
                p.z += abs(math.sin(uu * math.pi * 4)) * max(0.15, span * 0.12) * fade
            elif style == "swarm":                   # buzzing cloud that narrows as it funnels in
                w = (1 - uu) * max(0.2, span * 0.18) * fade
                p += Vector((rr.uniform(-w, w), rr.uniform(-w, w), rr.uniform(-w, w) * 0.6))
            elif ground is not None:                 # drip: falls off the edge, flows along, then up
                if uu < 0.25:
                    p = lift.lerp(Vector((lift.x, lift.y, ground)), uu / 0.25)
                else:
                    q = Vector((lift.x, lift.y, ground)).lerp(tgt, (uu - 0.25) / 0.75)
                    q.z = ground + (tgt.z - ground) * max(0.0, (uu - 0.7) / 0.3)
                    p = q
            pts.append(p)
        o.location = pts[0]
        _hidden_until(o, f_go, f_go + trip + 2)
        for i, q in enumerate(pts):
            key(o, "location", f_go + round(trip * i / steps), q)
        s_small = small / size
        key(o, "scale", f_go, (s_small, s_small, s_small))         # peels off at its own size, grows as it leaves
        key(o, "scale", f_go + max(2, trip // 5), (1, 1, 1))
        key(o, "scale", f_go + trip - 4, (1, 1, 1))
        key(o, "scale", f_go + trip, (0.15, 0.15, 1.6))              # sucked in AT the surface, stretched
        key(o, "scale", f_go + trip + 1, (0, 0, 0))
        o["face_camera"] = True
        if glow is not None:
            key(glow, "scale", f_go + trip - 1, (0.3, 0.3, 0.3))
            key(glow, "scale", f_go + trip + 1, (1, 1, 1))
            key(glow, "scale", f_go + trip + 4, (0.3, 0.3, 0.3))
        if k % 3 == 0:
            out.append((f_go + trip, "blip_up"))
    if glow is not None:
        key(glow, "scale", f0 + (m - 1) * gap + trip + 8, (0, 0, 0))
    if te is not None:
        flash(te, f0 + gap * m + trip, 2.0, 10)
        te["_words_in"] = f0 + (m - 1) * gap + trip + 2       # when the last letter has gone in (show_on_face waits)
    return out


FLOWS = {"electricity": _flow_electricity, "liquid": _flow_liquid, "air": _flow_air, "gas": _flow_gas,
         "heat": _flow_heat, "data": _flow_data, "signal": _flow_signal, "words": _flow_words}


def entrance(e, root, d, b, f0, n, r, loc0):
    """How a thing arrives (or leaves): style + energy, so no two entrances in a film match. -> sound cues"""
    st, en = b.get("style"), float(b.get("energy", 0.6))
    sc = root.scale.copy() if root.scale.length > 0.01 else Vector((1, 1, 1))
    rz = root.rotation_euler.z
    over = 1.05 + 0.18 * en                                 # how far it overshoots before it settles
    if d in ("appear", "grow_in"):
        st = st or "pop"
        if st == "spin":                                     # whirls in while it grows
            key(root, "scale", f0, (0, 0, 0))
            key(root, "rotation_euler", f0, (0, 0, rz - math.pi * (1 + en)))
            key(root, "scale", f0 + int(n * .7), sc * over)
            key(root, "rotation_euler", f0 + int(n * .7), (0, 0, rz + 0.1))
            key(root, "scale", f0 + n, sc)
            key(root, "rotation_euler", f0 + n, (0, 0, rz))
            return [(f0, "swish")]
        if st == "unfold":                                   # flat first, then folds up into shape
            key(root, "scale", f0, (sc.x * 0.05, sc.y, sc.z * 0.05))
            key(root, "scale", f0 + int(n * .45), (sc.x * over, sc.y, sc.z * 0.08))
            key(root, "scale", f0 + int(n * .85), (sc.x, sc.y, sc.z * over))
            key(root, "scale", f0 + n, sc)
            return [(f0, "click"), (f0 + int(n * .45), "swish")]
        if st == "bounce":                                   # drops from just above and bounces to a stop
            key(root, "scale", f0, sc * 0.6)
            for k_, (h, sq) in enumerate(((0.9, 1.0), (0.0, 0.8), (0.35 * en, 1.05), (0.0, 0.92), (0.0, 1.0))):
                fr = f0 + round(n * k_ / 4)
                key(root, "location", fr, loc0 + Vector((0, 0, h * r)))
                key(root, "scale", fr, (sc.x * (2 - sq), sc.y * (2 - sq), sc.z * sq))
            return [(f0 + n // 4, "boing")]
        if st == "flicker":                                  # blinks in like a hologram switching on
            for k_, v in enumerate((0, 1, 0, 1, 0.0, 1, 1)):
                fr = f0 + round(n * k_ / 6)
                key(root, "scale", fr, sc * v if v else (0, 0, 0))
                for fc in (root.animation_data.action.fcurves if root.animation_data else []):
                    if fc.data_path == "scale":
                        for kp in fc.keyframe_points:
                            if abs(kp.co.x - fr) < 0.5:
                                kp.interpolation = "CONSTANT"
            return [(f0, "zap")]
        key(root, "scale", f0, (0, 0, 0))                    # pop
        key(root, "scale", f0 + int(n * .6), sc * over)
        key(root, "scale", f0 + int(n * .8), sc * (2 - over) ** 0.3)
        key(root, "scale", f0 + n, sc)
        return [(f0, "pop")]
    if d == "drop_in":
        st = st or "thud"
        tip = 0.15 + 0.35 * en
        start_h = (3.2 * r + 1) * (0.6 + 0.6 * en)
        key(root, "scale", f0, sc)
        if st == "float":                                    # drifts down gently and settles
            key(root, "location", f0, loc0 + Vector((0, 0, start_h)))
            key(root, "rotation_euler", f0, (0.12, -0.08, rz + 0.3))
            key(root, "location", f0 + int(n * .85), loc0 + Vector((0, 0, 0.05 * r)))
            key(root, "rotation_euler", f0 + int(n * .85), (0, 0, rz))
            key(root, "location", f0 + n, loc0)
            return [(f0 + n, "thud")]
        key(root, "location", f0, loc0 + Vector((0, 0, start_h)))
        spin = math.pi * 2 * (1 if st == "spin" else 0)
        key(root, "rotation_euler", f0, (tip, -tip * 0.7, rz + 0.4 + spin))
        land = f0 + int(n * (.4 + 0.25 * (1 - en)))
        key(root, "location", land, loc0)
        key(root, "rotation_euler", land, (0, 0, rz))
        squash = 0.85 - 0.15 * en
        key(root, "scale", land, (sc.x * (2 - squash), sc.y * (2 - squash), sc.z * squash))
        key(root, "scale", land + 4, (sc.x * 0.95, sc.y * 0.95, sc.z * 1.08))
        hops = (0.12 * r,) if st != "bounce" else (0.45 * r * (0.5 + en), 0.15 * r)
        fr = land
        for h in hops:
            key(root, "location", fr + 6, loc0 + Vector((0, 0, h)))
            key(root, "location", fr + 11, loc0)
            fr += 11
        key(root, "scale", fr, sc)
        b["_shake"] = (land, 0.25 + 0.5 * en)
        return [(land, "thud")] + ([(land + 11, "boing")] if st == "bounce" else [])
    if d == "slide_in":
        st = st or "skid"
        side = -1 if b.get("from", "left") == "left" else 1
        dist = 4 * r + 2.5
        key(root, "scale", f0, sc)
        key(root, "location", f0, loc0 + Vector((side * dist, 0, 0)))
        if st == "glide":                                    # eases in, no fuss
            key(root, "location", f0 + n, loc0)
            return [(f0, "swish")]
        stop = f0 + int(n * (0.55 + 0.2 * (1 - en)))
        key(root, "location", stop, loc0 - Vector((side * (0.08 + 0.2 * en) * r, 0, 0)))
        if st == "wobble":                                   # stops short and rocks on the spot
            key(root, "rotation_euler", stop, (0, side * 0.12 * (0.5 + en), rz))
            key(root, "rotation_euler", stop + 5, (0, -side * 0.07, rz))
            key(root, "rotation_euler", stop + 10, (0, 0, rz))
        else:                                                # skids: leans into the stop, a puff of dust
            key(root, "rotation_euler", f0, (0, 0, rz))
            key(root, "rotation_euler", stop, (0, -side * 0.1 * en, rz))
            key(root, "rotation_euler", stop + 6, (0, 0, rz))
            lo, _ = bounds(e, f0)
            smoke(Vector((loc0.x - side * 0.3 * r, loc0.y, lo.z + 0.05)), stop, n=3, size=0.2 + 0.2 * en,
                  color="#d6d3d1", dur=24, rise=False)
        key(root, "location", f0 + n, loc0)
        return [(f0, "whoosh"), (stop, "thud")]
    if d == "rise_up":
        st = st or "smooth"
        key(root, "scale", f0, sc)
        key(root, "location", f0, loc0 - Vector((0, 0, 2.2 * r)))
        if st == "spiral":
            key(root, "rotation_euler", f0, (0, 0, rz - math.pi * 2))
            key(root, "rotation_euler", f0 + n, (0, 0, rz))
        if st == "pop":                                      # shoots up past its spot and drops back
            key(root, "location", f0 + int(n * .45), loc0 + Vector((0, 0, (0.3 + 0.5 * en) * r)))
            key(root, "location", f0 + int(n * .8), loc0 - Vector((0, 0, 0.04 * r)))
        else:
            key(root, "location", f0 + int(n * .8), loc0 + Vector((0, 0, 0.1 * r * en)))
        key(root, "location", f0 + n, loc0)
        return [(f0, "rise")]
    # vanish / shrink_out
    st = st or "shrink"
    key(root, "scale", f0)
    if st == "spin":
        key(root, "rotation_euler", f0, (0, 0, rz))
        key(root, "rotation_euler", f0 + n, (0, 0, rz + math.pi * (2 + 2 * en)))
        key(root, "scale", f0 + n, (0, 0, 0))
        return [(f0, "swish")]
    if st == "poof":                                         # gone in a puff of smoke
        key(root, "scale", f0 + 3, root.scale * 1.15)
        key(root, "scale", f0 + 6, (0, 0, 0))
        smoke(center(e, f0), f0 + 4, n=6, size=max(0.3, r * 0.8), color="#e5e7eb", dur=30, rise=True)
        return [(f0 + 4, "pop")]
    key(root, "scale", f0 + int(n * .3), root.scale * (1.05 + 0.1 * en))
    key(root, "scale", f0 + n, (0, 0, 0))
    return [(f0, "swish")]


def object_verb(reg, b, f0, n, origin):
    """Keys one object beat. -> [(frame, sound)]"""
    _frame(f0)                    # read every property as it is at this moment, not as it was last set
    e = reg[b["id"]]
    root = e["root"]
    d = b["do"]
    s = b.get("_sizes", {})
    r = radius(e, f0)
    loc0 = root.location.copy()
    cues = []
    if d in ("appear", "grow_in", "drop_in", "slide_in", "rise_up", "vanish", "shrink_out"):
        # GOLDEN LINE (owner, 2026-12-23: "objects entering looks same almost every time"): each entrance has its
        # styles (plan.STYLES, chosen per beat by plan.vary) and its energy sets the overshoot, the height, the speed
        cues += entrance(e, root, d, b, f0, n, r, loc0)
    elif d in ("fade_out", "fade_in"):
        alpha(e, [(f0, 1.0 if d == "fade_out" else 0.0), (f0 + n, 0.0 if d == "fade_out" else 1.0)])
    elif d in ("move_to", "hop_to", "fly_to"):
        tgt, te = _target_point(reg, b, e, f0)
        if tgt is not None:
            how = b.get("how", "beside")
            if te is not None and how == "onto":
                lo, hi = bounds(te, f0)
                dest = Vector((tgt.x, tgt.y, hi.z + (center(e, f0).z - bounds(e, f0)[0].z)))
            elif te is not None and how == "into":
                dest = tgt
            elif te is not None:
                away = (center(e, f0) - tgt)
                away.z = 0
                away = away.normalized() if away.length > 1e-3 else Vector((-1, 0, 0))
                dest = tgt + away * (half_along(te, away, f0) + half_along(e, away, f0) + 0.03)   # side by side
                dest.z = center(e, f0).z
            elif isinstance(b.get("to"), (list, tuple)) and len(b["to"]) > 2:
                dest = tgt                              # an exact point, height included
            else:
                dest = tgt + Vector((0, 0, center(e, f0).z - FLOOR))
            dest_l = to_local(root, dest - (center(e, f0) - root.matrix_world.translation))
            back = loc0 - (dest_l - loc0).normalized() * 0.08 * r
            key(root, "location", f0, loc0)
            key(root, "location", f0 + int(n * .2), back)
            blocked = d == "move_to" and route(reg, b["id"], center(e, f0), dest, f0,
                                               skip=[b.get("to")] if isinstance(b.get("to"), str) else [])[1]
            if d in ("hop_to", "fly_to") or blocked:          # over whatever stands in the way, never through it
                mid = (loc0 + dest_l) / 2 + Vector((0, 0, max(0.6, (dest_l - loc0).length * 0.45)))
                key(root, "location", f0 + int(n * .6), mid)
                cues.append((f0 + int(n * .2), "boing" if d == "hop_to" else "whoosh"))
            else:
                cues.append((f0 + int(n * .2), "swish"))
            key(root, "location", f0 + n, dest_l)
            if how == "into":
                key(root, "scale", f0 + int(n * .8))
                key(root, "scale", f0 + n, (0, 0, 0))
                if te is not None:
                    flash(te, f0 + n)
                cues.append((f0 + n, "pop"))
    elif d == "spin":
        z = root.rotation_euler.z
        key(root, "rotation_euler", f0)
        key(root, "rotation_euler", f0 + n, (root.rotation_euler.x, root.rotation_euler.y, z + 2 * math.pi * float(b.get("turns", 1))))
        cues.append((f0, "swish"))
    elif d in ("shake", "rattle"):
        smooth_shake(root, f0, n, 0.035 * max(0.3, min(r, 2.0)))
        cues.append((f0, "buzz"))
    elif d == "wobble":
        rot0 = root.rotation_euler.copy()
        for k, a in enumerate((0, .16, -.13, .09, -.05, 0)):
            key(root, "rotation_euler", f0 + k * n // 5, (rot0.x, rot0.y + a, rot0.z))
        cues.append((f0, "boing"))
    elif d == "bounce":
        hops = int(b.get("times", 2))
        el = Traits(e, f0).bounce                      # rubber springs high and squashes; metal barely hops
        for h in range(hops):
            a = f0 + h * n // hops
            height = 0.5 * r * (0.4 + 1.6 * el) * (0.65 ** h)
            sq = 0.05 + 0.4 * el
            key(root, "location", a, loc0)
            key(root, "scale", a, (1 + sq * 0.6, 1 + sq * 0.6, 1 - sq))
            key(root, "location", a + n // (2 * hops), loc0 + Vector((0, 0, height)))
            key(root, "scale", a + n // (2 * hops), (1 - sq * 0.3, 1 - sq * 0.3, 1 + sq * 0.5))
        key(root, "location", f0 + n, loc0)
        key(root, "scale", f0 + n, (1, 1, 1))
        cues.append((f0, "boing"))
    elif d in ("grow", "shrink", "squash"):
        k = float(b.get("factor", 1.8 if d == "grow" else 0.5))
        if d == "squash":
            key(root, "scale", f0)
            key(root, "scale", f0 + n // 3, (1.3, 1.3, 0.6))
            key(root, "scale", f0 + n, (1, 1, 1))
        else:
            key(root, "scale", f0)
            target = root.scale * k
            key(root, "scale", f0 + int(n * .7), target * (1.06 if k > 1 else 0.94))
            key(root, "scale", f0 + n, target)
        cues.append((f0, "rise" if d == "grow" else "swish"))
    elif d in ("open", "pop_off", "lift_lid"):
        part = b.get("part")
        pieces = e["named"].get(part) if part else None
        if not pieces:   # the top-most part lifts off
            _frame(f0)
            pieces = [max(e["parts"], key=lambda o: o.matrix_world.translation.z)]
        if d == "open":
            _hinge_open(e, pieces, f0, n, float(b.get("angle", 75)))
        for o in (pieces if d != "open" else []):
            p0, r0 = o.location.copy(), o.rotation_euler.copy()
            key(o, "location", f0)
            key(o, "rotation_euler", f0)
            key(o, "location", f0 + int(n * .3), p0 + Vector((0, 0, r * 0.4)))
            key(o, "rotation_euler", f0 + int(n * .3), (r0.x + 0.2, r0.y, r0.z))
            key(o, "location", f0 + n, p0 + Vector((r * 1.5, r * 2.5, r * 5)))
            key(o, "rotation_euler", f0 + n, (r0.x + 2.2, r0.y + 0.8, r0.z + 1.2))
            key(o, "scale", f0 + n)
            key(o, "scale", f0 + n + 1, (0, 0, 0))
        cues.append((f0, "click" if d == "open" else "pop"))
    elif d == "shatter":          # breaks apart under the place's physics: pieces fly, then fall and land (or drift)
        c0 = center(e, f0)
        g, drag, floor = _physics(b)
        end = max(f0 + n, b.get("_end", f0 + n))
        v_obj = _velocity(e, f0)
        burning = e.get("_burning_until", 0) >= f0
        tr = Traits(e, f0, "shatter")
        pr = tr.rnd
        kick = max(0.6, min(3.0, r * 2.2 * (1.0 / max(0.5, (tr.mass / 500.0) ** 0.15))))   # light things fly further
        others = [center(x, f0) for k, x in reg.items() if x is not e and x["kind"] == "object"
                  and (center(x, f0) - c0).length < 6 * r + 2]
        inv = root.matrix_world.inverted_safe()
        for o in e["parts"]:
            wc = o.matrix_world.translation.copy()
            out = wc - c0
            out = out.normalized() if out.length > 1e-3 else Vector((_rnd.uniform(-1, 1), _rnd.uniform(-1, 1), 0.5)).normalized()
            for oc in others:                      # pieces fly away from whatever is near, never into it
                away = c0 - oc
                if away.length > 1e-3 and out.dot(-away.normalized()) > 0.3:
                    out = (out + away.normalized() * 1.2).normalized()
            v0 = v_obj + out * kick * pr.uniform(0.7, 1.3) + Vector((0, 0, 1.2 if g else 0))
            piece_r = max(0.02, min(o.dimensions) / 2)
            path = ballistic(wc, v0, f0, end - f0, g, drag, floor, rad=piece_r, bounce=tr.bounce)
            w = min(9.0, 1.5 / max(0.05, max(o.dimensions)))      # small pieces tumble fast, big slabs turn slowly
            spin = Vector((pr.uniform(-w, w), pr.uniform(-w, w), pr.uniform(-w, w)))
            r0 = o.rotation_euler.copy()
            key(o, "location", f0)
            key(o, "rotation_euler", f0)
            for f, pt in path:
                key(o, "location", f, inv @ pt)
                t = (f - f0) / 30.0
                landed = floor is not None and pt.z <= floor + max(0.02, min(o.dimensions) / 2) + 1e-3
                if not landed:
                    o.rotation_euler = (r0.x + spin.x * t, r0.y + spin.y * t, r0.z + spin.z * t)
                    o.keyframe_insert("rotation_euler", frame=f)
            if burning:                            # still burning: each piece burns away in flight
                key(o, "scale", f0)
                key(o, "scale", f0 + int(n * 0.9) + _rnd.randint(0, 10), (0, 0, 0))
            elif g == 0:                           # in space the pieces drift off and are gone by the next scene
                key(o, "scale", end - 8)
                key(o, "scale", end, (0, 0, 0))
        sparks(c0, f0, size=r, color=FIRE[tr.kind][5], n=int(min(26, 8 + r * 10) * (1.5 if tr.kind == "metal" else 0.7)))
        if burning:
            embers(e, f0, f0 + n, b, t=tr)
        cues.append((f0, "shatter"))
        b["_shake"] = (f0, 0.6)
    elif d == "burn":             # burns up: drag slows it, it glows white-hot, a fire trail streams off it, embers fly,
        end = f0 + n              # and it shrinks away to nothing (re-entry, a meteor, a match)
        v = _velocity(e, f0)
        tr = Traits(e, f0, "burn")
        take_over(root, "location", f0)
        dirv = v.normalized() if v.length > 0.2 else Vector((0.3, 0, -1)).normalized()
        speed = max(v.length, float(b.get("speed") or 1.2))
        g, drag, floor = _physics(b)
        pos, vel = root.matrix_world.translation.copy(), dirv * speed
        c_off = center(e, f0) - pos
        near = [x for k_, x in reg.items() if x is not e and k_ != b.get("id")
                and (center(x, f0) - center(e, f0)).length < 12 * r + 4]
        clear = r * 3.2                                 # the body AND its flames keep clear of everything else
        for k in range(0, n + 1, 2):                   # keeps falling along its path, slowed by thickening air
            for x in near:                             # ...and steers round anything in its way, flames included
                oc = center(x, f0 + k)
                gap = (pos + c_off) - oc
                need = clear + radius(x, f0 + k)
                if gap.length < need:
                    away = gap.normalized() if gap.length > 1e-3 else Vector((0, -1, 0))
                    pos += away * (need - gap.length) * 0.5
            key(root, "location", f0 + k, to_local(root, pos))
            vel *= 0.985
            pos += vel * (2 / 30.0)
        interp(root, "location", "LINEAR")
        glowc = {"metal": (1.0, 0.75, 0.45), "plastic": (1.0, 0.45, 0.1), "organic": (0.9, 0.3, 0.08),
                 "glass": (0.9, 0.95, 1.0)}[tr.kind]
        emit(e, [(f0, 0.0), (f0 + n // 3, 1.2), (end, 2.4)], color=glowc)
        fire_trail(e, f0 + 2, end - 2, size=float(b.get("size", 1.0)), t=tr)
        embers(e, f0 + n // 4, end - 4, b, count=int(b["count"]) if b.get("count") else None, t=tr)
        drag_streaks(e, f0, end, color="#fde68a")
        sc0 = root.scale.copy()
        gone = 0.6 if tr.small else 1.0                 # a small thing flashes out early; a big one lasts the whole fall
        key(root, "scale", f0 + int(n * 0.55 * gone), sc0)
        key(root, "scale", f0 + int(n * gone), sc0 * 0.02)
        key(root, "scale", f0 + int(n * gone) + 1, (0, 0, 0))
        e["_burning_until"] = end
        smoke(center(e, f0 + n // 2), f0 + n // 2, n=3 + int(min(4, r * 3)), size=max(0.25, r * 0.6),
              color=FIRE[tr.kind][4], dur=max(40, n), rise=b.get("_kind") != "space", seed=tr.rnd.random())
        if tr.big and len(e["parts"]) > 2:              # a big one breaks up into burning chunks part-way down
            fb = f0 + int(n * 0.55)
            object_verb(reg, {**b, "do": "shatter", "label": None}, fb, max(8, end - fb), origin)
        cues += [(f0, "hiss"), (f0 + n // 2, "whoosh")]
    elif d == "drag":             # air rushing past it (or a wind blowing over it): visible drag, thin atmosphere, wind
        flow = None
        if b.get("dir"):
            dirs = {"left": (-1, 0, 0), "right": (1, 0, 0), "away": (0, 1, 0), "toward": (0, -1, 0), "up": (0, 0, 1),
                    "down": (0, 0, -1)}
            flow = Vector(dirs.get(str(b["dir"]), (-1, 0, 0)))
        drag_streaks(e, f0, f0 + n, flow=flow, count=int(b.get("count", 16)), color=b.get("color", "#a5f3fc"),
                     strength=float(b.get("strength", 1.0)))
        cues.append((f0, "whoosh"))
    elif d in ("explode_view", "assemble"):
        c0 = center(e, f0)
        for o in e["parts"]:
            p0, r0 = o.location.copy(), o.rotation_euler.copy()
            wc = o.matrix_world.translation
            out = (wc - c0)
            out = out.normalized() if out.length > 1e-3 else Vector((_rnd.uniform(-1, 1), _rnd.uniform(-1, 1), 0.5)).normalized()
            if d == "shatter":
                fly = Vector((out.x, out.y, 0)) * r * _rnd.uniform(1.2, 2.6)
                floor_l = to_local(o, Vector((0, 0, FLOOR))) if False else None
                key(o, "location", f0)
                key(o, "rotation_euler", f0)
                key(o, "location", f0 + n // 2, p0 + fly * 0.6 + Vector((0, 0, r * 0.8)))
                key(o, "location", f0 + n, p0 + fly - Vector((0, 0, max(0.0, wc.z - FLOOR - 0.05))))
                key(o, "rotation_euler", f0 + n, (r0.x + _rnd.uniform(-2, 2), r0.y + _rnd.uniform(-2, 2), r0.z + _rnd.uniform(-2, 2)))
            else:
                spread = p0 + out * r * float(b.get("factor", 0.9)) + Vector((0, 0, r * 0.25))
                a, z = (p0, spread) if d == "explode_view" else (spread, p0)
                key(o, "location", f0, a)
                key(o, "location", f0 + n, z)
        if d == "shatter":
            sparks(c0, f0, size=r)
            cues.append((f0, "shatter"))
            b["_shake"] = (f0, 0.6)
        else:
            cues.append((f0, "whoosh"))
    elif d == "xray":
        shell = any(o.get("shell") for o in e["parts"])
        if not shell:      # the biggest part is the outside
            big = max(e["parts"], key=lambda o: o.dimensions.length)
            big["shell"] = True
        alpha(e, [(f0, 1.0), (f0 + n, 0.12)], shell_only=True)
        cues.append((f0, "shimmer"))
    elif d in ("glow", "light_up"):
        emit(e, [(f0, 0.0), (f0 + n, min(0.9, 0.3 * float(b.get("power", 2.5))))])   # lit, but its shape still reads
        cues.append((f0, "shimmer"))
    elif d in ("pulse", "flash", "blink"):
        times = 4 if d == "blink" else (1 if d == "flash" else 2)
        for t in range(times):
            flash(e, f0 + t * n // times, 1.1, max(6, n // times))
        cues.append((f0, "ding"))
    elif d in ("dim", "power_down"):             # its lights go out from however bright each one is: never a flash
        _frame(f0)
        for pm in mats(e):
            es = pm.inputs["Emission Strength"]
            now = es.default_value
            for ff, val in ((f0, now), (f0 + n, 0.0)):
                es.default_value = val
                es.keyframe_insert("default_value", frame=ff)
        cues.append((f0, "hiss"))
    elif d in ("heat", "overheat", "cool"):
        hot = d != "cool"
        col = (1.0, 0.22, 0.04) if hot else (0.2, 0.6, 1.0)
        for p in mats(e):            # its own lights (LEDs, screens) turn red/blue; dark surfaces only take a trace
            es, ec = p.inputs["Emission Strength"], p.inputs["Emission Color"]
            lit = es.default_value > 0.5
            for ff, strength, colour in ((f0, es.default_value, tuple(ec.default_value)[:3]),
                                         (f0 + n, es.default_value * 1.4 if lit else 0.015, col)):
                es.default_value, ec.default_value = strength, (*colour, 1)
                es.keyframe_insert("default_value", frame=ff)
                ec.keyframe_insert("default_value", frame=ff)
        ld = bpy.data.lights.new("heatlight", "POINT")            # ...the heat shows as light glowing from it
        ld.color, ld.shadow_soft_size = col, max(0.3, r * 0.4)
        lamp = bpy.data.objects.new("heatlight", ld)
        bpy.context.collection.objects.link(lamp)
        lamp.location = center(e, f0) + Vector((0, -min(r, 1.5) * 0.4, min(r, 1.5) * 0.3))
        ld.volume_factor = ld.specular_factor = 0.0          # lights the object; no glow in fog, no disc in glossy floors
        lamp.visible_camera = False                          # the glow, never the bulb itself (it showed as an orb)
        # it travels with the thing and goes out after its scene: it was left glowing where a server had stood, an
        # orange orb in every later shot of the place after the server was thrown out
        mw = lamp.matrix_world.copy()
        lamp.parent = root
        lamp.matrix_world = mw
        peak = (220 if d == "overheat" else 120) * min(max(1.0, r), 2.5)
        off = max(f0 + n, int(b.get("_end") or 0) - 4)        # out by its shot's end: it glowed blue on the floor
        for ff, v in ((1, 0.0), (f0, 0.0), (f0 + n, peak), (off, peak), (off + 4, 0.0)):   # of the next shot
            ld.energy = v
            ld.keyframe_insert("energy", frame=ff)
        if hot:
            lo, hi = bounds(e, f0)
            tr = Traits(e, f0, d)
            smoke(Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z)), f0 + n // 3, n=8 if d == "overheat" else 5,
                  size=max(0.25, r * 0.5), dur=max(40, n), color=FIRE[tr.kind][4], rise=b.get("_kind") != "space",
                  seed=tr.rnd.random())
            if d == "overheat":                         # really on fire: flames and embers, not just a red tint
                fire_trail(e, f0 + n // 2, f0 + n + 20, size=0.6)
                embers(e, f0 + n // 2, f0 + n, b, count=10)
            cues.append((f0, "hiss"))
        if d == "overheat":
            smooth_shake(root, f0 + n // 3, n - n // 3, 0.025 * max(0.3, min(r, 2.0)), hz=7.0)
            sparks(center(e, f0), f0 + int(n * .7), size=r * 0.8)
            cues.append((f0 + int(n * .7), "buzz"))
    elif d == "melt":
        lo, hi = bounds(e, f0)
        h = hi.z - lo.z
        key(root, "scale", f0)
        key(root, "location", f0)
        key(root, "scale", f0 + n, (1.4, 1.4, 0.4))
        key(root, "location", f0 + n, loc0 - Vector((0, 0, h * 0.3)))
        emit(e, [(f0, 0.0), (f0 + n, 2.5)], color=(1.0, 0.35, 0.05))
        cues.append((f0, "trickle"))
    elif d in ("charge", "fill"):
        part = b.get("part")
        pieces = e["named"].get(part) if part else None
        if pieces:
            for o in pieces:
                # measured once, full: a meter filled again goes on from where it stands (30% then 80% read 24%, and
                # every fill started from empty: a running score kept resetting)
                if "fill_full" not in o:
                    o["fill_full"] = (o.scale.z, o.location.z, o.dimensions.z)
                    o["fill_level"] = 0.03
                sz, pz, dz = o["fill_full"]
                was, lv = float(o["fill_level"]), max(0.03, min(1.0, float(b.get("level", 1.0))))
                for ff, v in ((f0, was), (f0 + n, lv)):
                    key(o, "scale", ff, (o.scale.x, o.scale.y, sz * v))
                    key(o, "location", ff, (o.location.x, o.location.y, pz - dz * (1 - v) / 2))
                o["fill_level"] = lv
                interp(o, "scale", "LINEAR")
                interp(o, "location", "LINEAR")
        emit(e, [(f0, 0.2), (f0 + n, 2.6)])
        cues.append((f0, "rise"))
    elif d in ("fire", "spike", "zap"):
        c = center(e, f0)
        flash(e, f0, 6.0, 12)
        ring(c, f0, r * 1.2)
        sparks(c, f0, color="#a5f3fc", n=10, size=r * 0.7)
        cues.append((f0, "zap"))
        tgt, te = _target_point(reg, b, e, f0)
        if tgt is not None:
            via = b.get("via")
            path = None
            if via and via in reg and reg[via]["parts"]:
                tube = next((o for o in reg[via]["parts"] if o.type == "CURVE"), None)
                if tube:
                    pts = [tube.matrix_world @ bp.co for bp in tube.data.splines[0].bezier_points]
                    path = pts if (pts[0] - c).length < (pts[-1] - c).length else list(reversed(pts))
            path = path or arc(c, tgt, 0.15)
            m = max(8, n - 4)
            travel(path, f0 + 2, m, "#e0f2fe", size=0.11 * max(0.6, min(r, 2.5)), name="spike")
            if te is not None:
                flash(te, f0 + 2 + m, 4.0)
                ring(center(te, f0), f0 + 2 + m, radius(te, f0))
                cues.append((f0 + 2 + m, "ding"))
    elif d in ("stream", "send") and b.get("kind") in FLOWS:
        tgt, te = _target_point(reg, b, e, f0)
        if tgt is not None:
            cues += FLOWS[b["kind"]](e, te, tgt, b, f0, n, r)
    elif d in ("stream", "send"):
        tgt, te = _target_point(reg, b, e, f0)
        if tgt is not None:
            col = b.get("color", "#38bdf8")
            count = max(1, min(int(b.get("count", 6)), 24))
            trip = max(10, int(min(n, 2.2 * 30) * 0.6))
            both = bool(b.get("back_and_forth"))
            size = 0.07 * max(0.8, min(r, 3))
            moving = te is not None and (center(te, f0) - center(te, f0 + n)).length > 0.2
            path0 = _stream_path(e, te, tgt, f0 + trip, b)
            if not moving and not (te is not None and _named_like(te, ("intake", "scoop", "inlet", "mouth"))):
                lane = wire(path0, f0, col, thick=0.012 * max(1, min(r, 3)), grow=8, name="lane")
                lane.data.keyframe_insert("bevel_factor_start", frame=f0 + n + 6)
                lane.data.bevel_factor_start = 1.0
                lane.data.keyframe_insert("bevel_factor_start", frame=f0 + n + 18)
            for k in range(count):
                start = f0 + k * max(1, (n - trip) // max(1, count - 1)) if count > 1 else f0
                p = _stream_path(e, te, tgt, start + trip, b, k) if moving else path0
                p = p if (not both or k % 2 == 0) else list(reversed(p))
                travel(p, start, trip, col if (k % 2 == 0 or not both) else b.get("color_back", "#f472b6"), size=size)
                out = _exhaust_path(te, start + trip, b) if te is not None and not both else None
                if out:                              # ...and out of the back, changed (ionised, burnt, used)
                    travel(out, start + trip + 2, max(8, trip // 2), b.get("color_out", "#e879f9"), size=size * 0.9)
            cues += [(f0, "whoosh")] + ([(f0 + n // 2, "whoosh")] if n > 40 else [])
            if te is not None:
                flash(te, f0 + trip, 2.0, 10)
    elif d in ("connect", "beam"):
        tgt, te = _target_point(reg, b, e, f0)
        if tgt is not None:
            path = arc(center(e, f0), tgt, 0.0 if d == "beam" else 0.2, 6)
            w = wire(path, f0, b.get("color", "#facc15" if d == "connect" else "#f43f5e"),
                     thick=0.02 * max(1, min(r, 3)) * (0.6 if d == "beam" else 1), grow=min(14, n))
            e.setdefault("wires", {})[b.get("to") if isinstance(b.get("to"), str) else "x"] = w
            e.setdefault("wire_paths", {})[b.get("to") if isinstance(b.get("to"), str) else "x"] = [p.copy() for p in path]
            cues.append((f0, "click" if d == "connect" else "zap"))
            if d == "beam":
                w.data.keyframe_insert("bevel_factor_start", frame=f0 + n)
                w.data.bevel_factor_start = 1.0
                w.data.keyframe_insert("bevel_factor_start", frame=f0 + n + 6)
    elif d in ("disconnect", "cut"):
        w = e.get("wires", {}).get(b.get("to") if isinstance(b.get("to"), str) else "x")
        if w:
            w.data.keyframe_insert("bevel_factor_start", frame=f0)
            w.data.bevel_factor_start = 1.0
            w.data.keyframe_insert("bevel_factor_start", frame=f0 + n)
            sparks(center(e, f0), f0, size=r * 0.5)
            cues.append((f0, "zap"))
    elif d in ("collide", "crash_into", "hit"):
        tgt, te = _target_point(reg, b, e, f0)
        if tgt is not None and te is not None:
            c = center(e, f0)
            dirv = (tgt - c)
            dirv.z = 0
            dirv = dirv.normalized() if dirv.length > 1e-3 else Vector((1, 0, 0))
            gap = half_along(te, dirv, f0) + half_along(e, dirv, f0)          # surfaces meet, nothing passes in
            contact = tgt - dirv * gap
            hit = f0 + int(n * .55)
            key(root, "location", f0, loc0)
            key(root, "location", f0 + int(n * .2), loc0 - to_local(root, c + dirv * 0.2 * r) + to_local(root, c) - dirv * 0.0)
            key(root, "location", hit, loc0 + (to_local(root, contact) - to_local(root, c)))
            key(root, "scale", hit, (0.85, 0.85, 1.15))
            key(root, "scale", hit + 5, (1, 1, 1))
            key(root, "location", hit + 10, loc0 + (to_local(root, contact) - to_local(root, c)) - dirv * 0.25 * r)
            interp(root, "location", "BEZIER")
            t_root = te["root"]
            tl0, tr0 = t_root.location.copy(), t_root.rotation_euler.copy()
            key(t_root, "location", hit)
            key(t_root, "rotation_euler", hit)
            m_me, m_it = Traits(e, f0).mass, Traits(te, f0).mass
            share = m_me / max(1e-6, m_me + m_it)             # momentum: a light thing barely moves a heavy one
            heavy = share < 0.3
            push = dirv * max(0.05, min(1.1, 1.8 * share)) * radius(te, f0)
            key(t_root, "location", hit + 12, tl0 + push)
            axis = Vector((-dirv.y, dirv.x, 0))
            tip = max(0.05, min(0.6, share))
            key(t_root, "rotation_euler", hit + 6, (tr0.x + axis.x * tip, tr0.y + axis.y * tip, tr0.z))
            key(t_root, "rotation_euler", hit + 16, tr0)
            sparks(contact, hit, size=max(r, 0.3))
            ring(contact, hit, max(r, 0.4))
            impact_star(contact, hit, max(r, 0.4))
            cues.append((hit, "impact"))
            b["_shake"] = (hit, 0.8)
    elif d in ("knock_over", "topple", "fall_over") and PHYSICS and _physics_topple(reg, e, b, f0, n, cues):
        pass                                        # it tipped over for real (physics.py)
    elif d in ("knock_over", "topple", "fall_over"):
        rot0 = root.rotation_euler.copy()
        lo, hi = bounds(e, f0)
        key(root, "rotation_euler", f0)
        key(root, "location", f0)
        key(root, "rotation_euler", f0 + int(n * .8), (rot0.x, rot0.y + math.radians(88), rot0.z))
        drop = (hi.z - lo.z) / 2 - (hi.x - lo.x) / 2
        key(root, "location", f0 + int(n * .8), loc0 - Vector((0, 0, max(0.0, drop))))
        key(root, "rotation_euler", f0 + int(n * .9), (rot0.x, rot0.y + math.radians(84), rot0.z))
        key(root, "rotation_euler", f0 + n, (rot0.x, rot0.y + math.radians(88), rot0.z))
        cues.append((f0 + int(n * .8), "thud"))
        b["_shake"] = (f0 + int(n * .8), 0.5)
    elif d == "change_text":
        cues += change_text(e, b, f0, n)
    elif d == "chart_up":
        cues += chart_up(e, b, f0, n)
    elif d == "stack":
        cues += stack(e, b, f0, n)
    elif d == "accumulate":
        cues += accumulate(e, b, f0, n, reg)
    elif d == "pin_drop":
        cues += pin_drop(e, b, f0, n)
    elif d == "measure":
        cues += measure(e, b, f0, n)
    elif d == "count_up":
        part = b.get("part")
        pieces = sorted(e["named"].get(part, []) if part else e["parts"], key=lambda o: o.get("copy", 0))
        step = max(1, n // max(1, len(pieces)))
        for k, o in enumerate(pieces):
            sc = o.scale.copy()
            key(o, "scale", 1, (0, 0, 0))
            key(o, "scale", f0 + k * step, (0, 0, 0))
            key(o, "scale", f0 + k * step + 4, sc * 1.2)
            key(o, "scale", f0 + k * step + 7, sc)
        cues += [(f0 + k * step, "pop") for k in range(0, len(pieces), max(1, len(pieces) // 5))]
    elif d == "orbit":            # round and round its target (a planet, a nucleus, a sun), on a tilted ring
        tgt, te = _target_point(reg, b, e, f0)
        if tgt is not None:
            c = center(e, f0)
            rel = c - tgt
            flat = Vector((rel.x, rel.y, 0)).length
            rr = float(b.get("radius") or 0) or max(0.3, flat, rel.length * 0.9)
            if te is not None:                      # never through the thing it circles
                rr = max(rr, radius(te, f0) * 1.05 + r * 1.2)
            tilt = math.radians(max(-80.0, min(80.0, float(b.get("tilt", 0) or 0))))
            a0 = math.atan2(rel.y, rel.x) if flat > 1e-3 else 0.0
            h = rel.z if not tilt else 0.0
            turns = float(b.get("turns", 1) or 1)
            off = root.matrix_world.translation - c
            take_over(root, "location", f0)
            front = front_axis(e)
            nose_first = b.get("face_path", is_vehicle(e, b["id"]))
            if nose_first:
                take_over(root, "rotation_euler", f0)
            prev = None

            def ring_pt(a):
                return Vector((rr * math.cos(a), rr * math.sin(a) * math.cos(tilt), rr * math.sin(a) * math.sin(tilt) + h))
            sense = 1 if turns >= 0 else -1
            for k in list(range(0, n, 2)) + [n]:
                a = a0 + 2 * math.pi * turns * k / max(1, n)
                p = ring_pt(a)
                key(root, "location", f0 + k, to_local(root, tgt + p + off))
                if nose_first:                      # nose first along its path, as real orbiters fly
                    prev = face_along(root, front, (ring_pt(a + 0.02 * sense) - p), f0 + k, prev, pitch_max=60)
            interp(root, "location", "LINEAR")
            cues.append((f0, "whoosh"))
    elif d == "travel":           # goes somewhere at a steady speed: drives, flies, sails, cruises
        c = center(e, f0)
        tgt, te = _target_point(reg, b, e, f0)
        speed = float(b.get("speed") or 0)
        secs = n / 30.0
        if tgt is None:
            dirs = {"left": (-1, 0, 0), "right": (1, 0, 0), "away": (0, 1, 0), "forward": (0, 1, 0),
                    "toward": (0, -1, 0), "back": (0, -1, 0), "up": (0, 0, 1), "down": (0, 0, -1)}
            dv = Vector(dirs.get(str(b.get("dir", "right")), (1, 0, 0)))
            dist = (speed or max(1.2, 1.6 * r)) * secs
            tgt = c + dv * dist
        elif te is not None:                        # stops at the thing, never in it
            dv = Vector((tgt.x - c.x, tgt.y - c.y, 0))
            dv = dv.normalized() if dv.length > 1e-3 else Vector((1, 0, 0))
            tgt = tgt - dv * (half_along(te, dv, f0) + half_along(e, dv, f0) + 0.05)
            tgt.z = c.z
        else:                                       # a spot [x, y, z]: a thing on the ground sent to a floor spot
            lo_, _hi = bounds(e, f0)               # drives there at its own height (a bus sent to [0, 3.3, 0] sank
            if lo_.z < FLOOR + 0.3 and tgt.z < lo_.z + 0.3:   # into the road nose first, 2026-12-22)
                tgt.z = c.z
        pts = [c]
        if not b.get("float") and abs(tgt.z - c.z) < 0.3:       # on the ground: round whatever is in the way
            dest, way = route(reg, b["id"], c, tgt, f0, skip=[b.get("to")] if te is not None else [])
            pts += [Vector((w.x, w.y, c.z)) for w in way] + [Vector((dest.x, dest.y, c.z))]
        else:
            pts.append(tgt)
        lengths = [(pts[i + 1] - pts[i]).length for i in range(len(pts) - 1)]
        total = sum(lengths) or 1e-6
        off = root.matrix_world.translation - c
        take_over(root, "location", f0)
        front = front_axis(e)
        nosed = bool(e["root"].get("front") or _named_like(e, FRONT_PARTS + BACK_PARTS))
        prev = None
        nose_first = b.get("face_path", is_vehicle(e, b["id"]))
        if nose_first:
            take_over(root, "rotation_euler", f0)
        for k in list(range(0, n, 3)) + [n]:
            u = _cruise(k / max(1, n))                      # pulls away, then cruises at a steady speed
            s_, i = u * total, 0
            while i < len(lengths) - 1 and s_ > lengths[i]:
                s_ -= lengths[i]
                i += 1
            seg = pts[i + 1] - pts[i]
            p = pts[i] + seg * (s_ / lengths[i] if lengths[i] > 1e-6 else 0)
            key(root, "location", f0 + k, to_local(root, p + off))
            flat = Vector((seg.x, seg.y, 0))
            if nose_first and flat.length > 0.35 * seg.length:   # falling straight down: keeps its pose
                prev = face_along(root, front, seg, f0 + k, prev, pitch_max=20, sym=not nosed)
        interp(root, "location", "LINEAR")
        spin_wheels(e, f0, n, total)
        cues.append((f0, "whoosh"))
    elif d == "extract":          # a part (or the thing inside something) comes out to the viewer and turns slowly
        part = b.get("part")
        pieces = e["named"].get(part) if part else None
        factor = float(b.get("factor") or (1.8 if pieces else 2.4))
        host = root.parent
        _frame(f0)
        if pieces:
            lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
            for o in pieces:
                for w in _corners(o, o, o.matrix_world):
                    lo, hi = Vector(map(min, lo, w)), Vector(map(max, hi, w))
            pr = max(0.03, (hi - lo).length / 2)
            out = _out_dir(root, b) * (r * 0.75 + pr * factor * 1.1) + Vector((0, 0, pr * factor * 0.5))
            inv = root.matrix_world.inverted_safe()
            for o in pieces:
                wc = o.matrix_world.translation
                dl = (inv @ (wc + out)) - (inv @ wc)
                p0, s0, r0 = o.location.copy(), o.scale.copy(), o.rotation_euler.copy()
                key(o, "location", f0, p0)
                key(o, "scale", f0, s0)
                key(o, "rotation_euler", f0, r0)
                key(o, "location", f0 + int(n * .7), p0 + dl * 1.05)
                key(o, "location", f0 + n, p0 + dl)
                key(o, "scale", f0 + n, s0 * factor)
                key(o, "rotation_euler", f0 + n, (r0.x, r0.y, r0.z + 0.6))
            fade([o for o in e["parts"] if o not in pieces], f0, f0 + n, 0.35)
        else:                     # the whole thing leaves what it sits in (a brain out of a head, an engine out of a car)
            around = [o for o in (host.children_recursive if host else []) if o.type == "MESH" and o not in e["parts"]]
            hr = max(r, radius({"parts": around, "root": host}, f0)) if around else r
            out = _out_dir(root, b) * (hr * 0.9 + r * factor * 1.2)
            wc = root.matrix_world.translation
            dest = to_local(root, wc + out)
            s0 = root.scale.copy()
            key(root, "location", f0)
            key(root, "scale", f0)
            key(root, "location", f0 + int(n * .7), root.location + (dest - root.location) * 1.05)
            key(root, "location", f0 + n, dest)
            key(root, "scale", f0 + n, s0 * factor)
        rz = root.rotation_euler.copy()
        if not pieces:            # then it turns slowly in front of us, so every side reads
            key(root, "rotation_euler", f0 + n, rz)
            end = b.get("_end", f0 + n + 60)
            rz2 = rz.copy()
            rz2.z += math.radians(35) * max(1, (end - f0 - n)) / 60
            key(root, "rotation_euler", end, rz2)
            interp(root, "rotation_euler", "LINEAR")
        cues.append((f0, "whoosh"))
    elif d == "put_back":         # the extracted part or thing goes back where it was
        pieces = e["named"].get(b.get("part")) if b.get("part") else None
        for o in (pieces or [root]):
            for path in ("location", "scale"):
                fc = o.animation_data.action.fcurves if o.animation_data and o.animation_data.action else []
                for idx in range(3):
                    cur = next((f for f in fc if f.data_path == path and f.array_index == idx), None)
                    if cur and len(cur.keyframe_points):
                        first_v = min(cur.keyframe_points, key=lambda kp: kp.co.x).co.y
                        getattr(o, path)[idx] = cur.evaluate(f0)
                        o.keyframe_insert(path, index=idx, frame=f0)
                        getattr(o, path)[idx] = first_v
                        o.keyframe_insert(path, index=idx, frame=f0 + n)
        if pieces:
            alpha({"parts": [o for o in e["parts"] if o not in pieces]}, [(f0, 0.35), (f0 + n, 1.0)])
        cues.append((f0 + n, "click"))
    elif d == "highlight":        # one component lights up while the rest of the thing turns to glass round it
        part = b.get("part")
        pieces = e["named"].get(part) if part else None
        if pieces:
            col = rgb(b.get("color") or "#38bdf8")
            end = b.get("_end", f0 + n + 60)
            emit({"parts": pieces}, [(f0, 0.0), (f0 + n, 0.85), (max(f0 + n + 1, end - 2), 0.85), (end + 6, 0.0)],
                 color=col)
            if b.get("dim_rest", True):
                fade([o for o in e["parts"] if o not in pieces], f0, f0 + n, 0.3, back=(max(f0 + n + 1, end - 2), end + 6))
            ring(center({"parts": pieces, "root": root}, f0 + n), f0 + n, max(0.05, r * 0.4), color=b.get("color") or "#7dd3fc")
            cues.append((f0, "shimmer"))
    elif d == "follow":           # along a path: a tube object's curve ("via") or the points given
        via = b.get("via")
        pts = None
        if via in reg:
            tube = next((o for o in reg[via]["parts"] if o.type == "CURVE"), None)
            if tube:
                _frame(f0)
                pts = [tube.matrix_world @ bp.co for bp in tube.data.splines[0].bezier_points]
        if pts:
            c = center(e, f0)
            if (pts[-1] - c).length < (pts[0] - c).length:
                pts = list(reversed(pts))
            lift = Vector((0, 0, center(e, f0).z - bounds(e, f0)[0].z + float(b.get("above", 0.0))))
            stop = float(b.get("until", 1.0))            # e.g. 0.45: it gets stuck part-way
            m = max(2, round(len(pts) * stop))
            path = pts[:m]
            off = root.matrix_world.translation - c
            for i, p in enumerate(path):
                key(root, "location", f0 + round(n * i / max(1, len(path) - 1)), to_local(root, p + lift + off))
            if b.get("spin", True):
                rz = root.rotation_euler.copy()
                key(root, "rotation_euler", f0)
                key(root, "rotation_euler", f0 + n, (rz.x, rz.y + 6.0 * stop, rz.z))
            cues.append((f0, "whoosh"))
            if stop < 1.0:
                for k, a in enumerate((0, .12, -.1, .06, 0)):
                    key(root, "rotation_euler", f0 + n + 2 + k * 3, (root.rotation_euler.x, root.rotation_euler.y + a, root.rotation_euler.z))
                cues.append((f0 + n, "thud"))
    elif d == "smoke":
        lo, hi = bounds(e, f0)
        smoke(Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z)), f0, size=max(0.25, r * 0.5), dur=max(40, n))
        cues.append((f0, "hiss"))
    elif d == "sparks":
        sparks(center(e, f0), f0, size=r)
        cues.append((f0, "zap"))
    if b.get("label"):
        lo, hi = bounds(e, f0 + n)
        label(b["label"], Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z + 0.25 + 0.1 * r)), f0 + 4,
              b.get("_end", f0 + n + 60), size=max(0.09, min(0.35, r * 0.22)))
        cues.append((f0 + 4, "pop"))
    return cues


# --- character verbs ---
def place_character(c, f, spot, cut, reg=None, cid=None, skip=None):
    """Start a sentence at `spot`: a jump on a cut to a new place, else a short walk there (never a slide), never
    standing inside a thing and walking round what's in the way."""
    _frame(f)
    root = c["root"]
    if root.scale.x < 0.5:                 # got into a vehicle earlier (acts.get_in): a shot that places it shows it
        root.keyframe_insert("scale", frame=max(1, f - 1))
        root.scale = (1, 1, 1)
        root.keyframe_insert("scale", frame=f)
        for fc in root.animation_data.action.fcurves:
            if fc.data_path == "scale":
                for kp in fc.keyframe_points:
                    if abs(kp.co.x - (f - 1)) < 0.5:
                        kp.interpolation = "CONSTANT"
        c.pop("_inside", None)
    if c.get("_ride") is not None:         # riding in a vehicle (acts.ride): a shot that places it elsewhere ends it
        import acts
        acts.end_ride(c, f)
        cut = True
    here = root.location.copy()
    way = []
    if reg is not None:
        d, way = route(reg, cid, here, spot, f, skip=skip or [])   # the thing it's there to work isn't in the way
        spot = Vector((d.x, d.y, spot.z))
        if cut:
            way = []
    if (here - spot).length < 0.05:
        return
    if cut or (here - spot).length > 6:
        if cut and c.get("joints") and not c.get("_lying") and c.get("_ride") is None:
            # a new shot opens on it standing straight: the last shot's lean left its torso in the desk edge for the
            # first frames (2026-12-24)
            rig.pose(c, {**rig.IDLE, "aF": c["pose"].get("aF", 4), "bF": c["pose"].get("bF", 4)}, f, settle=False)
        key(root, "location", max(1, f - 1), here)
        key(root, "location", f, spot)
        for fc in root.animation_data.action.fcurves:
            if fc.data_path == "location":
                for kp in fc.keyframe_points:
                    if abs(kp.co.x - (f - 1)) < 0.5:
                        kp.interpolation = "CONSTANT"
    else:
        rig.walk(c, f, spot, via=way)


# --- character reactions --------------------------------------------------------------------------------
REACT = {"surprised": ("surprised", "wide", "boing"), "scared": ("scared", "wide", "buzz"), "cheer": ("cheer", "happy", "ding"),
         "shrug": ("shrug", "normal", None), "think": ("think", "squint", None), "facepalm": ("facepalm", "closed", "thud"),
         "wipe_sweat": ("wipe", "squint", None), "hot": ("hot", "squint", "hiss"), "tired": ("tired", "sad", None),
         "wave": ("wave", "happy", None), "talk": ("talk", "normal", None), "sit": ("sit", "normal", None),
         "type": ("type", "normal", None), "present": ("present", "happy", None), "hold_up": ("hold_up", "happy", "ding"),
         "crouch": ("crouch", "normal", None), "point_up": ("point_up", "normal", None),
         "glance": ("idle", "squint", None)}       # a deadpan look straight at us (the head turns in build.aim_heads)


def _hop_away(reg, c, f):
    """Which way to jump back: away from the nearest thing within reach, else backwards from its facing."""
    _frame(f)
    me = c["root"].matrix_world.translation
    best = None
    for k, e in reg.items():
        if e is c or e.get("kind") != "object" or e.get("far"):
            continue
        lo, hi = bounds(e, f)
        if (hi - lo).length > 12:
            continue
        cx, cy = min(max(me.x, lo.x), hi.x), min(max(me.y, lo.y), hi.y)
        d = Vector((me.x - cx, me.y - cy, 0))
        if d.length < 1.0 and (best is None or d.length < best[0]):
            best = (d.length, d)
    if best is not None and best[1].length > 1e-3:
        return best[1].normalized()
    fwd = c["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
    fwd.z = 0
    return -fwd.normalized() if fwd.length > 1e-3 else Vector((0, 1, 0))


def _get_to(reg, c, b, here, spot, f0):
    """Gets a character from `here` to `spot` before an action: a small step if it's within a stride, else a real
    walk round what's in the way. -> the frame the action can begin from (as if it had stepped in by f0 + 6)."""
    root = c["root"]
    flat = Vector((spot.x - here.x, spot.y - here.y, 0)).length
    if flat < 0.35:
        key(root, "location", f0, here)
        key(root, "location", f0 + 6, spot)
        return f0
    _, way = route(reg, b.get("who"), here, spot, f0, skip=[b.get("to")] if isinstance(b.get("to"), str) else [])
    arrive = rig.walk(c, f0, spot, via=way, face_camera=False)
    return max(f0, arrive - 6)


def free_spot(reg, c, spot, f, along=None, need=0.62, skip=None):
    """A spot another character already stands on is taken: slide along the thing's edge (`along`) until clear
    (2026-12-23: two characters told to act at one monitor stood 26 cm apart, inside each other)."""
    _frame(f)
    me = c["root"]
    others = [e["root"].matrix_world.translation.copy() for e in reg.values()
              if e.get("kind") == "character" and e["root"] is not me and e is not skip and not e.get("mascot")
              and e["root"].matrix_world.to_scale().length > 0.3]
    if along is None or along.length < 1e-3:
        along = Vector((1, 0, 0))
    along = Vector((along.x, along.y, 0)).normalized()
    for k in (0, 1, -1, 2, -2, 3, -3):
        p = spot + along * (k * need)
        if all((Vector((p.x - o.x, p.y - o.y, 0))).length >= need for o in others):
            return p
    return spot


def _stand_spot(reg, c, te, f, side=None, gap=None):
    """Where to stand by a thing: at its edge on the side we come from (side="front": its camera side; a vector:
    that way), `gap` metres off its edge (default 0.32; within arm's reach for working it by hand)."""
    tc = center(te, f)
    me = c["root"].location
    away = Vector((me.x - tc.x, me.y - tc.y, 0))
    if away.length < 1e-3:
        away = Vector((-1, -0.3, 0))
    away.normalize()
    if side == "front":
        away = Vector((0, -1, 0))
    elif isinstance(side, Vector):
        away = Vector((side.x, side.y, 0)).normalized()
    if gap is None:
        gap = 0.32
    elif c.get("kind") == "character":                  # `gap` is the AIR between its front and the thing: 5 cm to
        gap = rig.half_depth(c) + gap                   # work it by hand, about 30 cm to hand something to someone
        # (one fixed 5 cm for everything put the giver nearly touching the bot, arms in each other, 2026-12-24)
    host = host_of(reg, te) if reg else None
    edge = half_along(te, away, f)
    if host is not None:          # a laptop on a table: stand at the TABLE's edge, not 0.7 m back from it (2026-12-24)
        edge = max(edge, (center(host, f) - tc).dot(away) + half_along(host, away, f))
    spot = tc + away * (edge + gap)                       # right at its edge, never inside it
    if c.get("kind") == "character" and reg:
        spot = free_spot(reg, c, spot, f, Vector((-away.y, away.x, 0)), skip=te)
    return spot


def host_of(reg, te):
    """The thing a thing rests on (its parent in the plan: a laptop's table), or None."""
    o = te["root"].parent
    roots = {e["root"]: e for e in reg.values()}
    while o is not None:
        if o in roots and roots[o] is not te:
            return roots[o]
        o = o.parent
    return None


def _face_toward(c, f, point, cheat=0.6):
    """Turn partly toward a point, keeping the face readable to the camera (a stage 'cheat')."""
    me = c["root"].location
    dx, dy = point.x - me.x, point.y - me.y
    yaw = math.degrees(math.atan2(dx, -dy)) * cheat
    rig.turn(c, f, max(-50, min(50, yaw)), 5)        # never so far that we see its back


BODY_MOVES = {"enter", "exit", "walk_to", "run_to", "go_to", "push", "pull", "kick", "punt", "stomp", "crush",
              "hurl", "toss", "throw_out", "yeet", "jump", "celebrate",
              # acts.MOVES: the everyday actions that move the whole body
              "sit_on", "stand_up", "lie_down", "sleep", "get_in", "get_out", "fall", "run_away", "chase", "climb_on",
              "hide", "open", "use", "knock", "give", "act"}


ACTS = {"sit_on", "stand_up", "lie_down", "sleep", "get_in", "get_out", "open", "use", "phone", "drink", "eat",
        "smoke", "light", "give", "fall", "run_away", "chase", "climb_on", "hide", "knock", "nod", "shake_head",
        "laugh", "cry", "angry", "read", "write", "dance", "act"}   # as acts.ACTS (imported lazily: acts imports this)


def _react_style(c, d, b, f0, end, cues):
    """A reaction played its own way: its style (plan.STYLES) and energy (the line's mood) times the character's
    personality decide how big it is and what extra the body does (owner, 2026-12-23: never the same take twice)."""
    st, en = b.get("style"), float(b.get("energy", 0.6))
    amp, tempo = rig.persona(c)[5], rig.persona(c)[6]
    big = max(0.4, min(1.6, amp * (0.6 + 0.8 * en)))
    root = c["root"]
    p0 = root.location.copy()
    base = dict(c["pose"])
    t = lambda k: f0 + round(k * tempo)
    scaled = {k: v * big for k, v in base.items() if k in ("aF", "aO", "bF", "bO", "lean", "pitch", "tilt")}
    rig.pose(c, {**base, **scaled}, t(6), settle=False)
    if d == "surprised" and st == "double_take":           # looks away, then snaps back wide-eyed
        rig.pose(c, {**base, "yaw": 35, "aF": 10, "bF": 10}, t(2), settle=False)
        rig.pose(c, {**base, **scaled, "yaw": -8}, t(9), settle=False)
    elif d == "surprised" and st == "jump":
        key(root, "location", t(3), p0)
        key(root, "location", t(8), p0 + Vector((0, 0, 0.25 * big)))
        key(root, "location", t(13), p0)
    elif d == "surprised" and st == "lean_back":
        rig.pose(c, {**base, **scaled, "lean": -20 * big, "pitch": -12}, t(8), settle=False)
    elif d in ("cheer", "celebrate") and st in ("jump", "dance", "spin"):
        for k_ in range(2 if st == "jump" else 3):
            key(root, "location", t(6 + k_ * 9), p0)
            key(root, "location", t(10 + k_ * 9), p0 + Vector((0, 0, (0.3 if st == "jump" else 0.12) * big)))
        key(root, "location", t(6 + 2 * 9), p0)
    elif d == "cheer" and st == "fist_pump":
        for k_ in range(3):
            rig.pose(c, {**base, "aF": 150, "aB": 80, "bF": 10}, t(6 + k_ * 6), settle=False)
            rig.pose(c, {**base, "aF": 110, "aB": 120, "bF": 10}, t(9 + k_ * 6), settle=False)
    elif d == "facepalm" and st == "both_hands":
        rig.pose(c, {**base, "bF": 70, "bO": 15, "bB": 140, "pitch": 26}, t(6), settle=False)
    elif d == "facepalm" and st == "head_shake":
        for k_ in range(3):
            rig.pose(c, {**base, "yaw": 18 if k_ % 2 else -18}, t(8 + k_ * 4), settle=False)
    elif d == "scared" and st == "cower":
        rig.pose(c, {**rig.POSES["crouch"], "aF": 75, "aB": 125, "bF": 75, "bB": 125, "pitch": 15}, t(5))
    elif d == "scared" and st == "jump_back":
        back = c["root"].matrix_world.to_3x3() @ Vector((0, 0.5 * big, 0))
        key(root, "location", t(3), p0)
        key(root, "location", t(9), p0 + Vector((back.x, back.y, 0.2 * big)))
        key(root, "location", t(13), p0 + Vector((back.x, back.y, 0)))
    elif d == "wave" and st == "both":
        rig.pose(c, {**base, "bF": 20, "bO": 140, "bB": 40, "bT": 90}, t(5), settle=False)
    elif d == "wave" and st == "small":
        rig.pose(c, {**base, "aO": 70, "aB": 80}, t(5), settle=False)


def _emote_for(c, d, b, f0, end):
    """A symbol over the head for a reaction: the beat's own "emote" if it names one ("none" for none), else one
    that suits the reaction, chosen per moment (and skipped on quiet beats) so it is never a fixed stamp."""
    want = b.get("emote")
    if want == "none":
        return None
    en = float(b.get("energy", 0.6))
    rr = random.Random(hash((b.get("who"), d, f0)))
    if not want:
        opts = EMOTES.get(d) or (EMOTES.get(b.get("face")) if b.get("face") else None)
        if not opts or (en < 0.45 and rr.random() < 0.6):
            return None
        want = rr.choice(opts)
    at = f0 + 3 + rr.randint(0, 4)
    emote(c, want, at, dur=max(16, min(40, end - f0 - 4)), energy=en, side=rr.choice((-1, 1)))
    return (at + 2, EMOTE_SOUNDS[want]) if want in EMOTE_SOUNDS else None


# (owner, 2026-12-24: "scroll" - the eyes sliding up as the words slid into the middle - read as the robot rolling
# its eyes: dropped, with "flip" (the face screen spinning edge-on))
FACE_SHOWS = ("glitch", "type", "static", "grow")


def _tv_snow(name, tint):
    """Glitch static, not a white panel (owner, 2026-12-24: "it should glitch not turn white"): dark, fine-grained
    snow that changes every frame, torn by a few horizontal bands of the glitch's colour."""
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for nd in list(nt.nodes):
        if nd.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(nd)
    out = next(nd for nd in nt.nodes if nd.type == "OUTPUT_MATERIAL")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    grain = nt.nodes.new("ShaderNodeTexNoise")
    grain.noise_dimensions = "4D"
    grain.inputs["Scale"].default_value = 90.0
    grain.inputs["Detail"].default_value = 0.0
    grain.inputs["W"].driver_add("default_value").driver.expression = "frame * 3.7"
    nt.links.new(tc.outputs["Object"], grain.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].color = (0.02, 0.02, 0.03, 1)
    ramp.color_ramp.elements[1].position = 0.55
    ramp.color_ramp.elements[1].color = (0.45, 0.45, 0.5, 1)
    nt.links.new(grain.outputs["Fac"], ramp.inputs["Fac"])
    bands = nt.nodes.new("ShaderNodeTexWave")
    bands.wave_type, bands.bands_direction = "BANDS", "Z"
    bands.inputs["Scale"].default_value = 3.0
    bands.inputs["Distortion"].default_value = 6.0
    bands.inputs["Phase Offset"].driver_add("default_value").driver.expression = "frame * 1.9"
    nt.links.new(tc.outputs["Object"], bands.inputs["Vector"])
    gate = nt.nodes.new("ShaderNodeMath")
    gate.operation = "GREATER_THAN"
    gate.inputs[1].default_value = 0.85
    nt.links.new(bands.outputs["Fac"], gate.inputs[0])
    mix = nt.nodes.new("ShaderNodeMixRGB")
    mix.inputs["Color2"].default_value = (*rgb(tint), 1)
    nt.links.new(gate.outputs[0], mix.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], mix.inputs["Color1"])
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.6
    nt.links.new(mix.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    return m


def show_on_face(c, b, f0, n, end):
    """A building block (2026-12-24): a robot's face screen stops being a face and shows something else - the
    words it now obeys, a warning, a symbol ("text", up to 12 characters; "color"). HOW it changes is picked per
    beat from its own seed unless "style" says: glitch (flickers between face and words), type (letters appear one
    by one), static (a burst of noise, then the words), grow (the eyes shrink away as the words pop in). "after":
    the beat starts only once whatever this character was sent (a "words" stream into it) has arrived. The eyes go out while it shows; "hold": keeps it for the rest of the film, else back at the end.
    A character without a screen face shows it as a small sign over its head instead. -> sound cues"""
    rr = random.Random(f"{c['root'].name}|{f0}|face")
    text = str(b.get("text") or "!!!")[:12]
    style = b.get("style") if b.get("style") in FACE_SHOWS else rr.choice(FACE_SHOWS)
    col = b.get("color") or rr.choice(("#ef4444", "#f97316", "#22c55e", "#facc15"))
    name = c["root"].name
    scr = bpy.data.objects.get(f"{name}.screen")
    stop = int(b.get("_hold_end") or 10 ** 6) if b.get("hold") else max(end + 4, b.get("_end", end))
    if scr is not None:
        lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
        for v in scr.bound_box:
            lo, hi = Vector(map(min, lo, v)), Vector(map(max, hi, v))
        w = (hi.x - lo.x) * 0.86
        size = min((hi.z - lo.z) * 0.55, w / max(1, len(text)) * 1.7)
        host, at = scr, Vector(((lo.x + hi.x) / 2, lo.y - 0.004, (lo.z + hi.z) / 2))
    else:                                           # no screen: a little sign over the head
        head = c["joints"].get("head")
        host, at, size = head or c["root"], Vector((0, 0, 0.45)), 0.12
    arrived = c.get("_words_in")                      # cause first: after the words sent into it have gone in
    if arrived and arrived > f0 and (b.get("after") or arrived < f0 + n):
        f0 = arrived + 2
    mat = material(f"face.{name}.{f0}", col, "glow")
    principled(mat).inputs["Emission Strength"].default_value = 5
    letters = list(text) if style == "type" else [text]
    objs = []
    for k, piece in enumerate(letters):
        o = shape("text", (1, 1, size), f"{name}.facetext", text=piece)
        o.data.materials.append(mat)
        o.parent = host
        off = Vector(((k - (len(letters) - 1) / 2) * size * 0.62, 0, 0)) if style == "type" else Vector()
        o.location = at + off
        o.rotation_euler = (math.pi / 2, 0, 0)
        o.scale = (0, 0, 0)
        key(o, "scale", 1, (0, 0, 0))
        objs.append(o)
    eyes = [e_ for e_ in c.get("eyes", []) if e_ is not None]
    on = f0 + 3
    noise = None
    # the "before" state pinned one frame before it starts: keys added later by other passes (visibility per
    # place) made the static and the eyes ease in over 900 frames, so the face changed long before the words
    # arrived (2026-12-24)
    for o in objs:
        key(o, "scale", max(2, on - 1), (0, 0, 0))
    for e_ in eyes:
        key(e_, "scale", max(2, on - 1), (1, 1, 1))
    if style == "glitch":                            # flickers between its face and the words
        for i, show in enumerate((True, False, True, False, True)):
            for o in objs:
                key(o, "scale", on + i * 2, (1, 1, 1) if show else (0, 0, 0))
            for e_ in eyes:
                key(e_, "scale", on + i * 2, (0, 0, 0) if show else (1, 1, 1))
    elif style == "type":
        for e_ in eyes:
            key(e_, "scale", on - 1, (1, 1, 1))
            key(e_, "scale", on, (0, 0, 0))
        for k, o in enumerate(objs):
            key(o, "scale", on + k * 2, (0, 0, 0))
            key(o, "scale", on + k * 2 + 1, (1, 1, 1))
    elif style == "grow":                            # the eyes shrink away, the words pop in with a bounce
        for e_ in eyes:
            key(e_, "scale", on - 1, (1, 1, 1))
            key(e_, "scale", on + 3, (0, 0, 0))
        for o in objs:
            key(o, "scale", on + 2, (0, 0, 0))
            key(o, "scale", on + 6, (1.25, 1.25, 1.25))
            key(o, "scale", on + 9, (1, 1, 1))
    elif style == "static":                          # a burst of noise, then the words
        noise = shape("box", (1, 1, 1), f"{name}.facenoise")
        noise.data.materials.append(_tv_snow(f"face.noise.{name}", col))
        noise.parent = host
        noise.location = at
        noise.dimensions = ((hi.x - lo.x) * 0.9, 0.004, (hi.z - lo.z) * 0.85) if scr is not None else (0.2, 0.004, 0.12)
        sc0 = tuple(noise.scale)
        key(noise, "scale", 1, (0, 0, 0))
        key(noise, "scale", max(2, on - 1), (0, 0, 0))
        for i in range(5):
            key(noise, "scale", on + i, sc0 if i % 2 == 0 else (sc0[0], sc0[1], sc0[2] * 0.3))
        key(noise, "scale", on + 6, (0, 0, 0))
        for e_ in eyes:
            key(e_, "scale", on, (0, 0, 0))
        for o in objs:
            key(o, "scale", on + 5, (0, 0, 0))
            key(o, "scale", on + 7, (1, 1, 1))
    c.setdefault("_face_windows", []).append((on + 10, stop))   # after its own flicker or reveal
    if stop:                                         # back to its own face
        for o in objs:
            key(o, "scale", stop, (1, 1, 1))
            key(o, "scale", stop + 2, (0, 0, 0))
        for e_ in eyes:
            key(e_, "scale", stop, (0, 0, 0))
            key(e_, "scale", stop + 2, (1, 1, 1))
    if style != "grow":                              # flicker, type and static switch instantly
        for o in objs + eyes + ([noise] if noise is not None else []):   # the static too: it faded in from
            # frame 1 when it was looked up by a name it didn't have (2026-12-24)
            ad = o.animation_data
            for fc in (ad.action.fcurves if ad and ad.action else []):
                if fc.data_path == "scale":
                    for kp in fc.keyframe_points:
                        kp.interpolation = "CONSTANT"
    return [(on, "buzz" if style in ("glitch", "static") else "blip_up")]


def character_verb(reg, b, f0, n, carry_log):
    _frame(f0)
    c = reg[b["who"]]
    d = b["do"]
    cues = []
    end = f0 + n
    tgt, te = _target_point(reg, b, c, f0)
    if d in BODY_MOVES:
        # a new move takes over the body: what an earlier move (a walk still under way) keyed after this moment is
        # dropped, so two moves never fight frame by frame (back-and-forth sliding, spinning, a kick from the wrong side)
        take_over(c["root"], "location", f0)
        take_over(c["root"], "rotation_euler", f0)
        _frame(f0)
    if b.get("face"):
        rig.face(c, b["face"], f0 + 2)
    if d == "show_on_face":
        cues += show_on_face(c, b, f0, n, end)
        return cues
    if d == "xray":         # the body turns to glass, so what's inside it shows (a glowing brain, a beating heart)
        head = c["joints"].get("head")
        part = str(b.get("part") or "head")

        def under_head(o):
            while o is not None:
                if o == head:
                    return True
                o = o.parent
            return False
        pieces = [o for o in c["parts"] if o not in c["eyes"] and (part != "head" or under_head(o))]
        stop = b.get("_end", end + 30)
        pts = [(f0, 1.0), (end, 0.14)]
        if not b.get("hold"):
            pts += [(max(end + 1, stop - 6), 0.14), (stop + 4, 1.0)]
        alpha({"parts": pieces}, pts)
        cues.append((f0, "shimmer"))
    elif d in ("enter", "exit"):
        side = 1 if b.get("from", "left") == "right" else -1
        root = c["root"]
        home = root.location.copy()
        if d == "enter":
            key(root, "location", max(1, f0 - 1), home + Vector((side * 2.6, 0, 0)))
            root.location = home + Vector((side * 2.6, 0, 0))
            key(root, "location", f0)
            rig.walk(c, f0, home, run=b.get("run", False))
        else:
            rig.walk(c, f0, home + Vector((side * 5, 0, 0)), run=b.get("run", False))
    elif d in ("walk_to", "run_to", "go_to"):
        dest = _stand_spot(reg, c, te, f0, b.get("side")) if te is not None else tgt
        if dest is not None:
            dest, way = route(reg, b["who"], c["root"].location, dest, f0, skip=[b.get("to")] if te is not None else [])
            arrive = rig.walk(c, f0, dest, run=(d == "run_to"), via=way)
            if te is not None:
                _face_toward(c, arrive, center(te, arrive))
    elif d == "look_at" and tgt is not None:
        me = c["root"].location
        yaw = math.degrees(math.atan2(tgt.x - me.x, -(tgt.y - me.y))) - c["facing"]
        rig.hold(c, f0)
        rig.pose(c, {**c["pose"], "yaw": max(-70, min(70, yaw)), "pitch": -10 if tgt.z > me.z + 1.2 else 8}, f0 + 6)
    elif d in ("point_at", "point", "tap", "touch", "present"):
        if not b.get("_at_cut"):
            rig.hold(c, f0)
        if tgt is not None:
            _face_toward(c, f0, tgt, 0.5)
        name = {"tap": "point", "touch": "point", "point": "point", "point_at": "point"}.get(d, "present")
        elev = math.degrees(math.atan2((tgt.z if tgt is not None else 1) - (c["root"].location.z + 0.75), 1.5))
        p = dict(rig.POSES[name])
        if name == "point":
            p["aF"] = max(30, min(170, 88 + elev))
        rig.pose(c, p, f0 + 7)
        if d in ("tap", "touch"):
            rig.pose(c, {**p, "aF": p["aF"] + 12, "lean": 8}, f0 + 11)
            rig.pose(c, p, f0 + 15)
            if te is not None:
                flash(te, f0 + 11)
                ring(center(te, f0), f0 + 11, radius(te, f0) * 0.8)
            cues.append((f0 + 11, "ding"))
        rig.hold(c, max(f0 + 16, end - 6))
        rig.pose(c, "idle", end + 4)
        rig.turn(c, end, 0, 8)
    elif d in ("push", "pull"):
        if te is not None:
            dirv = Vector((center(te, f0).x - c["root"].location.x, center(te, f0).y - c["root"].location.y, 0))
            # square on to one face (owner, 2026-12-19: a diagonal shove slid the robot behind the fridge): along
            # x, side-on to the camera, unless the pusher is clearly in front of or behind it
            if abs(dirv.x) >= abs(dirv.y) * 0.5 or dirv.length < 1e-3:
                dirv = Vector((1 if dirv.x >= 0 else -1, 0, 0))
            else:
                dirv = Vector((0, 1 if dirv.y >= 0 else -1, 0))
            by = float(b.get("by", 1.0)) * (1 if d == "push" else -1)
            # step up to the thing's own surface first (owner, 2026-12-19: the robot sank into the fridge): hands
            # on its face, body just outside its footprint, never inside it, whatever spot it started from
            root = c["root"]
            here = root.location.copy()
            gap = half_along(te, dirv, f0) + PUSH_REACH
            tc = center(te, f0)
            contact = Vector((tc.x - dirv.x * gap, tc.y - dirv.y * gap, here.z))
            key(root, "location", f0, here)
            key(root, "location", f0 + 6, contact)
            rig.turn(c, f0, math.degrees(math.atan2(dirv.x, -dirv.y)), 5)
            rig.pose(c, d, f0 + 6)
            for o in (c["root"], te["root"]):
                key(o, "location", f0 + 8)
                key(o, "location", end - 4, o.location + to_local(o, dirv * by) - to_local(o, Vector()))
            for k in range(f0 + 8, end - 4, 8):
                rig.pose(c, {**rig.POSES[d], "lAF": 25 if (k // 8) % 2 else -10, "lBF": -10 if (k // 8) % 2 else 25}, k)
            rig.pose(c, "idle", end + 2)
            rig.turn(c, end, 0, 8)
            cues += [(f0 + 8, "impact"), (f0 + 10, "rumble")]
    elif d in ("kick", "punt"):
        if te is not None:
            # GOLDEN LINE (owner, 2026-12-23): never the same kick twice. Its style (plan.vary: toe, spin, run_up,
            # back, lazy) and energy (the line's mood) change the run-up, the turn, the leg, the force and the face.
            st, en = b.get("style") or "toe", float(b.get("energy", 0.6))
            want = float(b.get("by", 3.0)) * (0.6 + 0.8 * en) * (0.5 if st == "lazy" else 1.0)
            dirv = open_side(reg, te, c, f0, want)
            root = c["root"]
            here = root.location.copy()
            tc = center(te, f0)
            gap = half_along(te, dirv, f0) + KICK_REACH          # the kicker goes round to the far face first
            contact = Vector((tc.x - dirv.x * gap, tc.y - dirv.y * gap, here.z))
            far_ = (Vector((here.x, here.y, 0)) - Vector((contact.x, contact.y, 0))).length > 0.6
            if st == "run_up":                                   # back off for a run-up, then charge and hop
                back = contact - dirv * (1.2 + 0.8 * en)
                _, way = route(reg, b["who"], here, back, f0)
                start = rig.walk(c, f0, back, via=way, face_camera=False) if (here - back).length > 0.4 else f0
                rig.turn(c, start, math.degrees(math.atan2(dirv.x, -dirv.y)), 3)
                rig.pose(c, {"lAF": 30, "lBF": -30, "aF": -30, "bF": 30, "lean": 18}, start + 3)
                key(root, "location", start + 2, back)
                key(root, "location", start + 9, contact.lerp(back, 0.3))
                key(root, "location", start + 12, contact + Vector((0, 0, 0.18 + 0.15 * en)))
                arrive = start + 10
            elif far_:
                _, way = route(reg, b["who"], here, contact, f0)          # round the thing, never through it
                arrive = rig.walk(c, f0, contact, run=st != "lazy", via=way, face_camera=False)
            else:
                key(root, "location", f0, here)
                key(root, "location", f0 + 6, contact)
                arrive = f0 + 6
            yaw = math.degrees(math.atan2(dirv.x, -dirv.y))
            lift = 70 + 50 * en                                  # how high the leg goes
            if st == "spin":                                     # retired: a whirl reads as a glitch
                st = "toe"
            if st == "back":                                   # turns its back and donkey-kicks it
                rig.turn(c, arrive, yaw + 180, 4)
                rig.pose(c, {"lAF": 35, "lAB": 80, "lean": 12, "aF": 40, "bF": 40}, arrive + 4)
                hit = arrive + 9
                rig.pose(c, {"lAF": -lift * 0.9, "lAB": 15, "lean": 40, "aF": 70, "bF": 70, "pitch": -15}, hit)
            elif st == "lazy":                                   # can't even be bothered: a little shove with the foot
                rig.turn(c, arrive, yaw, 6)
                rig.pose(c, {**rig.POSES["kick_wind"], "lAF": -15, "lean": 2}, arrive + 6)
                hit = arrive + 12
                rig.pose(c, {**rig.POSES["kick"], "lAF": 55, "lean": -4, "aO": 15, "bO": 15}, hit)
            else:
                rig.turn(c, arrive, yaw, 4)
                rig.pose(c, {**rig.POSES["kick_wind"], "lAF": -30 - 20 * en}, arrive + 4)
                hit = arrive + 8
                rig.pose(c, {**rig.POSES["kick"], "lAF": lift}, hit)
            rig.pose(c, {**c["pose"], "lAF": c["pose"].get("lAF", 80) * 0.8}, hit + 5)
            rig.face(c, "squint" if st == "lazy" else "angry", f0 + 4, back_after=hit + 20)
            fly = max(12, min(28, round((n - 14) * (1.2 - 0.4 * en))))
            te["root"]["flung_at"] = hit
            land, _ = fling(reg, te, dirv, want, hit, fly, me=c, turns=1 + int(en > 0.75), energy=en)
            rig.pose(c, "idle", hit + 16)
            rig.turn(c, land, 0, 8)
            sparks(Vector((tc.x - dirv.x * half_along(te, dirv, f0), tc.y - dirv.y * half_along(te, dirv, f0),
                           here.z + 0.35)), hit, size=0.25 + 0.35 * en, **_spark_look(te, f0, en))
            impact_star(Vector((tc.x - dirv.x * half_along(te, dirv, f0), tc.y - dirv.y * half_along(te, dirv, f0),
                                here.z + 0.35)), hit, 0.35 + 0.5 * en, seed=hash(c["root"].name))
            cues += [(hit, "impact"), (hit + 2, "whoosh"), (land, "thud")]
            b["_shake"] = (land, 0.3 + 0.7 * en)
    elif d in ("stomp", "crush"):
        if te is not None:
            root = c["root"]
            here = root.location.copy()
            lo, hi = bounds(te, f0)
            tc = (lo + hi) / 2
            spot = _stand_spot(reg, c, te, f0)
            spot.z = here.z
            top = here.z + (hi.z - FLOOR)
            rig.face(c, "angry", f0 + 2, back_after=end + 6)
            # faces the thing before it leaps, so it jumps forward onto it, never backwards (2026-12-23)
            f0 = _get_to(reg, c, b, here, spot, f0) - 1   # beside it already, else it walks there (never a slide)
            rig.turn(c, f0 + 2, math.degrees(math.atan2(tc.x - spot.x, -(tc.y - spot.y))), 4)
            rig.pose(c, "crouch", f0 + 8)
            key(root, "location", f0 + 9, spot)
            rig.pose(c, "leap", f0 + 12)
            key(root, "location", f0 + 15, Vector(((spot.x + tc.x) / 2, (spot.y + tc.y) / 2, top + 1.1)))
            land = f0 + 20
            key(root, "location", land, Vector((tc.x, tc.y, top)))
            rig.pose(c, "stomp", land)
            # crushed flat from the top down, its base stays on the floor (scaled about its own bottom)
            t_root = te["root"]
            sz0, loc0 = t_root.scale.copy(), t_root.location.copy()
            k = float(b.get("factor", 0.3))
            base_z = lo.z
            org_z = t_root.matrix_world.translation.z
            key(t_root, "scale", land, sz0)
            key(t_root, "location", land, loc0)
            crush = land + 5
            key(t_root, "scale", crush, (sz0.x * 1.25, sz0.y * 1.25, sz0.z * k))
            shift = (base_z - org_z) * (1 - k)                 # keeps the bottom where it was
            key(t_root, "location", crush, loc0 + to_local(t_root, Vector((0, 0, shift))) - to_local(t_root, Vector()))
            new_top = here.z + (base_z - FLOOR) + (hi.z - base_z) * k
            key(root, "location", crush, Vector((tc.x, tc.y, new_top)))     # feet ride the top down
            sparks(Vector((tc.x, tc.y, base_z + (hi.z - base_z) * k)), crush, size=max(0.5, radius(te, f0) * 0.6))
            impact_star(Vector((tc.x, tc.y, base_z + (hi.z - base_z) * k)), crush, max(0.5, radius(te, f0) * 0.7))
            smoke(Vector((tc.x, tc.y, base_z + 0.1)), crush, n=7, size=max(0.4, radius(te, f0) * 0.5), dur=40,
                  rise=False)
            ring(Vector((tc.x, tc.y, base_z + 0.05)), crush, max(0.8, radius(te, f0) * 1.3))
            st, en = b.get("style") or "leap", float(b.get("energy", 0.6))
            if st == "butt":                                     # it lands on its bottom instead, legs out
                rig.pose(c, {**rig.POSES["sit"], "lAF": 95, "lBF": 95, "lAB": 10, "lBB": 10, "aO": 50, "bO": 50}, crush - 1)
            if st == "double" and k > 0.2:                       # and once more for luck, flatter still
                key(root, "location", crush + 4, Vector((tc.x, tc.y, new_top)))
                rig.pose(c, "leap", crush + 6)
                key(root, "location", crush + 9, Vector((tc.x, tc.y, new_top + 0.45 + 0.3 * en)))
                k2 = k * 0.55
                key(t_root, "scale", crush + 11)
                key(t_root, "scale", crush + 14, (sz0.x * 1.35, sz0.y * 1.35, sz0.z * k2))
                shift2 = (base_z - org_z) * (1 - k2)
                key(t_root, "location", crush + 14, loc0 + to_local(t_root, Vector((0, 0, shift2))) - to_local(t_root, Vector()))
                new_top = here.z + (base_z - FLOOR) + (hi.z - base_z) * k2
                key(root, "location", crush + 14, Vector((tc.x, tc.y, new_top)))
                rig.pose(c, "stomp", crush + 14)
                sparks(Vector((tc.x, tc.y, base_z + (hi.z - base_z) * k2)), crush + 14, size=0.4, **_spark_look(te, crush, en))
                cues.append((crush + 14, "impact"))
                crush += 12
            rig.pose(c, "cheer" if st != "butt" else {**rig.POSES["sit"], "aF": 150, "bF": 150, "aO": 30, "bO": 30}, crush + 6)
            key(root, "location", crush + 8, Vector((tc.x, tc.y, new_top)))
            rig.pose(c, "leap", crush + 11)
            key(root, "location", crush + 14, Vector(((spot.x + tc.x) / 2, (spot.y + tc.y) / 2, new_top + 0.7)))
            key(root, "location", crush + 19, spot)
            rig.pose(c, {"squash": 0.88, "bob": -0.05}, crush + 20)
            rig.pose(c, "idle", crush + 27)
            cues += [(f0 + 9, "boing"), (crush, "impact"), (crush + 1, "shatter"), (crush + 19, "thud")]
            b["_shake"] = (crush, 1.0)
    elif d in ("hurl", "toss", "throw_out", "yeet"):
        if te is not None:
            root = c["root"]
            here = root.location.copy()
            spot = _stand_spot(reg, c, te, f0)
            spot.z = here.z
            f0 = _get_to(reg, c, b, here, spot, f0)       # beside it already (placed on the cut), else it walks there
            tcen = center(te, f0)                          # faces what it lifts (2026-12-23: it grabbed sideways)
            rig.turn(c, f0 + 2, math.degrees(math.atan2(tcen.x - spot.x, -(tcen.y - spot.y))), 4)
            st, en = b.get("style") or "overhead", float(b.get("energy", 0.6))
            if st == "backward":                           # retired: turning its back to toss looked wrong
                st = "overhead"
            # where it will fly, decided now, so the body throws THAT way (2026-12-23: it faced the server, threw
            # away from us, the server went sideways and the robot spun back to us mid-flight: "it flew by itself")
            if b.get("toward") is not None and tgt is not None:
                dirv = Vector((tgt.x - spot.x, tgt.y - spot.y, 0))
            else:
                # across the SCREEN, so we see the throw side-on (2026-12-23: thrown along world x, the robot faced
                # away from a camera filming from its left): the camera's own right, from the shot's side
                az = math.radians({"left": -30, "right": 30, "side": 60, "front": 0}.get(b.get("_cam_side"), 0))
                right = Vector((math.cos(az), math.sin(az), 0))
                if b.get("side") in ("left", "right"):
                    dirv = right * (-1 if b["side"] == "left" else 1)
                else:
                    dirv = right * (1 if (tcen - spot).dot(right) >= 0 else -1)
            dirv = dirv.normalized() if dirv.length > 1e-3 else Vector((1, 0, 0))
            yaw_t = math.degrees(math.atan2(dirv.x, -dirv.y))
            rig.pose(c, "crouch", f0 + 8)
            rig.face(c, "angry", f0 + 8, back_after=end + 6)
            yaw0 = c.get("facing", 0) if isinstance(c.get("facing"), (int, float)) else 0
            if st == "shot_put":                                 # tucked by the shoulder and pushed off one arm
                rig.pose(c, {"aF": 110, "aO": 30, "aB": 120, "bF": 40, "bO": 20, "lean": -8, "lAF": 20}, f0 + 17,
                         settle=False)
                rig.turn(c, f0 + 18, yaw_t, 7)
                rel = f0 + 32
                rig.pose(c, {"aF": 120, "aO": 10, "aB": 0, "bF": -20, "bO": 30, "lean": 18, "lBF": 25}, rel,
                         settle=False)
            else:                                                # overhead: lift, turn to the throw, lean back, let fly
                rig.pose(c, "lift", f0 + 17, settle=False)
                rig.turn(c, f0 + 18, yaw_t, 7)
                rig.pose(c, "hurl_wind", f0 + 26, settle=False)
                rel = f0 + 32
                rig.pose(c, "hurl", rel, settle=False)
            # the whole throw is one clean arc of poses, each with room: before, a big pose's "settle" key landed one
            # frame before the next pose and the arms snapped up and down (2026-12-23)
            rig.pose(c, {**rig.POSES["hurl"], "lean": 6}, rel + 10, settle=False)   # the follow-through holds
            rig.pose(c, "idle", rel + 24, settle=False)
            if rel + 34 < end + 12:                              # once it has flown, back to us (it stood side-on
                rig.turn(c, rel + 22, 0, 12)                     # for two seconds, static)
            carry_log.append({"who": c, "item": te, "from": f0 + 11, "to": rel, "hurl": True, "hurl_dir": dirv,
                              "hurl_to": tgt if b.get("toward") is not None else None,
                              "hurl_side": b.get("side"), "reg": reg, "energy": float(b.get("energy", 0.6)),
                              # long enough in the air to be SEEN flying (it was gone in a blink)
                              "hurl_frames": max(22, min(36, round((n - 28) * (1.35 - 0.5 * float(b.get("energy", 0.6))))))})
            cues += [(f0 + 11, "swish"), (rel, "whoosh")]
    elif d in ("pick_up", "carry", "grab"):
        if te is not None:
            rig.hold(c, f0)
            rig.pose(c, "crouch", f0 + 7)
            rig.pose(c, "carry", f0 + 15)
            carry_log.append({"who": c, "item": te, "from": f0 + 10, "to": None})
            cues.append((f0 + 10, "swish"))
    elif d in ("put_down", "drop", "release"):
        for cl in carry_log:
            if cl["who"] is c and cl["to"] is None:
                cl["to"] = f0 + 8
                cl["place"] = tgt
                cl["into"] = te                # delivered into this (it takes it in and lights up)
        rig.hold(c, f0)
        rig.pose(c, "crouch", f0 + 8)
        rig.pose(c, "idle", f0 + 18)
        cues.append((f0 + 8, "thud"))
    elif d == "throw":
        for cl in carry_log:
            if cl["who"] is c and cl["to"] is None:
                cl["to"] = f0 + 10
                cl["throw_to"] = tgt
                cl["throw_frames"] = max(12, n - 10)
                cl["hit"] = te
        rig.hold(c, f0)
        rig.pose(c, "throw_wind", f0 + 6)
        rig.pose(c, "throw", f0 + 10)
        rig.pose(c, "idle", f0 + 22)
        cues.append((f0 + 10, "whoosh"))
    elif d in ("jump", "celebrate"):
        root = c["root"]
        p0 = root.location.copy()
        rig.hold(c, f0)
        rig.pose(c, "crouch", f0 + 5)
        key(root, "location", f0 + 6, p0)
        rig.pose(c, "cheer" if d == "celebrate" else {"aF": 150, "aO": 20, "bF": 150, "bO": 20, "squash": 1.1}, f0 + 9)
        key(root, "location", f0 + 15, p0 + Vector((0, 0, 0.55)))
        key(root, "location", f0 + 22, p0)
        rig.pose(c, {"squash": 0.85, "bob": -0.05}, f0 + 23)
        rig.pose(c, "cheer" if d == "celebrate" else "idle", f0 + 29)
        if d == "celebrate":
            rig.face(c, "happy", f0 + 6, back_after=end + 10)
        cues.append((f0 + 6, "boing"))
    elif d == "dizzy":
        rig.face(c, "dizzy", f0 + 2, back_after=end)
        for k in range(0, n, 6):
            rig.pose(c, {"tilt": 14 * math.sin(k / 4), "yaw": 18 * math.cos(k / 4), "lean": 6 * math.sin(k / 5)}, f0 + k)
        rig.pose(c, "idle", end)
        cues.append((f0, "boing"))
    elif d in ACTS:                   # everyday story actions (acts.py): sit, get in, open, use, phone, drink...
        import acts
        cues += acts.act(reg, c, b, d, f0, n, end, tgt, te, carry_log)
        if d in ("laugh", "cry", "angry", "sleep"):
            em = _emote_for(c, d, b, f0, end)
            if em:
                cues.append(em)
    elif d in REACT:
        name, fc, snd = REACT[d]
        if d == "glance":                                  # a look only (the head turns in build.aim_heads): never
            rig.face(c, fc, f0 + 2, back_after=end)         # resets the body's pose mid-action
            return cues
        if b.get("_at_cut"):          # the shot opens on it: already in the pose, no move from idle on camera
            rig.pose(c, name, max(1, f0 - 1), settle=False)
            f0 -= 5
        else:
            rig.hold(c, f0)
        if d == "surprised":
            root = c["root"]
            p0 = root.location.copy()
            away = _hop_away(reg, c, f0)                   # away from what's next to it - a fixed hop sent the
            key(root, "location", f0, p0)                  # researcher into the switch box beside her (2026-12-24)
            key(root, "location", f0 + 6, p0 + away * 0.25 + Vector((0, 0, 0.25)))
            key(root, "location", f0 + 11, p0 + away * 0.35)
        wf = rig.wave_fit(c, "A") if d == "wave" else None   # its hand stays in view, clear of its head
        rig.pose(c, {**rig.POSES[name], **{k: v for k, v in wf.items() if k != "amp"}} if wf else name, f0 + 5)
        _react_style(c, d, b, f0, end, cues)                # how big, how fast and in what way (GOLDEN LINE)
        em = _emote_for(c, d, b, f0, end)
        if em:
            cues.append(em)
        if d == "talk":
            rig.talk_mouth(c, f0 + 3, end - 3)
        if d in ("talk", "type", "hot", "wipe_sweat", "scared", "wave"):   # keep moving while it lasts
            for k in range(f0 + 10, end - 4, 7 if d == "wave" else 9):
                wig = 1 if ((k - f0) // 9) % 2 else -1
                p = dict(rig.POSES[name])
                if d == "talk":
                    p.update({"aB": 60 + 25 * wig, "bF": 20 - 15 * wig, "tilt": 6 * wig})
                elif d == "type":
                    p.update({"aB": 70 + 10 * wig, "bB": 70 - 10 * wig})
                elif d == "hot":
                    p.update({"aO": 30 + 25 * wig})
                elif d == "wipe_sweat":
                    p.update({"aO": 25 + 20 * wig})
                elif d == "wave":                                     # the hand swings side to side
                    p.update({k: v for k, v in wf.items() if k != "amp"})
                    p.update({"aB": wf["aB"] + wf["amp"] * wig, "tilt": 5 * wig})
                    if b.get("style") == "both":
                        p.update({"bF": 20, "bO": 140, "bB": 40 - 28 * wig, "bT": 90})
                else:
                    p.update({"lean": -8 + 3 * wig})
                rig.pose(c, p, k)
        if fc and not b.get("face"):
            rig.face(c, fc, f0 + 4, back_after=end + 8 if d not in ("tired",) else None)
        if not b.get("hold"):           # back to idle within this sentence: never leaks into the next shot
            stop = b.get("_end", end + 8)
            rig.hold(c, min(max(f0 + 8, end - 2), stop - 4))
            rig.pose(c, "idle", min(end + 8, stop), settle=False)
        if snd:
            cues.append((f0 + 4, snd))
        if d == "hot":
            lo, hi = bounds(c, f0)
            smoke(Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z)), f0, n=4, size=0.18, dur=max(40, n))
    if b.get("say") and c.get("kind") == "character" and not c.get("mascot"):   # its own cartoon voice
        cues.append((f0 + 3, "babble"))
        rig.talk_mouth(c, f0 + 3, f0 + 3 + max(8, 6 * len(str(b["say"]).split()) + 6))
    if b.get("say"):        # a short speech bubble, as a label over the head
        lo, hi = bounds(c, f0)
        bub = label(b["say"], Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z + 0.08)), f0 + 3,
                    max(f0 + 3 + 24 + 8 * len(str(b["say"]).split()), min(end + 10, b.get("_end", end + 10))),
                    size=0.11, color="#0f172a", bg="#f8fafc", bubble=True)
        # it rides over the speaker's head: left where the robot started, "I panicked" slid off screen in 0.7 s
        # as the camera followed it running away (2026-12-24); and it stays up long enough to read
        _frame(f0)
        mw = bub.matrix_world.copy()
        host = (c.get("joints") or {}).get("head") or c["root"]   # the HEAD: a hunched, running robot's head drops
        bub.parent = host                                         # 40 cm below where it stood (2026-12-24)
        bub.matrix_parent_inverse = host.matrix_world.inverted()
        bub.matrix_world = mw
    return cues


CUTS = set()
CONTACTS = []          # (a, b, from, to): two that touch on purpose then (a hand-over) - the un-stick pass leaves them          # the first frame of every shot (build fills it): a cut is a jump in time


def _one_holder(carry_log):
    """A thing is in one pair of hands at a time (2026-12-23: a card the robot picked up was never let go, so when the
    owner picked it up in the last scene both hands moved it every other frame and it flickered between them): a
    new carry ends the one before it at that moment. Taken right after a cut by someone else, it starts from where
    it lives (its spot at the start), not in the last holder's hand."""
    by_item = {}
    for cl in carry_log:
        by_item.setdefault(id(cl["item"]), []).append(cl)
    for runs in by_item.values():
        runs.sort(key=lambda cl: cl["from"])
        for a, b in zip(runs, runs[1:]):
            if a["to"] is None or a["to"] >= b["from"]:
                a["to"] = b["from"] - 1
                a["handed"] = True                    # it simply passes on: no put-down, no throw
                cuts = [k for k in CUTS if b["from"] - 16 <= k <= b["from"]]
                if a["who"] is not b["who"] and cuts and a["from"] < max(cuts):
                    b["home"] = True
                    a["to"] = max(cuts) - 1           # the last holder lets go before the cut, not after it


def _still_boxes(reg, holder, item, near, f):
    """Part boxes of the things that stand still near a carried thing (what it must not pass into)."""
    out = []
    for k, e in (reg or {}).items():
        if e is holder or e is item or e.get("kind") == "character" or e.get("far"):
            continue
        lo, hi = bounds(e, f)
        if (hi - lo).length > 30 or (Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 0)) - Vector((near.x, near.y, 0))).length > 2.5:
            continue
        for o in e.get("parts", []):
            if o.type != "MESH":
                continue
            pts = [o.matrix_world @ Vector(q) for q in o.bound_box]
            out.append((Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
                        Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))))
    return out


def _yaw_of(c, f, near):
    """The holder's facing as a yaw (radians), the way nearest `near` (no spin round)."""
    _frame(f)
    fwd = c["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
    yaw = math.atan2(fwd.x, -fwd.y)
    return yaw + 2 * math.pi * round((near - yaw) / (2 * math.pi))


def _head_box(holder):
    """The holder's head (skull, ears, hair, screen...) as a world box."""
    j = holder.get("joints") or {}
    hd = j.get("head")
    if hd is None:
        return None
    objs = [o for o in hd.children_recursive if o.type == "MESH" and o.visible_get()]
    if not objs:
        return None
    pts = [o.matrix_world @ Vector(q) for o in objs for q in o.bound_box]
    return (Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))))


def _clear_held(holder, centre, half, boxes):
    """How far to move a held thing so it's outside the body holding it (in front of it) and outside the things
    around it (resting on top). -> world offset (owner 2026-12-23: the card "phased into their bodies")."""
    shift = Vector((0, 0, 0))
    body = holder.get("_body")
    if body:
        chest = holder["joints"]["chest"]
        q = chest.matrix_world.inverted() @ centre
        pad = min(half.x, half.y, half.z) + 0.01          # its THIN side faces the body (an upright card is 1 cm deep;
        # padding by its width shoved it 20 cm out of the hands)
        t = 0.0
        while t < 0.5 and rig.inside_body(body, q + Vector((0, -t, 0)), pad):
            t += 0.01
        if t:
            shift += chest.matrix_world.to_3x3() @ Vector((0, -t, 0))
    c = centre + shift
    hb = _head_box(holder)
    if hb is not None:                                     # and never through its own head (held up overhead, lifted
        lo, hi = hb                                        # to be thrown: the card went through the bot's ears)
        if lo.x < c.x + half.x and c.x - half.x < hi.x and lo.y < c.y + half.y and c.y - half.y < hi.y \
                and lo.z < c.z + half.z and c.z - half.z < hi.z:
            if c.z > (lo.z + hi.z) / 2 and hi.z - (c.z - half.z) < 0.06:   # just touching the top: lift it a little
                shift.z += hi.z - (c.z - half.z) + 0.02
            else:                                          # else out in front of the face - never shoved far up out of
                # the hands (a card floated 20 cm over the bot's hands, 2026-12-24)
                fwd = holder["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
                fwd.z = 0
                fwd = fwd.normalized() if fwd.length > 1e-3 else Vector((0, -1, 0))
                ext = abs(fwd.x) * (hi.x - lo.x) / 2 + abs(fwd.y) * (hi.y - lo.y) / 2
                d = (Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 0)) - Vector((c.x, c.y, 0))).dot(fwd)
                shift += fwd * max(0.0, ext + max(half.x, half.y) * 0.3 + 0.02 + d)
            c = centre + shift
    for lo, hi in boxes:
        if lo.x < c.x + half.x and c.x - half.x < hi.x and lo.y < c.y + half.y and c.y - half.y < hi.y \
                and lo.z < c.z + half.z and c.z - half.z < hi.z:
            up = hi.z - (c.z - half.z) + 0.004
            if 0 < up < 0.25:                              # just into it from above: it rests on top instead
                shift.z += up
                c = centre + shift
    return shift


def resolve_carries(carry_log, last_frame, reg=None):
    """Carried things follow the hands frame by frame - never into the body holding them or the things around
    them - then are put down or thrown."""
    _one_holder(carry_log)
    for cl in carry_log:                                   # the arms HOLD it all the way: walking swung them and the
        c = cl["who"]                                      # card floated at the legs between two swinging hands
        if cl.get("hurl") or c.get("kind") != "character" or not c.get("_body"):    # (owner 2026-12-23)
            continue
        lo, hi = bounds(cl["item"], cl["from"])
        half = (hi - lo) / 2
        busy = c.get("_arms_busy", [])
        RAISED = ("hold_up", "present", "show")             # holding it UP: the hands on its edges above the head -
        raised = [(a, b_) for a, b_, *w in busy if w and w[0] in RAISED]   # the arms' own pose put a wide card
        busy = [(a, b_) for a, b_, *w in busy if not (w and w[0] in RAISED)]   # through the forearms (2026-12-24)
        start = cl["from"] + (2 if cl.get("taken") else 8)  # handed over: held straight away (8 frames late, a
        frames = [f for f in range(start, (cl["to"] or last_frame) + 1, 2)   # raise due by then became a jump)
                  if not any(a - 2 <= f <= b + 2 for a, b in busy)]
        if not frames:
            continue
        # the walk's own arm keys in between go first, or the arms flick between holding and swinging every frame
        # (the card floated 21 cm above two hanging hands, 2026-12-23)
        spans, s0 = [], frames[0]
        for a, b in zip(frames, frames[1:] + [None]):
            if b is None or b - a > 2:
                spans.append((s0, a))
                s0 = b
        j = c["joints"]
        for o in (j["shA"], j["elA"], j["shB"], j["elB"]):
            ad = o.animation_data
            for fc in (ad.action.fcurves if ad and ad.action else []):
                if fc.data_path in ("rotation_euler", "rotation_quaternion"):
                    for kp in reversed(list(fc.keyframe_points)):
                        if any(a - 0.5 <= kp.co.x <= b + 1.5 for a, b in spans):
                            fc.keyframe_points.remove(kp, fast=True)
                    fc.update()
        for f in frames:
            # raised over ~8 frames, lowered the same way: switched in one step, the arms jumped 66 deg a frame
            up = max([min(1.0, max(0.0, (f - max(a, frames[0])) / 8.0), max(0.0, (b_ + 8 - f) / 8.0))
                      for a, b_ in raised] or [0.0])             # the ease counts from when holding starts
            rig.key_arms(c, rig.hold_arms(c, half, f, up=up), f)
    for cl in carry_log:
        c, item = cl["who"], cl["item"]
        root = item["root"]
        grip_a = c["root"].children_recursive and next(o for o in bpy.data.objects if o.name == f"{c['root'].name}.gripA")
        grip_b = next(o for o in bpy.data.objects if o.name == f"{c['root'].name}.gripB")
        end = cl["to"] or last_frame
        off = None
        for f in range(cl["from"], end + 1, 2):
            _frame(f)
            hand = (grip_a.matrix_world.translation + grip_b.matrix_world.translation) / 2
            if cl.get("hurl"):
                # lifted overhead: it ends up resting ON the head-top line, never through it (2026-12-22: a robot's
                # short arms reach only its head's height, so a server held by the hands sank into its face). Eased
                # in as the hands come up, so it never pops.
                _lo, top = bounds(c, f)
                need = top.z + 0.04 - hand.z
                if need > 0:
                    k = max(0.0, min(1.0, (hand.z - (top.z - 0.7)) / 0.6))
                    hand = Vector((hand.x, hand.y, hand.z + need * k))
            if off is None:
                if cl.get("home"):                        # back where it lives on the cut, then picked up from there
                    cut = max(k for k in CUTS if k <= cl["from"])
                    _frame(1)
                    home = root.location.copy()
                    _frame(cut - 1)
                    prev = root.location.copy()
                    key(root, "location", cut - 1, prev)
                    key(root, "location", cut, home)
                    for fc in (root.animation_data.action.fcurves if root.animation_data and root.animation_data.action
                               else []):
                        if fc.data_path == "location":
                            for kp in fc.keyframe_points:
                                if abs(kp.co.x - (cut - 1)) < 0.5:
                                    kp.interpolation = "CONSTANT"
                    _frame(f)
                lo, hi = bounds(item)
                dims = hi - lo
                if dims.z < 0.3 * max(dims.x, dims.y) and max(dims.x, dims.y) < 0.6 and not cl.get("hurl"):
                    # a flat thing in the hand (a card, a letter, a phone) is held up facing out: flat, it showed
                    # only its thin edge - "what did the person bring to the bot?" (2026-12-23)
                    flat = root.rotation_euler.copy()
                    key(root, "rotation_euler", f - 1)
                    item["_up_rot"] = (flat.x + math.radians(80), flat.y)
                    root.rotation_euler = (flat.x + math.radians(80), flat.y, _yaw_of(c, f + 6, flat.z))
                    key(root, "rotation_euler", f + 6)
                    _frame(f)
                    root.rotation_euler = (flat.x + math.radians(80), flat.y, 0.0)
                    bpy.context.view_layer.update()
                    lo, hi = bounds(item)
                    off = root.matrix_world.translation - Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2,
                                                                  (lo.z + hi.z) / 2 - 0.02))
                    _frame(f)
                    item["_held_up"] = True
                elif item.get("_held_up"):                    # passed on still held up: the same hold, no jump
                    off = root.matrix_world.translation - Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2,
                                                                  (lo.z + hi.z) / 2 - 0.02))
                else:
                    off = root.matrix_world.translation - Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
                rest = root.matrix_world.translation.copy()
                ilo, ihi = bounds(item)
                cofs = rest - (ilo + ihi) / 2                 # from its middle to its origin
                half = (ihi - ilo) / 2
                boxes = _still_boxes(reg, c, item, rest, f)
                key(root, "location", f - 1)
                # eased up into the hands over a few frames, never snapped there (2026-12-23: "very jerkish")
                for k_ in range(1, 7):
                    u = k_ / 7
                    u = u * u * (3 - 2 * u)
                    _frame(f + k_)
                    hk = (grip_a.matrix_world.translation + grip_b.matrix_world.translation) / 2
                    key(root, "location", f + k_, to_local(root, rest.lerp(hk + off + Vector((0, 0, -0.05)), u)))
                continue
            if f < cl["from"] + 7:
                continue
            if item.get("_up_rot") is not None:
                # held up, its face turns WITH the one holding it, flat across the chest: locked facing the camera,
                # a turned holder had the card's width pointing into its own body (2026-12-23)
                _frame(f - 2)
                prev = root.rotation_euler.z
                yaw = _yaw_of(c, f, prev)
                yaw = prev + max(-0.8, min(0.8, yaw - prev))     # turned in the hands, never flipped in one frame
                root.rotation_euler = (item["_up_rot"][0], item["_up_rot"][1], yaw)
                key(root, "rotation_euler", f)
                _frame(f)
                nlo, nhi = bounds(item, f)
                off_now = root.matrix_world.translation - (nlo + nhi) / 2
                cen = hand + Vector((0, 0, -0.03))
                cen = cen + _clear_held(c, cen, (nhi - nlo) / 2, boxes)
                key(root, "location", f, to_local(root, cen + off_now))
                continue
            tgt = hand + off + Vector((0, 0, -0.05))
            nlo, nhi = bounds(item, f)                      # as it is now (held up, it's turned)
            tgt = tgt + _clear_held(c, tgt - cofs, (nhi - nlo) / 2, [] if cl.get("hurl") else boxes)
            key(root, "location", f, to_local(root, tgt))
        if cl.get("hurl"):                                  # thrown out of the scene (verbs.fling, out=True)
            _frame(end)
            here = root.matrix_world.translation
            if cl.get("hurl_dir") is not None:            # the way the body threw it
                dirv = Vector(cl["hurl_dir"])
            elif cl.get("hurl_to") is not None:
                dirv = Vector((cl["hurl_to"].x - here.x, cl["hurl_to"].y - here.y, 0))
            else:
                side = cl.get("hurl_side")
                fwd = c["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
                dirv = Vector((-1 if side == "left" else 1, 0, 0)) if side in ("left", "right") else \
                    Vector((1 if fwd.x >= 0 else -1, 0, 0))
            dirv = dirv.normalized() if dirv.length > 1e-3 else Vector((1, 0, 0))
            walled, ox, side_lim, back_lim = _room_at(here.x)
            if walled:
                to_wall = (ox + side_lim - here.x if dirv.x > 0.5 else here.x - (ox - side_lim) if dirv.x < -0.5
                           else back_lim - here.y)
                far = max(2.0, to_wall + 1.6)
            else:
                far = 7.0
            fling(cl["reg"], item, dirv, far, end, cl["hurl_frames"], me=c, turns=2, out=True,
                  energy=float(cl.get("energy", 0.6)))
            continue
        if cl.get("throw_to") is not None:
            _frame(end)
            a = root.matrix_world.translation.copy()
            path = arc(a, cl["throw_to"], 0.35, 7)
            nfr = cl["throw_frames"]
            for i, p in enumerate(path):
                key(root, "location", end + round(nfr * i / (len(path) - 1)), to_local(root, p))
            rz = root.rotation_euler.copy()
            key(root, "rotation_euler", end)
            key(root, "rotation_euler", end + nfr, (rz.x + 3.0, rz.y + 1.0, rz.z))
            if cl.get("hit"):
                flash(cl["hit"], end + nfr)
                sparks(center(cl["hit"], end + nfr), end + nfr, size=0.4)
        elif cl.get("handed"):                            # given to someone (acts.give): their hands have it now
            pass
        elif cl["to"] and cl.get("into") is not None:     # handed over: it goes into its target, which reacts
            _frame(end)
            tgt = center(cl["into"], end)
            key(root, "location", end + 10, to_local(root, tgt))
            key(root, "scale", end + 6)
            key(root, "scale", end + 10, (0, 0, 0))
            flash(cl["into"], end + 9)
            ring(tgt, end + 10, radius(cl["into"], end) * 0.7)
        elif cl["to"]:                                      # set down on the floor in front of the character
            _frame(end)
            p = root.matrix_world.translation.copy()
            lo, _ = bounds(item)
            fwd = c["root"].matrix_world.to_3x3() @ Vector((0, -0.45, 0))
            key(root, "location", end + 8, to_local(root, Vector((p.x + fwd.x, p.y + fwd.y, p.z - (lo.z - FLOOR)))))
