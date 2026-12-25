"""Slow motion and freeze frames on a film's biggest hits (brainstorm #2, owner 2026-12-23).

The voice never changes speed, so time is borrowed, not added: around the hit the story's animation is stretched
(slow-mo), held (freeze) or slowed just after the hit (ramp), and the frames that pays for are taken back by playing
the rest of that shot slightly faster. The hit itself stays on its frame, so its sound still lands on it, and the
shot still ends where the voice says it does. The camera is not warped: it keeps gliding through the slow moment,
which is what makes it feel like a film.

Which hits, and which treatment, come from the film itself (GOLDEN LINE): only hard hits (high energy), at most one
per shot and about one per 20 seconds, the treatment picked per moment unless the beat names one ("time")."""
import random

HITS = {"kick", "punt", "stomp", "crush", "hurl", "toss", "throw_out", "yeet", "smash", "explode", "crash",
        "knock_over", "topple", "fall_over", "fall", "slam"}
HIT_SOUNDS = ("impact", "shatter", "smash", "crash", "boom", "thud")
THROWS = {"hurl", "toss", "throw_out", "yeet", "throw"}   # their moment is the release (the whoosh), not the landing
KINDS = ("slowmo", "freeze", "ramp")


def pick(beats, sentences, fps, title=""):
    """[(frame of the hit, kind, shot start, shot end)] for the moments that earn it."""
    total_s = (sentences[-1]["start"] + sentences[-1]["frames"]) / fps if sentences else 0
    budget = max(1, round(total_s / 20))
    found = []
    for b in beats:
        want = b.get("time")
        if want == "none" or "_si" not in b or b.get("do") not in HITS and want not in KINDS:
            continue
        en = float(b.get("energy", 0.6))
        if want not in KINDS and en < 0.65:
            continue
        s = sentences[b["_si"]]
        line = [x for x in sentences if x.get("n") is not None and x.get("n") == s.get("n")] or [s]
        a = min(x["start"] for x in line)             # the whole line: a hit may land after its shot cuts away
        e = max(x["start"] + x["frames"] for x in line)
        edge = 12 if want in KINDS else 20
        if want in KINDS:                            # asked for: a hit just after the line ends still counts
            last = sentences[-1]["start"] + sentences[-1]["frames"]
            late = [f for f, c in (b.get("_cues") or []) if c.get("kind") in HIT_SOUNDS + ("whoosh",) and f > e - edge]
            if late:
                e = min(last, max(e, min(late) + 40))
        kinds = HIT_SOUNDS + (("whoosh",) if b.get("do") in THROWS else ())
        hits = [f for f, c in (b.get("_cues") or []) if c.get("kind") in kinds and a + edge <= f <= e - edge]
        if b.get("do") in THROWS:                    # just after the release: the thing in the air, the arm through
            hits = [f + 6 for f, c in (b.get("_cues") or []) if c.get("kind") == "whoosh" and a + edge <= f + 6 <= e - edge] \
                or hits
        if not hits:
            continue
        found.append((0 if want in KINDS else 1, -en, min(hits), want, a, e, b))
    found.sort(key=lambda x: (x[0], x[1]))
    out, used_shots = [], set()
    for _, _, h, want, a, e, b in found:
        gap = (5 if want in KINDS else 8) * fps          # asked for by the film: allowed a little closer
        if len(out) >= budget or (a, e) in used_shots or any(abs(h - o[0]) < gap for o in out):
            continue
        rr = random.Random(f"{title}|{h}|{b.get('do')}|{b.get('who') or b.get('id')}")
        kind = want if want in KINDS else rr.choices(KINDS, weights=(5, 3, 2))[0]
        out.append((h, kind, a, e))
        used_shots.add((a, e))
    return sorted(out)


def _map(kind, h, a, e):
    """old frame -> new frame inside [a, e]; outside it nothing moves. Returns (map, hold) where hold is the
    (new start, new end) of a freeze, else None."""
    room_before, room_after = h - a, e - h
    if kind == "slowmo":
        w = min(6, (room_before - 10) // 3, (room_after - 10) // 3)       # 2w old frames play over 2.5x as long
        add = round(w * 1.5)
        if w < 3:
            return None, None

        def m(x):
            if x <= a or x >= e:
                return x
            if x < h - w:
                return a + (x - a) * ((h - w - add) - a) / ((h - w) - a)
            if x <= h + w:
                return h + (x - h) * (w + add) / w
            return (h + w + add) + (x - (h + w)) * (e - (h + w + add)) / (e - (h + w))
        return m, None
    if kind == "ramp":                                                    # full speed in, half speed after the hit
        w = min(10, (room_after - 12) // 3)
        if w < 4:
            return None, None

        def m(x):
            if x <= h or x >= e:
                return x
            if x <= h + w:
                return h + (x - h) * 2
            return (h + 2 * w) + (x - (h + w)) * (e - (h + 2 * w)) / (e - (h + w))
        return m, None
    if kind == "freeze":
        half = min(5, (room_before - 10) // 3, (room_after - 10) // 3)
        if half < 3:
            return None, None

        def m(x):
            if x <= a or x >= e:
                return x
            if x <= h:
                return a + (x - a) * ((h - half) - a) / (h - a)
            return (h + half) + (x - h) * (e - (h + half)) / (e - h)
        return m, (h - half, h + half)
    return None, None


def _actions(skip):
    import bpy
    # the sky's colour (and a real background's switch) changes exactly ON the cut: warped with the action, the lake's
    # sky came in 6 frames after its shot - a blink (owner, 2026-12-24). Like the camera, the world is never warped.
    world = {w.node_tree.animation_data.action for w in bpy.data.worlds
             if w.node_tree and w.node_tree.animation_data and w.node_tree.animation_data.action}
    world |= {w.animation_data.action for w in bpy.data.worlds if w.animation_data and w.animation_data.action}
    for act in bpy.data.actions:
        if act in world:
            continue
        users = [o for o in list(bpy.data.objects) + list(bpy.data.cameras) if o.animation_data
                 and o.animation_data.action == act]
        if any(u in skip for u in users):
            continue
        yield act


def apply(scene, moments, cues, shakes):
    """Warps every animated thing except the camera. cues and shakes (lists of (frame, ...)) are remapped in place.
    Returns what it did, for the log."""
    import bpy
    cam = scene.camera
    skip = {o for o in (cam, cam.parent if cam else None, bpy.data.objects.get("cam.aim"),
                        cam.data if cam else None) if o is not None}
    done = []
    for h, kind, a, e in moments:
        m, hold = _map(kind, h, a, e)
        if m is None:
            continue
        for act in _actions(skip):
            for fc in act.fcurves:
                kps = fc.keyframe_points
                if not len(kps) or kps[-1].co.x <= a or kps[0].co.x >= e:
                    continue
                if hold:
                    kps.insert(h, fc.evaluate(h), options={"FAST"})
                for kp in kps:
                    for p in (kp.handle_left, kp.co, kp.handle_right):
                        p.x = m(p.x)
                if hold:
                    k0 = min(kps, key=lambda k: abs(k.co.x - hold[0]))
                    v = k0.co.y
                    was = k0.interpolation
                    k0.interpolation = "CONSTANT"                  # still for the freeze...
                    k1 = kps.insert(hold[1], v, options={"FAST"})
                    # ...and moving again after it: the end key came out "hold" too, and everything stayed frozen to
                    # its next key - an arm frozen from frame 103 snapped to typing at 1073 (2026-12-24)
                    k1.interpolation = was if was != "CONSTANT" else "BEZIER"
                fc.update()
        for lst in (cues, shakes):
            for i, item in enumerate(lst):
                f = item[0]
                if a < f < e:
                    nf = round(hold[0]) if hold and abs(f - h) < 0.5 else round(m(f))
                    lst[i] = (nf,) + tuple(item[1:])
        done.append((h, kind))
    return done


def sounds(moments, fps=30):
    """-> ([(frame, sound)], [(t0, t1) seconds the music drops out]) for the warps: a riser into slow motion and a
    low boom on its hit, a record scratch on a freeze, a boom on a ramp; the music ducks right out for the moment."""
    cues, drops = [], []
    for h, kind, a, e in moments:
        m, hold = _map(kind, h, a, e)
        if m is None:
            continue
        if kind == "freeze":
            cues.append((hold[0], "scratch"))
            drops.append(((hold[0] - 2) / fps, (hold[1] + 8) / fps))
        else:
            if kind == "slowmo" and h - 42 > a:
                cues.append((h - 42, "riser"))
            cues.append((h, "boom"))
            drops.append(((h - 6) / fps, (h + 30) / fps))
    return cues, drops


def punch(scene, moments):
    """After the camera is keyed: on a freeze the lens punches in a little and eases back as time restarts."""
    cam = scene.camera
    if not cam:
        return 0
    n = 0
    for h, kind, a, e in moments:
        if kind != "freeze":
            continue
        m, hold = _map(kind, h, a, e)
        if not hold:
            continue
        f0, f1 = hold
        ad = cam.data.animation_data
        fc = ad.action.fcurves.find("lens") if ad and ad.action else None
        if fc:                                         # the shot's own lens keys inside the punch would fight it
            for kp in reversed(list(fc.keyframe_points)):
                if f0 - 0.5 < kp.co.x < f1 + 6.5:
                    fc.keyframe_points.remove(kp, fast=True)
            fc.update()
        base = []
        for f in (f0, f1 + 6):
            scene.frame_set(int(f))
            base.append(cam.data.lens)
        cam.data.lens = base[0]
        cam.data.keyframe_insert("lens", frame=f0)
        cam.data.lens = base[0] * 1.22
        cam.data.keyframe_insert("lens", frame=f0 + 2)
        cam.data.keyframe_insert("lens", frame=f1)
        cam.data.lens = base[1]
        cam.data.keyframe_insert("lens", frame=f1 + 6)
        n += 1
    return n
