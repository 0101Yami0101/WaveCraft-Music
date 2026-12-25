"""Everyday story actions for characters (owner, 2026-12-22): "Every action every movement should express what is
meant accurately ... bus arrives > man enters > walks to the last seat > sits down > pulls out a cigarette > lights it
> blows smoke out of the window > meanwhile the bus drives away > cut to home > he gets off > the bus leaves."

Before this, a line could only be acted with walking, pointing, faces and a few big stunts (kick, stomp, hurl), so
lines were "acted" by a robot walking about and pulling faces. These are the ordinary things people (and robots) do
in a story: sit on a chair, get into a car and out again, open a door, use a machine, phone someone, drink, eat,
smoke, light something, hand a thing over, trip and fall, run away, chase, climb onto something, hide, knock, lie
down and sleep, nod, laugh, cry, get angry, read, write, dance. Each is general: it reads sizes and places from the
scene (a seat's height from its seat part or its shape, a vehicle's door side from where the camera is), never from
what a thing "is". Each keys one beat and returns sound cues [(frame, sound)], like verbs.character_verb.

Runs inside Blender (imported by verbs.character_verb)."""
import math

import bpy
from mathutils import Vector

import rig
import verbs as V

# the verbs this module acts (plan.CHARACTER_VERBS lists them for the writers)
ACTS = {"sit_on", "stand_up", "lie_down", "sleep", "get_in", "get_out", "open", "use", "phone", "drink", "eat",
        "smoke", "light", "give", "fall", "run_away", "chase", "climb_on", "hide", "knock", "nod", "shake_head",
        "laugh", "cry", "angry", "read", "write", "dance", "act"}
# the ones that move the whole body (a move takes over from what was still under way: verbs.BODY_MOVES)
MOVES = {"sit_on", "stand_up", "lie_down", "sleep", "get_in", "get_out", "fall", "run_away", "chase", "climb_on",
         "hide", "open", "use", "knock", "give", "act"}

# arm A is the hand that does things (it holds what a character holds: kit puts held things in gripA)
POSES = {
    "reach": {"aF": 82, "aO": 8, "aB": 25, "lean": 8},
    "to_mouth": {"aF": 72, "aO": 14, "aB": 138, "pitch": -4},
    "drink": {"aF": 80, "aO": 10, "aB": 128, "pitch": -24, "lean": -4},
    "phone": {"aF": 34, "aO": 38, "aB": 152, "tilt": 12, "bF": 10, "bO": 12, "bB": 30},
    "cup": {"aF": 74, "aO": 4, "aB": 132, "bF": 74, "bO": 4, "bB": 132, "pitch": 8},
    "smoke_low": {"aF": 38, "aO": 18, "aB": 92},
    "exhale": {"aF": 34, "aO": 18, "aB": 88, "pitch": -12, "tilt": 6},
    "knock": {"aF": 86, "aO": 4, "aB": 62, "lean": 6},
    "knock_hit": {"aF": 92, "aO": 4, "aB": 34, "lean": 8},
    "give": {"aF": 70, "aO": 6, "aB": 18, "bF": 70, "bO": 6, "bB": 18, "lean": 10},
    "read": {"aF": 62, "aO": 6, "aB": 105, "bF": 62, "bO": 6, "bB": 105, "pitch": 18},
    "write": {"aF": 96, "aO": 10, "aB": 42, "pitch": -4, "bF": 14, "bO": 8, "bB": 30},
    "laugh": {"aF": 30, "aO": 30, "aB": 110, "bF": 30, "bO": 30, "bB": 110, "pitch": -16, "lean": -6},
    "cry": {"aF": 70, "aO": 10, "aB": 145, "bF": 70, "bO": 10, "bB": 145, "pitch": 20, "lean": 10},
    "angry": {"aF": 60, "aO": 25, "aB": 120, "bF": 60, "bO": 25, "bB": 120, "lean": 10, "pitch": 6},
    "dance_a": {"aF": 140, "aO": 30, "aB": 40, "bF": 20, "bO": 40, "bB": 90, "tilt": 10, "lAF": 20, "lAB": 30},
    "dance_b": {"aF": 20, "aO": 40, "aB": 90, "bF": 140, "bO": 30, "bB": 40, "tilt": -10, "lBF": 20, "lBB": 30},
    "fallen": {"aF": 160, "aO": 30, "aB": 10, "bF": 160, "bO": 30, "bB": 10, "lAF": -10, "lBF": 10},
    "lying": {"aF": 10, "aO": 20, "aB": 20, "bF": 10, "bO": 20, "bB": 20},
    "climb": {"aF": 120, "aO": 20, "aB": 30, "bF": 120, "bO": 20, "bB": 30, "lAF": 70, "lAB": 90, "lean": 14},
    "hide": {"lAF": 60, "lAB": 100, "lBF": 60, "lBB": 100, "bob": -0.25, "lean": 22, "aF": 60, "aB": 120, "bF": 60,
             "bB": 120, "pitch": 10},
}
SEAT_WORDS = ("seat", "cushion", "bench", "mattress", "saddle", "stool", "top", "bed")
BACK_WORDS = ("back", "backrest", "headboard", "headrest")


def _yaw(d):
    """The turn (rig.turn degrees) that faces flat direction d."""
    return math.degrees(math.atan2(d.x, -d.y))


def _named(te, words):
    return [o for name, objs in (te.get("named") or {}).items() if any(w in name.lower() for w in words) for o in objs]


def _top_of(objs, f):
    return V.bounds({"parts": objs, "root": objs[0]}, f)[1].z if objs else None


def seat_height(te, f):
    """How high one sits on it: its seat (or cushion, mattress...) part's top; else the top of a low thing (a stool,
    a bench, a crate); else about 45% up a tall one (a chair with a back, an armchair)."""
    top = _top_of(_named(te, SEAT_WORDS), f)
    if top is not None:
        return top
    lo, hi = V.bounds(te, f)
    tall = hi.z - lo.z
    return hi.z if tall <= 0.75 else lo.z + min(0.55, tall * 0.45)


def _sitting_hips(c, f, seat_z, foot_z):
    """The root's height so the hips rest on the seat (the sit pose lowers them by its bob)."""
    bob = POSES_SIT["bob"]
    return max(foot_z, seat_z + 0.03 - (c["hip_h"] + bob))


POSES_SIT = dict(rig.POSES["sit"])


def _facing_off(te, f, me):
    """Which way someone sitting on it faces: away from its back part, else towards the camera (-y)."""
    back = _named(te, BACK_WORDS)
    if back:
        bc = V.center({"parts": back, "root": back[0]}, f)
        d = V.center(te, f) - bc
        d = Vector((d.x, d.y, 0))
        if d.length > 0.05:
            return d.normalized()
    return Vector((0, -1, 0))


def _hold_still(c, f0, f1):
    root = c["root"]
    V.key(root, "location", f0)
    V.key(root, "location", f1)


def _scale(root, f, s):
    root.scale = (s, s, s)
    root.keyframe_insert("scale", frame=f)


def _snap(root, path, f):
    """The key before f holds until f: a jump, never a slide (an appearance, a get-in)."""
    ad = root.animation_data
    for fc in (ad.action.fcurves if ad and ad.action else []):
        if fc.data_path == path:
            before = [kp for kp in fc.keyframe_points if kp.co.x < f - 0.5]
            if before:
                max(before, key=lambda kp: kp.co.x).interpolation = "CONSTANT"


def _go_beside(reg, c, b, te, f0, side=None, near=None, look=False, aim=None):
    """Walk up to the thing (round what's in the way) and face it, cheating towards the camera. -> the frame it's
    ready (turned). near: how close to its edge (m) - within arm's reach for working it by hand. look: face it
    properly (working it, handing over) rather than the half-turn that keeps the face to the camera."""
    here = c["root"].location.copy()
    spot = V._stand_spot(reg, c, te, f0, side, gap=near)
    spot.z = here.z
    if (Vector((here.x, here.y, 0)) - Vector((spot.x, spot.y, 0))).length < 0.35:
        arrive = f0                                       # already there (placed on the cut): still face it - it
    else:                                                # faced the camera and worked the thing blind (2026-12-23)
        dest, way = V.route(reg, b["who"], here, spot, f0, skip=[b.get("to")])
        arrive = rig.walk(c, f0, Vector((dest.x, dest.y, here.z)), via=way, face_camera=False)
    if look:
        _face_full(c, arrive, aim if aim is not None else V.center(te, arrive), cheat=1.0 if aim is not None else 0.88)
        return arrive + 7
    V._face_toward(c, arrive, V.center(te, arrive), 0.7)
    return arrive + 4


def _hand_over(reg, c, b, te, f0, end, carry_log, cues):
    """One character hands a thing to another, FACE TO FACE: the giver comes round to the receiver's side (across
    the frame, never from behind it), they turn to each other, the giver holds it out in both hands, the receiver's
    hands meet it there, and it changes hands at that point - nothing flies (2026-12-23: the bot faced us, the
    person came from behind, and the card flew into the bot's hand). Any two characters, their own arm lengths."""
    here, there = c["root"].location.copy(), te["root"].location.copy()
    sgn = 1.0 if here.x >= there.x else -1.0
    ready = _go_beside(reg, c, b, te, f0, side=Vector((sgn, -0.3, 0)), near=0.3, look=True)
    _face_full(te, ready - 9, c["root"].location.copy())  # the receiver turns to the giver as it arrives
    f = ready
    fwd, right = rig.facing(c, f)
    sa = [rig._arm_points(c, s, f, 0)[0] for s in "AB"]
    sb = [rig._arm_points(te, s, f, 0)[0] for s in "AB"]
    g, r = (sa[0] + sa[1]) / 2, (sb[0] + sb[1]) / 2
    m = g.lerp(r, 0.5)
    m.z = min(g.z, r.z) - 0.12                            # between them, a little under the shorter one's shoulders
    out = {}
    mine0 = next((cl for cl in carry_log if cl["who"] is c and cl["to"] is None), None)
    if mine0 is not None:                                  # the hands as far apart as the thing is wide - 9 cm apart,
        ilo, ihi = V.bounds(mine0["item"], f)              # a wide card went through both forearms (2026-12-24)
        iw = max(ihi.x - ilo.x, ihi.y - ilo.y) / 2
    else:
        iw = 0.04
    for who, ch in (("g", c), ("r", te)):
        fw, rt = rig.facing(ch, f)
        other = te if ch is c else c
        # the other one's body and head are in the way, its hands are not: at a hand-over the hands MEET
        o_body = rig.boxes_of(other, f, skip={o for o in other["parts"] if any(w in o.name.split(".", 1)[-1] for w in ARMISH)})
        ln = max(rig.reach(ch, m, f, s, avoid=o_body)[0]["bend"] for s in "AB")
        pose = {"bend": ln, "lean": 0}
        hw = iw + rig.hand_radius(ch, "A") + 0.006
        for s in "AB":
            sh_s, _, _ = rig._arm_points(ch, s, f, 0)
            q = m + rt * (hw if (sh_s - m).dot(rt) > 0 else -hw)     # each hand on its own side's edge
            p, _, _ = rig.reach_clear(ch, q, f, s, avoid=o_body, bend=ln)
            pose.update(p)
        out[who] = pose
    rig.pose(c, out["g"], f + 6)                          # held out...
    hand_at = f + 12
    rig.pose(te, out["r"], hand_at - 1)                   # ...the receiver's hands meet it...
    rig.hold(c, hand_at + 2)
    bpy.context.scene.frame_set(int(hand_at))
    hands = [bpy.data.objects.get(f"{ch['root'].name}.grip{s}") for ch in (c, te) for s in "AB"]
    if all(hands):                                        # both pairs of hands at one point (build log)
        gm = (hands[0].matrix_world.translation + hands[1].matrix_world.translation) / 2
        rm = (hands[2].matrix_world.translation + hands[3].matrix_world.translation) / 2
        print(f"HANDOVER {c['root'].name}->{te['root'].name} hands {(gm - rm).length:.3f} m apart, "
              f"{(gm - m).length:.3f} m from the meeting point")
    mine = next((cl for cl in carry_log if cl["who"] is c and cl["to"] is None), None)
    if mine is not None:                                  # ...and it changes hands there
        mine["to"] = hand_at
        mine["handed"] = True
        carry_log.append({"who": te, "item": mine["item"], "from": hand_at + 1, "to": None, "taken": True})
    c.setdefault("_arms_busy", []).append((f, hand_at + 10, "give"))   # these arm moves are the hand-over itself
    # the receiver's arms are free (and holding it) right after: its own fixed "carry" pose put the card through its
    # forearm for a few frames (2026-12-24); the holding pass draws it in to the chest
    te.setdefault("_arms_busy", []).append((hand_at - 12, hand_at + 1, "give"))
    rig.pose(c, "idle", hand_at + 10)
    # then the giver steps back and both turn back towards us: left face to face at arm's length, the receiver's
    # arms and the card went into the giver (2026-12-23)
    root = c["root"]
    here = root.location.copy()
    back = Vector((here.x - te["root"].location.x, here.y - te["root"].location.y, 0))
    back = back.normalized() if back.length > 1e-3 else Vector((1, 0, 0))
    done = rig.walk(c, hand_at + 12, here + back * 0.4, speed=0.9, face_camera=False)   # real steps, no sliding
    rig.turn(c, done + 1, 0.0, 8)
    rig.turn(te, hand_at + 16, 0.0, 8)
    c["_busy_until"] = max(c.get("_busy_until") or 0, done + 9)        # neither starts anything else until done
    V.CONTACTS.append((c["root"].name, te["root"].name, f - 10, done + 12))   # their hands meet on purpose
    te["_busy_until"] = max(te.get("_busy_until") or 0, hand_at + 24)
    rig.face(te, "happy", hand_at + 3, back_after=hand_at + 30)
    cues.append((hand_at, "swish"))
    return hand_at


def _face_full(c, f, point, frames=6, cheat=0.88):
    """Turn to face a point properly (a little cheat towards the camera, never the back to it): someone working a
    thing or handing something over looks AT it, not at us (2026-12-23)."""
    me = c["root"].location
    dx, dy = point.x - me.x, point.y - me.y
    if math.hypot(dx, dy) < 1e-3:
        return
    yaw = math.degrees(math.atan2(dx, -dy))
    if cheat < 1.0:                                      # a half-turn kept for the camera; working a thing: exactly
        yaw = max(-150.0, min(150.0, yaw)) * cheat       # (cheated, she faced 48 deg off the desk, 2026-12-23)
    rig.turn(c, f, yaw, frames)


def _contact(te, near, words, f, objs=None):
    """Where a hand goes on a thing: the named part (a button, a switch, the keys) if it has one, else the thing's
    top nearest the character - the point on that box closest to `near` (its shoulder)."""
    parts = objs or _parts_named(te, words)
    objs = parts or [o for o in te["parts"] if o.type == "MESH"]
    bpy.context.scene.frame_set(int(f))
    pts = [o.matrix_world @ Vector(q) for o in objs for q in o.bound_box]
    if not pts:
        return V.center(te, f)
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    if not parts:                                        # a desk, a panel: its working top, not its far side
        z = min(hi.z, near.z)
        return Vector((min(max(near.x, lo.x), hi.x), min(max(near.y, lo.y), hi.y), z))
    q = Vector((min(max(near.x, lo.x), hi.x), min(max(near.y, lo.y), hi.y), min(max(near.z, lo.z), hi.z)))
    return q.lerp((lo + hi) / 2, 0.35)                   # on its face, towards its middle


def _step_in_line(c, f, point, frames=6):
    """A small side-step so the working shoulder lines up with the point (a hand lands ON the button, not beside it)."""
    fwd, right = rig.facing(c, f)
    root = c["root"]
    _, side, _ = rig.reach(c, point, f)
    s, _, _ = rig._arm_points(c, side, f, 0)
    off = (point - s).dot(right)
    if abs(off) < 0.03:
        return side
    here = root.location.copy()
    V.key(root, "location", f, here)
    V.key(root, "location", f + frames, here + right * off)
    return side


ARMISH = ("upper", "fore", "hand", "thumb", "cuff", "elbow", "cap", "grip")


def _body_clear_at(c, te, move, f, air=0.02):
    """Would the character's body (arms aside), moved by `move`, stay clear of every part of the thing?"""
    bpy.context.scene.frame_set(int(f))
    objs = [o for o in c["parts"] if o.type == "MESH" and not any(w in o.name.split(".", 1)[-1] for w in ARMISH)]
    pts = [o.matrix_world @ Vector(q) + move for o in objs for q in o.bound_box]
    if not pts:
        return True
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    lo2, hi2 = lo.lerp(hi, 0.12), hi.lerp(lo, 0.12)         # a body is round, not its box
    for blo, bhi in rig.boxes_of(te, f):
        if blo.x - air < hi2.x and lo2.x < bhi.x + air and blo.y - air < hi2.y and lo2.y < bhi.y + air \
                and blo.z - air < hi2.z and lo2.z < bhi.z + air:
            return False
    return True


def _room_ahead(c, te, f):
    """How far the character's front is from the thing's nearest box, straight ahead (m)."""
    fwd, _ = rig.facing(c, f)
    me = c["root"].matrix_world.translation
    front = me + fwd * rig.half_depth(c)
    best = 9.0
    for lo, hi in rig.boxes_of(te, f):
        if hi.z < 0.2:
            continue
        for t in range(0, 60):
            q = front + fwd * (t * 0.01)
            if lo.x <= q.x <= hi.x and lo.y <= q.y <= hi.y:
                best = min(best, t * 0.01)
                break
    return best


def _press_normal(te, buttons, p, c, f):
    """The way a button faces: up if it sits on the thing's top, else out of the side it's on (towards the one
    pressing). The finger comes in along it - from the shoulder at a slant, the fist went through the pillar's top
    edge on its way to a button on top (owner 2026-12-24)."""
    lo, hi = V.bounds(te, f)
    if buttons:
        pts = [o.matrix_world @ Vector(q) for o in buttons for q in o.bound_box]
        btop = max(q.z for q in pts)
    else:
        btop = p.z
    if btop >= hi.z - 0.04:
        return Vector((0, 0, 1))
    mid = (lo + hi) / 2
    v = Vector((p.x - mid.x, p.y - mid.y, 0))
    if v.length < 1e-3:
        fwd, _ = rig.facing(c, f)
        v = -fwd
    return v.normalized()


def _press_at(c, te, f0, end, cues, firm=1, buttons=None):
    """Reach out, PRESS the button or switch with the hand, hold, let go: the real action (owner 2026-12-23: 'it
    should press the button fr not just stand near it and shake his hands')."""
    words = ("button", "switch", "lever", "knob", "handle", "key", "pad", "trigger", "plunger", "valve", "breaker")
    s0, _, _ = rig._arm_points(c, "A", f0, 0)
    p = _contact(te, s0, words, f0, objs=buttons)
    side = _step_in_line(c, f0, p)
    c["_work_arm"] = side
    c["_work_pt"] = tuple(p)
    f = f0 + 7
    n = _press_normal(te, buttons, p, c, f)               # straight in along the button's own face
    if n.z > 0.9:                                          # pressed from above: the fist's underside comes down on it
        p = p + Vector((0, 0, rig.hand_radius(c, side) * 0.85))   # (the tip on it sank the fist into the top)
    avoid = rig.boxes_of(te, f, skip=set(buttons or []))
    root = c["root"]
    for _ in range(3):                                     # can't reach with the arm clear of it: a small shuffle
        hover, _, _ = rig.reach(c, p + n * 0.09, f, side, avoid=avoid, eff="tip")   # closer (never into it), again
        push, _, ok = rig.reach_clear(c, p - n * 0.012, f, side, avoid=avoid, bend=hover["bend"], eff="tip")
        hover, _, _ = rig.reach_clear(c, p + n * 0.09, f, side, avoid=avoid, bend=hover["bend"], eff="tip",
                                      swivel=push["_th"])    # the same elbow for the reach and the press
        if ok:
            break
        fwd, _ = rig.facing(c, f)
        here = root.location.copy()
        stepv = fwd * 0.04
        if not _body_clear_at(c, te, stepv, f):            # only a step that keeps its WHOLE body clear of the thing
            break                                          # (it stepped into the switch box and its sign)
        V.key(root, "location", f, here)
        V.key(root, "location", f + 4, here + stepv)
        f += 5
        n = _press_normal(te, buttons, p, c, f)
    rig.pose(c, hover, f)
    k = f + 7
    presses = 1 + (firm > 1)
    for i in range(presses):
        rig.pose(c, push, k, settle=False)                 # in...
        rig.pose(c, push, k + 4 + 2 * (i == presses - 1), settle=False)     # ...held...
        rig.pose(c, hover, k + 9, settle=False)            # ...and out
        cues.append((k, "click"))
        k += 14
    bpy.context.scene.frame_set(int(f + 7))
    el = c["joints"][f"el{side}"]                        # how close the fingertips really got (build log)
    tip_w = el.matrix_world @ rig.effector(c, side, "tip")
    print(f"PRESS {c['root'].name} fingertips {(tip_w - p).length:.3f} m from the button")
    pressed = buttons or _parts_named(te, words) or te["parts"][-1:]
    _press(pressed, f + 7, k - 4, step=14, depth=0.02)
    V.flash(te, f + 8, peak=1.8, hold=max(10, k - f - 6))
    # the hand comes back up and in towards the body, clear of the thing, before the arm drops: straight down from
    # over the panel, the forearm swept through its top edge (2026-12-24)
    sh_w, _, _ = rig._arm_points(c, side, k, 0)
    fwd_k, _ = rig.facing(c, k)
    lift = Vector((sh_w.x, sh_w.y, 0)) + fwd_k * 0.12 + Vector((0, 0, max(p.z + 0.06, sh_w.z - 0.12)))
    back, _, _ = rig.reach_clear(c, lift, k, side, avoid=avoid, bend=0, eff="tip")
    rig.pose(c, back, k + 2)
    rig.pose(c, "idle", k + 14)                          # back down at a natural pace, not a 3-frame snap
    return k


def _type_at(c, te, f0, end, cues, reg=None):
    """Hands ON the keys, typing - the fingers' hand going down and up in turn, uneven like real typing."""
    words = ("key", "keyboard", "trackpad", "touchpad")
    sa, _, _ = rig._arm_points(c, "A", f0, 0)
    sb, _, _ = rig._arm_points(c, "B", f0, 0)
    mid = (sa + sb) / 2
    # the fist rests ON the keys (its underside), so the forearm rises from them over the desk: aimed at the keys'
    # surface, every arm lay in the desk top (2026-12-24: "half the arm is inside the table")
    p = _contact(te, mid, words, f0) + Vector((0, 0, rig.hand_radius(c, "A") * 0.85 + 0.004))
    c["_work_pt"] = tuple(p)
    f = f0 + 6
    ups, downs = {}, {}
    fwd, right = rig.facing(c, f)
    keys = {side: p + right * ((s - mid).dot(right) * 0.7) for side, s in (("A", sa), ("B", sb))}
    avoid = rig.boxes_of(te, f, skip=set(_parts_named(te, words)))
    lean = max(rig.reach(c, keys[s], f, s, avoid=avoid, eff="tip")[0]["bend"] for s in "AB")
    for side in "AB":                                   # fingertips ON the keys, lifting 2 cm between presses,
        downs[side], _, _ = rig.reach_clear(c, keys[side], f, side, avoid=avoid, bend=lean, eff="tip")   # same elbow
        ups[side], _, _ = rig.reach_clear(c, keys[side] + Vector((0, 0, 0.02)), f, side, avoid=avoid, bend=lean,
                                          eff="tip", swivel=downs[side]["_th"])
    bpy.context.scene.frame_set(int(f))
    # first up to a ready position over the front of the desk, THEN onto the keys: straight from hanging, the
    # forearm rose through the desk's front edge (2026-12-24)
    readys = {}
    for side in "AB":
        s_w, _, _ = rig._arm_points(c, side, f, 0)
        q = Vector((s_w.x, s_w.y, 0)) + fwd * 0.14 + Vector((0, 0, max(p.z + 0.08, s_w.z - 0.1)))
        readys[side], _, _ = rig.reach_clear(c, q, f, side, avoid=avoid, bend=lean, eff="tip")
    rig.pose(c, {**readys["A"], **readys["B"], "bend": lean, "lean": 0}, f - 5, settle=False)
    rig.key_arms(c, {**downs["A"], **downs["B"]}, f)     # build log: how close the fingertips got to the keys
    bpy.context.scene.frame_set(int(f))
    for side in "AB":
        tip_w = c["joints"][f"el{side}"].matrix_world @ rig.effector(c, side, "tip")
        sh = c["joints"][f"sh{side}"].matrix_world.translation
        print(f"TYPE {c['root'].name} {side} f{f} fingertips {(tip_w - keys[side]).length:.3f} m from the keys | "
              f"root {tuple(round(v, 2) for v in c['root'].matrix_world.translation)} faces "
              f"{tuple(round(v, 2) for v in fwd)} shoulder {tuple(round(v, 2) for v in sh)} key "
              f"{tuple(round(v, 2) for v in keys[side])} bend {lean} arm {({k: round(v) for k, v in downs[side].items() if k[0] in 'ab'})}")
    base = {**downs["A"], **downs["B"], "bend": lean, "lean": 0, "pitch": 14}
    rig.pose(c, base, f)
    k, i = f + 4, 0
    while k < max(f + 24, end - 6):
        a_up = i % 2 == 0
        rig.pose(c, {**base, **(ups["A"] if a_up else downs["A"]), **(downs["B"] if a_up else ups["B"]),
                     "bend": lean, "lean": 0, "pitch": 14}, k, settle=False)
        if i % 2:
            cues.append((k, "click"))
        k += 3 + (i * 7) % 3                               # uneven, like real typing
        i += 1
    return f, k


TYPED_ON = ("key", "keyboard", "laptop", "computer", "pc", "terminal", "desk", "tablet", "console", "typewriter")
BY_HAND = ("switch", "lever", "button", "knob", "handle", "valve", "breaker", "trigger", "plunger", "crank")


NOT_BUTTON = ("text", "screen", "display", "monitor", "cable", "wire", "light", "lamp", "webcam", "logo", "sign",
              "leg", "base", "stand", "foot", "wheel", "chip", "hologram", "stripe", "label")


def _buttons(te, b):
    """The part a hand presses: the one the script names ("part"), else one named like a control (button, switch,
    lever...), else one SHAPED like a button - small, round and flat (an APPROVE button named "approve")."""
    if b.get("part"):
        named = _parts_named(te, (str(b["part"]).lower(),))
        if named:
            return named[:1]
    named = _parts_named(te, BY_HAND)
    if named:
        return named[:1]
    out = []
    for o in te["parts"]:
        nm = o.name.split(".", 1)[-1].lower()
        if o.type != "MESH" or any(w in nm for w in NOT_BUTTON):
            continue
        pts = [o.matrix_world @ Vector(q) for q in o.bound_box]
        dx = max(p.x for p in pts) - min(p.x for p in pts)
        dy = max(p.y for p in pts) - min(p.y for p in pts)
        dz = max(p.z for p in pts) - min(p.z for p in pts)
        w, d_ = max(dx, dy), min(dx, dy)
        if 0.05 <= w <= 0.3 and dz <= 0.12 and d_ >= 0.6 * w:
            out.append((w, o))
    return [max(out, key=lambda t: t[0])[1]] if out else []    # the biggest: the one that matters


def keys_for(reg, te, b):
    """What a 'use' actually works with the hands: the thing itself if it has keys or buttons, else the desk or
    table it stands on when that has a keyboard (a monitor is used at its desk's keyboard: with no keys of its own
    the robot was sent to the desk's END, 2026-12-24)."""
    if te is None or work_parts(te, b) or not reg:
        return te
    host = V.host_of(reg, te)
    return host if host is not None and _parts_named(host, ("key", "keyboard")) else te


def work_parts(te, b):
    """The parts a 'use' works: its button/switch when it's pressed, else its keys."""
    if _works_by_hand(te, b):
        return _buttons(te, b)
    return _parts_named(te, ("key", "keyboard", "trackpad", "touchpad"))


def work_side(te, b, f=None):
    """The side to work a thing from: the side its button or keys face (a button on the FRONT of a box is pressed
    from the front - 2026-12-23 the researcher stood at the switch's side with the button facing away). None: any."""
    parts = work_parts(te, b)
    if not parts:
        return None
    bpy.context.scene.frame_set(int(f or bpy.context.scene.frame_current))
    pts = [o.matrix_world @ Vector(q) for o in parts for q in o.bound_box]
    pc = sum(pts, Vector()) / len(pts)
    tc = V.center(te, f)
    v = Vector((pc.x - tc.x, pc.y - tc.y, 0))
    if v.length < 0.05 or v.length < 0.3 * V.half_along(te, v, f):
        # on top, in the middle: from a side with a CLEAR way to it - not from behind the panel's screen, which stood
        # taller than her shoulder between her and the button (2026-12-24). The camera's side first when it's clear.
        others = [o for o in te["parts"] if o.type == "MESH" and o not in parts]
        boxes = []
        for o in others:
            q = [o.matrix_world @ Vector(c_) for c_ in o.bound_box]
            lo = Vector((min(p.x for p in q), min(p.y for p in q), min(p.z for p in q)))
            hi = Vector((max(p.x for p in q), max(p.y for p in q), max(p.z for p in q)))
            if hi.z > pc.z + 0.01:                         # only what stands up above the button can be in the way
                boxes.append((lo, hi))
        if not boxes:
            return None
        R = te["root"].matrix_world.to_3x3()
        sides = []
        for ax in (Vector((0, -1, 0)), Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0))):
            d = R @ ax
            d.z = 0
            if d.length > 1e-3:
                sides.append(d.normalized())
        sides.sort(key=lambda d: d.y)                       # the camera's side (-y) first
        for d in sides:
            start = pc + d * (V.half_along(te, d, f) + 0.25) + Vector((0, 0, 0.12))
            seg = [start.lerp(pc, t / 12) for t in range(1, 12)]
            if not any(lo.x < p.x < hi.x and lo.y < p.y < hi.y and lo.z < p.z < hi.z for p in seg for lo, hi in boxes):
                return d
        return None
    if v.y > 0.25 * v.length:                              # never round the back of it, away from the camera
        v.y = 0.0
        if v.length < 1e-3:
            return None
    # square on to that face: keys near a desk's front-left corner had the robot typing from the desk's END
    # (owner, 2026-12-24) - it stands in front of the face the keys are on
    R = te["root"].matrix_world.to_3x3()
    faces = [d for d in ((R @ ax) for ax in (Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0)), Vector((0, -1, 0))))]
    faces = [Vector((d.x, d.y, 0)).normalized() for d in faces if Vector((d.x, d.y, 0)).length > 1e-3]
    if faces:
        u = v.normalized()
        return max(faces, key=lambda d: d.dot(u))
    return v.normalized()


def _works_by_hand(te, b):
    """Pressed or pulled rather than typed on: a switch, a lever, a button (by name or by shape). Keys win."""
    names = [o.name.split(".", 1)[-1].lower() for o in te["parts"]]
    if any(w in n for n in names for w in ("key", "keyboard", "typewriter")) and not b.get("part"):
        return False
    return bool(_buttons(te, b))


def _loop(c, f0, f1, a, b_, step=8):
    """Alternate two poses from f0 to f1 (laughing, dancing, typing...)."""
    k = 0
    for f in range(f0, max(f0 + 1, f1), step):
        rig.pose(c, a if k % 2 == 0 else b_, f, settle=False)
        k += 1


def _mouth(c, f):
    lo, hi = V.bounds(c, f)
    fwd = c["root"].matrix_world.to_3x3() @ Vector((0, -1, 0))
    fwd.z = 0
    fwd = fwd.normalized() if fwd.length > 1e-3 else Vector((0, -1, 0))
    return Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z + (hi.z - lo.z) * 0.8)) + fwd * 0.16, fwd


def _flame(at, f, frames=14):
    """A small lighter flame: a bright drop that flickers, then goes out."""
    o = V._piece("sphere", (0.035, 0.035, 0.07), "#ffb347", "glow", at, "flame")
    V.principled(o.data.materials[0]).inputs["Emission Strength"].default_value = 16
    V._hidden_until(o, f, f + frames)
    for k in range(0, frames, 3):
        s = 1.0 + 0.25 * math.sin(k * 1.7)
        o.scale = (1.0, 1.0, s)
        o.keyframe_insert("scale", frame=f + k)


def _tears(c, f0, f1):
    """Little blue drops fall from the eyes while it cries."""
    for f in range(f0, f1, 9):
        lo, hi = V.bounds(c, f)
        for side in (-1, 1):
            at = Vector(((lo.x + hi.x) / 2 + side * (hi.x - lo.x) * 0.16, lo.y - 0.02, lo.z + (hi.z - lo.z) * 0.82))
            o = V._piece("sphere", (0.03, 0.03, 0.045), "#7dd3fc", "glow", at, "tear")
            V._hidden_until(o, f, f + 10)
            V.key(o, "location", f, at)
            V.key(o, "location", f + 10, at + Vector((0, -0.02, -0.35)))


GLASS = ("window", "windshield", "windscreen", "glass", "cabin", "cockpit", "canopy")


def _see_inside(te):
    """Can a rider be seen inside it? It has windows (glass parts) and is big enough to sit in."""
    lo, hi = V.bounds(te)
    if hi.z - lo.z < 0.9 or max(hi.x - lo.x, hi.y - lo.y) < 1.6:
        return False
    for o in te["parts"]:
        names = o.name.split(".", 1)[-1].lower()
        fin = [m.get("finish") for m in getattr(o.data, "materials", []) or [] if m]
        if "glass" in fin or any(w in names for w in GLASS):
            return True
    return False


def ride(c, te, f):
    """From frame f the character goes wherever the vehicle goes (it sits in it): a Child Of constraint switched on
    at f, measured against where the vehicle is at f, so nothing jumps. -> the constraint"""
    root = c["root"]
    V._frame(f)
    bpy.context.view_layer.update()
    con = root.constraints.new("CHILD_OF")
    con.name = f"ride.{te['root'].name}.{f}"
    con.target = te["root"]
    con.inverse_matrix = te["root"].matrix_world.inverted_safe()
    for fr, v in ((max(1, f - 1), 0.0), (f, 1.0)):
        con.influence = v
        con.keyframe_insert("influence", frame=fr)
    _snap_constraint(root)
    c["_ride"] = con
    return con


def end_ride(c, f):
    """The rider steps off at frame f: from there its own position counts again."""
    con = c.pop("_ride", None)
    if con is None:
        return
    for fr, v in ((max(1, f - 1), 1.0), (f, 0.0)):
        con.influence = v
        con.keyframe_insert("influence", frame=fr)
    _snap_constraint(c["root"])


def _snap_constraint(root):
    ad = root.animation_data
    for fc in (ad.action.fcurves if ad and ad.action else []):
        if fc.data_path.startswith("constraints["):
            for kp in fc.keyframe_points:
                kp.interpolation = "CONSTANT"


def held(c):
    """The things in its hand (held_by, or picked up and parented to its grip)."""
    grip = f"{c['root'].name}.gripA"
    return [o for o in bpy.data.objects if o.parent is not None and o.parent.name == grip]


def held_parts(c):
    """The visible parts of what it holds (a held thing is an empty with its parts under it)."""
    return [o for r in held(c) for o in [r, *r.children_recursive] if o.type in ("MESH", "CURVE", "FONT")]


def _parts_named(objs_or_entry, words):
    objs = objs_or_entry["parts"] if isinstance(objs_or_entry, dict) else objs_or_entry
    return [o for o in objs if any(w in o.name.split(".", 1)[-1].lower() for w in words)]


def _light_up(objs, f0, f1, peak=4.0):
    """These parts glow from f0 to f1 (a phone screen during a call, a cigarette's tip, a laptop screen in use)."""
    for o in objs:
        for m in [m for m in getattr(o.data, "materials", []) or [] if m and m.node_tree]:
            try:
                p = V.principled(m)
            except StopIteration:
                continue
            s_ = p.inputs["Emission Strength"]
            base = s_.default_value
            for fr, v in ((f0, base), (f0 + 4, max(base, peak)), (f1, max(base, peak)), (f1 + 6, base)):
                s_.default_value = v
                s_.keyframe_insert("default_value", frame=fr)
            s_.default_value = base


def _press(objs, f0, f1, step=5, depth=0.008):
    """Keys and buttons dip while someone types on them."""
    for o in objs:
        z0 = o.location.z
        for k, fr in enumerate(range(f0, f1, step)):
            o.location.z = z0 - (depth if k % 2 == 0 else 0.0)
            o.keyframe_insert("location", index=2, frame=fr)
        o.location.z = z0
        o.keyframe_insert("location", index=2, frame=f1)


def _tilt(objs, f, deg, hold=8):
    """A cup or a bottle tips toward the mouth with the sip, then rights itself."""
    for o in objs:
        r0 = o.rotation_euler.copy()
        o.keyframe_insert("rotation_euler", frame=f)
        o.rotation_euler.x = r0.x + math.radians(deg)
        o.keyframe_insert("rotation_euler", frame=f + 6)
        o.keyframe_insert("rotation_euler", frame=f + 6 + hold)
        o.rotation_euler = r0
        o.keyframe_insert("rotation_euler", frame=f + 12 + hold)


def _squash(objs, f, k=0.9):
    """A cushion gives under someone sitting down."""
    for o in objs:
        s0 = o.scale.copy()
        o.keyframe_insert("scale", frame=f)
        o.scale = (s0.x * 1.03, s0.y * 1.03, s0.z * k)
        o.keyframe_insert("scale", frame=f + 4)
        o.scale = (s0.x, s0.y, s0.z * (1 - (1 - k) * 0.5))
        o.keyframe_insert("scale", frame=f + 10)
        o.scale = s0


def _close_later(pieces, f_open, f_close):
    """A door that swung open (verbs._hinge_open, starting at f_open) swings shut again at f_close: back to the pose
    it had at f_open, before it opened."""
    for o in pieces:
        V._frame(f_open)
        loc, rot = o.location.copy(), o.rotation_euler.copy()
        V._frame(f_close - 8)
        o.keyframe_insert("location", frame=f_close - 8)
        o.keyframe_insert("rotation_euler", frame=f_close - 8)
        o.location, o.rotation_euler = loc, rot
        o.keyframe_insert("location", frame=f_close)
        o.keyframe_insert("rotation_euler", frame=f_close)


ANTICIPATE = ("aF", "bF", "lAF", "lBF", "lean")


def invented(reg, c, b, f0, n, end):
    """LAYER 4 (owner, 2026-12-23): an action the film wrote itself, as timed key poses (plan.act_keys cleaned them).
    Played with cartoon timing: a small wind-up the other way before every big change, an overshoot that settles,
    steps that walk round what's in the way, hops that leave the floor and come back down. -> sound cues"""
    root = c["root"]
    keys = b.get("keys") or []
    cues = []
    rig.hold(c, f0)
    prev = dict(c["pose"])
    yaw = float(c.get("facing") or 0.0)
    f_prev = f0
    for k in keys:
        f = max(f_prev + 2, f0 + round(float(k.get("t", 0)) * n))
        pose = {**rig.IDLE, **(k.get("pose") or {})}
        change = sum(abs(pose.get(x, 0) - prev.get(x, 0)) for x in ANTICIPATE)
        if change > 70 and f - 3 > f_prev:          # wind-up: a touch the other way first
            rig.pose(c, {**prev, **{x: prev.get(x, 0) - 0.15 * (pose.get(x, 0) - prev.get(x, 0)) for x in ANTICIPATE}},
                     f - 3, settle=False)
            cues.append((f, "swish"))
        if k.get("turn"):
            yaw += float(k["turn"])
            rig.turn(c, f_prev, yaw, max(3, f - f_prev))
        mv = k.get("move")
        if mv and (abs(mv[0]) + abs(mv[1])) > 0.05:
            here = root.location.copy()
            r = math.radians(yaw)
            fwd = Vector((math.sin(r), -math.cos(r), 0))
            left = Vector((-fwd.y, fwd.x, 0))          # its own left (facing us, that's our right)
            dest = here + fwd * float(mv[0]) + left * float(mv[1])
            dest, way = V.route(reg, b["who"], here, Vector((dest.x, dest.y, here.z)), f_prev)
            if (dest - Vector((here.x, here.y, 0))).length > 0.6:
                rig.walk(c, f_prev, Vector((dest.x, dest.y, here.z)), via=way, face_camera=False)
            else:                                     # a shuffle: too short for a walk
                V.key(root, "location", f_prev, here)
                V.key(root, "location", f, Vector((dest.x, dest.y, here.z)))
        if k.get("hop"):
            here = root.location.copy()
            V.key(root, "location", f_prev, here)
            V.key(root, "location", (f_prev + f) // 2, here + Vector((0, 0, float(k["hop"]))))
            V.key(root, "location", f, here)
            rig.pose(c, {**pose, "squash": 0.86, "bob": -0.04}, f + 2, settle=False)
            cues.append((f, "thud"))
        rig.pose(c, pose, f, settle=change > 70)       # big changes overshoot and settle
        if k.get("face"):
            rig.face(c, k["face"], f)
        prev, f_prev = pose, f
    if not b.get("hold"):
        rig.pose(c, "idle", max(f_prev + 6, end + 2))
    return cues


def act(reg, c, b, d, f0, n, end, tgt, te, carry_log):
    """Key one everyday action. -> sound cues [(frame, sound)]"""
    if d == "act":
        return invented(reg, c, b, f0, n, end)
    cues = []
    root = c["root"]
    here = root.location.copy()
    rest = c.setdefault("_floor_z", here.z)

    if d in ("sit_on", "stand_up", "lie_down", "sleep") and c.get("_lying") and d != "lie_down":
        V.key(root, "rotation_euler", f0)                           # up from lying first
        root.rotation_euler.x = 0.0
        V.key(root, "rotation_euler", f0 + 8)
        c["_lying"] = False

    if d == "sit_on":
        if te is None:                                             # nowhere given: sits on the floor where it is
            rig.hold(c, f0)
            rig.pose(c, {**POSES_SIT, "bob": -c["hip_h"] * 0.85, "lAF": 80, "lAB": 20, "lBF": 80, "lBB": 20}, f0 + 8)
            return cues
        face = _facing_off(te, f0, c)
        lo, hi = V.bounds(te, f0)
        tc = (lo + hi) / 2
        front = Vector((tc.x, tc.y, here.z)) + face * (V.half_along(te, face, f0) + 0.45)
        dest, way = V.route(reg, b["who"], here, front, f0, skip=[b.get("to")])
        arrive = rig.walk(c, f0, Vector((dest.x, dest.y, here.z)), via=way, face_camera=False)
        rig.turn(c, arrive, _yaw(face), 6)                         # back to the seat
        seat = Vector((tc.x, tc.y, 0)) + face * 0.08               # hips over the seat, legs off its front edge
        z = _sitting_hips(c, arrive, seat_height(te, arrive), rest)
        V.key(root, "location", arrive + 4, Vector((dest.x, dest.y, here.z)))
        rig.pose(c, {**POSES_SIT, "bob": POSES_SIT["bob"]}, arrive + 6)
        V.key(root, "location", arrive + 12, Vector((seat.x, seat.y, z)))
        rig.hold(c, arrive + 14)
        _squash(_named(te, SEAT_WORDS) or te["parts"][:1], arrive + 10)
        c["_seated"] = {"stand": Vector((dest.x, dest.y, here.z))}
        cues.append((arrive + 11, "thud"))
    elif d == "stand_up":
        seated = c.pop("_seated", None)
        rig.hold(c, f0)
        rig.pose(c, {**rig.POSES["crouch"], "lean": 24}, f0 + 5)
        to = seated["stand"] if seated else Vector((here.x, here.y - 0.4, rest))
        V.key(root, "location", f0 + 3, here)
        V.key(root, "location", f0 + 11, Vector((to.x, to.y, rest)))
        rig.pose(c, "idle", f0 + 14)
        rig.turn(c, f0 + 12, 0, 8)
    elif d in ("lie_down", "sleep"):
        if te is not None:
            lo, hi = V.bounds(te, f0)
            long_x = (hi.x - lo.x) >= (hi.y - lo.y)
            top = _top_of(_named(te, ("mattress", "cushion", "seat", "top", "bed")), f0) or hi.z
            # feet at one end of its long side, the body along it; we see it side-on
            if long_x:
                feet = Vector((lo.x + 0.12, (lo.y + hi.y) / 2, top + 0.02))
                yaw = -90.0
            else:
                feet = Vector(((lo.x + hi.x) / 2, lo.y + 0.12, top + 0.02))
                yaw = 0.0
            stand = Vector((feet.x, feet.y, here.z)) + Vector((0, -0.6, 0))
            dest, way = V.route(reg, b["who"], here, stand, f0, skip=[b.get("to")])
            arrive = rig.walk(c, f0, Vector((dest.x, dest.y, here.z)), via=way, face_camera=False)
        else:
            feet, yaw, arrive = Vector((here.x, here.y, rest)), -90.0, f0
        V.key(root, "location", arrive + 2)
        V.key(root, "rotation_euler", arrive + 2)
        rig.pose(c, POSES["lying"], arrive + 8)
        root.location = feet + Vector((0, 0, 0.12))
        V.key(root, "location", arrive + 10)
        root.rotation_euler = (math.radians(-90), 0, math.radians(yaw))
        V.key(root, "rotation_euler", arrive + 10)
        c["_lying"] = True
        if d == "sleep":
            rig.face(c, "closed", arrive + 12)
            for k in range(arrive + 18, end + 30, 28):            # slow breathing, a "z" now and then
                rig.pose(c, {**POSES["lying"], "squash": 1.03}, k, settle=False)
                rig.pose(c, POSES["lying"], k + 14, settle=False)
            lo2, hi2 = V.bounds(c, arrive + 12)
            V.label("Zzz", Vector(((lo2.x + hi2.x) / 2, (lo2.y + hi2.y) / 2, hi2.z + 0.25)), arrive + 16,
                    min(end + 20, b.get("_end", end + 20)), size=0.12, color="#e0f2fe", bg="#1e293b")
        cues.append((arrive + 10, "thud"))
    elif d == "get_in":
        if te is not None:
            door = V._stand_spot(reg, c, te, f0, "front")          # the side we see: its doors face the camera
            door.z = here.z
            dest, way = V.route(reg, b["who"], here, door, f0, skip=[b.get("to")])
            arrive = rig.walk(c, f0, Vector((dest.x, dest.y, here.z)), via=way, face_camera=False)
            inward = V.center(te, arrive) - Vector((dest.x, dest.y, 0))
            inward = Vector((inward.x, inward.y, 0)).normalized() if inward.length > 1e-3 else Vector((0, 1, 0))
            rig.turn(c, arrive, _yaw(inward), 5)
            doors = _named(te, ("door",))
            if doors:
                V._hinge_open(te, doors[:1], arrive, 10, 70.0)
                _close_later(doors[:1], arrive, arrive + 28)       # (its closed pose is the one before it opened)
            rig.pose(c, {**rig.POSES["crouch"], "lean": 28}, arrive + 6)
            V.key(root, "location", arrive + 4, Vector((dest.x, dest.y, here.z)))
            board = arrive + 12
            if _see_inside(te):
                # a seat on the near side, a little toward its nose: we see the rider through the windows and it
                # goes wherever the vehicle goes (a visible driver at the wheel)
                lo, hi = V.bounds(te, board)
                fwd = te["root"].matrix_world.to_3x3() @ V.front_axis(te)
                fwd = Vector((fwd.x, fwd.y, 0)).normalized() if Vector((fwd.x, fwd.y)).length > 1e-3 else Vector((1, 0, 0))
                tc = (lo + hi) / 2
                side = -inward
                seat = Vector((tc.x, tc.y, 0)) + fwd * (V.half_along(te, fwd, board) * 0.25)   # inside, behind glass
                seat.z = lo.z + max(0.12, (hi.z - lo.z) * 0.22)
                V.key(root, "location", board, seat)
                rig.turn(c, board, _yaw(fwd), 3)
                rig.pose(c, {**POSES_SIT, "aF": 70, "aB": 60, "bF": 70, "bB": 60}, board + 2)   # hands on the wheel
                ride(c, te, board)
            else:
                V.key(root, "location", board, Vector((dest.x, dest.y, here.z)) + inward * 0.55)
                _scale(root, arrive + 6, 1.0)
                _scale(root, board, 0.0)                           # in: out of sight until it gets out (or a cut)
            c["_inside"] = b.get("to")
            cues += [(board, "click"), (arrive + 28, "thud")]
    elif d == "get_out":
        car = te if te is not None else reg.get(c.get("_inside") or "")
        if car is not None:
            door = V._stand_spot(reg, c, car, f0, "front")
            door.z = rest
            out = door + Vector((0, -0.5, 0))
            inward = V.center(car, f0) - Vector((door.x, door.y, 0))
            inward = Vector((inward.x, inward.y, 0)).normalized() if inward.length > 1e-3 else Vector((0, 1, 0))
            end_ride(c, f0)
            V.key(root, "location", max(1, f0 - 1))
            root.location = door + inward * 0.4
            V.key(root, "location", f0)
            _snap(root, "location", f0)
            if root.scale.x < 0.5:
                _scale(root, max(1, f0 - 1), 0.0)
            _scale(root, f0 + 6, 1.0)
            rig.turn(c, f0, _yaw(-inward), 4)
            rig.pose(c, {**rig.POSES["crouch"], "lean": 20}, f0 + 2)
            V.key(root, "location", f0 + 10, out)
            rig.pose(c, "idle", f0 + 14)
            rig.turn(c, f0 + 12, 0, 8)
            c.pop("_inside", None)
            cues.append((f0 + 2, "click"))
    elif d == "open":
        if te is not None:
            arrive = _go_beside(reg, c, b, te, f0)
            rig.pose(c, POSES["reach"], arrive + 6)
            part = b.get("part")
            pieces = (te.get("named") or {}).get(part) if part else None
            if not pieces:
                pieces = _named(te, ("door", "lid", "hood", "hatch", "flap", "cover", "drawer")) or None
            if pieces:
                V._hinge_open(te, pieces[:2], arrive + 8, max(10, min(24, n // 2)), float(b.get("angle", 80)))
            else:
                V.flash(te, arrive + 8)
            rig.pose(c, {**POSES["reach"], "aF": 60, "lean": -2}, arrive + 18)
            rig.pose(c, "idle", arrive + 28)
            cues.append((arrive + 8, "click"))
    elif d == "use":
        shown = te                                   # the thing whose screen lights up
        te = keys_for(reg, te, b)                    # ...and the thing actually worked (a desk's keyboard)
        if te is not None:
            wp = work_parts(te, b)
            aim = None
            if wp:
                bpy.context.scene.frame_set(int(f0))
                pts = [o.matrix_world @ Vector(q) for o in wp for q in o.bound_box]
                aim = sum(pts, Vector()) / len(pts)
            arrive = _go_beside(reg, c, b, te, f0, side=work_side(te, b, f0), near=0.05, look=True,
                                aim=aim if aim is not None else V.center(te, f0)) - 4
            if _works_by_hand(te, b):
                # a switch, a lever, a big button: the hand goes ON it and presses (2026-12-23: the researcher
                # "typed" at a SHUTDOWN switch from a metre away, facing us)
                done = _press_at(c, te, arrive + 4, end, cues, firm=2 if float(b.get("energy", 0.5)) > 0.7 else 1,
                                 buttons=_buttons(te, b))
                b["_arm"] = c.pop("_work_arm", None)       # the camera shows the arm doing the work
                b["_work_pt"] = c.pop("_work_pt", None)    # ...and the button it presses
                c["_act_end"] = done + 8                   # its REAL end: nothing starts on top of it
                return cues
            t0, t1 = _type_at(c, te, arrive + 4, end, cues, reg)
            c["_act_end"] = t1 + 2
            b["_work_pt"] = c.pop("_work_pt", None)
            arrive = t0 - 2
            screens = _parts_named(shown, ("screen", "display", "monitor", "lcd", "lid")) or \
                _parts_named(te, ("screen", "display", "monitor", "lcd", "lid"))
            if screens:                                            # its screen lights up while it's in use
                _light_up(screens, arrive + 4, max(arrive + 20, end - 2))
            else:
                V.flash(te, arrive + 6, peak=2.2, hold=max(14, end - arrive - 8))
            _press(_parts_named(te, ("key", "button", "pad")), arrive + 4, max(arrive + 20, end - 4))
            rig.pose(c, "idle", max(t1 + 2, end + 2))
    elif d == "phone":
        rig.hold(c, f0)
        rig.pose(c, POSES["phone"], f0 + 7)
        _light_up(_parts_named(held_parts(c), ("screen", "display")) or held_parts(c)[:1], f0 + 6, max(f0 + 20, end - 4), 2.5)
        for k in range(f0 + 12, max(f0 + 20, end - 4), 9):       # talking into it, head bobbing
            wig = 1 if ((k - f0) // 9) % 2 else -1
            rig.pose(c, {**POSES["phone"], "tilt": 12 + 5 * wig, "bF": 10 + 14 * wig, "bB": 30 + 25 * wig}, k,
                     settle=False)
        if not b.get("hold"):
            rig.pose(c, "idle", end + 2)
        cues.append((f0 + 4, "ding"))
    elif d in ("drink", "eat"):
        rig.hold(c, f0)
        k, sips = f0 + 4, 0
        while k < max(f0 + 30, end - 6) and sips < 3:
            rig.pose(c, POSES["drink" if d == "drink" else "to_mouth"], k + 6)
            if d == "drink":
                _tilt(held(c), k + 4, -55)
            if d == "eat":                                        # chewing
                for q in range(k + 8, k + 20, 4):
                    rig.pose(c, {**POSES["to_mouth"], "pitch": 2 if (q // 4) % 2 else -6}, q, settle=False)
            rig.pose(c, {**POSES["smoke_low"], "aB": 70}, k + 22)
            cues.append((k + 6, "swish"))
            k, sips = k + 26, sips + 1
        rig.pose(c, "idle", k + 4)
    elif d == "smoke":
        rig.hold(c, f0)
        rig.pose(c, POSES["to_mouth"], f0 + 7)                   # a drag
        _light_up(_parts_named(held_parts(c), ("tip", "ember", "end")), f0 + 8, f0 + 22, 8.0)
        rig.pose(c, POSES["smoke_low"], f0 + 20)
        rig.pose(c, POSES["exhale"], f0 + 26)
        at, fwd = _mouth(c, f0 + 28)
        V.smoke(at + fwd * 0.05, f0 + 28, n=4, size=0.16, color="#cbd5e1", dur=max(36, min(70, n)))
        tip = at + fwd * 0.1 + Vector((0.12, 0, -0.25))
        o = V._piece("sphere", (0.02, 0.02, 0.02), "#fb923c", "glow", tip, "ember")
        V._hidden_until(o, f0 + 7, f0 + 22)
        rig.pose(c, POSES["smoke_low"], f0 + 40)
        if not b.get("hold"):
            rig.pose(c, "idle", end + 2)
        cues.append((f0 + 28, "hiss"))
    elif d == "light":
        if te is not None:                                         # lights a thing: a stove, a candle, a fuse
            arrive = _go_beside(reg, c, b, te, f0)
            rig.pose(c, POSES["reach"], arrive + 6)
            lo, hi = V.bounds(te, arrive + 8)
            _flame(Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z + 0.05)), arrive + 8, 18)
            V.emit(te, [(arrive + 9, 0.0), (arrive + 14, 2.4)])
            rig.pose(c, "idle", arrive + 24)
            cues.append((arrive + 8, "click"))
        else:                                                      # a lighter to its mouth: a cigarette
            rig.hold(c, f0)
            rig.pose(c, POSES["cup"], f0 + 7)
            at, fwd = _mouth(c, f0 + 10)
            _flame(at + fwd * 0.14 - Vector((0, 0, 0.04)), f0 + 10, 16)
            _light_up(_parts_named(held_parts(c), ("tip", "ember", "end", "wick")), f0 + 14, end + 40, 6.0)
            rig.pose(c, POSES["smoke_low"], f0 + 30)
            V.smoke(at + fwd * 0.1, f0 + 30, n=3, size=0.12, color="#cbd5e1", dur=40)
            cues += [(f0 + 9, "click"), (f0 + 11, "hiss")]
    elif d == "give":
        if te is not None and te.get("kind") == "character":
            _hand_over(reg, c, b, te, f0, end, carry_log, cues)
        elif te is not None:
            arrive = _go_beside(reg, c, b, te, f0)
            rig.pose(c, POSES["give"], arrive + 6)
            mine = next((cl for cl in carry_log if cl["who"] is c and cl["to"] is None), None)
            hand_at = arrive + 10
            if mine is not None:
                mine["to"] = hand_at
                mine["handed"] = True
                carry_log.append({"who": te, "item": mine["item"], "from": hand_at, "to": None})
            if te.get("kind") == "character":
                rig.pose(te, rig.POSES["carry"], hand_at + 2)
                rig.face(te, "happy", hand_at + 2, back_after=hand_at + 30)
            rig.pose(c, "idle", hand_at + 12)
            cues.append((hand_at, "swish"))
    elif d == "fall":
        fwd = root.matrix_world.to_3x3() @ Vector((0, -1, 0))
        rig.face(c, "wide", f0 + 2, back_after=end)
        rig.pose(c, {**rig.POSES["surprised"], "lean": 30}, f0 + 4)
        V.key(root, "rotation_euler", f0 + 4)
        root.rotation_euler.x = math.radians(84)                  # flat on its face, towards the camera
        V.key(root, "rotation_euler", f0 + 12)
        V.key(root, "location", f0 + 4, here)
        V.key(root, "location", f0 + 12, here + Vector((fwd.x * 0.3, fwd.y * 0.3, 0.08)))
        rig.pose(c, POSES["fallen"], f0 + 12)
        cues += [(f0 + 12, "thud")]
        b["_shake"] = (f0 + 12, 0.4)
        if not b.get("hold"):
            up = max(f0 + 30, end - 10)
            V.key(root, "rotation_euler", up)
            root.rotation_euler.x = 0.0
            V.key(root, "rotation_euler", up + 10)
            V.key(root, "location", up + 10, here)
            rig.pose(c, "idle", up + 12)
            rig.face(c, "dizzy", up + 4, back_after=up + 30)
    elif d == "run_away":
        src = V.center(te, f0) if te is not None else (tgt if tgt is not None else here + Vector((0, 1, 0)))
        away = Vector((here.x - src.x, here.y - src.y, 0))
        away = Vector((1 if away.x >= 0 else -1, 0, 0)) if abs(away.x) >= abs(away.y) * 0.4 or away.length < 1e-3 \
            else Vector((0, -1 if away.y < 0 else 1, 0))
        rig.face(c, "wide", f0 + 2, back_after=end + 10)
        rig.pose(c, rig.POSES["scared"], f0 + 3)
        dest, way = V.route(reg, b["who"], here, here + away * float(b.get("by", 5.0)), f0 + 6)
        rig.walk(c, f0 + 6, Vector((dest.x, dest.y, here.z)), run=True, via=way, face_camera=False)
        cues += [(f0 + 3, "buzz"), (f0 + 8, "whoosh")]
    elif d == "chase":
        if te is not None:
            ahead = V.center(te, min(end, f0 + n))
            dest, way = V.route(reg, b["who"], here, Vector((ahead.x, ahead.y, 0)), f0, skip=[b.get("to")])
            rig.face(c, "angry", f0 + 2, back_after=end + 10)
            rig.walk(c, f0, Vector((dest.x, dest.y, here.z)), run=True, via=way, face_camera=False)
            cues.append((f0 + 4, "whoosh"))
    elif d == "climb_on":
        if te is not None:
            arrive = _go_beside(reg, c, b, te, f0)
            lo, hi = V.bounds(te, arrive)
            tc = (lo + hi) / 2
            top = hi.z
            rig.pose(c, rig.POSES["crouch"], arrive + 4)
            V.key(root, "location", arrive + 5)
            rig.pose(c, POSES["climb"], arrive + 9)
            V.key(root, "location", arrive + 12, Vector(((root.location.x + tc.x) / 2, (root.location.y + tc.y) / 2,
                                                         top + 0.5)))
            V.key(root, "location", arrive + 18, Vector((tc.x, tc.y, top)))
            rig.pose(c, {"squash": 0.88, "bob": -0.05}, arrive + 18)
            rig.pose(c, "cheer" if b.get("face") == "happy" else "idle", arrive + 25)
            rig.turn(c, arrive + 18, 0, 8)
            cues += [(arrive + 9, "boing"), (arrive + 18, "thud")]
    elif d == "hide":
        if te is not None:
            lo, hi = V.bounds(te, f0)
            behind = Vector(((lo.x + hi.x) / 2 + 0.3, hi.y + 0.45, here.z))
            dest, way = V.route(reg, b["who"], here, behind, f0, skip=[b.get("to")])
            arrive = rig.walk(c, f0, Vector((dest.x, dest.y, here.z)), run=True, via=way, face_camera=True)
            rig.pose(c, POSES["hide"], arrive + 2)
            rig.face(c, "wide", arrive + 2, back_after=end + 10)
            for k in range(arrive + 14, end, 16):                 # peeking over the top
                rig.pose(c, {**POSES["hide"], "bob": -0.12, "pitch": -6}, k, settle=False)
                rig.pose(c, POSES["hide"], k + 8, settle=False)
    elif d == "knock":
        if te is not None:
            # a thing on furniture is knocked from the furniture's working side (its keys, else its front), facing
            # it: the robot punched the iced keyboard from the desk's END, then had to walk round to type (2026-12-24)
            host = V.host_of(reg, te) if reg else None
            side = None
            if host is not None:
                side = work_side(keys_for(reg, host, b), b, f0) or "front"
            arrive = _go_beside(reg, c, b, te, f0, side=side, look=side is not None)
            for k in range(3):
                rig.pose(c, POSES["knock"], arrive + 4 + k * 6, settle=False)
                rig.pose(c, POSES["knock_hit"], arrive + 7 + k * 6, settle=False)
                cues.append((arrive + 7 + k * 6, "thud"))
            rig.pose(c, "idle", arrive + 26)
            V.smooth_shake(te["root"], arrive + 6, 16, 0.015)          # the door rattles under the knocks
    elif d in ("nod", "shake_head"):                       # the head only: whatever the body is doing goes on
        rig.key_head(c, f0)
        for k in range(4):
            if d == "nod":
                rig.key_head(c, f0 + 3 + k * 5, pitch=18 if k % 2 == 0 else -4)
            else:
                rig.key_head(c, f0 + 3 + k * 5, yaw=28 if k % 2 == 0 else -28)
        rig.key_head(c, f0 + 26)
        if not b.get("face"):
            rig.face(c, "happy" if d == "nod" else "squint", f0 + 2, back_after=f0 + 30)
    elif d in ("laugh", "cry", "angry", "dance", "read", "write"):
        rig.hold(c, f0)
        stop = max(f0 + 20, end - 4)
        if d == "laugh":
            _loop(c, f0 + 2, stop, POSES["laugh"], {**POSES["laugh"], "bob": 0.04, "pitch": -24}, 5)
            rig.face(c, "happy", f0 + 2, back_after=end + 4)
            cues.append((f0 + 3, "boing"))
        elif d == "cry":
            _loop(c, f0 + 2, stop, POSES["cry"], {**POSES["cry"], "pitch": 26, "bob": -0.02}, 7)
            rig.face(c, "sad", f0 + 2, back_after=end + 4)
            _tears(c, f0 + 6, stop)
        elif d == "angry":
            _loop(c, f0 + 2, stop, POSES["angry"], {**POSES["angry"], "aB": 100, "bB": 100, "bob": -0.03}, 4)
            rig.face(c, "angry", f0 + 2, back_after=end + 4)
            cues.append((f0 + 3, "buzz"))
        elif d == "dance":
            _loop(c, f0 + 2, stop, POSES["dance_a"], POSES["dance_b"], 8)
            rig.face(c, "happy", f0 + 2, back_after=end + 4)
        elif d == "read":
            _loop(c, f0 + 2, stop, POSES["read"], {**POSES["read"], "yaw": 8}, 14)
        else:
            _loop(c, f0 + 2, stop, POSES["write"], {**POSES["write"], "aO": 22, "aB": 50}, 4)
        if not b.get("hold"):
            rig.pose(c, "idle", end + 2)
    return cues
