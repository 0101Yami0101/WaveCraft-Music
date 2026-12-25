"""Background characters ("extras") that keep places alive: groups that wander, work at stations, carry things
between two objects in a loop, walk past, or react. Planned per place by the director; built from the same rig as
the cast, with a little variety per member. Animated only while their place is on screen."""
import math
import random

import bpy
from mathutils import Vector

import rig
from kit import material
from verbs import center, emote, flash, key

ACTIVITIES = ("wander", "work", "carry_loop", "walk_path", "cheer")


def _vary(hexcol, rnd, amount=0.12):
    h = hexcol.lstrip("#")
    rgb = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    k = 1 + rnd.uniform(-amount, amount)
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v * k))) for v in rgb)


def _ranges(plan, timing, place):
    """Frames during which a place is on screen (first..last sentence there)."""
    idx = [i for i, s in enumerate(plan["sentences"]) if s.get("place") == place]
    if not idx:
        return None
    a = timing["sentences"][idx[0]]["start"] + 1
    z = timing["sentences"][idx[-1]]["start"] + timing["sentences"][idx[-1]]["frames"]
    return a, z


def _spot(area, rnd, origin):
    x0, y0, x1, y1 = area
    return origin + Vector((rnd.uniform(x0, x1), rnd.uniform(y0, y1), 0))


def build(plan, places, reg, first_place):
    """Create and animate every extras group. -> ids of the characters made (for blinks)."""
    made = []
    timing = plan["timing"]
    for g in plan.get("extras", []):
        origin = places.get(g.get("place"), first_place)
        span = _ranges(plan, timing, g.get("place"))
        if span is None:
            continue
        rnd = random.Random(g["id"])
        area = g.get("area") or [-6, 3, 6, 7]
        look = dict(g.get("look") or {})
        for i in range(max(1, min(int(g.get("count", 3)), 6))):
            cid = f"{g['id']}{i}"
            lk = {**look}
            for k in ("color", "trim", "hair", "pants"):
                if isinstance(lk.get(k), str) and lk[k].startswith("#"):
                    lk[k] = _vary(lk[k], rnd)
            if g.get("kind") == "person" and "skin" not in look:
                lk["skin"] = rnd.choice(["#f1c7a0", "#d9a37a", "#a8734f", "#7a4e33", "#f5d6bd"])
                lk["hair_style"] = look.get("hair_style") or rnd.choice(["short", "long", "bun", "curly", "short"])
            lk["size"] = float(look.get("size", 1.0)) * rnd.uniform(0.92, 1.08)
            spec = {"id": cid, "kind": g.get("kind", "robot"), "look": lk,
                    "at": list(_spot(area, rnd, Vector()))[:2] + [0]}
            rig.build(spec, origin, reg)
            c = reg[cid]
            c["extra"] = True                 # background life: may step out of a shot that it blocks
            rig.pose(c, "idle", 1, settle=False)
            rig.face(c, "normal", 1)
            gag = g.get("gag") or (rnd.choice(GAGS) if rnd.random() < 0.3 else None)
            try:
                if gag and (i == 0 or (gag == "argue" and i == 1)):
                    _gag(c, gag, span, rnd, origin, i, area)
                else:
                    _animate(c, g, span, rnd, origin, reg, i)
            except Exception as exc:                       # an extra never breaks the film
                print("EXTRA FAILED", cid, exc)
            made.append(cid)
    return made


GAGS = ("trip", "nap", "dance", "argue")


def _gag(c, gag, span, rnd, origin, i, area):
    """A background micro-story (brainstorm #14): one extra has a little life of its own that rewards a rewatch:
    trips and gets up embarrassed, naps and jolts awake, dances when it thinks nobody looks, or argues with the one
    next to it. Never in the way: it plays at the back of its area."""
    a, z = span
    root = c["root"]
    x0, y0, x1, y1 = area
    home = origin + Vector(((x0 + x1) / 2 + (0.7 if i else -0.7), max(y0, y1) - 0.3, 0))
    key(root, "location", a, home)
    if gag == "argue":                                        # the pair face each other and bicker
        rig.turn(c, a, 70 if i == 0 else -70, 1)
        f = a + 10 + i * 9
        k = 0
        while f < z - 20:
            rig.pose(c, {**rig.POSES["talk"], "aB": 60 + 30 * (k % 2), "tilt": 8 * (1 if k % 2 else -1)}, f, settle=False)
            if k % 3 == i:
                emote(c, "anger", f, 22, 0.8, side=1 if i else -1)
            rig.face(c, "angry", f + 1)
            f += rnd.randint(18, 30)
            k += 1
        return
    t = a + max(10, int((z - a) * rnd.uniform(0.25, 0.55)))
    if gag == "trip":                                         # strolls across, trips flat, gets up, looks round
        start = origin + Vector((x0, max(y0, y1) - 0.3, 0))
        key(root, "location", a, start)
        f = rig.walk(c, max(a + 1, t - 45), home)
        rig.pose(c, {**rig.POSES["idle"], "lean": 40, "aF": 120, "bF": 120, "lAF": -30, "bob": -0.25}, f + 4, settle=False)
        rig.face(c, "wide", f + 3)
        emote(c, "!", f + 2, 18, 0.9)
        rig.pose(c, {**rig.POSES["idle"], "lean": 45, "aF": 160, "bF": 160, "bob": -0.55, "lAB": 30, "lBB": 30}, f + 9,
                 settle=False)
        rig.pose(c, {**rig.POSES["idle"], "lean": 30, "bob": -0.3}, f + 30, settle=False)
        rig.pose(c, "idle", f + 40)
        rig.face(c, "sad", f + 38, back_after=f + 70)
        emote(c, "sweat", f + 42, 26, 0.6)
        rig.pose(c, {**rig.POSES["idle"], "yaw": 40}, f + 50, settle=False)
        rig.pose(c, {**rig.POSES["idle"], "yaw": -40}, f + 60, settle=False)
        rig.pose(c, "idle", f + 68)
    elif gag == "nap":                                        # dozing on its feet, a jolt awake, then dozing again
        doze = {**rig.POSES["tired"], "pitch": 38, "lean": 20, "bob": -0.06}
        rig.pose(c, doze, a + 2, settle=False)
        rig.face(c, "closed", a + 2)
        f = a + 6
        while f < t:
            emote(c, "zz", f, 36, 0.5)
            f += 40
        rig.pose(c, {**rig.POSES["idle"], "bob": 0.15}, t, settle=False)
        rig.face(c, "wide", t)
        emote(c, "!", t, 18, 1.0)
        rig.pose(c, {**rig.POSES["idle"], "yaw": 35}, t + 10, settle=False)
        rig.pose(c, {**rig.POSES["idle"], "yaw": -35}, t + 20, settle=False)
        rig.pose(c, doze, t + 34, settle=False)
        rig.face(c, "closed", t + 36)
    elif gag == "dance":                                      # a private little dance, then freezes when looked at
        f = t
        for k in range(8):
            rig.pose(c, {**rig.POSES["cheer" if k % 2 else "idle"], "tilt": 10 * (1 if k % 2 else -1),
                         "bob": 0.08 if k % 2 else 0.0}, f, settle=False)
            f += 6
        rig.face(c, "happy", t)
        emote(c, "sparkle", t, 30, 0.6)
        rig.pose(c, {**rig.POSES["idle"], "yaw": -30}, f + 2, settle=False)
        rig.face(c, "wide", f + 2, back_after=f + 40)
        rig.pose(c, "idle", f + 30)


def _animate(c, g, span, rnd, origin, reg, i):
    a, z = span
    act = g.get("activity", "wander")
    area = g.get("area") or [-6, 3, 6, 7]
    f = a + rnd.randint(0, 25)
    root = c["root"]
    if act == "work":                       # at a station: typing / talking, glancing around now and then
        anchor = reg.get(g.get("at"))
        if anchor:
            p = center(anchor, a)
            yaw = math.degrees(math.atan2(p.x - root.location.x, -(p.y - root.location.y)))
            rig.turn(c, a, max(-70, min(70, yaw)), 1)
        k = 0
        while f < z:
            w = 1 if k % 2 else -1
            rig.pose(c, {**rig.POSES["type" if (k // 6) % 3 else "talk"], "aB": 70 + 12 * w, "bB": 70 - 12 * w,
                         "yaw": 10 * w if k % 9 == 0 else 0}, f, settle=False)
            f += rnd.randint(8, 12)
            k += 1
    elif act == "walk_path":                # passers-by: across the area, then again
        x0, y0, x1, y1 = area
        y = rnd.uniform(y0, y1)
        while f < z:
            go_right = (i + (f // 200)) % 2 == 0
            start = origin + Vector((x0 if go_right else x1, y, 0))
            end = origin + Vector((x1 if go_right else x0, y, 0))
            key(root, "location", f - 1, start)
            f = rig.walk(c, f, end) + rnd.randint(10, 40)
    elif act == "carry_loop" and isinstance(g.get("from"), str) and g["from"] in reg and isinstance(g.get("to"), str) and g["to"] in reg:
        crate = _crate(c, g)
        src, dst = reg[g["from"]], reg[g["to"]]
        while f < z - 40:
            f = rig.walk(c, f, _beside(src, f, rnd))
            rig.pose(c, "crouch", f + 3, settle=False)
            key(crate, "scale", f + 6, (0, 0, 0))
            key(crate, "scale", f + 8, (1, 1, 1))
            rig.pose(c, "carry", f + 12, settle=False)
            f = rig.walk(c, f + 14, _beside(dst, f + 14, rnd))
            for jj, step in enumerate((0, 6)):
                rig.pose(c, "carry" if jj == 0 else "present", f + step, settle=False)
            key(crate, "scale", f + 6, (1, 1, 1))
            key(crate, "scale", f + 9, (0, 0, 0))             # handed in: it goes into the target, which lights up
            flash(dst, f + 8, 2.0, 10)
            rig.pose(c, "idle", f + 12, settle=False)
            f += 16 + rnd.randint(0, 20)
    elif act == "cheer":
        while f < z:
            f += rnd.randint(40, 90)
            rig.pose(c, "cheer" if rnd.random() < 0.5 else "wave", f, settle=False)
            rig.pose(c, "idle", f + 18, settle=False)
    else:                                   # wander: stroll to spots in the area, pause, look around
        while f < z - 30:
            f = rig.walk(c, f, _spot(area, rnd, origin)) + rnd.randint(15, 50)
            if rnd.random() < 0.5:
                rig.pose(c, rnd.choice(["think", "talk", "point", "shrug"]), f - 12, settle=False)
                rig.pose(c, "idle", f - 2, settle=False)


def _beside(entry, f, rnd):
    p = center(entry, f)
    return Vector((p.x + rnd.uniform(-0.6, 0.6), p.y - 0.9 - rnd.uniform(0, 0.3), 0))


def _crate(c, g):
    """What this group carries: a small glowing block in its hands (visible only while carried)."""
    grip = bpy.data.objects[f"{c['root'].name}.gripA"]
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.object
    o.name, o.scale = f"{c['root'].name}.load", (0.22, 0.2, 0.2)
    bpy.ops.object.transform_apply(scale=True)
    o.data.materials.append(material(o.name, g.get("carry_color", "#f472b6"), "glow"))
    o.parent, o.location = grip, (-0.1, -0.08, 0.02)
    key(o, "scale", 1, (0, 0, 0))
    return o
