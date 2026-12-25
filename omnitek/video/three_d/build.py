"""Scene plan (JSON) -> Blender scene -> video. Run by Blender:

    blender -b --factory-startup -P build.py -- plan.json out.mp4 [--stills 30,200,...] [--percent 50] [--samples 16]

The plan is data only (validated by video/three_d/plan.py before it gets here). Writes out.mp4, out.blend and
out.cues.json (sound cues in seconds) next to it. --stills renders those frames as PNGs instead of the video."""
import json
import re
import math
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import camera  # noqa: E402
import timewarp  # noqa: E402
import crowd  # noqa: E402
import kit  # noqa: E402
import life  # noqa: E402
import rig  # noqa: E402
import verbs  # noqa: E402

CONTINUOUS = ("travel", "orbit", "spin")    # verbs that keep going for the rest of the sentence unless given a dur
DEFAULT_DUR = {"stack": 2.4, "accumulate": 5.0, "chart_up": 3.2, "pin_drop": 4.5, "measure": 2.5, "change_text": 1.2, "act": 2.0, "appear": .5, "grow_in": .5, "drop_in": .9, "slide_in": .7, "rise_up": .8, "vanish": .4, "fade_out": .6,
               "fade_in": .6, "move_to": 1.0, "hop_to": .9, "fly_to": 1.0, "spin": .8, "shake": .7, "wobble": .8,
               "bounce": .8, "grow": .8, "shrink": .8, "squash": .5, "open": .8, "pop_off": 1.0, "explode_view": 1.2,
               "assemble": 1.2, "shatter": 1.0, "xray": .9, "glow": .7, "pulse": .8, "blink": 1.2, "dim": .8,
               "heat": 1.6, "overheat": 2.0, "cool": 1.2, "melt": 1.8, "charge": 1.6, "fill": 1.6, "fire": .7,
               "stream": 2.4, "connect": .7, "beam": 1.0, "disconnect": .5, "collide": 1.0, "knock_over": .9,
               "count_up": 1.6, "orbit": 2.0, "travel": 3.0, "extract": 1.2, "put_back": 1.0, "highlight": .8, "smoke": 1.5, "sparks": .5, "flash": .4,
               "enter": 1.5, "exit": 1.5, "walk_to": 1.5, "run_to": 1.0, "look_at": .5, "point_at": 1.2, "tap": .8,
               "present": 1.2, "push": 1.6, "pull": 1.6, "pick_up": .8, "put_down": .7, "throw": 1.1, "jump": 1.0,
               "kick": 1.6, "stomp": 2.0, "hurl": 2.2,
               "celebrate": 1.3, "dizzy": 1.5}


_T0 = [0.0]


def _t(stage):
    """Progress with timing (flushed, so a slow stage shows up while it runs)."""
    import time
    if not _T0[0]:
        _T0[0] = time.time()
    print(f"STAGE {time.time() - _T0[0]:7.1f}s {stage}", flush=True)


def _animated(o):
    """Moves, changes or is hidden at some point: itself or anything it hangs from has keys or drivers."""
    while o is not None:
        ad = o.animation_data
        if (ad and (ad.action or len(ad.drivers))) or len(o.constraints):
            return True
        if o.type in ("CURVE", "FONT") and o.data.animation_data and o.data.animation_data.action:
            return True              # growing wires, travelling lanes
        o = o.parent
    return False


def _flickers(o):
    """Uses a material that flickers per object (LEDs): merging would put every copy in sync."""
    for slot in getattr(o, "material_slots", []):
        nt = slot.material.node_tree if slot.material and slot.material.use_nodes else None
        if nt and nt.animation_data and len(nt.animation_data.drivers):
            return True
    return False


def merge_static(gap):
    """Everything that never moves becomes one object per place (walls, skylines, shelves, set dressing, unanimated
    parts). Rendering then updates a few hundred objects per frame instead of thousands. Run after all animation
    and the camera are done; materials (and their animation) are kept as they are."""
    static = [o for o in bpy.context.scene.objects
              if o.type in ("MESH", "CURVE") and not _animated(o)        # never text: merged, it got the ink
                                                                          # outline and small letters went to blobs
              and not o.name.startswith(("fog.", "cam", "beam.", "dust.", "weather.")) and not o.get("never_render")
              and not o.hide_render          # see-through light and weather stay apart: merged, they got outlined
              and not any(s.material and s.material.get("no_merge") for s in o.material_slots)]
    if len(static) < 2:
        return 0
    groups = {}
    for o in static:
        groups.setdefault(round(o.matrix_world.translation.x / gap), []).append(o)
    bpy.ops.object.select_all(action="DESELECT")
    done = 0
    for objs in groups.values():
        if len(objs) < 2:
            continue
        for o in objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = objs[0]
        bpy.ops.object.make_single_user(object=True, obdata=True)
        bpy.ops.object.convert(target="MESH")              # bakes bevels, smoothing, curves and text into meshes
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
        bpy.ops.object.join()
        done += len(objs)
        bpy.ops.object.select_all(action="DESELECT")
    return done


def _footprints(plan):
    """Per place: (x, y, radius) of the story's objects and of where characters stand, so set props keep clear."""
    out = {}
    for o in plan.get("objects", []):
        if o.get("parent") or o.get("held_by") or o.get("dressing") or o.get("inside_of"):
            continue
        r = 0.3
        for p in o.get("parts", []):
            at, sz = (list(p.get("at") or [0, 0, 0]) + [0, 0])[:2], (list(p.get("size") or [0.1, 0.1]) + [0.1])[:2]
            r = max(r, abs(at[0]) + sz[0] / 2, abs(at[1]) + sz[1] / 2)
        at = list(o.get("at") or [0, 0])
        out.setdefault(o.get("place"), []).append((float(at[0]), float(at[1]), min(r, 6.0)))
    for c in plan.get("cast", []):
        at = list(c.get("at") or [0, 0])
        out.setdefault(c.get("place"), []).append((float(at[0]), float(at[1]), 0.6))
    for st in plan.get("sentences", []):
        for xy in (st.get("positions") or {}).values():
            out.setdefault(st.get("place"), []).append((float(xy[0]), float(xy[1]), 0.6))
    # and the ground the story's things move over: a boat circling buoys never ploughs through the rocks around them
    # (2026-12-23), a car driving to a spot never through a bin
    at = {o["id"]: list(o.get("at") or [0, 0]) for o in plan.get("objects", [])}
    for st in plan.get("sentences", []):
        for b in st.get("beats") or []:
            if b.get("do") == "orbit" and isinstance(b.get("to"), str) and b["to"] in at:
                cx, cy = at[b["to"]][:2]
                out.setdefault(st.get("place"), []).append((float(cx), float(cy), float(b.get("radius", 2.0)) + 1.2))
            elif b.get("do") in ("travel", "move_to") and isinstance(b.get("to"), (list, tuple)) and b.get("id") in at:
                (x0, y0), (x1, y1) = at[b["id"]][:2], list(b["to"])[:2]
                for k in range(6):
                    u = k / 5
                    out.setdefault(st.get("place"), []).append((x0 + (x1 - x0) * u, y0 + (y1 - y0) * u, 1.5))
    return out


# the builder's own scenery and the words that name the same thing in a plan: if the film has its own model of it
# (a downloaded Earth, a modelled moon), the scenery wears that model's look instead of a second, different one
SCENERY = {"amb.earth": r"\b(?:earth|globe|planet|world)\b|(?:^|_)(?:earth|globe|planet)(?:_|$)",
           "amb.moon": r"\bmoon\b|(?:^|_)moon(?:_|$)"}


# Far-away bodies (owner, 2026-12-17: "why the sun looks so close to earth"): a Sun next to a 1.5 m globe looks like a
# lamp on a desk. Real distances wouldn't fit any frame, so a far body goes FAR ENOUGH to read as real: out in the sky
# in the direction the director gave, at a believable size on screen (the Sun ~4 degrees across, a moon ~2.5), still
# lighting the scene from where it is. The camera never frames on it (camera.py): it is backdrop, not subject.
FAR_ALWAYS = re.compile(r"\b(?:sun|stars?)\b|(?:^|_)(?:sun|stars?)(?:_|$)", re.I)
FAR_MOON = re.compile(r"\bmoon\b|(?:^|_)moon(?:_|$)", re.I)
NEAR_VERBS = ("orbit", "travel", "collide", "land", "dock", "put_back", "extract", "pick_up", "follow", "push", "pull",
              "attach", "carry", "dive_into", "kick", "stomp", "hurl")
FAR_SPAN = {"sun": math.radians(4.4), "moon": math.radians(2.5), "other": math.radians(2.0)}
FAR_ROOM = ("space", "outdoor", "void")          # a room's walls would hide anything pushed past them


def push_far(plan, reg, places):
    """-> [(id, distance, radius)] for every body moved out to the distance."""
    kinds = {p["id"]: p.get("kind") for p in plan.get("places", [])}
    near_only = set()
    for s in plan.get("sentences", []):
        for b in s.get("beats", []):
            if b.get("do") in NEAR_VERBS:
                near_only |= {x for x in (b.get("to"), b.get("via"), b.get("id")) if isinstance(x, str)}
        for x in ((s.get("camera") or {}).get("end_on") or []):
            near_only.add(x)                       # a zoom ends on it: it has to be reachable
    done = []
    by_place = {}
    for o in plan.get("objects", []):
        by_place.setdefault(o.get("place"), []).append(o)
    for pid, objs in by_place.items():
        if kinds.get(pid) not in FAR_ROOM:
            continue
        origin = places.get(pid)
        if origin is None:
            continue
        text = {o["id"]: f"{o['id']} {o.get('search', '')} {o.get('name', '')}" for o in objs}
        globes = [o for o in objs if GLOBE.search(text[o["id"]]) and not FAR_ALWAYS.search(text[o["id"]])
                  and o["id"] in reg]
        near = max(globes, key=lambda o: (lambda b: (b[1] - b[0]).length)(verbs.bounds(reg[o["id"]])), default=None)
        for o in objs:
            oid = o["id"]
            if oid not in reg or o.get("far") is False or oid in near_only or o.get("parent") or \
                    (near and oid == near["id"]):
                continue
            kind = "sun" if FAR_ALWAYS.search(text[oid]) else ("moon" if FAR_MOON.search(text[oid]) else "other")
            if not (o.get("far") is True or kind == "sun" or (kind == "moon" and near)):
                continue
            root = reg[oid]["root"]
            lo, hi = verbs.bounds(reg[oid])
            centre = (lo + hi) / 2
            if near:
                nlo, nhi = verbs.bounds(reg[near["id"]])
                anchor, nr = (nlo + nhi) / 2, max((nhi - nlo).length / 2, 0.3)
            else:
                anchor, nr = origin + Vector((0, 0, 1.0)), 1.0
            d = centre - anchor
            d = d.normalized() if d.length > 1e-3 else Vector((-0.5, 0.7, 0.5)).normalized()
            if d.y < 0.15:                         # mostly behind the action, where the camera looks
                d.y = 0.15 + abs(d.y) * 0.5
                d.normalize()
            dist = min(110.0, max(60.0, nr * 70))
            if abs(d.x) * dist > 34:              # never so far sideways it drifts into the next place
                d.x = math.copysign(34 / dist, d.x)
                rest = math.sqrt(max(1e-6, 1 - d.x * d.x))
                yz = Vector((0, d.y, d.z))
                yz = yz.normalized() * rest if yz.length > 1e-6 else Vector((0, rest, 0))
                d = Vector((d.x, yz.y, yz.z))
            r_now = max((hi - lo).length / 2 / math.sqrt(3), 1e-3)
            r_far = dist * math.tan(FAR_SPAN[kind] / 2)
            k = r_far / r_now
            root.scale = tuple(v * k for v in root.scale)
            root.location += (anchor + d * dist) - centre
            root["far"] = True
            o["far"] = True
            reg[oid]["far"] = True
            if kind == "sun":                      # the place's sunlight comes from where the Sun is
                for ob in bpy.context.scene.objects:
                    if ob.type == "LIGHT" and ob.data.type == "SUN" and abs(ob.location.x - origin.x) < kit.PLACE_GAP / 2:
                        ob.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
            done.append((oid, round(dist, 1), round(r_far, 2)))
    bpy.context.view_layer.update()
    return done


def share_scenery(plan, reg):
    """One look per real thing (owner, 2026-12-17): the backdrop planet (or moon) behind orbit scenes becomes a copy of
    the film's own model of it, every layer included (surface, clouds, atmosphere), scaled up to fill the backdrop
    and smoothed for its size: the globe in one scene and the planet below the satellites in the next are the same
    world. (Lifting one picture off the model picked its cloud map and looked nothing like it.) No model with a
    picture of its own: the scenery keeps its built-in look."""
    from kit import _texture_image
    done = 0
    for prefix, words in SCENERY.items():
        rx = re.compile(words, re.I)
        src = next((o for o in plan.get("objects", []) if o["id"] in reg and not o.get("dressing")
                    and rx.search(f"{o['id']} {o.get('search', '')}")), None)
        if not src:
            continue
        parts = [o for o in reg[src["id"]]["parts"] if o.type == "MESH"]
        if not any(_texture_image(m) is not None for o in parts for m in getattr(o.data, "materials", []) if m):
            continue
        bpy.context.view_layer.update()
        pts = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
        lo, hi = Vector(map(min, *pts)), Vector(map(max, *pts))
        size, mid = max(hi - lo), (lo + hi) / 2
        for bd in [x for x in bpy.data.objects if x.name.startswith(prefix + ".") and x.type == "MESH"]:
            want = max(bd.dimensions)
            k = want / max(size, 1e-6)
            holder = bpy.data.objects.new(f"scenery.{bd.name}", None)
            bpy.context.collection.objects.link(holder)
            holder.location = bd.matrix_world.translation
            for o in parts:
                c = o.copy()                                   # the same mesh and materials, a new place
                c.name = f"scenery.{o.name}"
                c.animation_data_clear()
                bpy.context.collection.objects.link(c)
                c.parent = holder
                c.matrix_parent_inverse = Matrix.Identity(4)
                c.matrix_basis = Matrix.Scale(k, 4) @ Matrix.Translation(-mid) @ o.matrix_world
                for mo in [m for m in c.modifiers if m.type == "SUBSURF"]:
                    c.modifiers.remove(mo)
                sub = c.modifiers.new("planet", "SUBSURF")       # planet-sized: a smooth rim, never facets
                sub.levels, sub.render_levels = 0, 1
            for hide in [bd] + [x for x in bpy.data.objects if x.name.startswith(prefix.replace("earth", "air") + ".")
                                and prefix == "amb.earth"]:
                hide.hide_render = True                       # the built-in one (and its glow shell) step aside
                hide["never_render"] = True
            done += 1
    return done


GLOBE = re.compile(r"\b(?:earth|globe|planet|world)\b|(?:^|_)(?:earth|globe|planet)(?:_|$)", re.I)
SPOTS = {"head": "headidle", "chest": "chest", "hand": "gripA", "body": "chest"}


def put_inside(plan, reg):
    """Things that live inside something (a brain in a person's head, an engine under a car's hood, a battery in a
    phone): shrunk to fit inside it, centred in it, and moving with it. A character's x-ray shows them; extract
    takes them out."""
    done = 0
    for o in plan.get("objects", []):
        host, me = o.get("inside_of"), reg.get(o["id"])
        if host not in reg or me is None or host == o["id"]:
            continue
        he = reg[host]
        if he["kind"] == "character":
            joint = bpy.data.objects.get(f"{host}.{SPOTS.get(o.get('spot', 'head'), 'headidle')}") or he["root"]
            shell = [q for q in he["parts"] if q in joint.children_recursive] or he["parts"]
            if o.get("spot", "head") == "head":
                shell = [q for q in shell if q.name.split(".", 1)[-1] in ("face", "hair")] or shell
        else:
            joint, shell = he["root"], he["parts"]
        bpy.context.view_layer.update()
        lo, hi = verbs.bounds({"parts": shell, "root": joint})
        room = (hi - lo) * (0.6 if he["kind"] == "character" else 0.5)
        mlo, mhi = verbs.bounds(me)
        size = mhi - mlo
        k = min(room[i] / max(size[i], 1e-3) for i in range(3))
        r = me["root"]
        r.scale = r.scale * k
        bpy.context.view_layer.update()
        mlo, mhi = verbs.bounds(me)
        want = (lo + hi) / 2 + (Vector((0, 0, (hi.z - lo.z) * 0.06)) if he["kind"] == "character" else Vector())
        r.location = r.location + (want - (mlo + mhi) / 2)
        bpy.context.view_layer.update()
        mw = r.matrix_world.copy()
        r.parent = joint
        r.matrix_world = mw
        o["float"] = True
        done += 1
    bpy.context.view_layer.update()
    return done


GONE_AFTER = {"travel", "fly_to", "move_to", "hop_to", "follow", "orbit", "knock_over", "collide", "shake", "heat",
              "overheat", "drag"}


def retire_spent(plan, reg, beats, sentences):
    """A thing whose part in the story is over leaves the stage: after its last action (it flew off, fell, crashed),
    it is gone from the next shot of its place instead of hanging around in later scenes (a used-up cubesat floating
    behind the next idea). Furniture and things the camera still shows later stay."""
    last = {}
    for b in beats:
        if b.get("id") in reg and b["do"] != "_place":
            last[b["id"]] = b
    done = 0
    for oid, b in last.items():
        o = next((x for x in plan.get("objects", []) if x["id"] == oid), {})
        if o.get("dressing") or b["do"] not in GONE_AFTER:
            continue
        si = b["_si"]
        shown_later = any(oid in ((plan["sentences"][k].get("camera") or {}).get("on") or []) for k in range(si + 1, len(sentences)))
        nxt = next((k for k in range(si + 1, len(sentences)) if plan["sentences"][k].get("place") == o.get("place")), None)
        if shown_later or nxt is None:
            continue
        at = sentences[nxt]["start"] + 1                  # on the cut into its place's next scene: never seen leaving
        root = reg[oid]["root"]
        bpy.context.scene.frame_set(at - 1)
        verbs.key(root, "scale", at - 1)
        verbs.key(root, "scale", at, (0, 0, 0))
        for fc in root.animation_data.action.fcurves:
            if fc.data_path == "scale":
                for kp in fc.keyframe_points:
                    if abs(kp.co.x - (at - 1)) < 0.5:
                        kp.interpolation = "CONSTANT"
        done += 1
    return done


def _vec3(v):
    try:
        return [float(x) for x in (list(v or [0.1, 0.1, 0.1]) + [0.1, 0.1, 0.1])[:3]]
    except (TypeError, ValueError):
        return [0.1, 0.1, 0.1]


def ground_on_parents(plan, reg):
    """Things set on furniture rest on its surface: dropped onto whatever is under them, never hovering."""
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    for o in plan.get("objects", []):
        if o.get("parent") not in reg or o.get("float") or o["id"] not in reg:
            continue
        parts = o.get("parts") or []
        if parts and all(p.get("shape") == "text" or min(_vec3(p.get("size"))) <= 0.025 for p in parts):
            continue                       # words or a thin overlay ON its parent's face (a screen's message): placed
                                           # exactly, never dropped onto the top (it floated above the laptop lid)
        e = reg[o["id"]]
        mine = {*e["parts"], e["root"]}
        lo, hi = verbs.bounds(e)
        x, y = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2
        # from above its own top, so a thing sunk into the table (a laptop half inside it, 2026-12-23) finds the
        # table's top surface too, not the underside of the slab it sits in
        origin = Vector((x, y, hi.z + 0.05))
        hit = False
        for _ in range(8):
            hit, loc, _n, _i, ob, _m = sc.ray_cast(dg, origin, Vector((0, 0, -1)), distance=hi.z - lo.z + 0.7)
            if not hit or ob not in mine:
                break
            origin = loc - Vector((0, 0, 0.002))
        if hit and -(hi.z - lo.z) < lo.z - loc.z < 0.6 and abs(lo.z - loc.z) > 0.003:
            e["root"].location.z -= (lo.z - loc.z)
            bpy.context.view_layer.update()


def separate(plan, reg):
    """No two things start inside each other: overlapping boxes (same place, same surface) are pushed apart the short
    way, the lesser thing moving (set dressing before story objects, smaller before bigger)."""
    groups = {}
    for o in plan.get("objects", []):
        if o["id"] in reg and not o.get("held_by") and not o.get("inside_of"):
            groups.setdefault((o.get("place"), o.get("parent")), []).append(o)
    moved = 0
    for objs in groups.values():
        if len(objs) < 2:
            continue
        for _ in range(12):
            bpy.context.view_layer.update()
            box = {o["id"]: verbs.bounds(reg[o["id"]]) for o in objs}
            changed = False
            for i, a in enumerate(objs):
                for b in objs[i + 1:]:
                    if a.get("encases") == b["id"] or b.get("encases") == a["id"]:
                        continue            # a glass case over a rack IS round it (it was pushed off to the side)
                    (alo, ahi), (blo, bhi) = box[a["id"]], box[b["id"]]
                    pen = [min(ahi[k], bhi[k]) - max(alo[k], blo[k]) for k in range(3)]
                    if min(pen) <= 0.01:
                        continue
                    vol = lambda q: (q[1] - q[0]).x * (q[1] - q[0]).y * (q[1] - q[0]).z
                    lesser = sorted((a, b), key=lambda o: (not o.get("dressing") and not str(o["id"]).startswith("set_"),
                                                           vol(box[o["id"]])))[0]
                    other = b if lesser is a else a
                    k = 0 if pen[0] <= pen[1] else 1
                    lc = (box[lesser["id"]][0][k] + box[lesser["id"]][1][k]) / 2
                    oc = (box[other["id"]][0][k] + box[other["id"]][1][k]) / 2
                    step = pen[k] + 0.03
                    if step > 2.0:
                        continue                         # one inside the other on purpose (or a vast set piece)
                    d = Vector((0, 0, 0))
                    d[k] = step if lc >= oc else -step
                    r = reg[lesser["id"]]["root"]
                    r.matrix_world.translation = r.matrix_world.translation + d
                    moved += 1
                    changed = True
                    bpy.context.view_layer.update()
                    box[lesser["id"]] = verbs.bounds(reg[lesser["id"]])
            if not changed:
                break
    return moved


def _excused(plan_beats, carry, reg):
    """Pairs that are meant to touch, and when: a thing and what it collides with, is put onto or into, follows,
    is carried by, comes out of... -> {frozenset(a, b): [(f_from, f_to)]}"""
    out = {}

    def add(a, b, f1, f2):
        if a in reg and b in reg and a != b:
            out.setdefault(frozenset((a, b)), []).append((f1, f2))
    for b in plan_beats:
        me = b.get("id") or b.get("who")
        for k in ("to", "via"):
            if isinstance(b.get(k), str):
                add(me, b[k], b["_f0"] - 6, b["_f0"] + b["_n"] + 30)
        if b.get("do") == "orbit" and isinstance(b.get("to"), str) and b["to"] in reg:     # what it circles, and all that hangs on that
            host = reg[b["to"]]["root"]
            for k2, e2 in reg.items():
                if _hangs_on(e2["root"], host):
                    add(me, k2, b["_f0"] - 6, b["_f0"] + b["_n"] + 30)
    for a, b, f1, f2 in verbs.CONTACTS:                      # contact an action means: a hand-over's two people
        add(a, b, f1, f2)
    by_root = {e["root"]: k for k, e in reg.items()}
    for cl in carry:
        who = by_root.get(cl["who"]["root"])
        item = by_root.get(cl["item"]["root"])
        add(who, item, cl["from"] - 12, (cl["to"] or 10 ** 6) + 40)
        if cl.get("into") is not None:
            add(item, by_root.get(cl["into"]["root"]), cl["from"], 10 ** 6)
    return out


def _hangs_on(o, host):
    while o is not None:
        if o == host:
            return True
        o = o.parent
    return False


def _solid(o):
    """Glass (an atmosphere, a window, a force field) isn't something to bump into."""
    ms = [m for m in getattr(o.data, "materials", []) if m and m.name != "ink"] if o.data else []
    return not ms or not all(m.get("see_through") for m in ms)


def _part_boxes(e):
    out = []
    for o in e["parts"]:
        if o.type not in ("MESH", "CURVE") or not _solid(o):
            continue
        mw = o.matrix_world
        if mw.to_scale().length < 1e-3:
            continue
        pts = verbs._corners(o, o, mw)
        if not pts:
            continue
        out.append((Vector(map(min, *pts)) if len(pts) > 1 else pts[0], Vector(map(max, *pts)) if len(pts) > 1 else pts[0], o))
    return out


_BVH = {}


def _bvh(o, f):
    """The part's real surface in world space at frame f (cached; a still part once per sentence)."""
    from mathutils.bvhtree import BVHTree
    k = (o.name, f if _animated(o) else -1)
    if k not in _BVH:
        dg = bpy.context.evaluated_depsgraph_get()
        ev = o.evaluated_get(dg)
        try:
            me = ev.to_mesh()
        except Exception:
            _BVH[k] = None
            return None
        mw = ev.matrix_world
        verts = [mw @ v.co for v in me.vertices]
        polys = [tuple(p.vertices) for p in me.polygons]
        ev.to_mesh_clear()
        _BVH[k] = BVHTree.FromPolygons(verts, polys) if polys else None
    return _BVH[k]


def _touch(a, b, f):
    """Do the two parts' real surfaces cross? Boxes alone flagged a satellite circling a ball as 'inside' it (the
    ball's box corners reach far past its round surface)."""
    ta, tb = _bvh(a, f), _bvh(b, f)
    if ta is None or tb is None:
        return True
    return bool(ta.overlap(tb))


def _related(a, b):
    """One hangs from the other (sits inside it, is held by it, is its part)."""
    ra, rb = a["root"], b["root"]
    return ra in rb.children_recursive or rb in ra.children_recursive


def resolve_overlaps(plan, reg, sentences, plan_beats, carry, gap, step=3, passes=2):
    """Nothing passes through anything while it moves (owner, 2026-12-17: "objects are still phasing and
    overlapping"). Every few frames each sentence's place is checked part by part; whatever moved into something
    (a walker, a flying thing, a sliding crate) is nudged out of it the short way, eased in and out, on top of its
    own animation (delta_location), so the action still reads. Contact that is meant (a collision, a carry, a
    put-into) is left alone, and so is a thing sitting inside a much bigger one on purpose."""
    excused = _excused(plan_beats, carry, reg)
    for o in plan.get("objects", []):          # a thing that encases someone (frozen in ice, caged) is meant to
        if o.get("encases") in reg and o["id"] in reg:   # overlap them
            excused.setdefault(frozenset((o["id"], o["encases"])), []).append((0, 10 ** 6))
    for o in plan.get("objects", []):          # targets are there to be passed through (water.pickups): never pushed
        if o.get("pickup") and o["id"] in reg:  # (a boat looping through hoops was shoved under the water)
            for k in reg:
                if k != o["id"]:
                    excused.setdefault(frozenset((o["id"], k)), []).append((0, 10 ** 6))
    place_of = {o["id"]: o.get("place") for o in plan.get("objects", [])}
    fixed = 0
    for _ in range(passes):
        offs = {}
        still = {k for k, e in reg.items() if not any(_animated(o) for o in [e["root"], *e["parts"]])}
        for sd in sentences:
            cache = {}
            _BVH.clear()
            ox = sd["place_origin"].x
            ids = [k for k, e in reg.items()
                   if (e["kind"] == "character" or place_of.get(k) == sd.get("place"))]
            samples = list(range(sd["start"] + 1, sd["start"] + sd["frames"] + 1, step))
            last = {}
            for f in samples:
                bpy.context.scene.frame_set(f)
                live = {}
                for k in ids:
                    e = reg[k]
                    w = e["root"].matrix_world
                    if w.to_scale().length < 0.05 or e["root"].hide_render:
                        continue
                    if e["kind"] == "character" and abs(w.translation.x - ox) > gap / 2:
                        continue
                    boxes = cache.get(k) if k in still else None
                    if boxes is None:
                        boxes = cache[k] = _part_boxes(e)
                    if not boxes:
                        continue
                    lo = Vector(map(min, *[b[0] for b in boxes])) if len(boxes) > 1 else boxes[0][0]
                    hi = Vector(map(max, *[b[1] for b in boxes])) if len(boxes) > 1 else boxes[0][1]
                    moved = k in last and (w.translation - last[k]).length > 0.004 * step
                    live[k] = (lo, hi, boxes, moved, w.translation.copy())
                for k, v in live.items():
                    last[k] = v[4]
                keys = list(live)
                for i, a in enumerate(keys):
                    for b in keys[i + 1:]:
                        A, B = live[a], live[b]
                        if any(min(A[1][j], B[1][j]) - max(A[0][j], B[0][j]) <= 0.02 for j in range(3)):
                            continue
                        if any(f0 <= f <= f1 for f0, f1 in excused.get(frozenset((a, b)), ())):
                            continue
                        if not (A[3] or B[3]) and reg[a]["kind"] != "character" and reg[b]["kind"] != "character":
                            continue                     # neither moves: how they were set (see separate). A
                        # character always counts: standing still, its POSE moves (a dozing extra slumped its torso
                        # into the lab counter, 2026-12-23)
                        if _related(reg[a], reg[b]):
                            continue
                        hits = []
                        for pa in A[2]:
                            for pb in B[2]:
                                pen = [min(pa[1][j], pb[1][j]) - max(pa[0][j], pb[0][j]) for j in range(3)]
                                if min(pen) > 0.02:
                                    hits.append((pen, pa, pb))
                        hits.sort(key=lambda h: -min(h[0][:2]))
                        worst = next((h for h in hits[:6] if _touch(h[1][2], h[2][2], f)), None)   # real contact only
                        if worst is None:
                            continue
                        vol = lambda X: max(1e-6, (X[1] - X[0]).x * (X[1] - X[0]).y * (X[1] - X[0]).z)
                        big, small = (A, B) if vol(A) > vol(B) else (B, A)
                        if vol(big) > 8 * vol(small) and any(all(pb[0][j] <= small[0][j] + 0.01 and small[1][j] <= pb[1][j] + 0.01
                                                              for j in range(3)) for pb in big[2]):
                            continue                     # inside a much bigger thing on purpose (a tunnel, a room)
                        if A[3] != B[3]:
                            mover = a if A[3] else b
                        else:
                            mover = a if vol(A) <= vol(B) else b
                        M, O = (A, B) if mover == a else (B, A)
                        pen, pm, po = worst if mover == a else (worst[0], worst[2], worst[1])
                        axes = [0, 1] + ([2] if reg[mover]["kind"] != "character" and M[0].z > O[0].z + 0.05 else [])
                        j = min(axes, key=lambda q: pen[q])
                        if pen[j] > 1.2:
                            continue                     # too deep to be an accident
                        sign = 1 if (pm[0][j] + pm[1][j]) >= (po[0][j] + po[1][j]) else -1
                        d = Vector((0, 0, 0))
                        d[j] = sign * (pen[j] + 0.03)
                        cur = offs.setdefault(mover, {}).get(f, Vector((0, 0, 0)))
                        for q in range(3):
                            if abs(d[q]) > abs(cur[q]):
                                cur[q] = d[q]
                        offs[mover][f] = cur
        if not offs:
            break
        for k, per in offs.items():
            root = reg[k]["root"]
            fr = sorted(per)
            if not fr:
                continue
            for f1, f2 in zip(fr, fr[1:]):              # short gaps are held, so it never flickers in and out
                if f2 - f1 <= 4 * step:
                    big = per[f1] if per[f1].length >= per[f2].length else per[f2]
                    for g in range(f1 + step, f2, step):
                        per[g] = big.copy()
            fr = sorted(per)
            smooth = {}
            for f in fr:                                 # eased: starts moving aside a little before, back after
                for df in range(-3 * step, 3 * step + 1, step):
                    g = f + df
                    v = per[f] * (1 - abs(df) / (4 * step))
                    cur = smooth.get(g, Vector((0, 0, 0)))
                    smooth[g] = Vector([v[q] if abs(v[q]) > abs(cur[q]) else cur[q] for q in range(3)])
            ad = root.animation_data
            old = {}
            for fc in (ad.action.fcurves if ad and ad.action else []):
                if fc.data_path == "delta_location":
                    old[fc.array_index] = fc
            # a steady push, not a sawtooth: each frame takes the biggest push needed within +-2 samples, so it
            # eases aside once and stays there (re-measured every 3 frames, the person shivered, 2026-12-24)
            smooth = {g: Vector([max((smooth[h][q] for h in smooth if abs(h - g) <= 2 * step), key=abs)
                                 for q in range(3)]) for g in smooth}
            allf = sorted(set(smooth) | {min(smooth) - step, max(smooth) + step})
            bases = {g: Vector([old[q].evaluate(g) if q in old else 0.0 for q in range(3)]) for g in allf}
            for g in allf:
                v = smooth.get(g, Vector((0, 0, 0)))
                base = bases[g]
                if root.parent:
                    bpy.context.scene.frame_set(g)
                    v = root.parent.matrix_world.to_3x3().inverted_safe() @ v
                root.delta_location = base + v
                root.keyframe_insert("delta_location", frame=max(1, g))
            fixed += len(fr)
    return fixed


ROUND = {"sphere", "ellipsoid", "capsule", "torus", "blob"}     # round all over (smoothing never softens a rim)


def refine_curves(sc, step=12):
    """Round things the camera comes close to get smoother, for this film only (adaptive): how big each one gets on
    screen is measured over the whole film; past ~35% of the frame it gets a smoothing level, past ~80% two. Far or
    small ones stay light, so the render stays cheap."""
    from bpy_extras.object_utils import world_to_camera_view
    cam = sc.camera
    fx = ("smoke", "ember", "streak", "spark", "packet", "fx", "ring", "fire", "label", "spike", "heatlight")
    objs = [o for o in sc.objects if o.type == "MESH" and o.get("kind") in ROUND and not o.name.startswith(fx)
            and not any(m.type == "SUBSURF" for m in o.modifiers) and max(o.dimensions) > 0.02]
    if not objs or cam is None:
        return 0
    most = {o.name: 0.0 for o in objs}
    for f in range(1, sc.frame_end + 1, step):
        sc.frame_set(f)
        for o in objs:
            if o.hide_render or o.matrix_world.to_scale().length < 1e-3:
                continue
            pts = [world_to_camera_view(sc, cam, o.matrix_world @ Vector(c)) for c in o.bound_box]
            if any(p.z <= 0 for p in pts):
                continue
            w = max(p.x for p in pts) - min(p.x for p in pts)
            h = max(p.y for p in pts) - min(p.y for p in pts)
            most[o.name] = max(most[o.name], min(max(w, h), 3.0))
    done = 0
    for o in sorted(objs, key=lambda q: -most[q.name])[:60]:     # the biggest on screen first; the render stays light
        big = most[o.name]
        if 0.35 < big < 2.9:                                      # (2.9+: the camera is inside it, no point)
            sub = o.modifiers.new("close", "SUBSURF")
            sub.levels, sub.render_levels = 0, (2 if big > 0.8 else 1)
            done += 1
    return done


def settle_transparency(sc, step=3):
    """See-through layers nested inside each other (a model's atmosphere and clouds inside a glass shell) flickered
    as the camera moved: Eevee draws see-through objects in order of how far each one's centre is from the camera,
    and shells sharing a centre swapped places frame to frame. Dithering them instead showed as grain. So every layer
    stays smoothly blended, and each one sits a hair nearer the camera the further out it is (a fraction of a
    percent of its size, invisible): the drawing order is then always inside-out, the right one, from any angle."""
    skip = ("fog.", "amb.", "fire", "smoke", "streak", "label", "packet", "ember", "spark", "ring", "lane", "wire", "cam")
    cam = sc.camera

    def glassy(o):                    # see-through by nature (glass, a model's atmosphere), not an x-ray or a fade
        ms = [m for m in getattr(o.data, "materials", []) if m and m.name != "ink"] if o.type == "MESH" else []
        return bool(ms) and all(m.blend_method == "BLEND" and m.get("see_through") for m in ms)

    def moves(o):
        ad = o.animation_data
        return bool(ad and ad.action and any(fc.data_path == "location" for fc in ad.action.fcurves))
    layers = [o for o in sc.objects if not o.name.startswith(skip) and glassy(o) and not moves(o)]
    if cam is None or len(layers) < 2:
        return 0
    sc.frame_set(1)
    box = {}
    for o in layers:
        pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
        box[o.name] = (Vector(map(min, *pts)), Vector(map(max, *pts)))
    nested = []                                           # (layer, its rank in its group, the group's size)
    for a in layers:
        alo, ahi = box[a.name]
        ac, asz = (alo + ahi) / 2, (ahi - alo).length
        group = [b for b in layers if b is not a and all(box[b.name][0][i] - 1e-3 <= ac[i] <= box[b.name][1][i] + 1e-3
                                                        for i in range(3))
                 and ((box[b.name][0] + box[b.name][1]) / 2 - ac).length < 0.1 * max(asz, 1e-3)]
        if not group and not any(a is not b and all(alo[i] - 1e-3 <= (box[b.name][0][i] + box[b.name][1][i]) / 2
                                                      <= ahi[i] + 1e-3 for i in range(3)) for b in layers):
            continue                                       # stands alone: nothing to sort against
        rank = sum(1 for b in group if (box[b.name][1] - box[b.name][0]).length < asz) + 1
        nested.append((a, rank, asz))
    if not nested:
        return 0
    base = {a.name: a.location.copy() for a, _, _ in nested}
    for f in range(1, sc.frame_end + 1, step):
        sc.frame_set(f)
        camp = cam.matrix_world.translation
        for a, rank, size in nested:
            par = a.parent.matrix_world if a.parent else Matrix.Identity(4)
            if abs(par.determinant()) < 1e-12:            # hidden (shrunk to nothing) at this moment: nothing to sort
                continue
            home = par @ base[a.name]
            toward = camp - home
            if toward.length < 1e-6:
                continue
            shifted = home + toward.normalized() * size * 0.004 * rank
            a.location = par.inverted_safe() @ shifted
            a.keyframe_insert("location", frame=f)
    return len(nested)


def screen_labels(sc, fps):
    """Labels leave the 3D scene: each becomes a flat, crisp tag drawn over the video (Reel), following where its
    object is on screen. In 3D they grew huge in close-ups and got cut off. -> [{text, pts: [[sec, x, y], ...]}]"""
    from bpy_extras.object_utils import world_to_camera_view
    cam = sc.camera
    out, holders = [], [o for o in sc.objects if o.get("is_label") and not o.get("bubble")]
    for h in holders:
        text = next((c.data.body for c in h.children if c.type == "FONT"), "")
        fc = h.animation_data.action.fcurves if h.animation_data and h.animation_data.action else []
        # when it is really up: its own pop-in scale, never any other key on it (a visibility key per place, a
        # slow-motion key) - those showed "I panicked" during the throw before it and FAILED before the crash
        sfc = [f for f in fc if f.data_path == "scale"]
        if not text or not sfc:
            continue
        keys = sorted({int(k.co.x) for k in sfc[0].keyframe_points})
        if len(keys) < 2:
            continue
        up = [f for f in range(max(2, keys[0]), keys[-1] + 1) if sfc[0].evaluate(f) > 0.05]
        if not up:
            continue
        f_on, f_off = up[0], up[-1]
        pts = []
        for f in range(f_on, f_off + 1, 2):
            if sfc[0].evaluate(f) <= 0.05:
                continue
            sc.frame_set(f)
            v = world_to_camera_view(sc, cam, h.matrix_world.translation)
            if v.z > 0 and -0.1 < v.x < 1.1 and -0.1 < v.y < 1.1:
                pts.append([round(f / fps, 3), round(v.x, 4), round(1 - v.y, 4)])
        if pts:
            out.append({"text": text, "pts": pts})
        for c in [h, *h.children]:
            c.hide_render = True
            c.hide_viewport = True
    return out


# what each sound is made of (owner, 2026-12-17: "sounds as per scene... not reuse again and again"): every cue
# carries the thing that makes it (its stuff, size, speed) and the place it happens in, so voice/sfx.py builds a
# sound of its own for it. Fire crackles, drag roars like wind, a metal knock rings.
EXTRA_SOUNDS = {"burn": "crackle", "overheat": "crackle", "drag": "wind", "travel": "hum"}


PLACE_FLOOR = {}          # place id -> what its floor sounds like (filled in main)
FLOOR_OF = {"carpet": "carpet", "wood": "wood", "checker": "tile", "tiles": "tile", "lino": "tile", "grid": "metal",
            "concrete": "concrete"}
STINGS = ("tada", "fail", "shock", "scratch")


def floor_sound(p):
    """What walking on a place sounds like: a styled room's own floor; outdoors grass, sand or road."""
    try:
        import rooms
        st = rooms.STYLES.get(p.get("style") or "")
        if st:
            return FLOOR_OF.get(st["floor"][0], "concrete")
    except Exception:
        pass
    kind = p.get("kind") or "room"
    if kind == "space":
        return None
    words = " ".join(str(p.get(k, "")) for k in ("id", "style", "scenery")).lower()
    if kind in ("room", "inside"):
        return "metal" if re.search(r"server|ship|station|lab", words) else "concrete"
    if re.search(r"beach|sand|desert|lake|sea|shore|dune", words):
        return "sand"
    if re.search(r"park|field|farm|garden|forest|meadow|lawn|hill", words):
        return "grass"
    return "asphalt"


def sound_cues(new, b, reg):
    """[(frame, kind)] from one beat -> [(frame, {kind, stuff, size, speed, place, seed})]."""
    who = b.get("id") or b.get("who")
    e = reg.get(who)
    info = {"place": b.get("_kind") or ""}
    if e:
        try:
            t = verbs.Traits(e, b["_f0"], "sound")
            stuff = t.kind
            if e.get("kind") == "character":
                stuff = "metal" if (e.get("mascot") or "robot" in who) else "organic"
            info.update({"stuff": stuff, "size": round(t.r, 3), "speed": round(t.speed, 3)})
        except Exception:
            pass
    if b.get("_pl") in PLACE_FLOOR:
        info["floor"] = PLACE_FLOOR[b["_pl"]]
    out = []
    extra = EXTRA_SOUNDS.get(b.get("do"))
    if extra and new is not None:
        new = list(new) + [(b["_f0"], extra)]
    for k, (f, kind) in enumerate(new or []):
        q = {**info, "kind": kind, "seed": abs(hash((who, b.get("do"), int(f), k))) % 100000}
        if kind == "babble" and e:               # its own voice: the same character always sounds the same
            q.update({"voice": sum(ord(ch) * (i + 1) for i, ch in enumerate(who)) % 9973,
                      "robot": e.get("species") == "robot", "words": len(str(b.get("say", "")).split()),
                      "ask": str(b.get("say", "")).strip().endswith("?")})
        out.append((f, q))
    if b.get("sting") in STINGS:                 # a comic music hit on the beat
        out.append((b["_f0"] + 6, {"kind": b["sting"], "seed": abs(hash((who, b["sting"]))) % 100000}))
    return out


def footsteps(plan, reg, sentences):
    """Every footfall of the story's characters as a sound on the floor it lands on (robots clank a little)."""
    out = []
    spans = [(sd["start"] + 1, sd["start"] + sd["frames"], sd.get("place")) for sd in sentences]
    for c in plan.get("cast", []):
        e = reg.get(c["id"])
        if not e or e.get("mascot"):
            continue
        for k, (f, run) in enumerate(e.get("steps", [])):
            place = next((p for a, z, p in spans if a <= f <= z), None)
            fl = PLACE_FLOOR.get(place)
            if not fl:
                continue
            out.append((f, {"kind": "step", "floor": fl, "stuff": "metal" if e.get("species") == "robot" else "organic",
                            "speed": 1.4 if run else 1.0, "size": 0.5, "seed": (k * 37 + len(c["id"]) * 101) % 100000}))
    return out


LIGHT = {"nod", "shake_head", "glance", "emote", "face", "look", "blink", "talk", "laugh", "frown", "smile"}


def clear_of_furniture(reg, step=4):
    """Last safety net: a character whose body goes into a room's furniture (a counter, a shelf) is eased back
    out of it, mesh against mesh (2026-12-23: a dozing extra slumped into the lab counter - room furniture wasn't
    in any of the other checks). -> how many characters moved."""
    from mathutils.bvhtree import BVHTree
    sc = bpy.context.scene
    furn = [o for o in sc.objects if o.type == "MESH" and o.name.startswith("room.")]
    if not furn:
        return 0
    def box(o):
        q = [o.matrix_world @ Vector(v) for v in o.bound_box]
        return (Vector((min(v.x for v in q), min(v.y for v in q), min(v.z for v in q))),
                Vector((max(v.x for v in q), max(v.y for v in q), max(v.z for v in q))))
    fboxes = [(o, box(o)) for o in furn]                  # furniture stands still

    def tree(o, dg):
        eo = o.evaluated_get(dg)
        me = eo.to_mesh()
        t = BVHTree.FromPolygons([o.matrix_world @ v.co for v in me.vertices], [tuple(p.vertices) for p in me.polygons]) \
            if len(me.polygons) else None
        eo.to_mesh_clear()
        return t
    ftrees = {}
    moved = 0
    skip = ("grip", "hand", "thumb", "fore", "cuff", "foot", "sole", "shin")
    for k, e in reg.items():
        if e.get("kind") != "character" or e.get("mascot"):
            continue
        root = e["root"]
        body = [o for o in e["parts"] if o.type == "MESH" and not any(w in o.name.split(".", 1)[-1] for w in skip)]
        offs = {}
        for f in range(1, sc.frame_end + 1, step):
            sc.frame_set(f)
            if root.matrix_world.to_scale().length < 0.3:
                continue
            c = root.matrix_world.translation
            near = [(o, b) for o, b in fboxes if b[0].x - 1.2 < c.x < b[1].x + 1.2 and b[0].y - 1.2 < c.y < b[1].y + 1.2]
            if not near:
                continue
            dg = bpy.context.evaluated_depsgraph_get()
            bt = [t for t in (tree(o, dg) for o in body) if t]
            push = Vector((0, 0, 0))
            for o, (lo, hi) in near:
                if o.name not in ftrees:
                    ftrees[o.name] = tree(o, dg)
                ft = ftrees[o.name]
                if ft is None or not any(t.overlap(ft) for t in bt):
                    continue
                # out the short way from that piece, flat on the floor
                cx, cy = min(max(c.x, lo.x), hi.x), min(max(c.y, lo.y), hi.y)
                away = Vector((c.x - cx, c.y - cy, 0))
                if away.length < 1e-3:
                    mid = (lo + hi) / 2
                    away = Vector((c.x - mid.x, c.y - mid.y, 0))
                away = away.normalized() if away.length > 1e-3 else Vector((0, -1, 0))
                push += away * 0.12
            if push.length:
                offs[f] = push
        if not offs:
            continue
        moved += 1
        fr = sorted(offs)
        for f in fr:                                       # grow the push while it's still touching
            pass
        cur = Vector((0, 0, 0))
        for f in range(fr[0] - 6, fr[-1] + 20, 2):
            want = max((offs[g] for g in fr if abs(g - f) <= step * 2), key=lambda v: v.length, default=None)
            tgt = (want * 2.0) if want is not None else Vector((0, 0, 0))   # well clear, not just touching
            cur = cur.lerp(tgt, 0.5)
            base = root.delta_location.copy()
            sc.frame_set(f)
            root.delta_location = root.delta_location + cur
            root.keyframe_insert("delta_location", frame=f)
            root.delta_location = base
    return moved


def fit_to_users(beats, reg):
    """Things a character works by hand are sized for THAT character: its button at the user's chest, its keys a
    little above the elbow (owner 2026-12-23: "the objects are taller than the characters" - a 1 m panel's
    button sat above a researcher's shoulder, so she couldn't reach it). Only shrunk (never below 55%), evenly from
    its base, and only furniture-sized things (a 3 m machine keeps its size). -> {thing: scale}"""
    import acts
    want = {}
    for b in beats:
        if b.get("do") != "use" or b.get("who") not in reg or b.get("to") not in reg:
            continue
        c, te = reg[b["who"]], reg[b["to"]]
        if c.get("kind") != "character" or te.get("kind") != "object":
            continue
        parts = acts.work_parts(te, b)
        if not parts:
            continue
        bpy.context.scene.frame_set(1)
        top = max((o.matrix_world @ Vector(q)).z for o in parts for q in o.bound_box)
        lo, hi = verbs.bounds(te, 1)
        sh, upper, _ = rig._arm_points(c, "A", 1, 0)
        floor = lo.z
        target = (sh.z - 0.08) if acts._works_by_hand(te, b) else (sh.z - upper * 0.85 + 0.1)
        if hi.z - floor > 1.9 or top - floor < 0.05 or top <= target + 0.04:
            continue
        k = max(0.55, (target - floor) / (top - floor))
        want[b["to"]] = min(want.get(b["to"], 1.0), k)
    for tid, k in want.items():
        root = reg[tid]["root"]
        lo, _ = verbs.bounds(reg[tid], 1)
        w = root.matrix_world.translation
        pivot = Vector((w.x, w.y, lo.z))                    # shrunk towards its own foot, in place
        root.matrix_world = Matrix.Translation(pivot) @ Matrix.Diagonal((k, k, k, 1.0)) @ \
            Matrix.Translation(-pivot) @ root.matrix_world
        bpy.context.view_layer.update()
    return {t: round(k, 2) for t, k in want.items()}


def clear_spot(spot, place_id, plan, reg, kinds, r_char=0.42, f=None, skip=None):
    """A character never stands inside a thing, glass shells included (OMNI was put inside the Earth's atmosphere
    bubble: two see-through shells one inside the other swap drawing order as the camera moves, and the helmet
    flickered, owner 2026-12-17). The spot moves straight out from whatever it overlaps until it's clear.
    Things are boxes, not circles round their longest side: a desk's circle pushed the one typing at it a metre
    away, typing at air (2026-12-23). `skip`: the thing the character is acting on - its stand spot is already
    at that thing's edge, so it never pushes its own user away."""
    p = Vector(spot)
    tall = 1.5 + (0.35 if kinds.get(place_id) == "space" else 0.0)
    obs = []
    for o in plan.get("objects", []):
        if o.get("place") != place_id or o["id"] not in reg or o.get("far") or o.get("inside_of") or \
                o.get("held_by") or o.get("dressing") or o["id"] == skip or o.get("encases"):
            continue                                    # (an ice block or a cage MEANT to hold someone stays round them)
        lo, hi = verbs.bounds(reg[o["id"]], f)          # as it is then (an atmosphere that grew earlier counts)
        if (hi - lo).length > 40 or (hi - lo).length < 1e-3:
            continue
        obs.append((lo, hi))
    m = r_char * 0.75 + 0.06                            # a body's half-width plus a little air, from the box's edge
    for _ in range(5):
        moved = False
        for lo, hi in obs:
            if hi.z < p.z - 0.05 or lo.z > p.z + tall:
                continue
            x0, x1, y0, y1 = lo.x - m, hi.x + m, lo.y - m, hi.y + m
            if not (x0 < p.x < x1 and y0 < p.y < y1):
                continue
            # out across the nearest side (the front side wins a near tie: the open side of the set)
            opts = sorted(((p.x - x0, "x", x0), (x1 - p.x, "x", x1), ((p.y - y0) * 0.85, "y", y0), (y1 - p.y, "y", y1)))
            _, axis, v = opts[0]
            if axis == "x":
                p.x = v
            else:
                p.y = v
            moved = True
        if not moved:
            break
    return p


# Heads follow the story (owner, 2026-12-17: OMNI "is looking down. It should look towards the camera or the object at
# focus"): a character talking to the viewer (waving, presenting, talking, cheering) looks into the lens; otherwise it
# watches the shot's subject (or what it points at); busy with a task, it looks at the task. Turns past ~45 degrees
# bring the body round too. Layered on top of the poses (delta rotations), smoothed, reset on every cut.
JOLTS = {"surprised", "scared", "kick", "punt", "stomp", "crush", "hurl", "toss", "jump", "cheer", "celebrate",
         "fall", "facepalm", "angry", "laugh", "dance", "run_to", "run_away", "chase", "knock", "act"}
ADDRESS = {"wave", "talk", "present", "cheer", "hold_up", "shrug", "celebrate", "glance"}
TASK = {"walk_to", "run_to", "push", "pull", "pick_up", "put_down", "throw", "kick", "stomp", "hurl", "type", "enter", "exit", "sit", "crouch",
        "facepalm", "wipe_sweat", "tired"} | set(verbs.BODY_MOVES)   # any whole-body action: the head and body
# stay with what the body is doing (aim_heads turned a robot running away back toward the camera mid-run)


AT_THING = {"hurl", "toss", "throw_out", "yeet", "stomp", "crush", "pick_up", "carry", "grab", "use", "give", "open",
            "knock", "tap", "sit_on", "climb_on", "get_in", "drink", "eat", "read", "write"}   # actions done AT a thing
STAYS = {"sit_on", "lie_down", "sleep", "get_in", "hide", "climb_on", "sit", "crouch", "type", "use", "read",
         "write", "phone", "smoke"}           # after these it is still busy: no fidgeting over it


REACH_VERBS = {"use", "type", "tap", "press", "read", "write", "open"}


def within_reach(plan, reg):
    """Whatever a character works with its hands starts within its reach - set out that way from the start, never
    slid towards it on camera (owner, 2026-12-24: "the entire table moved... just dont make it that way to begin
    with"). For each use/type/press beat: the keys, buttons or controls must sit within about half an arm of the
    edge the character works from. A thing resting on furniture (a laptop on a deep table) is moved to that edge; a
    thing's own controls part (a desk's keyboard) is moved to its own front. Static, before anything is animated.
    -> how many things were moved"""
    import acts
    moved = 0
    done = set()
    for s in plan.get("sentences", []):
        for b in s.get("beats") or []:
            who, to = b.get("who"), b.get("to")
            if b.get("do") not in REACH_VERBS or who not in reg or not isinstance(to, str) or to not in reg \
                    or to in done or reg[to].get("kind") != "object":
                continue
            te, c = acts.keys_for(reg, reg[to], b), reg[who]
            parts = acts.work_parts(te, b)
            side = acts.work_side(te, b, 1)
            if not parts or side is None:
                continue
            done.add(to)
            reach = max(0.18, rig.arm_length(c) * 0.5)
            pts = [o.matrix_world @ Vector(q) for o in parts for q in o.bound_box]
            pc = sum(pts, Vector()) / len(pts)
            host = verbs.host_of(reg, te)
            base = host if host is not None else te          # the edge it is worked from
            lo, hi = verbs.bounds(base)
            ctr = (lo + hi) / 2
            edge = ctr + side * verbs.half_along(base, side)
            far = (edge - pc).dot(side)                       # how far in from that edge the controls are
            if far <= reach:
                continue
            shift = side * (far - reach * 0.6)
            shift.z = 0
            if host is not None:                              # the thing slides to the edge, staying on it
                tlo, thi = verbs.bounds(te)
                for i in (0, 1):
                    room = (hi[i] - 0.02 - thi[i]) if shift[i] > 0 else (lo[i] + 0.02 - tlo[i])
                    shift[i] = min(shift[i], max(0.0, room)) if shift[i] > 0 else max(shift[i], min(0.0, room))
                r_ = te["root"]
                r_.location += (r_.parent.matrix_world.to_3x3().inverted() @ shift) if r_.parent else shift
            else:                                             # its own controls come to its front
                for o in parts:
                    o.location += (o.parent.matrix_world.to_3x3().inverted() @ shift) if o.parent else shift
            bpy.context.view_layer.update()
            print(f"WITHIN REACH {to}: controls were {far:.2f} m in from the edge, moved {shift.length:.2f} m")
            moved += 1
    return moved


def introduce_late(plan, reg):
    """Things come on set when their line does (owner, 2026-12-24: the iced keyboard and the frozen team stood in the
    office through "I panicked", before the code freeze was even mentioned). A thing first named in a later line of
    its place (a beat on it or the camera on it) is hidden until that line starts - unless something named earlier
    stands on it or in it (the desk the screen sits on is setting). -> how many held back"""
    timing = plan["timing"]["sentences"]
    first, line_of = {}, {}
    for i, s in enumerate(plan["sentences"]):
        named = set((s.get("camera") or {}).get("on") or [])
        for b in s.get("beats") or []:
            for k in ("id", "who", "to", "via"):
                if isinstance(b.get(k), str):
                    named.add(b[k])
        for oid in named:
            first.setdefault(oid, i)
        line_of[i] = s.get("n")
    by_id = {o["id"]: o for o in plan.get("objects", [])}
    for o in plan.get("objects", []):                  # a host is named when what's on it is
        k = first.get(o["id"])
        par = o.get("parent")
        while k is not None and par in by_id:
            if first.get(par) is None or first[par] > k:
                first[par] = k
            par = by_id[par].get("parent")
    place_first = {}
    for i, s in enumerate(plan["sentences"]):
        place_first.setdefault(s.get("place"), i)
    held = 0
    for o in plan.get("objects", []):
        oid = o["id"]
        k = first.get(oid)
        p0 = place_first.get(o.get("place"))
        if oid not in reg or k is None or p0 is None:
            continue
        if line_of.get(k) == line_of.get(p0) or k <= p0:
            continue                                    # named in its place's first line: it's there from the start
        root = reg[oid]["root"]
        on = timing[k]["start"] + 1
        sc0 = tuple(root.scale)
        ad = root.animation_data
        if ad and ad.action and any(fc.data_path == "scale" and any(kp.co.x < on for kp in fc.keyframe_points)
                                    for fc in ad.action.fcurves):
            continue                                    # already animated before then: leave it alone
        root.scale = (0, 0, 0)
        root.keyframe_insert("scale", frame=1)
        root.keyframe_insert("scale", frame=on - 1)
        root.scale = sc0
        root.keyframe_insert("scale", frame=on)
        for fc in root.animation_data.action.fcurves:
            if fc.data_path == "scale":
                for kp in fc.keyframe_points:
                    if kp.co.x <= on:
                        kp.interpolation = "CONSTANT"
        held += 1
    return held


def fidgets(plan, reg, beats, sentences, min_gap=50):
    """Every story character, in every stretch of a shot where it has nothing to do, plays its personality's habits
    (rig.fidget). Never the mascot (it hosts from its corner), never over a held or seated pose."""
    sc = bpy.context.scene
    n = 0
    for c in plan.get("cast", []):
        e = reg.get(c["id"])
        if not e or e.get("mascot") or e.get("kind") != "character" or c.get("frozen"):
            continue
        mine = sorted((b for b in beats if b.get("who") == c["id"] and b.get("do") != "_place"), key=lambda b: b["_f0"])
        keyed = rig.busy_frames(e)
        for sd in sentences:
            a, z = sd["start"] + 1, sd["start"] + sd["frames"]
            sc.frame_set(a)
            if abs(e["root"].matrix_world.translation.x - sd["place_origin"].x) > kit.PLACE_GAP / 2:
                continue
            busy = [(b["_f0"] - 6, b["_f0"] + b.get("_n", 30) + 12, b) for b in mine
                    if b["_f0"] <= z and b["_f0"] + b.get("_n", 30) >= a - 60]
            cur = a
            for b0, b1, b in busy + [(z, z, None)]:
                before = [x for x in mine if x["_f0"] < cur]
                held = before and (before[-1].get("hold") or before[-1]["do"] in STAYS)
                if b0 - cur >= min_gap and not held:
                    n += rig.fidget(e, cur, b0, seed=len(c["id"]) * 31 + a, busy=keyed)
                cur = max(cur, b1)
    return n


def aim_heads(plan, reg, beats, sentences, total, step=4):
    sc = bpy.context.scene
    cam, aim = sc.camera, bpy.data.objects.get("cam.aim")
    if cam is None or aim is None:
        return 0
    keyed = 0
    for c in plan.get("cast", []):
        e = reg.get(c["id"])
        if not e or c.get("frozen") or "headidle" not in " ".join(o.name for o in e["root"].children_recursive):
            continue
        idle = bpy.data.objects.get(f"{c['id']}.headidle")
        head, root = e["joints"]["head"], e["root"]
        mine = [b for b in beats if b.get("who") == c["id"] and b.get("do") != "_place"]
        samples = []                                        # (frame, yaw, pitch, cut)
        for sd in sentences:
            f0, f1 = sd["start"] + 1, sd["start"] + sd["frames"]
            sc.frame_set(f0)
            if abs(root.matrix_world.translation.x - sd["place_origin"].x) > kit.PLACE_GAP / 2:
                continue                                    # not in this place: nobody sees it
            first = True
            for f in list(range(f0, f1 + 1, step)):
                sc.frame_set(f)
                now = [b for b in mine if b["_f0"] - 3 <= f <= b["_f0"] + b.get("_n", 30) + 8]
                if any(b["do"] in TASK for b in now):
                    yaw = pitch = 0.0
                else:
                    mh = head.matrix_world
                    hp = mh.translation + mh.to_3x3() @ Vector((0, 0, 0.2))
                    tgt = None
                    pt = next((b for b in now if b["do"] in ("point_at", "look_at", "tap") and isinstance(b.get("to"), str) and b["to"] in reg
                               and not plan.get("still_camera")), None)
                    if pt:
                        lo, hi = verbs.bounds(reg[pt["to"]], f)
                        tgt = (lo + hi) / 2
                    elif any(b["do"] in ADDRESS for b in now) or (aim.matrix_world.translation - hp).length < 1.3 \
                            or plan.get("still_camera"):           # a thumbnail: eyes on the viewer
                        tgt = cam.matrix_world.translation
                    else:
                        tgt = aim.matrix_world.translation
                    d = mh.to_3x3().inverted_safe() @ (tgt - hp)
                    yaw = math.atan2(d.x, -d.y)
                    pitch = -math.atan2(d.z, max(1e-4, math.hypot(d.x, d.y)))
                    yaw = max(-math.radians(110), min(math.radians(110), yaw))
                    pitch = max(-math.radians(35), min(math.radians(35), pitch))
                samples.append((f, yaw, pitch, first))
                first = False
        if not samples:
            continue
        sy = sp = 0.0
        for f, yaw, pitch, cut in samples:
            if cut:
                sy, sp = yaw, pitch
                for ob in (idle, root):                     # hold the old look up to the cut, then jump
                    ob.keyframe_insert("delta_rotation_euler", frame=max(1, f - 1))
            else:
                sy, sp = sy + (yaw - sy) * 0.45, sp + (pitch - sp) * 0.45
            body = math.copysign(max(0.0, abs(sy) - math.radians(45)), sy)
            idle.delta_rotation_euler = (sp, 0, sy - body)
            idle.keyframe_insert("delta_rotation_euler", frame=f)
            root.delta_rotation_euler = (0, 0, body)
            root.keyframe_insert("delta_rotation_euler", frame=f)
            keyed += 1
    return keyed


def mascot_space(plan, reg, sentences):
    """OMNI follows the place it's in: in space its helmet and thruster pack are on and it floats with a slow bob;
    on the ground they're off and it stands. -> how many sentences it spends in space."""
    kinds = {p["id"]: p.get("kind") for p in plan.get("places", [])}
    n = 0
    for c in plan.get("cast", []):
        e = reg.get(c["id"])
        if not e or not e.get("mascot"):
            continue
        root, cur, before = e["root"], c.get("place"), None
        for sd, s in zip(sentences, plan["sentences"]):
            if c["id"] in (s.get("positions") or {}):
                cur = s.get("place")
            space = kinds.get(cur) == "space"
            n += space
            f0, f1 = sd["start"] + 1, sd["start"] + sd["frames"]
            for g in e["spacegear"]:
                rig.show_at(g, f0, space)
            if before is not None:                      # hold the last look up to the cut
                root.delta_location = (0, 0, before)
                root.keyframe_insert("delta_location", index=2, frame=max(1, sd["start"]))
            for f in range(f0, f1 + 1, 12):
                z = 0.3 + 0.05 * math.sin(f / 9) if space else 0.0
                root.delta_location = (0, 0, z)
                root.keyframe_insert("delta_location", index=2, frame=f)
                before = z
    return n


def _clear_from(root, f0) -> int:
    """Removes a character root's location/rotation keys from frame f0 on (see the placement at a cut). -> how many"""
    ad = root.animation_data
    if not ad or not ad.action:
        return 0
    n = 0
    for fc in ad.action.fcurves:
        if fc.data_path in ("location", "rotation_euler"):
            for k in reversed(list(fc.keyframe_points)):
                if k.co[0] >= f0 - 0.5:
                    fc.keyframe_points.remove(k)
                    n += 1
            fc.update()
    return n


def hide_offstage(sentences, cast_roots, gap):
    """Only the place on screen is rendered: other places' lights, shadows and props are switched off, so a frame
    costs what its own place costs. Characters (they travel between places) always stay."""
    sc = bpy.context.scene
    keep = set()
    for r in cast_roots:
        keep |= {r, *r.children_recursive}
    keep |= {o for o in sc.objects if o.get("is_label")}
    keep |= {c for o in list(keep) for c in getattr(o, "children_recursive", [])}
    # the place switches on the very frame the camera cuts (a sentence's shot starts at start + 1, camera.py): one
    # frame earlier, the camera still stood in the old place and saw the new place's giant Earth from afar (a flash
    # of an empty globe between two shots, owner 2026-12-17)
    on = [(sd["start"] + 1, round(sd["place_origin"].x / gap)) for sd in sentences]
    for o in sc.objects:
        if o in keep or o.type == "CAMERA" or o.name.startswith("cam") or o.get("never_render"):
            continue
        place = round(o.matrix_world.translation.x / gap)
        prev = None
        for start, pl in on:
            vis = pl == place
            if vis != prev:
                o.hide_render = not vis
                o.keyframe_insert("hide_render", frame=max(1, start))
                prev = vis
    return len(on)


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    plan_path, out = args[0], args[1]
    flags = [a for a in args[2:] if a == "--build-only"]
    rest = [a for a in args[2:] if a != "--build-only"]
    opt = {rest[i].lstrip("-"): rest[i + 1] for i in range(0, len(rest) - 1, 2)}
    args = args + [f.lstrip("-") for f in flags]
    plan = json.load(open(plan_path, encoding="utf-8"))
    tm = plan["timing"]
    fps, total = tm.get("fps", 30), int(tm["total_frames"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, total
    w_, h_ = (int(v) for v in opt.get("size", "1080x1920").split("x"))
    kit.look(sc, width=w_, height=h_, percent=int(opt.get("percent", 100)), samples=int(opt.get("samples", 24)),
             fast=opt.get("quality") == "fast")
    w = bpy.data.worlds.new("world")
    sc.world, w.use_nodes = w, True
    bg = w.node_tree.nodes["Background"]

    _t("places")
    for p, fp in ((p, _footprints(plan).get(p["id"], [])) for p in plan.get("places", [])):
        p["_avoid"] = fp
        p["_story"] = " ".join(o["id"] for o in plan.get("objects", []) if o.get("place") == p["id"])   # rooms.furnish
        p["_globe"] = any(o.get("place") == p["id"] and GLOBE.search(f"{o['id']} {o.get('search', '')}")
                          for o in plan.get("objects", []))
    places = {}
    for i, p in enumerate(plan.get("places", [])):
        places[p["id"]] = kit.build_place(p, i)
    # real backgrounds (hdri.py): each open place's panorama is the sky while its sentences are on (owner, 2026-12-19)
    nt = w.node_tree
    sky_socket, hdri_mix = bg.inputs[0], {}
    for p in plan.get("places", []):
        if not p.get("_hdri"):
            continue
        try:
            env = nt.nodes.new("ShaderNodeTexEnvironment")
            env.image = kit.hdri_image(p["hdri"]["path"])
        except Exception as exc:                         # an unreadable file: that place keeps its sky colour
            print(f"hdri failed for {p['id']}: {exc}")
            continue
        mix = nt.nodes.new("ShaderNodeMixRGB")
        mix.inputs[0].default_value = 0.0
        src = sky_socket.links[0].from_socket if sky_socket.is_linked else None
        if src is None:
            rgbn = nt.nodes.new("ShaderNodeRGB")            # the plain sky colour, keyframed per sentence below
            rgbn.outputs[0].default_value = (0.04, 0.05, 0.1, 1)
            src = rgbn.outputs[0]
            plain_sky = rgbn.outputs[0]
        nt.links.new(src, mix.inputs[1])
        nt.links.new(env.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], sky_socket)
        hdri_mix[p["id"]] = mix
    if hdri_mix:
        sky_socket = plain_sky                              # the sky colour is keyed on the first node of the chain
    first_place = next(iter(places.values()), Vector())
    reg = {}
    for o in plan.get("objects", []):
        kit.build_object(o, places.get(o.get("place"), first_place), reg)
    for o in plan.get("objects", []):                 # parents after all exist: positions become relative
        if o.get("parent") in reg and o["parent"] != o["id"]:
            r = reg[o["id"]]["root"]
            r.parent = reg[o["parent"]]["root"]
            r.location = Vector((list(o.get("at", [0, 0, 0])) + [0, 0, 0])[:3])
    for c in plan.get("cast", []):
        rig.build(c, places.get(c.get("place"), first_place), reg)
        reg[c["id"]]["personality"] = c.get("personality")        # how it walks and reacts (rig.PERSONA)
        if c.get("frozen"):                                         # frozen still: not even breathing
            br = bpy.data.objects.get(f"{c['id']}.breath")
            if br is not None:
                br.driver_remove("scale", 2)
    for o in plan.get("objects", []):                 # things held in a hand go wherever that hand goes
        grip = bpy.data.objects.get(f"{o.get('held_by')}.gripA")
        if grip and o["id"] in reg:
            r = reg[o["id"]]["root"]
            r.parent, r.location = grip, (0, 0, 0)
            o["float"] = True
    bpy.context.view_layer.update()
    print("INSIDE", put_inside(plan, reg))
    print("SCENERY", share_scenery(plan, reg))
    print("FAR", push_far(plan, reg, places))
    kinds = {p["id"]: p.get("kind") for p in plan.get("places", [])}
    for o in plan.get("objects", []):                 # standing things stand on the floor (not floating by accident)
        if o.get("parent") in reg or o.get("float") or kinds.get(o.get("place")) == "space":
            continue                                   # in orbit nothing rests on a floor
        e = reg[o["id"]]
        lo, hi = verbs.bounds(e)
        floor = places.get(o.get("place"), first_place).z
        if -0.8 < lo.z - floor < 0.8 and abs(lo.z - floor) > 0.005:
            e["root"].location.z -= lo.z - floor

    ground_on_parents(plan, reg)
    print("SEPARATED", separate(plan, reg))
    kinds_all = {p["id"]: p.get("kind") for p in plan.get("places", [])}
    for c in plan.get("cast", []):                   # where each character starts is clear of things too
        if c["id"] in reg and c.get("place") in places:
            r = reg[c["id"]]["root"]
            r.location = clear_spot(r.location, c["place"], plan, reg, kinds_all)
    try:
        print("WITHIN REACH", within_reach(plan, reg))
    except Exception:
        traceback.print_exc()
    _t("objects+cast built")
    # schedule: every beat at its moment in its sentence
    beats = []
    sentences = []
    for si, s in enumerate(plan["sentences"]):
        t = tm["sentences"][si]
        start, frames = int(t["start"]), int(t["frames"])
        origin = places.get(s.get("place"), first_place)
        actors = []
        for b in s.get("beats", []):
            who = b.get("who") or b.get("id")
            if who not in reg:
                continue
            actors.append(who)
            at = min(max(float(b.get("at", 0)), 0.0), 0.95)
            dur = float(b.get("dur") or DEFAULT_DUR.get(b.get("do"), .8))
            f0 = start + 1 + round(at * frames)
            n = max(6, round(dur * fps))
            if b.get("do") in CONTINUOUS and (b.get("hold") or (b.get("dur") is None and b.get("do") != "spin")):
                n = max(6, start + frames - f0)          # keeps going for the rest of the sentence
            elif f0 + n > start + frames:                # starts early enough to finish while its sentence is on
                n = min(n, frames - 2)
                f0 = max(start + 1, start + frames - n)
            # a shot opens on a cut when it changes place or its camera cuts (a line's next shot, 2026-12-22)
            cut_in = si == 0 or s.get("place") != plan["sentences"][si - 1].get("place") or \
                bool((s.get("camera") or {}).get("cut"))
            # how long a "hold" lasts: through the NEXT narration line, never into the rest of the film (the
            # hijacked robot still had SEND CARD on its face in the ending, 2026-12-24)
            n_line = s.get("n")
            nxt = [k for k, s2 in enumerate(plan["sentences"]) if isinstance(n_line, int) and s2.get("n") == n_line + 1]
            last = nxt[-1] if nxt else si
            hold_end = plan["timing"]["sentences"][last]["start"] + plan["timing"]["sentences"][last]["frames"]
            beats.append({**b, "_hold_end": hold_end, "_f0": f0, "_n": n, "_si": si, "_pl": s.get("place"), "_origin": tuple(origin), "_end": start + frames,
                          "_cam_side": (s.get("camera") or {}).get("side"),
                          "_kind": kinds.get(s.get("place")),
                          "_at_cut": cut_in and at <= 0.02})
        sentences.append({"start": start, "frames": frames, "place_origin": origin, "camera": s.get("camera"),
                          "actors": actors, "place": s.get("place"), "room": kit.ROOM_DIMS.get(s.get("place")),
                          "kind": next((p.get("kind") for p in plan.get("places", []) if p["id"] == s.get("place")), ""),
                          "accent": next((p.get("accent") for p in plan.get("places", []) if p["id"] == s.get("place")), None),
                          "n": s.get("n")})
        for pid, mix in hdri_mix.items():                  # this place's panorama on, the others off
            mix.inputs[0].default_value = 1.0 if s.get("place") == pid else 0.0
            mix.inputs[0].keyframe_insert("default_value", frame=start + 1)
        sky_socket.default_value = (*kit.rgb(next(("#010208" if p.get("kind") == "space" else p.get("sky", "#0b1020")
                                                     for p in plan.get("places", [])
                                                     if p["id"] == s.get("place")), "#0b1020")), 1)
        sky_socket.keyframe_insert("default_value", frame=start + 1)
    for fc in (w.node_tree.animation_data.action.fcurves if w.node_tree.animation_data else []):
        for kp in fc.keyframe_points:
            kp.interpolation = "CONSTANT"
    beats.sort(key=lambda b: b["_f0"])

    # where characters start each sentence: done in time order with the beats (see _place), so a move always
    # starts from where the character really is at that moment
    for c in plan.get("cast", []):
        e = reg[c["id"]]
        rig.pose(e, "idle", 1)
        rig.face(e, "normal", 1)
        for si, s in enumerate(plan["sentences"]):
            spot = (s.get("positions") or {}).get(c["id"])
            if spot and s.get("place") in places:
                at = places[s["place"]] + Vector((float(spot[0]), float(spot[1]), 0))
                beats.append({"who": c["id"], "do": "_place", "_f0": sentences[si]["start"] + 1, "_n": 1, "_order": -1,
                              "_spot": tuple(at), "_place_id": s["place"],
                              "_cut": s.get("place") != (plan["sentences"][si - 1].get("place") if si else None)
                              or bool((s.get("camera") or {}).get("cut"))})
    verbs.CUTS.clear()
    verbs.CUTS.update(sd["start"] + 1 for sd in sentences)
    # already in place when the shot begins (2026-12-23: the robot stood by the desk at the cut, then slid to the
    # server in 6 frames - "teleporting"): a shot that opens with an action on a thing puts the character at that
    # thing on the cut. Only on a cut, never mid-shot (there it walks).
    placed = {(b["who"], b["_f0"]) for b in beats if b["do"] == "_place"}
    for si, s in enumerate(plan["sentences"]):
        start = sentences[si]["start"] + 1
        cut = si == 0 or s.get("place") != plan["sentences"][si - 1].get("place") or bool((s.get("camera") or {}).get("cut"))
        if not cut:
            continue
        for b in beats:
            if b.get("_si") != si or b["do"] not in AT_THING or not isinstance(b.get("to"), str) or b["to"] not in reg \
                    or b.get("who") not in reg or b["_f0"] - start > 12:
                continue
            if (b["who"], start) not in placed and s.get("place") in places:
                beats.append({"who": b["who"], "do": "_place", "_f0": start, "_n": 1, "_order": -1, "_spot": None,
                              "_place_id": s["place"], "_cut": True})
                placed.add((b["who"], start))
            for p in beats:
                if p["do"] == "_place" and p["who"] == b["who"] and p["_f0"] == start:
                    p["_at_thing"] = b["to"]
                    p["_at_beat"] = b
    beats.sort(key=lambda b: (b["_f0"], b.get("_order", 0)))

    try:
        print("FITTED", fit_to_users(beats, reg))
    except Exception:
        traceback.print_exc()
    # things that arrive later are hidden until they do
    for o in plan.get("objects", []):
        if o["id"] in reg:
            reg[o["id"]]["place"] = o.get("place")
    opening = {}
    for si, s in enumerate(plan["sentences"]):
        opening.setdefault(s.get("place"), si)

    def used_before(oid, si):
        """Shown or named by an earlier sentence (a camera subject): then it is meant to be seen already."""
        return any(oid in ((plan["sentences"][k].get("camera") or {}).get("on") or []) for k in range(si))
    first = {}
    for b in beats:
        if b["do"] != "_place":
            first.setdefault(b.get("id") or b.get("who"), b)
    for i, b in first.items():
        if reg[i]["kind"] == "object" and b["do"] in verbs.ENTRY and b["do"] != "fade_in":
            root = reg[i]["root"]
            full = root.scale.copy() if root.scale.length > 0.01 else Vector((1, 1, 1))
            verbs.key(root, "scale", 1, (0, 0, 0))
            verbs.key(root, "scale", b["_f0"] - 1, (0, 0, 0))
            verbs.key(root, "scale", b["_f0"], full)     # every entrance ends with the thing really there
            root.scale = full
        elif reg[i]["kind"] == "object" and b["do"] == "fade_in":
            verbs.alpha(reg[i], [(1, 0.0)])
        elif reg[i]["kind"] == "object" and b.get("_si", 0) > opening.get(reg[i].get("place"), 0) \
                and not used_before(i, b.get("_si", 0)):
            # it first acts in a later sentence of its place: it isn't hanging around in the shots before that, and
            # it is simply there from the first frame of its sentence (that sentence opens on a cut), never popping in
            # while the previous shot is still on screen
            root = reg[i]["root"]
            full = root.scale.copy() if root.scale.length > 0.01 else Vector((1, 1, 1))
            at = sentences[b["_si"]]["start"] + 1
            verbs.key(root, "scale", 1, (0, 0, 0))
            verbs.key(root, "scale", at - 1, (0, 0, 0))
            verbs.key(root, "scale", at, full)
            root.scale = full
            for fc in (root.animation_data.action.fcurves if root.animation_data and root.animation_data.action else []):
                for kp in fc.keyframe_points:
                    if fc.data_path == "scale" and abs(kp.co.x - (at - 1)) < 0.5:
                        kp.interpolation = "CONSTANT"

    _t("beats scheduled")
    PLACE_FLOOR.clear()
    PLACE_FLOOR.update({p["id"]: floor_sound(p) for p in plan.get("places", []) if p.get("id")})
    cues, shakes, carry = [], [], []
    for b in beats:
        try:
            if b["do"] == "_place":
                ch = reg[b["who"]]
                if b.get("_at_thing") in reg:            # straight to the thing its first action is on
                    root = ch["root"]
                    keep = root.location.copy()
                    if b.get("_spot") is not None:       # approached from the side the script put it on
                        root.location = Vector(b["_spot"])
                    bpy.context.view_layer.update()
                    first = b.get("_at_beat") or {}
                    side, gap = None, None
                    if first.get("do") == "use":           # worked by hand: on its button's side, within reach
                        import acts
                        side, gap = acts.work_side(reg[b["_at_thing"]], first, b["_f0"]), 0.05
                    at = verbs._stand_spot(reg, ch, reg[b["_at_thing"]], b["_f0"], side, gap=gap)
                    root.location = keep
                    bpy.context.view_layer.update()
                    b["_spot"] = (at.x, at.y, keep.z)
                if b.get("_spot") is None:
                    continue
                spot = clear_spot(Vector(b["_spot"]), b["_place_id"], plan, reg, kinds_all, f=b["_f0"],
                                  skip=b.get("_at_thing"))
                if b.get("_at_thing"):
                    print(f"PLACED {b['who']} at {b['_at_thing']} f{b['_f0']}: spot "
                          f"{tuple(round(v, 2) for v in b['_spot'][:2])} -> {tuple(round(v, 2) for v in spot[:2])}")
                if b["_cut"]:
                    # an action from the shot before (a run_away, a walk) that runs past this cut kept its last
                    # keys and snapped the character back where it ran off, 5 frames into the new shot - the man
                    # placed in the court was yanked back to the cafe and the shot filmed empty air (2026-12-25).
                    # Beats are keyed in time order, so any key on its root from this frame on is such a leftover.
                    left = _clear_from(ch["root"], b["_f0"])
                    if left:
                        print(f"CLEARED {b['who']} f{b['_f0']}: {left} key(s) left over from before the cut")
                verbs.place_character(ch, b["_f0"], spot, b["_cut"], reg, b["who"],
                                      skip=[b["_at_thing"]] if b.get("_at_thing") else None)
                if b.get("_at_thing") and b["_cut"]:
                    # already facing the thing it's there to work: turning on the spot swept the coat's corners
                    # through the desk edge in the shot's first frames (2026-12-24)
                    tc = verbs.center(reg[b["_at_thing"]], b["_f0"])
                    yaw = math.degrees(math.atan2(tc.x - spot.x, -(tc.y - spot.y)))
                    rt = ch["root"]
                    rt.keyframe_insert("rotation_euler", frame=max(1, b["_f0"] - 1))
                    rt.rotation_euler.z = math.radians(yaw)
                    rt.keyframe_insert("rotation_euler", frame=b["_f0"])
                    for fc in rt.animation_data.action.fcurves:
                        if fc.data_path == "rotation_euler":
                            for kp in fc.keyframe_points:
                                if abs(kp.co.x - (b["_f0"] - 1)) < 0.5:
                                    kp.interpolation = "CONSTANT"
            elif b.get("who") in reg and reg[b["who"]]["kind"] == "character":
                ch = reg[b["who"]]
                busy = ch.get("_busy_until")
                if busy is not None and busy >= b["_f0"] and b["do"] not in LIGHT and busy - b["_f0"] <= 45:
                    # one thing at a time: it waits until its last action is done (2026-12-23: the bot raised the
                    # card while the hand-over was still going on, its hand went into the owner's face)
                    b["_f0"] = busy + 1
                if ch.get("_last_end") is not None and ch["_last_end"] <= b["_f0"] + 2:
                    rig.cut_after(ch, b["_f0"])        # the last action's leftovers never run into this one
                b["_cues"] = sound_cues(verbs.character_verb(reg, b, b["_f0"], b["_n"], carry), b, reg)
                ch["_last_end"] = max(ch.get("_last_end") or 0, b["_f0"] + b["_n"]) if ch.get("_last_end") is not None \
                    and ch["_last_end"] > b["_f0"] + 2 else b["_f0"] + b["_n"]
                real = ch.pop("_act_end", None)            # an action that ran longer than planned (walked up, stepped
                if real is not None:                       # closer, then pressed): its keys are never wiped early
                    ch["_last_end"] = max(ch["_last_end"], real)
                    ch["_busy_until"] = max(ch.get("_busy_until") or 0, real)
                if b["do"] not in LIGHT:
                    ch["_busy_until"] = max(ch.get("_busy_until") or 0, b["_f0"] + min(b["_n"], 40))
                cues += b["_cues"]
            elif b.get("id") in reg:
                b["_cues"] = sound_cues(verbs.object_verb(reg, b, b["_f0"], b["_n"], b["_origin"]), b, reg)
                cues += b["_cues"]
            if b.get("_shake"):
                shakes.append(b["_shake"])
            elif b.get("do") in timewarp.HITS:        # every hard hit shakes the lens, harder the harder it hits
                hit = next((f for f, c in (b.get("_cues") or []) if c.get("kind") in timewarp.HIT_SOUNDS), None)
                if hit is not None:
                    shakes.append((hit, 0.2 + 0.5 * float(b.get("energy", 0.6))))
        except Exception:
            print("BEAT FAILED", json.dumps({k: v for k, v in b.items() if not k.startswith("_")}))
            traceback.print_exc()
    _t("beats keyed")
    print("INTRODUCED LATE", introduce_late(plan, reg))
    jolts = 0                                 # cartoon follow-through: antennas whip after every jolt
    for b in beats:
        c = reg.get(b.get("who"))
        if c and c.get("kind") == "character" and not c.get("mascot") and b.get("do") in JOLTS:
            hit = next((f for f, q in (b.get("_cues") or []) if q.get("kind") in timewarp.HIT_SOUNDS), None)
            try:
                jolts += rig.jiggle(c, hit or b["_f0"] + 4, 0.6 + 0.6 * float(b.get("energy", 0.6)), seed=len(b["who"]))
            except Exception:
                traceback.print_exc()
    print("JIGGLES", jolts)
    try:                                       # waiting habits never break a film
        print("FIDGETS", fidgets(plan, reg, beats, sentences))
    except Exception:
        print("FIDGETS FAILED")
        traceback.print_exc()
    print("MASCOT IN SPACE", mascot_space(plan, reg, sentences))
    print("RETIRED", retire_spent(plan, reg, beats, sentences))
    # while a character holds something, its arms are busy only when it does something with them on purpose
    FREE_ARMS = {"walk_to", "run_to", "go_to", "enter", "exit", "follow", "chase", "run_away", "turn", "face", "look",
                 "nod", "shake_head", "glance", "emote", "_place", "stream", "glow",
                 "give", "pick_up", "carry", "grab"}    # these mark their own exact arm moments (or the carry waits)
    for b in beats:
        c = reg.get(b.get("who"))
        if c and c.get("kind") == "character" and b.get("do") not in FREE_ARMS:
            c.setdefault("_arms_busy", []).append((b["_f0"], b["_f0"] + b.get("_n", 30), b.get("do")))
    verbs.resolve_carries(carry, total, reg)
    print("QUAT SIGNS FLIPPED", rig.fix_quat_signs(reg))
    _t("carries done")
    extras = crowd.build(plan, places, reg, first_place)       # background characters, after the story's beats
    try:                                                     # background life never breaks a film
        spans = {pid: crowd._ranges(plan, plan["timing"], pid) for pid in places}
        print("TRAFFIC", life.traffic(plan, places, spans))
        events = []
        for b in beats:                                      # the story's big moments: the crowd around reacts
            if b.get("do") in life.BIG and "_si" in b:
                what = b.get("to") if isinstance(b.get("to"), str) and b.get("to") in reg else (b.get("id") or b.get("who"))
                if what in reg:
                    pl = places.get(plan["sentences"][b["_si"]].get("place"), first_place)
                    events.append((b["_f0"] + 8, pl.x, verbs.center(reg[what], b["_f0"] + 8), b["do"]))
        print("CROWD REACTIONS", life.react(reg, extras, events))
    except Exception:
        print("BACKGROUND LIFE FAILED")
        traceback.print_exc()
    print("QUAT SIGNS FLIPPED (extras)", rig.fix_quat_signs(reg))
    try:
        print("CLEAR OF FURNITURE", clear_of_furniture(reg))
    except Exception:
        traceback.print_exc()
    for i, cid in enumerate([c["id"] for c in plan.get("cast", []) if not c.get("frozen")] + extras):
        rig.blinks(reg[cid], total, seed=i)
    for cid in [c["id"] for c in plan.get("cast", [])]:      # while a face SHOWS something the eyes stay off,
        for a_, z_ in reg[cid].get("_face_windows", []):       # whatever blinks or expressions keyed there since
            for e_ in reg[cid].get("eyes", []):
                ad = e_.animation_data
                for fc in (ad.action.fcurves if ad and ad.action else []):
                    if fc.data_path == "scale":
                        for kp in [k for k in fc.keyframe_points if a_ < k.co.x < z_]:
                            fc.keyframe_points.remove(kp)
                e_.scale = (0, 0, 0)
                e_.keyframe_insert("scale", frame=a_)
                e_.keyframe_insert("scale", frame=z_ - 1)
    _t("extras done")
    for si, sd in enumerate(sentences):
        sd["beats"] = [b for b in beats if b.get("_si") == si]
    print("UNSTUCK", resolve_overlaps(plan, reg, sentences, [b for b in beats if b["do"] != "_place"], carry, kit.PLACE_GAP))
    _t("overlaps resolved")
    cues += footsteps(plan, reg, sentences)
    moments = []
    try:                                     # slow-mo / freeze on the biggest hits (never breaks a film)
        moments = timewarp.pick(beats, sentences, fps, plan.get("title", ""))
        print("TIME WARPS", timewarp.apply(sc, moments, cues, shakes))
    except Exception:
        print("TIME WARP FAILED")
        traceback.print_exc()
        moments = []
    try:                                     # wakes on the water; targets that pop and score (water.py)
        import water
        wspans = {pid: crowd._ranges(plan, plan["timing"], pid) for pid in places}
        # floating goes on LAST, after every move is keyed: a move that started from where the bob had the boat
        # that frame keyed it lower each time, until a looping boat was under the water (2026-12-24)
        print("FLOATING", water.floaters(plan, reg, places))
        print("WAKES", water.wakes(plan, reg, places, wspans))
        print("PICKUPS POPPED", water.pickups(plan, reg, places, wspans, cues))
    except Exception:
        print("WATER FAILED")
        traceback.print_exc()
    # a counter riding on a thing (a score over a boat, a STEP tag on a robot arm) is framed with it: the tag was
    # cut off at the frame's edge (2026-12-24)
    counters = {o.get("counter") for o in plan.get("objects", []) if o.get("pickup")} | {
        b.get("counter") for b in beats if isinstance(b.get("counter"), str)}
    riders = {o["id"]: o.get("parent") for o in plan.get("objects", []) if o["id"] in counters and o.get("parent")}
    for sd in sentences:
        cam_ = sd.get("camera") or {}
        on = cam_.get("on") or []
        for cid, host in riders.items():
            if host in on and cid not in on and cid in reg:
                cam_["on"] = on = on + [cid]
    camera.shoot(sc, reg, sentences, total, shakes)
    # floating stream digits (0s and 1s) always turn to face the camera: seen from behind, "10" read as "bl"
    # (2026-12-24)
    faced = 0
    for o in sc.objects:
        if o.type == "FONT" and (o.name.startswith(("packet", "popup")) or o.get("face_camera")) \
                and sc.camera is not None:
            con = o.constraints.new("TRACK_TO")
            con.target, con.track_axis, con.up_axis = sc.camera, "TRACK_Z", "UP_Y"
            faced += 1
    print("STREAM DIGITS FACING CAMERA", faced)
    # speech bubbles stay 3D (owner, 2026-12-24: the flat overlay looked like a label and flickered): each turns to
    # the camera and keeps about the same size on screen, whatever the distance (3D ones once grew huge in close-ups)
    bubbles = 0
    for o in sc.objects:
        if o.get("bubble") and sc.camera is not None:
            con = o.constraints.new("TRACK_TO")
            con.target, con.track_axis, con.up_axis = sc.camera, "TRACK_Z", "UP_Y"
            for i in range(3):
                d = o.driver_add("delta_scale", i).driver
                v = d.variables.new()
                v.name, v.type = "dist", "LOC_DIFF"
                v.targets[0].id, v.targets[1].id = o, sc.camera
                d.expression = "min(3.0, max(0.45, dist / 3.2))"
            bubbles += 1
    print("3D BUBBLES", bubbles)
    try:
        print("FREEZE PUNCHES", timewarp.punch(sc, moments))
    except Exception:
        traceback.print_exc()
    music_drops = []
    try:                                     # the camera's and the slow moments' own sounds
        warp_cues, music_drops = timewarp.sounds(moments, fps)
        for f, kind in list(camera.EVENTS) + warp_cues:
            cues.append((f, {"kind": kind, "seed": int(f) * 13 % 100000}))
    except Exception:
        traceback.print_exc()
    fixed = plan.get("still_camera")
    if fixed:            # a posed still (a thumbnail): the camera stands exactly here, relative to the first place
        o0 = places.get(plan["sentences"][0].get("place"), first_place)
        cam, aim = sc.camera, bpy.data.objects.get("cam.aim")
        for ob in (cam, aim, cam.data, cam.parent):
            if ob is not None and ob.animation_data:
                ob.animation_data_clear()
        cam.parent.location = (0, 0, 0)
        cam.location = o0 + Vector(fixed["pos"])
        aim.location = o0 + Vector(fixed["at"])
        cam.data.lens = float(fixed.get("lens", 35))
        cam.data.clip_start = 0.05
        cam.data.dof.aperture_fstop = float(fixed.get("fstop", 8))
        print("STILL CAMERA", tuple(cam.location), tuple(aim.location))
    print("HEADS", aim_heads(plan, reg, beats, sentences, total))
    print("SMOOTHED", refine_curves(sc), "LAYERS", settle_transparency(sc))
    try:                                       # the film's colour grade, from its mood (look.py)
        import look
        print("GRADE", look.grade(sc, look.mood_of(plan)), "EXPOSURE", look.exposure(sc, plan, sentences))
    except Exception:
        traceback.print_exc()
    labels = screen_labels(sc, fps)

    _t("camera done")
    stem = os.path.splitext(out)[0]
    json.dump({"sounds": [[round(f / fps, 3), s] for f, s in sorted(cues, key=lambda c: c[0])], "labels": labels,
               "music_drops": [[round(a, 2), round(z, 2)] for a, z in music_drops]},
              open(stem + ".cues.json", "w"))
    if opt.get("engine") == "cycles":
        kit.cycles(sc, samples=int(opt.get("samples", 24)))
    elif opt.get("bounce"):                  # local EEVEE tests: stand-in for Cycles' bounce light (kit.eevee_bounce)
        print("EEVEE BOUNCE", kit.eevee_bounce(sc, None if opt["bounce"] == "auto" else opt["bounce"]))
    sc.render.image_settings.file_format = "FFMPEG"
    sc.render.ffmpeg.format, sc.render.ffmpeg.codec = "MPEG4", "H264"
    sc.render.ffmpeg.constant_rate_factor = "HIGH"
    sc.render.filepath = out
    _t("saving")
    for oid, e in reg.items():                       # which story thing every object belongs to (cut-out stills)
        for ob in [e["root"], *e["root"].children_recursive, *e.get("parts", [])]:
            ob["actor"] = oid
    merged = 0 if plan.get("cutouts") else merge_static(kit.PLACE_GAP)   # cut-outs need each thing on its own
    print("MERGED", merged, "OUTLINED", kit.outline(list(sc.objects)))
    hide_offstage(sentences, [reg[c["id"]]["root"] for c in plan.get("cast", []) if c["id"] in reg], kit.PLACE_GAP)
    out_fps = int(opt.get("fps", fps))
    if out_fps != fps:                    # e.g. 24: the 30 fps animation is time-remapped, nothing re-timed
        sc.render.fps, sc.render.frame_map_old, sc.render.frame_map_new = out_fps, fps, out_fps
        sc.frame_end = math.ceil(total * out_fps / fps)
    print("FRAMES", sc.frame_end)
    bpy.ops.wm.save_as_mainfile(filepath=stem + ".blend")
    if "build-only" in args:
        print("BUILD DONE (saved only)", len(beats), "beats")
        return
    if "stills" in opt:
        sc.render.image_settings.file_format = "PNG"
        for f in [max(1, round(int(x) * out_fps / fps)) for x in opt["stills"].split(",")]:
            sc.frame_set(f)
            sc.render.filepath = f"{stem}_f{f:04d}.png"
            bpy.ops.render.render(write_still=True)
    else:
        if "frames" in opt:
            a, z = opt["frames"].split("-")
            sc.frame_start, sc.frame_end = int(a), int(z)
        sc.render.image_settings.file_format = "FFMPEG"
        sc.render.ffmpeg.format, sc.render.ffmpeg.codec = "MPEG4", "H264"
        sc.render.ffmpeg.constant_rate_factor = "HIGH"
        sc.render.filepath = out
        bpy.ops.render.render(animation=True)
    print("BUILD DONE", len(beats), "beats")


main()
