"""Background life (owner, 2026-12-22: "busier outdoor places, crowds that react"): traffic on a street's road and
background people who react when something big happens near them. Never part of the story: the camera may cut it
away like any bystander. Runs inside Blender; called by build.py after the story's beats."""
import math
import random

import bpy
from mathutils import Vector

import plan
import rig
from kit import material, shape

SPEED = (6.0, 10.0)                  # m/s
LANE_DIR = {"near": 1, "far": -1}   # near lane drives right, far lane left (as the camera sees it)
RUN = 70.0                           # a car drives this far, from one side of the place out to the other


def _car(name, rnd):
    """A plain car, van or small truck: body, cabin with glass, wheels, lights. -> (root, length)"""
    kind = rnd.choice(["car", "car", "car", "van", "truck"])
    col = rnd.choice(["#dc2626", "#2563eb", "#e5e7eb", "#facc15", "#0f766e", "#111827", "#f97316"])
    L, H = {"car": (2.4, 0.55), "van": (2.8, 1.1), "truck": (3.6, 1.2)}[kind]
    root = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(root)
    parts = [("round_box", (L, 1.05, H), (0, 0, 0.25 + H / 2), col, "plastic")]
    if kind == "car":
        parts += [("round_box", (1.3, 0.98, 0.5), (-0.1, 0, 0.25 + H + 0.24), col, "plastic"),
                  ("round_box", (1.2, 1.0, 0.4), (-0.1, 0, 0.25 + H + 0.24), "#93c5fd", "glass")]
    elif kind == "truck":
        parts += [("round_box", (1.0, 1.05, 0.9), (L / 2 + 0.45, 0, 0.75), col, "plastic"),
                  ("box", (0.05, 0.95, 0.45), (L / 2 + 0.96, 0, 0.95), "#93c5fd", "glass")]
    else:
        parts += [("box", (0.05, 0.95, 0.4), (L / 2 + 0.01, 0, 0.25 + H * 0.7), "#93c5fd", "glass")]
    for x in (-L * 0.32, L * 0.32):
        for y in (-0.5, 0.5):
            parts.append(("cylinder", (0.42, 0.42, 0.22), (x, y, 0.21), "#111827", "rubber"))
    parts += [("box", (0.05, 0.22, 0.1), (L / 2 + (1.0 if kind == "truck" else 0.02), y, 0.55), "#fef3c7", "glow")
              for y in (-0.33, 0.33)]
    parts += [("box", (0.05, 0.22, 0.1), (-L / 2 - 0.02, y, 0.55), "#ef4444", "glow") for y in (-0.33, 0.33)]
    for k, (sh, size, off, c, fin) in enumerate(parts):
        o = shape(sh, size, f"{name}.{k}")
        if sh == "cylinder":
            o.rotation_euler.x = math.pi / 2
        o.location = Vector(off)
        o.data.materials.append(material(f"{name}.{k}", c, fin))
        o.parent = root
    return root, L + (1.0 if kind == "truck" else 0.0)


def traffic(plan_, places, spans):
    """Cars drive along each street's free lanes while that place is on screen, one after another, nose first."""
    made = 0
    for p in plan_.get("places", []):
        lanes = p.get("traffic") or []
        span = spans.get(p["id"])
        if not lanes or not span or p["id"] not in places:
            continue
        o = places[p["id"]]
        a, z = span
        rnd = random.Random("traffic" + p["id"])
        for lane in lanes:
            d = LANE_DIR[lane]
            y = plan.LANES[lane]
            f = a - rnd.randint(0, 60)                    # already under way when the place first shows
            k = 0
            while f < z:
                root, length = _car(f"traffic.{p['id']}.{lane}.{k}", rnd)
                speed = rnd.uniform(*SPEED)
                n = int(RUN / speed * 30)
                start = o + Vector((-d * RUN / 2, y, 0))
                end = o + Vector((d * RUN / 2, y, 0))
                root.rotation_euler.z = 0 if d > 0 else math.pi
                root.location = start
                root.scale = (0, 0, 0)
                root.keyframe_insert("scale", frame=max(1, f - 1))
                root.scale = (1, 1, 1)
                root.keyframe_insert("scale", frame=max(1, f))
                root.keyframe_insert("location", frame=max(1, f))
                root.location = end
                root.keyframe_insert("location", frame=f + n)
                root.keyframe_insert("scale", frame=f + n)
                root.scale = (0, 0, 0)
                root.keyframe_insert("scale", frame=f + n + 1)
                for fc in root.animation_data.action.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "LINEAR" if fc.data_path == "location" else "CONSTANT"
                made += 1
                k += 1
                f += int((length + rnd.uniform(6, 16)) / speed * 30)
    return made


# --- background people react to the story's big moments -------------------------------------------------------------
BIG = {"kick", "stomp", "hurl", "shatter", "collide", "knock_over", "burn", "overheat", "fire", "explode_view", "fall",
       "pop_off"}
REACT_RANGE = 14.0                   # metres: people this close turn and react


def _clear_pose_keys(c, f0, f1):
    for o in list(c["joints"].values()):
        ad = o.animation_data
        for fc in (ad.action.fcurves if ad and ad.action else []):
            # by index, last first: removing one key invalidates Python's handles on the others ("Keyframe not in
            # F-Curve" crashed a whole film build, 2026-12-22)
            for i in reversed([i for i, k in enumerate(fc.keyframe_points) if f0 - 0.5 < k.co.x < f1 + 0.5]):
                fc.keyframe_points.remove(fc.keyframe_points[i], fast=True)
            fc.update()


def react(reg, extras_ids, events):
    """events: [(frame, place origin x, world point)]. Every background person in that place within reach turns to
    it and gasps (or ducks from a fire), then gets on with what it was doing. -> how many reactions."""
    n = 0
    for cid in extras_ids:
        c = reg.get(cid)
        if not c:
            continue
        rnd = random.Random(cid)
        last = -999
        for f, ox, point, verb in sorted(events, key=lambda e: e[0]):
            here = c["root"].matrix_world.translation
            if abs(here.x - ox) > 150 or (here - point).length > REACT_RANGE or f - last < 45:
                continue
            g = f + rnd.randint(2, 7)                      # not all in the same frame: a ripple through the crowd
            _clear_pose_keys(c, g, g + 32)
            bpy.context.scene.frame_set(g)
            rig.hold(c, g)
            yaw = math.degrees(math.atan2(point.x - here.x, -(point.y - here.y)))
            rig.turn(c, g, max(-80, min(80, yaw)), 5)
            name = "scared" if verb in ("burn", "overheat", "fire") else rnd.choice(["surprised", "surprised", "point"])
            rig.pose(c, name, g + 5)
            rig.face(c, "wide", g + 4, back_after=g + 30)
            rig.pose(c, "idle", g + 30, settle=False)
            last = f
            n += 1
    return n
