"""Real physics for things that get kicked, thrown or knocked over (GOLDEN LINE, owner 2026-12-23: "real dynamics,
everything depends on the unique script"). Before this, a kicked fridge followed the same scripted arc every time:
whole flips, landing upright, never touching what stood in its way.

Each event is simulated on its own in a small, separate scene (so the film's heavy scene is never stepped frame by
frame): the thing as a box of its size, mass and material, the floor, the room's walls and the things standing near it
as boxes. It is launched with the push it got (a kinematic box moving at that speed, then let go, so Blender's rigid
body solver takes the velocity over), tumbles, bounces off the floor, walls and furniture, and comes to rest however it
lands. Its motion is then written onto the real object as keyframes. Runs inside Blender."""
import math

import bpy
from mathutils import Matrix, Vector

FRICTION = {"metal": 0.45, "plastic": 0.55, "glass": 0.3, "organic": 0.7}
SETTLE = 36                     # frames after the flight for it to come to rest


def _box(scn, name, size, mat_world, kind="PASSIVE", mass=1.0, friction=0.5, bounce=0.3):
    me = bpy.data.meshes.new(name)
    sx, sy, sz = (max(0.02, v) / 2 for v in size)
    verts = [(x, y, z) for x in (-sx, sx) for y in (-sy, sy) for z in (-sz, sz)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new(name, me)
    scn.collection.objects.link(ob)
    ob.matrix_world = mat_world
    with bpy.context.temp_override(scene=scn, object=ob, active_object=ob, selected_objects=[ob],
                                   view_layer=scn.view_layers[0]):
        bpy.ops.rigidbody.object_add(type=kind)
    rb = ob.rigid_body
    rb.collision_shape = "BOX"
    rb.friction, rb.restitution = friction, bounce
    rb.collision_margin = 0.002
    if kind == "ACTIVE":
        rb.mass = max(0.2, mass)
        rb.linear_damping, rb.angular_damping = 0.05, 0.15
    return ob


def simulate(item, launch, frames, floor_z, walls=(), obstacles=(), gone=None):
    """item: {"center": Vector, "size": (x, y, z), "mass", "kind" (material), "bounce"}; launch: (velocity Vector m/s,
    spin Vector rad/s); frames: flight frames before it may settle; walls / obstacles: [(size, Matrix)] boxes it can
    hit; gone: a function(point) -> True once the thing has left the scene (hurled out through a wall).
    -> [Matrix per frame from the launch frame on] (the proxy's world matrix), or None if Blender refused."""
    fps = 30
    scn = bpy.data.scenes.new("physics")
    try:
        scn.render.fps = fps
        with bpy.context.temp_override(scene=scn, view_layer=scn.view_layers[0]):
            bpy.ops.rigidbody.world_add()
        world = scn.rigidbody_world
        world.substeps_per_frame, world.solver_iterations = 12, 12
        total = frames + SETTLE + 3
        world.point_cache.frame_start, world.point_cache.frame_end = 1, total
        _box(scn, "phys.floor", (400, 400, 1.0), Matrix.Translation(Vector((item["center"].x, item["center"].y, floor_z - 0.5))),
             friction=0.6, bounce=0.25)
        for k, (size, m) in enumerate(list(walls) + list(obstacles)):
            _box(scn, f"phys.wall.{k}", size, m, friction=0.5, bounce=0.2)
        v, w = launch
        m0 = Matrix.Translation(item["center"])
        prox = _box(scn, "phys.item", item["size"], m0, kind="ACTIVE", mass=item.get("mass", 10),
                    friction=FRICTION.get(item.get("kind"), 0.5), bounce=min(0.8, item.get("bounce", 0.3)))
        rb = prox.rigid_body
        # launched: carried at its launch velocity for two frames as a kinematic box, then let go
        rb.kinematic = True
        rb.keyframe_insert("kinematic", frame=1)
        half = Vector(item["size"]) / 2
        corners = [Vector((x, y, z)) for x in (-half.x, half.x) for y in (-half.y, half.y) for z in (-half.z, half.z)]
        lift = 0.0
        for f in (1, 2, 3):
            t = (f - 1) / fps
            rot = Matrix.Rotation(w.length * t, 4, w.normalized() if w.length > 1e-6 else Vector((1, 0, 0)))
            m = Matrix.Translation(item["center"] + v * t + Vector((0, 0, lift))) @ rot
            low = min((m @ c).z for c in corners)
            if low < floor_z + 0.003:              # never pushed into the floor by its own spin: the solver would
                lift += floor_z + 0.003 - low      # shove it out violently (a finish line flew 10 m, 2026-12-23)
                m = Matrix.Translation(item["center"] + v * t + Vector((0, 0, lift))) @ rot
            prox.matrix_world = m
            prox.keyframe_insert("location", frame=f)
            prox.keyframe_insert("rotation_euler", frame=f)
        rb.kinematic = False
        rb.keyframe_insert("kinematic", frame=4)
        out = []
        for f in range(1, total + 1):
            scn.frame_set(f)
            dg = bpy.context.evaluated_depsgraph_get() if bpy.context.scene == scn else scn.view_layers[0].depsgraph
            mw = prox.evaluated_get(dg).matrix_world.copy()
            if f >= 3:
                out.append(mw)
                if gone and gone(mw.translation):
                    break
        return out
    except Exception as exc:                   # never break a film: the caller falls back to the keyed arc
        print("PHYSICS FAILED", type(exc).__name__, exc)
        return None
    finally:
        for ob in list(scn.collection.objects):
            me = ob.data
            bpy.data.objects.remove(ob, do_unlink=True)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        bpy.data.scenes.remove(scn)


def launch_for(dirv, want, energy, rnd):
    """The push a kick or a throw gives: about far enough to land `want` metres away (before it slides and tumbles
    on), up at a steeper or flatter angle by energy, spinning about the axis across its flight."""
    g = 9.81
    ang = math.radians(28 + 22 * energy + rnd.uniform(-6, 6))
    speed = math.sqrt(max(0.5, want) * g / max(0.3, math.sin(2 * ang))) * rnd.uniform(0.85, 1.05)
    flat = Vector((dirv.x, dirv.y, 0)).normalized() if Vector((dirv.x, dirv.y)).length > 1e-6 else Vector((1, 0, 0))
    v = flat * speed * math.cos(ang) + Vector((0, 0, speed * math.sin(ang)))
    across = Vector((-flat.y, flat.x, 0))
    w = across * (3 + 7 * energy) * rnd.choice((-1, 1)) + Vector((0, 0, rnd.uniform(-2, 2) * energy)) \
        + flat * rnd.uniform(-1.5, 1.5)
    return v, w


def landing(mats, floor_z, half_h, fps=30):
    """The frame (index into mats) of its first real impact: falling fast, then suddenly stopped or bounced (a
    standing thing at floor height hasn't "landed"); if there is none, when it comes to rest."""
    zs = [m.translation.z for m in mats]
    vz = [(zs[i + 1] - zs[i]) * fps for i in range(len(zs) - 1)]
    for i in range(3, len(vz) - 1):
        if vz[i] < -0.8 and vz[i + 1] > vz[i] + 1.0:
            return i + 1
    final = zs[-1]
    for i in range(len(zs)):
        if all(abs(z - final) < 0.03 for z in zs[i:]):
            return max(1, i)
    return len(zs) - 1
