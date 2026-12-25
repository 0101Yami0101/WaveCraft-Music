"""The camera: shots framed from what's actually on screen at each moment, for every film.

Each sentence gets the director's shot (size, subject, move, angle, side). On top of that, the camera adds its own
coverage: when a sentence has a key action (a collision, a spike firing, something heating up...), it cuts to a
closer angle on that action and what it acts on, from the other side, so cause and effect are seen up close.
Same place -> glide; new place or a coverage cut -> hard cut. Dives go into their subject from above. The camera
never goes under a floor or behind a set's walls. Depth of field focuses the subject; impacts shake the camera."""
import math
import random

import bpy
from mathutils import Vector

from verbs import bounds

# How much room round the subject: 1.0 = it exactly fills the frame's width. Owner, 2026-12-17: "too zoomed in ...
# looks very odd" and "if a scene has too many objects we can zoom out": a close-up leaves air round its subject,
# a medium shot shows it in its surroundings, and every shot widens to hold everything acting in it.
# r is the subject's half-size AS SEEN (its width across the frame, or its height scaled to the frame's shape).
SIZE = {"extreme_close": 1.1, "close": 1.25, "medium": 1.45, "wide": 1.8, "establishing": 2.4}   # tighter wides: a group never sits tiny mid-frame (owner, 2026-12-19)
# 2026-12-22 (storyboards, watched on a phone): medium 1.75 -> 1.45 and close 1.4 -> 1.25: a person at a desk in a
# "medium" shot filled a sixth of the frame; a storyboard shot lasts ~1.5 s and has to read at once
DRAMA = ("collide", "overheat", "shatter", "fire", "knock_over", "surprised", "scared", "celebrate", "cheer", "jump")
LENS = {"extreme_close": 50, "close": 42, "medium": 35, "wide": 28, "establishing": 24}
FSTOP = {"extreme_close": 1.4, "close": 2.0, "medium": 2.8, "wide": 4.5, "establishing": 6.0}
ELEV = {"eye": 9, "high": 30, "low": -2, "top": 72, None: 16}
SIDES = {"left": -30, "right": 30, "side": 60, "front": 0, "back": 160}
KEY_VERBS = ("collide", "fire", "overheat", "heat", "shatter", "charge", "fill", "stream", "assemble", "explode_view",
             "xray", "knock_over", "melt", "open", "pop_off", "beam", "connect", "count_up", "follow", "push", "pull",
             "throw", "tap", "pick_up")
SPREADING = ("shatter", "burn", "explode_view", "stream", "drag", "assemble", "orbit", "travel", "fire")
# when the director names no move: a rhythm per shot size, never the same move twice in a row
RHYTHM = {"establishing": ("crane_up", "pull_out"), "wide": ("track", "orbit", "pull_out"),
          "medium": ("orbit", "push_in", "track"), "close": ("push_in", "orbit", "static"),
          "extreme_close": ("push_in", "static")}
MIN_R = {"extreme_close": 0.05, "close": 0.12, "medium": 0.35, "wide": 0.6, "establishing": 0.9}
# how far the camera may stand from what it films (owner, 2026-12-19: shots that started too far away showed the set's
# edges, the floor ending and the void behind it). A group too spread out to fit from there gets a wider lens instead.
REACH = {"room": 12.0, "inside": 12.0, "void": 16.0, "outdoor": 22.0}
WIDEST_LENS = 14.0
CUT_KINDS = ("whip", "wipe", "match")
EVENTS = []               # (frame, sound) for the camera's own moments: whips, wipes, crash and dolly zooms
SMOOTH = 2                 # samples (3 frames apart) either side averaged into each camera keyframe
WALL = 8.6        # sets' walls stand 9 m from a place's centre (kit.build_place); the camera stays inside them


def _ease(u):
    return u * u * (3 - 2 * u)


def setup(scene):
    shaker = bpy.data.objects.new("cam.shaker", None)
    bpy.context.collection.objects.link(shaker)
    aim = bpy.data.objects.new("cam.aim", None)
    bpy.context.collection.objects.link(aim)
    cd = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cd)
    bpy.context.collection.objects.link(cam)
    cam.parent = shaker
    t = cam.constraints.new("TRACK_TO")
    t.target, t.track_axis, t.up_axis = aim, "TRACK_NEGATIVE_Z", "UP_Y"
    cd.sensor_fit, cd.sensor_width, cd.clip_start, cd.clip_end = "AUTO", 36, 0.01, 400
    cd.dof.use_dof, cd.dof.focus_object = True, aim
    scene.camera = cam
    return cam, aim, shaker


def _own(ids, reg):
    """The shot's subjects' own surfaces, and whatever they hold or carry: the judge's gavel, raised in his hand in
    front of his chest, counted as something blocking him from every front angle, and the camera filmed him from
    behind (2026-12-25). Held things hang from the hand (children of its root); carried ones ride at its grips."""
    names = {o.name for i in ids if i in reg for o in reg[i]["parts"]}
    roots = [reg[i]["root"] for i in ids if i in reg and reg[i].get("kind") == "character"]
    if not roots:
        return names
    kids = {c for r in roots for c in r.children_recursive}
    grips = [g.matrix_world.translation for r in roots for g in r.children_recursive if g.name.endswith((".gripA", ".gripB"))]
    for k, e in reg.items():
        if k in ids or e.get("kind") == "character":
            continue
        r_ = e["root"]
        if r_ in kids or any((r_.matrix_world.translation - g).length < 0.3 for g in grips):
            names.update(o.name for o in e.get("parts", []))
    return names


def _blocked(target, pos, ids, reg):
    """Is something other than the shot's subjects between the camera and its subject?"""
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    mine = _own(ids, reg)
    d = pos - target
    dist = d.length
    if dist < 0.3:
        return False
    hit, loc, _, _, obj, _ = scene.ray_cast(dg, target + d.normalized() * 0.15, d.normalized(), distance=dist - 0.2)
    return bool(hit and obj and obj.name not in mine and not obj.name.startswith(("fog.", "floor.", "backdrop.", "wall.",
                                                                                   "ceiling.")))


def _screen_backs(a, ids, reg, f):
    """Screens in the shot (the subjects' own, or ones standing on them) whose BACK would face the camera from
    azimuth a: from behind the desk the monitor showed its back and the robot seemed to sit behind it (2026-12-24).
    -> how many"""
    bpy.context.scene.frame_set(int(f))
    roots = [reg[i]["root"] for i in ids if i in reg]
    n = 0
    view = Vector((math.sin(a), -math.cos(a), 0))           # from the subject towards the camera
    for k, e in reg.items():
        r_ = e["root"]
        if not any(r_ is q or any(r_ is c for c in q.children_recursive) for q in roots):
            continue
        for o in e.get("parts", []):
            if o.type != "MESH" or not any(w in o.name for w in (".screen", ".monitor", ".display")):
                continue
            dims = o.dimensions
            thin = min(range(3), key=lambda i: dims[i])
            ax = [0.0, 0.0, 0.0]
            ax[thin] = -1.0                                  # a screen's face looks along its thin axis, -y in build
            nrm = o.matrix_world.to_3x3() @ Vector(ax)
            nrm.z = 0
            if nrm.length > 1e-3 and nrm.normalized().dot(view) < -0.2:
                n += 1
    return n


def _work_hidden(a, el, dist, ids, reg, frames, s):
    """The thing being worked (the button, the keys) must be in view too, not only the face: from in front of her
    the panel's screen hid the button she pressed (2026-12-24). Her own arm over it is the action, so it doesn't count."""
    b = next((b for b in s.get("beats") or [] if b.get("_work_pt") and b.get("who") in reg), None)
    if b is None:
        return 0
    wp = Vector(b["_work_pt"])
    n = 0
    for f in frames:
        bpy.context.scene.frame_set(int(f))
        lo, hi = _union(reg, ids, f)
        centre = (lo + hi) / 2
        pos = centre + Vector((math.sin(a) * math.cos(el), -math.cos(a) * math.cos(el), math.sin(el))) * dist
        start = wp + (pos - wp).normalized() * 0.04         # just off the button itself
        n += 1 if _blocked_close(start, pos, [b["who"]], reg) else 0
    return n


HITS: list = []           # what blocked the last views checked (named in the SIDEON log line)


def _blocked_close(target, pos, ids, reg):
    """Like _blocked, but from right at the body: steps past the character's own surfaces and reports anything
    else on the way to the camera - a desk 5 cm in front of her was skipped by the 15 cm head start (2026-12-24)."""
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    mine = _own(ids, reg)
    d = pos - target
    dist = d.length
    if dist < 0.3:
        return False
    n = d / dist
    start = target + n * 0.005
    for _ in range(10):
        left = dist - (start - target).length - 0.2
        if left <= 0:
            return False
        hit, loc, _, _, obj, _ = scene.ray_cast(dg, start, n, distance=left)
        if not hit or obj is None:
            return False
        if obj.name in mine or obj.name.startswith(("fog.", "floor.", "backdrop.", "wall.", "ceiling.", "amb.", "beam.",
                                                     "dust.", "weather.")):
            start = loc + n * 0.005
            continue
        HITS.append(obj.name)
        return True
    return False


def _in_the_way(target, pos, ids, reg):
    """Every object between the subject and the camera (walls of a tunnel round it, a shell it sits in)."""
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    mine = {o.name for i in ids for o in reg[i]["parts"]}
    d = pos - target
    dist, n = d.length, d.normalized()
    start, found = target + n * 0.05, []
    for _ in range(12):
        left = dist - (start - target).length
        if left <= 0.05:
            break
        hit, loc, _, _, obj, _ = scene.ray_cast(dg, start, n, distance=left)
        if not hit:
            break
        if obj.name not in mine and not obj.name.startswith(("fog.", "floor.", "amb.sky", "amb.earth", "amb.air",
                                                              "amb.stars", "wall.", "ceiling.")):
            found.append(obj)
        start = loc + n * 0.01
    return found


def _clear_side(az, el, dist, centre, ids, reg, f):
    """The azimuth nearest the planned one from which the subject is in clear view (tries swinging either way).
    -> (azimuth, things to cut away): if no side is clear, what blocks the planned view is hidden for the shot."""
    bpy.context.scene.frame_set(int(f))
    for da in (0, 25, -25, 50, -50, 80, -80):
        a = az + math.radians(da)
        pos = centre + Vector((math.sin(a) * math.cos(el), -math.cos(a) * math.cos(el), math.sin(el))) * dist
        if not _blocked(centre, pos, ids, reg):
            return a, []
    pos = centre + Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el))) * dist
    return az, _in_the_way(centre, pos, ids, reg)


def _see_through(ob):
    """Glass (an atmosphere, a window): the camera looks through it, so it is never cut away."""
    ms = [m for m in getattr(ob.data, "materials", []) if m] if ob.data else []
    return bool(ms) and all(m.blend_method != "OPAQUE" for m in ms if m.name != "ink")


def _encloses(ob, p):
    """Its box holds the point the camera looks at: the subject is inside it (a shell, a tunnel), not behind it."""
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    return all(min(q[i] for q in pts) <= p[i] <= max(q[i] for q in pts) for i in range(3))


def _seen_r(lo, hi, az, aspect):
    """Half the size a box shows the camera from azimuth az: its width across the view, or its height fitted to the
    frame's shape (a portrait frame is 16/9 taller than wide), whichever needs more room."""
    d = hi - lo
    width = abs(d.x * math.cos(az)) + abs(d.y * math.sin(az))
    if aspect > 1:
        # a WIDE frame (a long video's 16:9 chapters): the lens maths below works on the frame's SHORT side, which
        # is now its height - measured on the width as for a phone, everything came out about half size (2026-12-25)
        return max(0.02, d.z / 2, width / 2 / aspect)
    return max(0.02, width / 2, d.z / 2 * aspect)


def _acting(s, f0, f1, reg, origin, gap=40.0):
    """Everything that acts in the sentence during [f0, f1], in its place: a wide shot holds all of it."""
    out = []
    for b in s.get("beats", []):
        if b.get("do") == "_place" or not (f0 - 10 <= b.get("_f0", 0) <= f1):
            continue
        for k in (b.get("id") or b.get("who"), b.get("to") if isinstance(b.get("to"), str) else None):
            if k in reg and k not in out and not reg[k].get("far"):     # far bodies are backdrop, not framed
                lo, hi = bounds(reg[k], b["_f0"])
                if abs((lo.x + hi.x) / 2 - origin.x) < gap / 2 and (hi - lo).length < 30:
                    out.append(k)
    return out


def _count_blocked(a, el, dist, ids, reg, frames, heights=(0.12, 0.28, 0.44, 0.6, 0.76, 0.9)):
    """How many times something blocks the subjects from azimuth a (each character's whole silhouette counted)."""
    blocked = 0
    if True:
        for f in frames:
            bpy.context.scene.frame_set(int(f))
            lo, hi = _union(reg, ids, f)
            centre = (lo + hi) / 2
            pos = centre + Vector((math.sin(a) * math.cos(el), -math.cos(a) * math.cos(el), math.sin(el))) * dist
            # the middle ray starts where the body check looks: asked for the upper body only (a person at a desk),
            # the box's middle is its waist, below the desk top, and the desk "blocked" the judge from every front
            # angle although his chest and head were in plain view (2026-12-25)
            mid = centre.copy()
            if all(reg[i].get("kind") == "character" for i in ids if i in reg):
                mid.z = lo.z + max(0.5, min(heights)) * (hi.z - lo.z)
            blocked += _blocked(mid, pos, ids, reg)
            # each subject on its own too: the group's middle was clear while a panel hid the switch the
            # researcher was at (2026-12-23)
            for i in ids[:3]:
                slo, shi = _union(reg, [i], f)
                if reg[i].get("kind") == "character":
                    # a character's body must be in clear view - even the desk it works at, or the one it talks to,
                    # crossing in front of it reads as it standing INSIDE them (owner 2026-12-23)
                    # its whole silhouette, not 3 thin lines through its middle: the desk top at belly height
                    # passed between those and covered her (2026-12-24) - 6 heights x 3 points across its width
                    cx, cy = (slo.x + shi.x) / 2, (slo.y + shi.y) / 2
                    side = Vector((pos.y - cy, -(pos.x - cx), 0))
                    side = side.normalized() if side.length > 1e-3 else Vector((1, 0, 0))
                    half_w = 0.35 * min(shi.x - slo.x, shi.y - slo.y)
                    hit = False
                    for hgt in heights:
                        for lat in (-1, 0, 1):
                            body = Vector((cx, cy, slo.z + hgt * (shi.z - slo.z))) + side * (lat * half_w)
                            if _blocked_close(body, pos, [i], reg):
                                hit = True
                                break
                        if hit:
                            break
                    blocked += 1 if hit else 0
                else:
                    blocked += 0.5 * _blocked((slo + shi) / 2, pos, ids, reg)
            blocked += _crowded(pos, centre, ids, reg)
    return blocked


def _crowded(pos, centre, ids, reg, cone=0.45):
    """Someone with no part in the shot standing in the near half of the view, filling the foreground (2026-12-24:
    the owner's back took half the frame as the robot walked off behind her). -> 1 per such character"""
    view = centre - pos
    dist = view.length
    if dist < 0.5:
        return 0
    view.normalize()
    n = 0
    for k, e in reg.items():
        if k in ids or e.get("kind") != "character" or e.get("mascot") or e.get("extra"):
            continue
        p = e["root"].matrix_world.translation + Vector((0, 0, 0.7))
        v = p - pos
        along = v.dot(view)
        # anywhere between the lens and the subject (she stood 80% of the way there, a metre in front of the robot,
        # and still filled half the frame)
        if 0.2 < along < dist - 0.35 and (v - view * along).length < along * cone:
            n += 1
    return n


def _clear_side_all(az, el, dist, ids, reg, frames, swings=None):
    """The azimuth nearest the planned one with the fewest moments where something blocks the subject, checked
    at the start, middle and end of the shot (a character walking in front halfway through counts)."""
    best = None
    people = bool(ids) and all(reg[i].get("kind") == "character" for i in ids if i in reg)
    for da in (swings or (0, 25, -25, 50, -50, 80, -80)):
        a = az + math.radians(da)
        blocked = _count_blocked(a, el, dist, ids, reg, frames)
        if blocked and people and abs(da) <= 25 and _count_blocked(a, el, dist, ids, reg, frames,
                                                                    heights=(0.62, 0.74, 0.86, 0.95)) == 0:
            # only its legs are behind something - a person at a desk, a judge at the bench - and its chest and
            # face read clear: that IS the shot (swinging on, the judge was filmed from behind, and cutting the
            # bench away left him standing at nothing, 2026-12-25)
            blocked = 0
        if best is None or blocked < best[1]:
            best = (a, blocked)
        if blocked == 0:
            break
    a = best[0]
    if best[1] == 0:
        return a, []
    cut = []
    for f in frames:
        bpy.context.scene.frame_set(int(f))
        lo, hi = _union(reg, ids, f)
        centre = (lo + hi) / 2
        pos = centre + Vector((math.sin(a) * math.cos(el), -math.cos(a) * math.cos(el), math.sin(el))) * dist
        cut += _in_the_way(centre, pos, ids, reg)
    return a, cut


def _bystanders(reg, cam, aim, keep, frames):
    """Characters with no part in the shot that stand in view between the lens and the subject (a technician's face
    filled a rack close-up, 2026-12-18): hidden for the shot, like any cutaway. Never one that acts in the sentence
    or that the shot is about."""
    from bpy_extras.object_utils import world_to_camera_view
    sc = bpy.context.scene
    out = set()
    for cid, e in reg.items():
        if e.get("kind") != "character" or cid in keep:
            continue
        for f in frames:
            sc.frame_set(int(f))
            lo, hi = bounds(e, f)
            c = (lo + hi) / 2
            cp, d_sub = cam.matrix_world.translation, (aim - cam.matrix_world.translation).length
            if (c - cp).length > d_sub * 0.7:
                continue                              # behind or beside the subject: part of the scene, not in the way
            v = world_to_camera_view(sc, cam, c)
            if v.z > 0 and -0.15 <= v.x <= 1.15 and -0.15 <= v.y <= 1.15:
                for o in e["parts"]:
                    o["bystander"] = True
                    out.add(o)
                break
    return out


def _union(reg, ids, f):
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    # a thing hurled out of the scene stops being framed once it leaves the hands (the camera never chases it off)
    kept = [i for i in ids if reg[i]["root"].get("thrown_at", 1e9) > f]
    ids = kept or ids
    for i in ids:
        # a thing kicked away is framed where it stood until the kick, then left to fly out of the shot on its own
        # (chasing it dragged the camera after a flying fridge and lost the kicker)
        a, b = bounds(reg[i], min(f, reg[i]["root"].get("flung_at", 1e9)), framing=True)
        lo, hi = Vector(map(min, lo, a)), Vector(map(max, hi, b))
    return lo, hi


def _shots(s, reg):
    """The sentence's shots: the director's, then (if there's a key action worth it) a closer coverage angle."""
    c = s.get("camera") or {}
    ids = [i for i in (c.get("on") if isinstance(c.get("on"), list) else [c.get("on")]) if i in reg] or \
          [i for i in s.get("actors", []) if i in reg]
    # a far body (the Sun out in the sky) is never framed on: the shot frames what's near and is turned so the far
    # body sits in the background (shoot)
    backdrop = [i for i in ids if reg[i].get("far")]
    ids = [i for i in ids if not reg[i].get("far")] or \
          [i for i in s.get("actors", []) if i in reg and not reg[i].get("far")] or backdrop
    if ids == backdrop:
        backdrop = []
    if not ids:
        return []
    first = {"ids": ids, "shot": c.get("shot") if c.get("shot") in SIZE else "medium", "move": c.get("move") or None,
             "angle": c.get("angle"), "side": c.get("side"), "start": s["start"] + 1, "end": s["start"] + s["frames"],
             "cut": c.get("cut") if c.get("cut") in CUT_KINDS else bool(c.get("cut")),
             "end_on": [i for i in (c.get("end_on") or []) if i in reg], "backdrop": backdrop,
             "from": c.get("from") if c.get("from") in reg else None}
    if first["angle"] in ("pov", "ots") and not first["from"]:
        first["angle"] = None
    if first["move"] in ("dive_into", "static", "zoom_to", "reveal", "crash_zoom", "dolly_zoom") \
            or first["angle"] in ("pov", "ots") or s["frames"] < 100:
        return [first]
    key = next((b for b in s.get("beats", []) if b.get("do") in KEY_VERBS
                and b["_f0"] - s["start"] >= s["frames"] * 0.3 and s["start"] + s["frames"] - b["_f0"] >= 40), None)
    if not key:
        return [first]
    subject = key.get("id") or key.get("who")
    if reg.get(subject, {}).get("far"):
        return [first]
    focus = [subject] + [x for x in (key.get("to"), key.get("via")) if isinstance(x, str) and x in reg]
    cut_at = max(first["start"] + 30, key["_f0"] - 8)
    # everything else acting while the coverage is on screen belongs in it (a craft flying past the debris it
    # explains): a lone close-up cut it out and it drifted in awkwardly (owner, 2026-12-17)
    for b in s.get("beats", []):
        x = b.get("id") or b.get("who")
        if x in reg and x not in focus and cut_at - 10 <= b["_f0"] <= first["end"] and b.get("do") != "_place" \
                and not reg[x].get("far"):
            focus.append(x)
    if set(focus) == set(ids) and first["shot"] in ("close", "extreme_close"):
        return [first]
    spreads = key.get("do") in SPREADING                # a break-up, a burn, a stream: it needs room, not a zoom
    side = {"left": "right", "right": "left"}.get(first["side"], "right" if (s["start"] // 7) % 2 else "left")
    alone = len(focus) == 1 and not spreads
    second = {"ids": focus, "shot": "close" if alone else ("wide" if spreads else "medium"),
              "move": ("reveal" if len(focus) > 1 else "pull_out") if spreads else
                      ("track" if key.get("do") in ("follow", "push", "pull", "pick_up", "throw", "collide")
                       else ("push_in" if alone else "orbit")),
              "angle": "low" if key.get("do") in DRAMA else "eye", "side": side,
              "start": cut_at, "end": first["end"], "cut": True, "punch": alone, "backdrop": first["backdrop"]}
    first["end"] = cut_at - 1
    return [first, second]


USE_VERBS = {"use", "type", "read", "write", "phone", "drink", "eat", "open", "knock", "tap", "smoke", "light"}


FACE_VERBS = {"show_on_face"}


def _face_on(scene, s, reg, f0, f1):
    """When a character's FACE changes in this shot (show_on_face), the camera stands in front of it - in profile
    the face screen read as a pale slab (owner, 2026-12-24). -> (azimuths best first, facing) or None"""
    b = next((b for b in s.get("beats") or [] if b.get("do") in FACE_VERBS and b.get("who") in reg
              and f0 - 5 <= b.get("_f0", f0) <= f1), None)
    if b is None:
        return None
    scene.frame_set(int(min(f1, max(f0, b.get("_f0", f0)) + 0.5 * (f1 - max(f0, b.get("_f0", f0))))))
    u = reg[b["who"]]["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
    u.z = 0
    if u.length < 1e-3:
        return None
    u.normalize()
    out = []
    for a in (15, 30, 45):
        for sgn in (1, -1):
            d = Vector((u.x * math.cos(math.radians(a * sgn)) - u.y * math.sin(math.radians(a * sgn)),
                        u.x * math.sin(math.radians(a * sgn)) + u.y * math.cos(math.radians(a * sgn)), 0))
            out.append(math.atan2(d.x, -d.y))
    return out, u


def _faces_away(scene, reg, ids, f0, f1, az, prefer):
    """A close or medium shot of a CHARACTER from an angle that would show its back (the planned side is the place's
    front, and it had just walked off facing away: the judge and the passer-by filmed from behind, 2026-12-25) ->
    (azimuths in front of it, best first, facing) or None when the planned angle already sees its face."""
    if not ids or ids[0] not in reg or reg[ids[0]].get("kind") != "character" or reg[ids[0]].get("mascot"):
        return None
    scene.frame_set(int((f0 + f1) / 2))
    u = reg[ids[0]]["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
    u.z = 0
    if u.length < 1e-3:
        return None
    u.normalize()
    if Vector((math.sin(az), -math.cos(az), 0)).dot(u) > math.cos(math.radians(70)):
        return None
    out = []
    for a in dict.fromkeys((max(-45, min(45, prefer)), 15, -15, 30, -30, 45, -45, 60, -60)):
        r = math.radians(a)
        d = Vector((u.x * math.cos(r) - u.y * math.sin(r), u.x * math.sin(r) + u.y * math.cos(r), 0))
        out.append(math.atan2(d.x, -d.y))
    return out, u


def _side_on_use(scene, s, reg, f0, f1):
    """When a character uses a thing in this shot (types at a computer, opens a door), the camera stands to the side
    of the two, a little towards the character's face, so we see the face and the thing (2026-12-23: from behind,
    the body covered the screen and we saw only a back). -> camera azimuth (radians) or None."""
    b = next((b for b in s.get("beats") or [] if b.get("do") in USE_VERBS and b.get("who") in reg
              and isinstance(b.get("to"), str) and b["to"] in reg and f0 - 5 <= b.get("_f0", f0) <= f1), None)
    if b is None:
        return None
    # the way it ACTUALLY faces while it works the thing (from where it stood before walking up, the camera ended up
    # 105 deg round, behind her, 2026-12-23)
    # while it's AT the thing, working it: the frame it stands closest to it in the shot's first two thirds (late
    # in the shot it had already turned back to us, and the camera caught the press from behind, 2026-12-24)
    who, thing = reg[b["who"]]["root"], reg[b["to"]]
    best = None
    for fr in range(int(max(f0, b["_f0"])), int(f0 + 0.67 * (f1 - f0)) + 1, 3):
        scene.frame_set(fr)
        lo, hi = _union(reg, [b["to"]], fr)
        d = (who.matrix_world.translation - (lo + hi) / 2).length
        if best is None or d < best[0] - 0.02:
            best = (d, fr)
    scene.frame_set(best[1] + 6 if best else int(b["_f0"] + 12))
    u = reg[b["who"]]["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
    u.z = 0
    if u.length < 1e-3:
        return None
    u.normalize()
    # where we may stand, best first: three-quarters in front on the side of the arm doing the work (its face, and
    # the hand on the button), then more and more side-on, then the other side. The first with its body in clear view
    # wins: a narrow pillar allows the three-quarter view, a wide desk only the side (2026-12-24: side-on, these round
    # heads read as the back of the head, and the pressing arm was the one hidden behind the body)
    sv = reg[b["who"]]["root"].matrix_world.to_3x3() @ Vector((1, 0, 0))
    sv.z = 0
    sv = sv.normalized() if sv.length > 1e-3 else Vector((-u.y, u.x, 0))
    arm = b.get("_arm")
    if arm == "B":
        sv = -sv
    elif arm is None and sv.y > 0:                    # no working arm: start on the side of the set's open front
        sv = -sv
    # within ~40-55 deg of its facing its FACE reads; past ~60 these round heads show hair and a bun and read as a
    # back view (2026-12-24). Nearest the face first, the working arm's side first at each step.
    out = []
    for a in (40, 55, 70, 85):
        for sgn in (1, -1):
            d = u * math.cos(math.radians(a)) + sv * sgn * math.sin(math.radians(a))
            out.append(math.atan2(d.x, -d.y))
    return out, u


def _face_for_shot(scene, c, ids, reg, f0, f1):
    """Over a character's shoulder (or through its eyes) it must face what we look at: it faced the camera, and
    the 'over the shoulder' shot showed its face (2026-12-23). Turned for this shot only, back after the cut."""
    root = c.get("root")
    if root is None or not ids:
        return
    scene.frame_set(int(f0))
    lo, hi = _union(reg, ids, f0)
    tgt, me = (lo + hi) / 2, root.matrix_world.translation
    yaw = math.atan2(tgt.x - me.x, -(tgt.y - me.y))
    scene.frame_set(max(1, int(f0) - 1))
    before = root.rotation_euler.z
    scene.frame_set(int(f1) + 1)
    after = root.rotation_euler.z
    yaw += 2 * math.pi * round((before - yaw) / (2 * math.pi))
    for fr, v in ((max(1, f0 - 1), before), (f0, yaw), (f1, yaw), (f1 + 1, after)):
        root.rotation_euler.z = v
        root.keyframe_insert("rotation_euler", index=2, frame=fr)
    fc = root.animation_data.action.fcurves.find("rotation_euler", index=2)
    for kp in fc.keyframe_points:
        if f0 - 1.5 < kp.co.x < f1 + 1.5:
            kp.interpolation = "CONSTANT"


def shoot(scene, reg, sentences, total, shakes):
    """sentences: [{"start", "frames", "place_origin", "camera": {...}, "actors": [ids], "beats": [...]}] in order."""
    cam, aim, shaker = setup(scene)
    cd = cam.data
    prev = None
    n = 0
    whips = []                                    # transitions and blur moments, done once all shots are keyed
    spans = []                                    # (first frame, last frame, shot size) of each shot
    EVENTS.clear()
    for s in sentences:
        for sh in _shots(s, reg):
            n += 1
            ids, shot, move = sh["ids"], sh["shot"], sh["move"]
            if not move:                          # the camera's own choice: varied, and following what moves
                opts = [m for m in RHYTHM.get(shot, ("push_in",)) if not prev or m != prev["move"]] or ["push_in"]
                move = opts[n % len(opts)]
            if sh.get("cut") == "match" and prev is not None:     # same framing as the last shot, new subject
                shot = prev["shot"]
            lens = LENS[shot]
            pov = sh.get("angle") in ("pov", "ots") and sh.get("from") in reg
            if pov and sh.get("angle") == "ots" and any(
                    bb.get("who") == sh.get("from") and bb.get("do") in USE_VERBS for bb in s.get("beats") or []
                    if sh["start"] - 5 <= bb.get("_f0", sh["start"]) <= sh["end"]):
                # over the shoulder of someone WORKING the thing showed only their back hiding it (owner 2026-12-23:
                # "the pc is covered by the persons body"): the side view shows their face, hands and the thing
                pov = False
            if pov:
                lens = 30 if sh["angle"] == "pov" else 30
                _face_for_shot(scene, reg[sh["from"]], ids, reg, sh["start"], sh["end"])
            hfov_half = math.atan(18 * 9 / 16 / lens)
            el = math.radians(ELEV.get(sh.get("angle"), 16))
            az = math.radians(SIDES.get(sh.get("side"), 18 if n % 2 else -18))
            if sh.get("cut") == "match" and prev is not None:
                az, el = prev["az"], prev["el"]
            f_start, f_end = sh["start"], sh["end"]
            face_swings, side_list = None, None
            if not pov:
                side_on = _face_on(scene, s, reg, f_start, f_end) or _side_on_use(scene, s, reg, f_start, f_end)
                if side_on is None and shot in ("extreme_close", "close", "medium") and sh.get("side") != "back":
                    side_on = _faces_away(scene, reg, ids, f_start, f_end, az, SIDES.get(sh.get("side"), 0))
                if side_on is not None:                   # someone using a thing: we see their face AND the thing
                    side_list, fu = side_on
                    az = side_list[0]
                    # if that view is blocked, swing a little either way but stay between three-quarters and side-on:
                    # straight in front, the screen hid its hands; behind, its back hid the screen (2026-12-23)
                    dv = Vector((math.sin(az), -math.cos(az), 0))
                    sg = 1 if dv.x * fu.y - dv.y * fu.x > 0 else -1
                    face_swings = (0, sg * 10, -sg * 10, sg * 20)    # stays near square to its side
            o = s["place_origin"]
            # only what is really in this place frames the shot: a character left in another place (600 m off) made
            # the camera back away to fit both and film empty air (2026-12-25)
            mid = int((f_start + f_end) / 2)
            here_ids = [i for i in ids if ((lambda q: (q[0] + q[1]) / 2)(_union(reg, [i], mid)) - Vector(o)).length < 40]
            if here_ids and len(here_ids) < len(ids):
                print(f"OFFSITE {f_start}-{f_end}: {[i for i in ids if i not in here_ids]} not in this place, left out")
                ids = here_ids
            sweep = 1.0                                   # how far moves swing round the subject
            far = [i for i in (sh.get("backdrop") or []) if i in reg]
            if far:                                       # stand opposite the far body: it shows behind the subject
                bpy.context.scene.frame_set(int(f_start))
                slo, shi = _union(reg, ids, f_start)
                flo, fhi = _union(reg, far, f_start)
                v = ((flo + fhi) / 2 - (slo + shi) / 2).normalized()
                vfov_half = math.atan(18 / lens)
                side_k = 1 if (n % 2) else -1             # off to one side of the subject, never hidden right behind it
                az = math.atan2(-v.x, v.y) + side_k * 0.5 * hfov_half
                phi = math.asin(max(-1.0, min(1.0, v.z)))
                el = max(math.radians(-12), min(el, 0.7 * vfov_half - phi))
                sweep = 0.4
            # a hard cut, unless the camera stays on the same thing in the same place (then it glides): gliding from
            # one subject to another showed the old shot's things and the new shot's things mixed in one frame
            hard = prev is None or prev["origin"] != o or sh["cut"] or prev["move"] == "dive_into" \
                or not set(ids) & set(prev["ids"])
            first = f_start if hard else f_start + 14
            samples = list(range(first, f_end + 1, 3))
            if not samples or samples[-1] != f_end:
                samples.append(f_end)
            if shot in ("medium", "wide", "establishing") and move != "dive_into":
                # the mascot reacting at the side only widens a wide shot; a medium shot stays on the story
                ids = ids + [a for a in _acting(s, f_start, f_end, reg, o) if a not in ids
                             and not (reg[a].get("mascot") and shot == "medium")]
            solo = len(ids) == 1 and reg[ids[0]]["kind"] == "character"
            aspect = scene.render.resolution_x / max(1, scene.render.resolution_y)
            az_plan = math.radians(SIDES.get(sh.get("side"), 18 if n % 2 else -18))
            seq = [_seen_r(*_union(reg, ids, f), az_plan, aspect) for f in samples[::3]]
            rs = sorted(seq)
            rs = [x for x in rs if x >= 0.3 * rs[-1]] or rs   # moments when it has burnt or shrunk away don't count
            r = max(rs[len(rs) // 3], MIN_R[shot])  # small things get macro close-ups; wider shots keep context
            # something that GROWS during the shot (a tower being stacked, a pile, a chart) is framed at its full
            # size: framed as the empty pallet it was at the start, the tower grew out of the top (2026-12-24)
            grows = len(seq) > 2 and max(seq[len(seq) // 2:]) > 1.4 * max(0.05, min(seq[:max(1, len(seq) // 3)]))
            if grows:
                r = max(r, max(seq) * 0.92)
            if solo and shot in ("extreme_close", "close"):     # a character close-up is its upper body
                r = 0.3 if shot == "close" else 0.22
            lean_main = False
            if shot in ("close", "medium", "wide") and len(ids) > 1 and move not in ("reveal", "zoom_to"):
                # things far apart made everything tiny (2026-12-23: the owner's glance unreadable in a whole room):
                # the main one (first named) stays readable, the camera leans to it, the rest may sit at the edge
                m_seq = [_seen_r(*_union(reg, ids[:1], f), az_plan, aspect) for f in samples[::3]]
                main_grows = len(m_seq) > 2 and max(m_seq[len(m_seq) // 2:]) > 1.4 * max(
                    0.05, min(m_seq[:max(1, len(m_seq) // 3)]))
                r0 = max(MIN_R[shot], max(m_seq) if (grows or main_grows) else min(m_seq))
                if main_grows:                         # the main thing grows: frame it at its full size
                    r = max(r, min(max(seq), max(m_seq) * {"close": 1.3, "medium": 1.6, "wide": 2.2}[shot]))
                cap = r0 * {"close": 1.6, "medium": 2.4, "wide": 3.4}[shot]
                if r > cap:
                    r, lean_main = cap, True
            print(f"SHOT {f_start}-{f_end} {shot} {move} {ids} r={r:.2f} " + " ".join(f"{i}:{tuple(round(v, 2) for v in (lambda q: q[1] - q[0])(_union(reg, [i], f_start + 5)))}" for i in ids))
            target_ids = ids[:1] if move == "dive_into" else ids
            checks = [samples[0], samples[len(samples) // 2], samples[-1]]      # a side clear for the WHOLE shot
            dist_c = r / math.tan(hfov_half) * SIZE[shot] * 1.35
            if side_list and not far:                     # the first preferred angle with the body in clear view
                fallback = None
                tried = []
                for cand in side_list:                    # by the REAL count: the cut-away list leaves out the shot's
                    # its chest, shoulders and head in clear view - a desk in front of its legs is just someone
                    # standing at a desk; the body never touches it now
                    HITS.clear()
                    nb_body = _count_blocked(cand, el, dist_c, target_ids, reg, checks, heights=(0.62, 0.74, 0.86, 0.95))
                    nb_work = _work_hidden(cand, el, dist_c, target_ids, reg, checks, s)
                    nb_back = 1.5 * _screen_backs(cand, target_ids, reg, checks[len(checks) // 2])
                    nb = nb_body + nb_work + nb_back
                    tried.append((round(math.degrees(cand)), nb, f"body {nb_body} work {nb_work} backs {nb_back}"
                                  + (f" by {sorted(set(HITS))[:3]}" if HITS else "")))
                    if fallback is None or nb < fallback[1]:
                        fallback = (cand, nb)
                    if nb == 0:
                        break
                if el < math.radians(15) and fallback[0] not in side_list[:4]:
                    # a LOW angle on someone behind a desk: from below, the desk top hides the body, and the
                    # search swung round until it filmed the judge from behind (2026-12-25). His front at eye level
                    # beats his back: raise the camera before giving the front up
                    el_eye = math.radians(18)                # just over the desk, still a front view
                    for cand in side_list[:4]:
                        HITS.clear()
                        nr = _count_blocked(cand, el_eye, dist_c, target_ids, reg, checks, heights=(0.62, 0.74, 0.86, 0.95))
                        tried.append((round(math.degrees(cand)), nr, "raised over the desk"
                                      + (f" by {sorted(set(HITS))[:2]}" if HITS else "")))
                        if nr == 0:
                            fallback, el = (cand, 0), el_eye
                            break
                az, cut = _clear_side_all(fallback[0], el, dist_c, target_ids, reg, checks, (0,))
                bpy.context.scene.frame_set(int(checks[0]))
                _lo, _hi = _union(reg, target_ids[:1], checks[0])
                print(f"SIDEON {f_start}-{f_end} tried (az, blocked): {tried} -> {round(math.degrees(az))} "
                      f"[{target_ids[0]} box {tuple(round(v, 2) for v in _lo)}-{tuple(round(v, 2) for v in _hi)}]")
            else:
                az, cut = _clear_side_all(az, el, dist_c, target_ids, reg, checks,
                                          (0, 15, -15, 30, -30) if far else face_swings)
            cut = set(cut)
            end_on = [i for i in (sh.get("end_on") or []) if i in reg]
            blend = None                                  # (ids_from, r_from, size_from, ids_to, r_to, size_to)

            def tight_r(sub):
                q = sorted(_seen_r(*_union(reg, sub, f), az, aspect) for f in samples[::3])
                rr = max(q[len(q) // 3], MIN_R["close"])
                a0 = (lambda w: (w[0] + w[1]) / 2)(_union(reg, sub, samples[0]))
                a1 = (lambda w: (w[0] + w[1]) / 2)(_union(reg, sub, samples[-1]))
                sp = (a1 - a0).length / max(1, f_end - f_start) * 30
                return max(rr, min(sp * 0.35, rr * 2.0))     # a fast one isn't framed so tight it escapes
            if move == "zoom_to" and end_on:              # wide on the group, then in on the one that matters
                blend = (target_ids, r, SIZE[shot], end_on, tight_r(end_on), SIZE["close"])
            elif move == "reveal" and len(target_ids) > 1:   # close on the first thing, then back to show the rest
                blend = (target_ids[:1], tight_r(target_ids[:1]), SIZE["close"], target_ids, r,
                         max(SIZE[shot], SIZE["medium"]))
            c_first, c_last = (lambda q: (q[0] + q[1]) / 2)(_union(reg, target_ids, samples[0])), \
                (lambda q: (q[0] + q[1]) / 2)(_union(reg, target_ids, samples[-1]))
            follow = (c_last - c_first).length > r * 0.5      # the subject travels: the camera keeps up with it
            if follow and shot in ("extreme_close", "close"):   # fast in a close-up: a little looser, never lost
                speed = (c_last - c_first).length / max(1, f_end - f_start) * 30
                r = max(r, min(speed * 0.35, r * 2.0))
            reach = REACH.get(s.get("kind") or "room")       # space has no edges: no limit there
            room = s.get("room")                             # a styled room (rooms.py): its own walls, its own reach
            if room and reach:
                reach = min(reach, max(3.5, 1.0 - room[2] - 0.6))
            if reach:
                need = r * SIZE[shot] * 1.4 / reach          # the farthest any move takes it (push_in 1.35, pull_out 1.37)
                if need > math.tan(hfov_half):
                    hfov_half = math.atan(min(need, 18 * 9 / 16 / WIDEST_LENS))
                    lens = 18 * 9 / 16 / math.tan(hfov_half)
                    print(f"  shot {f_start}: too spread out to film from inside the set: lens {lens:.0f} mm")
            sm = None
            last_pos = None
            path = []
            nearest = 1e9                                 # how close the lens comes to the subject in this shot
            dive_box = _union(reg, target_ids, f_end) if move == "dive_into" else None
            if dive_box and (dive_box[1] - dive_box[0]).length < 0.02:
                dive_box = _union(reg, target_ids, s.get("start", f_start) + s.get("frames", 0))
            for f in samples:
                lo, hi = _union(reg, target_ids, f)
                ctr = (lo + hi) / 2
                u = (f - samples[0]) / max(1, samples[-1] - samples[0])
                if blend:
                    k_b = _ease(min(1.0, u * 1.25))
                    alo, ahi = _union(reg, blend[0], f)
                    blo, bhi = _union(reg, blend[3], f)
                    ctr = ((alo + ahi) / 2).lerp((blo + bhi) / 2, k_b)
                if lean_main:
                    lo0, hi0 = _union(reg, ids[:1], f)
                    ctr = ctr.lerp((lo0 + hi0) / 2, 0.65)
                if solo:
                    ctr.z = lo.z + (hi.z - lo.z) * (0.78 if shot in ("extreme_close", "close") else 0.6)
                elif aspect > 1 and shot in ("close", "medium") and not blend:
                    # a wide frame is short: a character with the thing it works at, framed on their middle, lost
                    # its head off the top (2026-12-25) - the aim rises until the tallest one's head is in
                    tops = [_union(reg, [i], f)[1].z for i in target_ids if reg[i].get("kind") == "character"]
                    if tops:
                        ctr.z = max(ctr.z, max(tops) - r * SIZE[shot] * 0.82)
                if move == "dive_into":                     # aim at the thing as it finally is (visible, assembled)
                    lo, hi = dive_box
                    ctr = (lo + hi) / 2
                    ctr.z = hi.z                                    # dive onto its top surface, never under it
                lock = (follow and len(target_ids) == 1) or bool(blend)   # a lone travelling subject: aim stays on it
                sm = ctr if sm is None else sm.lerp(ctr, 0.85 if lock else (0.35 if move == "track" else 0.15))
                dist = r / math.tan(hfov_half) * SIZE[shot]
                if blend:                                # the framing eases from the first subject to the second
                    k = _ease(min(1.0, u * 1.25))
                    dist = (blend[1] * blend[2] * (1 - k) + blend[4] * blend[5] * k) / math.tan(hfov_half)
                a, e = az, el
                # moves swing gently round the shot's right framing (owner, 2026-12-19: shots started "too close or
                # too far" and then settled): a push-in no longer starts at 135% of it, a pull-out not at 72%
                if move == "push_in":                    # a dolly in that also arcs: never a flat zoom
                    dist *= 1.15 - 0.3 * _ease(u)
                    a += math.radians(22) * sweep * (_ease(u) - 0.5) * (1 if n % 2 else -1)
                    e += math.radians(6) * (0.5 - _ease(u))
                elif move == "pull_out":                 # a reveal: back and up
                    dist *= 0.9 + 0.3 * _ease(u)
                    e += math.radians(14) * sweep * _ease(u)
                    a += math.radians(12) * sweep * _ease(u)
                elif move == "orbit":
                    a += math.radians(50) * sweep * (_ease(u) - 0.5)
                    dist *= 1.0 - 0.12 * math.sin(math.pi * u)
                elif move == "crane_up":                 # rises from the shot's own height, never from the floor
                    e += math.radians(28) * _ease(u) * sweep
                    dist *= 1.0 - 0.1 * _ease(u)
                elif move == "dive_into":
                    k = max(0.0, (u - 0.4) / 0.6)
                    e += math.radians(45) * _ease(k)
                    rt = max((dive_box[1] - dive_box[0]).length / 2, 0.02)   # ends just above the thing itself
                    dist = dist * (1.0 - 0.05 * u) * (1 - k ** 1.5) + rt * 0.45 * k ** 1.5
                elif move == "track":                    # alongside the action, drifting round it
                    a += math.radians(30) * sweep * (_ease(u) - 0.5)
                    dist *= 1.05 - 0.15 * _ease(u)
                elif move == "dolly_zoom":               # backs away while the lens zooms in (keyed below)
                    dist *= 0.8 + 0.9 * _ease(u)
                elif move == "crash_zoom":               # the camera holds; the lens slams in (keyed below)
                    pass
                else:
                    dist *= 1.0 - 0.06 * u
                if reach:
                    dist = min(dist, reach)                  # never back out past the set's edges
                dirv = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
                pos = sm + dirv * dist
                if pov:                                  # through its eyes, or just over its shoulder
                    bpy.context.scene.frame_set(int(f))
                    hd = reg[sh["from"]]["joints"]["head"].matrix_world.translation.copy()
                    hd.z += 0.08 * reg[sh["from"]].get("height", 1.0)
                    d_ = hd - sm
                    d_.z = 0
                    d_ = d_.normalized() if d_.length > 1e-3 else Vector((0, -1, 0))
                    if sh["angle"] == "pov":
                        pos = hd - d_ * 0.1
                        far = (pos - sm).length                  # it leans in: what it looks at fills the view
                        want = max(0.7, r * 2.4)
                        if far > want:
                            pos = sm + (pos - sm) * (want / far)
                    else:
                        side_k = 1 if n % 2 else -1
                        pos = hd + d_ * 1.4 + Vector((-d_.y, d_.x, 0)) * 1.0 * side_k + Vector((0, 0, 0.35))   # the
                        # shoulder frames the shot, what it faces is the subject (the head filled half the frame)
                if lock and last_pos is not None:   # ...while the camera body moves smoothly behind it
                    pos = last_pos.lerp(pos, 0.55)
                last_pos = pos.copy()
                nearest = min(nearest, max(0.05, (pos - sm).length - r))
                pos.z = max(pos.z, o.z + 0.2)                       # never under the floor
                if room:                                            # inside this room's walls and under its ceiling
                    pos.x = min(max(pos.x, o.x - room[0] + 0.35), o.x + room[0] - 0.35)
                    pos.y = min(max(pos.y, o.y + room[2] + 0.35), o.y + room[1] - 0.35)
                    pos.z = min(pos.z, o.z + room[3] - 0.15)
                else:
                    pos.x = min(max(pos.x, o.x - WALL), o.x + WALL)     # never behind the set's walls
                    pos.y = min(pos.y, o.y + WALL)
                path.append((f, pos.copy(), sm.copy()))
                cut |= set(_in_the_way(sm, pos, target_ids + ([sh["from"]] if pov else []), reg))
            # the whole path smoothed before it is keyed (a moving average over ~half a second), so frame-to-frame
            # wobble in the framing never shows as a jerk; the shot's first and last positions stay where they are
            for i, (f, _, _) in enumerate(path):
                win = path[max(0, i - SMOOTH):i + SMOOTH + 1]
                if 0 < i < len(path) - 1:
                    pos = sum((q[1] for q in win), Vector()) / len(win)
                    at = sum((q[2] for q in win), Vector()) / len(win)
                else:
                    pos, at = path[i][1], path[i][2]
                pos.z = max(pos.z, o.z + 0.2)
                cam.location, aim.location = pos, at
                cam.keyframe_insert("location", frame=f)
                aim.keyframe_insert("location", frame=f)
            acting = set(s.get("actors", []))
            cut |= _bystanders(reg, cam, sm, set(ids) | acting, (samples[0], samples[len(samples) // 2], samples[-1]))
            cut = {ob for ob in cut if not _see_through(ob) and not _encloses(ob, sm)}   # glass and shells stay
            # a thing in the way goes WHOLE, with whatever rests on it: hiding only the table's top left its legs,
            # the laptop and the mug floating (2026-12-24)
            roots = {e["root"]: k for k, e in reg.items()}
            whole = set()
            for ob in cut:
                oid = ob.name.split(".")[0]
                if oid in reg and reg[oid].get("kind") == "object":
                    host_root = reg[oid]["root"]
                    for k, e in reg.items():
                        r_ = e["root"]
                        while r_ is not None and r_ is not host_root:
                            r_ = r_.parent
                        if r_ is host_root and e.get("kind") == "object" and k not in ids and k not in acting:
                            whole |= {p for p in e["parts"] if p.type in ("MESH", "FONT", "CURVE")}
                            e["root"]["no_merge"] = True
            cut |= whole
            # never hidden: what the shot's things stand on and what someone in it is working at (the table went
            # whole, and the laptop being used floated on nothing, 2026-12-24) - the camera looks across them
            keep = set(ids) | {b_.get("to") for b_ in s.get("beats") or [] if isinstance(b_.get("to"), str)}
            hosts = set()
            for k in keep:
                r_ = reg[k]["root"].parent if k in reg else None
                while r_ is not None:
                    if r_ in roots:
                        hosts.add(roots[r_])
                    r_ = r_.parent
            spare = keep | hosts
            cut = {ob for ob in cut if ob.name.split(".")[0] not in spare}
            for ob in cut:                         # a cutaway: hidden for this shot only, back right after
                oid = ob.name.split(".")[0]        # never a thing acting in this sentence or in the shot; a
                if ob.get("never_render") or oid in acting or oid in ids or (   # character only as a bystander
                        reg.get(oid, {}).get("kind") == "character" and not reg[oid].get("extra")
                        and not ob.get("bystander")):
                    continue
                for fr, v in ((max(1, f_start - 1), False), (f_start, True), (f_end + 1, False)):
                    ob.hide_render = v
                    ob.keyframe_insert("hide_render", frame=fr)
            cut = {ob for ob in cut if ob.name.split(".")[0] not in acting and ob.name.split(".")[0] not in ids
                   and (reg.get(ob.name.split(".")[0], {}).get("kind") != "character"
                        or reg[ob.name.split(".")[0]].get("extra") or ob.get("bystander"))}
            if cut:
                print(f"CUTAWAY {f_start}-{f_end}: {sorted({o.name.split('.')[0] for o in cut})[:6]}")
            if pov and sh["angle"] == "pov":           # its own head would fill the lens
                for ob in reg[sh["from"]].get("parts", []):
                    for fr, v in ((max(1, f_start - 1), False), (f_start, True), (f_end + 1, False)):
                        ob.hide_render = v
                        ob.keyframe_insert("hide_render", frame=fr)
            zoomed = 1.0
            if move == "crash_zoom" and f_end - first > 24 and not follow:   # a moving subject: no slam (it
                hit = first + max(8, int((f_end - first) * 0.4))              # filled the lens, a blur, 2026-12-23)
                zoomed = 1.6
                cd.lens = lens
                cd.keyframe_insert("lens", frame=first)
                cd.keyframe_insert("lens", frame=hit)
                cd.lens = lens * zoomed
                cd.keyframe_insert("lens", frame=hit + 4)
                EVENTS.append((hit - 4, "zoom_hit"))
            elif move == "dolly_zoom" and len(path) > 1:
                EVENTS.append((first, "riser"))
                d0 = max(0.05, (path[0][1] - path[0][2]).length)
                for f, p_, a_ in path:
                    cd.lens = lens * max(0.05, (p_ - a_).length) / d0
                    cd.keyframe_insert("lens", frame=f)
            elif sh.get("punch") and f_end - f_start > 20:     # a quick zoom punch-in as the key action lands
                cd.lens = lens * 0.82
                cd.keyframe_insert("lens", frame=first)
                cd.lens = lens * 1.1
                cd.keyframe_insert("lens", frame=first + 7)
                cd.lens = lens
                cd.keyframe_insert("lens", frame=min(f_end, first + 30))
            else:
                cd.lens = lens
                cd.keyframe_insert("lens", frame=first)
            # the near limit follows the shot: a few cm for a close-up, further out for a wide space shot, so far-away
            # surfaces close together (a planet and its cloud layer) never fight for the same pixels (black stripes)
            cd.clip_start = min(0.6, max(0.01, nearest * 0.03))
            cd.keyframe_insert("clip_start", frame=first)
            # the whole subject in focus (2026-12-23: close-ups were a blur): depth of field ~ 2*N*c*d^2/f^2 must
            # cover the subject's depth, so the f-number never goes below what that needs at this lens and distance
            d_mid = sum((q[1] - q[2]).length for q in path) / max(1, len(path))
            f_m = lens * zoomed / 1000.0
            need = (2.4 * r) * f_m * f_m / (2 * 3e-5 * max(0.2, d_mid) ** 2)
            cd.dof.aperture_fstop = min(22.0, max(FSTOP[shot] * (2.5 if move == "dive_into" else 1.0), need)) * \
                (4.0 if s.get("kind") == "space" else 1.0)      # stars stay pin-sharp points, never blurry blobs
            cd.dof.keyframe_insert("aperture_fstop", frame=first)
            if hard and prev is not None:         # the frame before holds, then jumps: a clean cut
                for ob in (cam, aim, cd):
                    ad = ob.animation_data
                    for fc in (ad.action.fcurves if ad and ad.action else []):
                        before = [kp for kp in fc.keyframe_points if kp.co.x < f_start]
                        if before:
                            max(before, key=lambda kp: kp.co.x).interpolation = "CONSTANT"
            if sh.get("cut") in ("whip", "wipe") and prev is not None:
                whips.append((sh["cut"], f_start, s.get("accent")))
            prev = {"origin": o, "move": move, "ids": list(sh["ids"]), "shot": shot, "az": az, "el": el}
            spans.append((f_start, f_end, shot))
    # handheld life + impact shakes on the shaker
    rnd = random.Random(3)
    for f in range(1, total + 1, 10):              # a hand-held float, never perfectly still
        size = next((sz for a, z, sz in spans if a <= f <= z), "medium")
        k = {"extreme_close": 0.3, "close": 0.45, "medium": 0.75}.get(size, 1.0)     # steadier the closer it is
        shaker.location = (rnd.uniform(-1, 1) * 0.018 * k, rnd.uniform(-1, 1) * 0.008 * k, rnd.uniform(-1, 1) * 0.014 * k)
        shaker.keyframe_insert("location", frame=f)
    for f, amp in shakes:
        size = next((sz for a, z, sz in spans if a <= f <= z), "medium")
        amp *= {"extreme_close": 0.35, "close": 0.5, "medium": 0.75}.get(size, 1.0)   # a close-up shakes less
        for k in range(0, 14, 2):
            a = 0.1 * amp * (1 - k / 14)
            shaker.location = (rnd.uniform(-a, a), rnd.uniform(-a, a) * 0.3, rnd.uniform(-a, a))
            shaker.keyframe_insert("location", frame=f + k)
        if amp >= 0.45:                           # a hard hit smears for a moment
            whips.append(("blur", f - 1, f + 4))
    try:
        print("TRANSITIONS", transitions(scene, cam, aim, whips))
    except Exception:
        import traceback
        traceback.print_exc()
    return cam


def transitions(scene, cam, aim, items):
    """Whip pans, colour wipes and motion-blur moments (brainstorm #5/#9/#10, owner 2026-12-23).
    whip: the old shot's aim flicks away in its last frames and the new one's flicks in, smeared by motion blur.
    wipe: a bar in the place's accent colour sweeps across the lens and the cut happens behind it (depth of field
    is opened up for those frames so the bar stays crisp). Motion blur is switched on only for these few frames, so
    it costs almost nothing."""
    done = []
    blur = []
    cd = cam.data
    for it in items:
        kind = it[0]
        if kind == "blur":
            blur.append((it[1], it[2], "zoom"))
            continue
        f = it[1]
        rr = random.Random(f)
        if kind == "whip":
            scene.frame_set(f - 1)
            a_out = aim.matrix_world.translation.copy()
            c_out = cam.matrix_world.translation.copy()
            scene.frame_set(f + 5)
            a_in = aim.matrix_world.translation.copy()
            c_in = cam.matrix_world.translation.copy()
            k = rr.choice((-1, 1))
            for at, cp, fa, fb in ((a_out, c_out, f - 5, f - 1), (a_in, c_in, f + 5, f)):
                v = at - cp
                side = Vector((-v.y, v.x, 0)).normalized() * v.length * 1.3 * k
                scene.frame_set(fa)
                aim.location = aim.location.copy()
                aim.keyframe_insert("location", frame=fa)
                aim.location = at + side
                aim.keyframe_insert("location", frame=fb)
            blur.append((f - 5, f + 5, "pan"))
            EVENTS.append((f - 5, "whip"))
            done.append(("whip", f))
        elif kind == "wipe":
            col = it[2] or rr.choice(("#38bdf8", "#facc15", "#f472b6", "#a3e635"))
            bar = bpy.data.objects.new("wipe", bpy.data.meshes.new("wipe"))
            bpy.context.collection.objects.link(bar)
            import bmesh
            bm = bmesh.new()
            bmesh.ops.create_cube(bm, size=1.0)
            bm.to_mesh(bar.data)
            bm.free()
            from kit import material
            bar.data.materials.append(material("wipe", col, "glow"))
            bar.parent = cam
            bar.scale = (3.2, 4.2, 0.01)
            ang = rr.choice((0.0, 0.0, 90.0, 25.0, -25.0))
            bar.rotation_euler = (0, 0, math.radians(ang))
            d = Vector((math.cos(math.radians(ang)), math.sin(math.radians(ang)), 0)) * rr.choice((-1, 1))
            z = -1.0
            for fr, t in ((1, -2.0), (f - 5, -2.0), (f, 0.0), (f + 5, 2.0), (f + 6, 2.0)):
                bar.location = Vector((0, 0, z)) + d * 3.3 * t / 2
                bar.keyframe_insert("location", frame=fr)
            bar.hide_render = True
            bar.keyframe_insert("hide_render", frame=f - 6)
            bar.hide_render = False
            bar.keyframe_insert("hide_render", frame=f - 5)
            bar.keyframe_insert("hide_render", frame=f + 5)
            bar.hide_render = True
            bar.keyframe_insert("hide_render", frame=f + 6)
            for fr, v in ((f - 6, None), (f - 5, 64.0), (f + 5, 64.0), (f + 6, None)):
                scene.frame_set(fr)
                if v is not None:
                    cd.dof.aperture_fstop = v
                cd.dof.keyframe_insert("aperture_fstop", frame=fr)
            EVENTS.append((f - 5, "swish"))
            done.append(("wipe", f))
    if blur:                                  # a smear in the compositor: whip pans streak sideways, hits zoom-blur
        try:
            scene.use_nodes = True
            nt = scene.node_tree
            comp = next(n for n in nt.nodes if n.type == "COMPOSITE")
            src = comp.inputs["Image"].links[0].from_socket
            db = nt.nodes.new("CompositorNodeDBlur")
            db.name = "smear"
            db.iterations = 4
            nt.links.new(src, db.inputs["Image"])
            nt.links.new(db.outputs["Image"], comp.inputs["Image"])
            path = 'nodes["smear"].'

            def k(fr, dist, zoom):
                db.distance, db.zoom = dist, zoom
                nt.keyframe_insert(path + "distance", frame=fr)
                nt.keyframe_insert(path + "zoom", frame=fr)
            k(1, 0.0, 0.0)
            for f0, f1, how in sorted(blur):
                mid = (f0 + f1) // 2
                k(f0, 0.0, 0.0)
                k(mid, 0.14 if how == "pan" else 0.0, 0.0 if how == "pan" else 0.07)
                k(f1, 0.0, 0.0)
            done.append(("smears", len(blur)))
        except Exception as ex:
            done.append(("smear failed", str(ex)[:80]))
    return done
