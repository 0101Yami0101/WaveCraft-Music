"""The film writer's checks (owner, 2026-12-18: "make Gemini write exactly like ours").

The Claude-written film that came out right followed a handful of habits; Gemini's film of the same pipeline broke
them and showed it on screen: things floating in mid-air, three boxes sent to one spot (a black frame), abstract
spaces of glowing lines, a robot arm gliding across the room, busy 13-part models overlapping each other. problems()
names every broken habit in words Gemini can act on (one repair round); autofix() makes the fixes code can make
safely, so what is left after the repair never reaches the render broken. plan.check() still mends the syntax.

Pure Python (no bpy): runs in the pipeline and in tests."""
import json
import math
import re

from video.three_d import plan as film

GOOD_KINDS = {"room", "outdoor", "space"}         # "inside" only as the inside of a real thing ("of": its id)
MOVERS = {"travel", "orbit", "follow", "fly_to", "hop_to"}   # a thing moving under its own power
HANDLES = {"push", "pull", "pick_up", "throw", "kick", "stomp", "hurl"}   # a character acting on a thing
DRAMATIC = {"kick", "stomp", "hurl"}
TRAVEL = {"walk_to", "run_to", "go_to"}
DRAMA_MAX = {"kick": 2.2, "stomp": 2.0, "hurl": 2.2}     # metres: how big a thing a character can do it to


def _size(o: dict) -> tuple[float, float]:
    """(height, widest footprint side) of an object, repeats included."""
    lo, hi = [9e9] * 3, [-9e9] * 3
    for p in o.get("parts") or []:
        if not isinstance(p, dict):
            continue
        a, z = film._box(p)
        for off in film.repeat_offsets(p):
            for k in range(3):
                lo[k], hi[k] = min(lo[k], a[k] + off[k]), max(hi[k], z[k] + off[k])
    if lo[0] > hi[0]:
        return 0.0, 0.0
    return hi[2] - min(0.0, lo[2]), max(hi[0] - lo[0], hi[1] - lo[1])
TARGETED = {"travel", "move_to", "hop_to", "fly_to"}         # verbs that end at a spot
# a character WORKING at something from behind it (a judge at the bench, a clerk at a counter): above its waist the
# thing hides its body from every front angle and the camera ended up behind it (2026-12-25)
WORK_AT = {"use", "type", "tap", "knock"}
WAIST = 0.62
DOORISH = re.compile(r"door|gate|shutter|wall|fence|window", re.I)
# a thing on display ON a tall stand, framed close: the close-up framed the stand, the thing a speck on top (2026-12-25)
STANDS = re.compile(r"(?:^|_)(?:stand|pedestal|plinth|tripod|easel)(?:$|_)", re.I)
ROUND = {"cylinder", "sphere", "ellipsoid", "capsule", "lathe", "torus", "cone", "blob"}
MIN_PARTS, MAX_PARTS = 3, 30                     # detailed satellites have 13-16; Gemini's first films 2
SYMBOL_SIZE = 0.15                                # glowing balls this big are a symbol; smaller ones are particles
MIN_AVERAGE_PARTS = 6.0                           # the winning satellites film averages 9; "very basic" below 5
# owner, 2026-12-22 ("hard to understand what it means like the board"): a sign, board, screen or display says what it
# is with real lettering on it (a "text" part: "SCORE 9,999", "EXIT", "CODE FREEZE"), not a blank panel
SIGNS = re.compile(r"(?:^|_)(?:sign|signs|board|scoreboard|billboard|poster|banner|screen|display|monitor|dashboard|"
                   r"placard|plaque|menu|notice|ticker|scoreboard|marquee)(?:_|$|s?\d*$)", re.I)
# things that move by themselves (as verbs.VEHICLE / BACK_PARTS in the builder, which needs Blender to import):
# a "front" alone doesn't make an arm or a counter drive (2026-12-18: Gemini gave a robot arm one to dodge the rule)
VEHICLE = re.compile(r"(?:^|_)(?:car|cars|truck|bus|van|taxi|satellite|sat|cubesat|plane|airplane|aircraft|jet|"
                     r"rocket|ship|boat|ferry|submarine|sub|drone|train|tram|craft|spacecraft|shuttle|probe|"
                     r"rover|bike|motorbike|scooter|helicopter|missile|capsule|lander|vehicle|airliner|yacht|"
                     r"ball|marble|puck|wheel|tyre|tire|meteor|asteroid|comet|debris|bird|fish)(?:_|$|s?\d*$)", re.I)
DRIVE_PARTS = ("wheel", "thruster", "nozzle", "exhaust", "propeller", "rotor", "engine_bell", "booster", "wing")
SYMBOL_SHAPES = {"sphere", "blob", "ellipsoid", "torus"}
MIN_PLACES, MAX_PLACES = 4, 9                     # owner, 2026-12-22: "way more variations in locations"
MAX_RUN = 2                                       # lines in a row in one place
MIN_BEATS, MAX_BEATS = 1, 6                       # per shot: a storyboard shot is one step, often one action
MAX_LABELS, LABEL_WORDS = 2, 4
CLUTTER = re.compile(r"\((?:[^)]*)\)|\b(?:1[89]|20)\d\d\b|\bQ[1-4]\b")    # brackets, years, quarters on a label
DEPTH = 0.05                                      # two things may touch; sunk deeper than this into each other is a clash
FLOOR = 0.08                                      # how far off its support a thing may start
FLAT = 0.12                                       # thinner than this (a socket, a sign, a screen): it may hang on a wall
THIN = 0.1                                        # cables and wires (tubes thinner than this) never clash
SPOT = 0.8                                        # a moved thing never ends closer than this to another thing
MAX_CAST = 5                                      # people and robots besides OMNI (a storyboard has a few more roles)
# light changes and small shakes only ACCENT a shot; every shot needs a real action besides (the example: packets
# stream in -> the rack heats -> it smokes). Gemini's 2nd film leaned on "highlight" 7 times (the example: once).
ACCENTS = {"glow", "pulse", "flash", "blink", "dim", "highlight", "wobble", "shake", "cool"}
SHOWS_UP = {"appear", "drop_in", "slide_in", "rise_up", "fade_in", "grow_in", "change_text"}
SIGN_WORDS = ("sign", "board", "banner", "poster", "placard", "notice", "label", "plaque", "billboard")


def _is_sign(o: dict) -> bool:
    """A thing that is mostly a surface with words on it (a sign, a board, a banner)."""
    name = str(o.get("id", "")).lower()
    parts = [p for p in o.get("parts") or [] if isinstance(p, dict)]
    texts = [p for p in parts if p.get("shape") == "text"]
    return bool(texts) and (any(w in name for w in SIGN_WORDS) or len(parts) <= len(texts) + 2)
REACTIONS = {"look_at", "point_at", "present", "surprised", "scared", "cheer", "shrug", "think", "facepalm",
             "wipe_sweat", "hot", "tired", "dizzy", "wave", "talk", "celebrate", "point_up", "crouch", "sit", "nod",
             "shake_head", "laugh", "cry", "angry", "dance", "glance"}
MAX_HIGHLIGHTS = 3
WIDE = ("wide", "establishing")
# was 1/3 (the example's 7 of 13); owner, 2026-12-22 (channel analysis): the 86-view film spent its middle on wide shots
# of small buildings, tiny on a phone; the winner's wide shots worked because the Earth fills them. Wides are allowed,
# no longer forced.
MIN_WIDE_SHARE = 1 / 8                            # of all the shots, now that a line has several


MASCOT = film.MASCOT
# storyboards (owner, 2026-12-22): a line is cut into shots of ~1-1.8 s, each one step of what it says
WORDS_PER_SECOND = 2.6
SHOT_SECS = 1.8                                   # a line gets at least one shot per this many seconds
LONG_ACTS = {"kick", "stomp", "hurl", "get_in", "get_out", "sit_on", "lie_down", "climb_on", "give", "smoke",
             "drink", "eat", "phone", "open_door"}
LONG_SECS = 1.4                                   # those need this much shot to play out on screen
SPREAD = {"extreme_close": 0.8, "close": 1.0, "medium": 1.4}   # how wide (x its height) a shot's group may be: a
# portrait frame is narrow, so two things 3 m apart side by side made a "medium" shot of a whole room (2026-12-22)


def _world_xy(o: dict, by_id: dict) -> list[float]:
    """Where it stands in its place: a thing on another thing ("parent") is at its parent's spot plus its own."""
    x, y = _at(o)[:2]
    p = by_id.get(o.get("parent"))
    if p is not None and p is not o:
        px, py = _world_xy(p, by_id)
        return [px + x, py + y]
    return [x, y]


def _body_r(o: dict) -> float:
    """Half its footprint's widest side, cables and wires left out (a cabinet with a 3 m cable is not 3 m wide)."""
    boxes = solids(o, clash=True)
    if not boxes:
        return 0.3
    return max(max(hi[0] for _, hi in boxes) - min(lo[0] for lo, _ in boxes),
               max(hi[1] for _, hi in boxes) - min(lo[1] for lo, _ in boxes)) / 2
_STOP = set("""about after again also because been before being between both could does doing down each even every
from have here into just like made make many more most much never only other over same should since some such than
that their them then there these they this those through under until very want were what when where which while
will with would your you're it's that's way too really still just than then thing things stuff something""".split())


def seconds(line: str) -> float:
    """About how long a narration line is spoken."""
    return max(1.0, len(str(line).split()) / WORDS_PER_SECOND)


def shots_wanted(line: str) -> tuple[int, int]:
    """(fewest, most) shots for a line: a cut every ~1-1.8 s, none shorter than 0.6 s."""
    secs = seconds(line)
    return (1 if secs < 2.2 else max(2, math.ceil(secs / SHOT_SECS)),
            max(1, min(film.MAX_SHOTS, int(secs / (film.MIN_SHOT_FRAMES / 30)))))


def _stem(w: str) -> str:
    return w[:5]


def unshown(line: str, subs: list) -> list[str]:
    """The line's content words that none of its shots shows (not in any shot's idea, ids or beats). Only reported
    when most of them are missing: a line whose pictures have nothing to do with what is said."""
    words = [w for w in dict.fromkeys(re.findall(r"[a-z][a-z']+", str(line).lower()))
             if len(w) > 3 and w not in _STOP and not w.isdigit()]
    if len(words) < 3:
        return []
    seen = " ".join(str(x.get("idea", "")) + " " + json.dumps(x.get("beats") or []) + " " +
                    json.dumps((x.get("camera") or {}).get("on") or []) for x in subs if isinstance(x, dict)).lower()
    stems = {_stem(w) for w in re.findall(r"[a-z]+", seen)}
    missing = [w for w in words if _stem(w) not in stems]
    return missing if len(missing) / len(words) > 0.6 else []


def moves_itself(o: dict, kind: str = "room") -> bool:
    """A vehicle, a ball, a flying thing, anything in space: it may travel, orbit, follow a path, fly or hop."""
    names = " ".join(str(p.get("name", "")).lower() for p in o.get("parts") or [] if isinstance(p, dict))
    return bool(o.get("float") or kind == "space" or VEHICLE.search(str(o.get("id", ""))) or
                any(w in names for w in DRIVE_PARTS))


def symbol(o: dict) -> bool:
    """Built mostly of big glowing balls, blobs and rings: a symbol for an idea, not a real thing. The Sun and the stars
    are real glowing balls, and a cloud of tiny glowing atoms is particles, so neither counts."""
    if o.get("far") or film.FAR_WORDS.search(str(o.get("id", ""))):
        return False
    parts = [p for p in o.get("parts") or [] if isinstance(p, dict)]
    glowing = [p for p in parts if p.get("finish") == "glow" and p.get("shape") in SYMBOL_SHAPES | {"tube"}]
    big = [p for p in glowing if p.get("shape") in SYMBOL_SHAPES and
           max(film._vec(p.get("size") or [0.1] * 3, 3, 0, 30, 0.1)) >= SYMBOL_SIZE]
    return len(parts) >= 2 and len(glowing) * 2 >= len(parts) and bool(big)


def single(o: dict) -> bool:
    """A thing that is rightly one part: a path or cable (tubes), a see-through shell, a flat plate on the floor."""
    parts = [p for p in o.get("parts") or [] if isinstance(p, dict)]
    return bool(parts) and all(p.get("shape") == "tube" or p.get("finish") == "glass" or
                               min(film._vec(p.get("size") or [0.1] * 3, 3, 0, 30, 0.1)) <= 0.03 for p in parts)


def _held(o: dict) -> bool:
    """Things whose height is not on the floor by design."""
    return bool(o.get("float") or o.get("parent") or o.get("held_by") or o.get("inside_of") or o.get("far"))


def _corners(lo, hi):
    return [[(lo, hi)[i >> k & 1][k] for k in range(3)] for i in range(8)]


def part_box(p: dict) -> tuple[list[float], list[float]]:
    """A part's box relative to its object's spot, by its real shape: a lathe by its profile, an extrude by its
    outline and thickness, any rotation applied exactly (plan._box guesses those)."""
    pts = p.get("points") or []
    at = film._vec(p.get("at") or [0, 0, 0], 3, -40, 40)
    if p.get("shape") == "lathe" and len(pts) >= 2:
        prof = [(list(q) + [0, 0])[:2] for q in pts]
        r = max(abs(float(q[0])) for q in prof)
        lo, hi = [-r, -r, min(float(q[1]) for q in prof)], [r, r, max(float(q[1]) for q in prof)]
    elif p.get("shape") == "extrude" and len(pts) >= 3:
        flat = [(list(q) + [0, 0])[:2] for q in pts]
        d = film._vec(p.get("size") or [0.1] * 3, 3, 0.003, 30, 0.1)[2]
        lo = [min(float(q[0]) for q in flat), min(float(q[1]) for q in flat), -d / 2]
        hi = [max(float(q[0]) for q in flat), max(float(q[1]) for q in flat), d / 2]
    elif p.get("shape") == "tube":
        return film._box(p)                        # its points are already where it runs
    else:
        half = [v / 2 for v in film._vec(p.get("size") or [0.1] * 3, 3, 0.003, 30, 0.1)]
        lo, hi = [-h for h in half], half
    corners = [film._shifted(at, p.get("rot") or [0, 0, 0], c) for c in _corners(lo, hi)]
    return [min(c[k] for c in corners) for k in range(3)], [max(c[k] for c in corners) for k in range(3)]


def _turned(o: dict, lo, hi):
    """A box in the place: the object's turn about z and its spot applied."""
    x, y, z = _at(o)
    t = math.radians(film._vec([o.get("turn", 0)], 1, -360, 360)[0])
    c, s = math.cos(t), math.sin(t)
    xs = [x + px * c - py * s for px in (lo[0], hi[0]) for py in (lo[1], hi[1])]
    ys = [y + px * s + py * c for px in (lo[0], hi[0]) for py in (lo[1], hi[1])]
    return [min(xs), min(ys), z + lo[2]], [max(xs), max(ys), z + hi[2]]


def solids(o: dict, clash: bool = False) -> list:
    """The object's parts as boxes in the place, each covering all its repeat copies. clash=True: for telling two
    things apart, so thin cables are left out and round things count by their inner square."""
    out = []
    for p in o.get("parts") or []:
        if not isinstance(p, dict):
            continue
        lo, hi = part_box(p)
        if clash and p.get("shape") == "tube" and film._vec(p.get("size") or [0.1], 1, 0, 30, 0.1)[0] < THIN:
            continue
        offs = film.repeat_offsets(p)
        lo = [lo[k] + min(o_[k] for o_ in offs) for k in range(3)]
        hi = [hi[k] + max(o_[k] for o_ in offs) for k in range(3)]
        if clash and p.get("shape") in ROUND:
            for k in (0, 1):
                mid, half = (lo[k] + hi[k]) / 2, (hi[k] - lo[k]) / 2 * 0.71
                lo[k], hi[k] = mid - half, mid + half
        out.append(_turned(o, lo, hi))
    return out


def _at(o: dict) -> list[float]:
    return film._vec(o.get("at") or [0, 0, 0], 3, -40, 40)


def bottom(o: dict) -> float | None:
    """Height of the object's lowest point in its place."""
    boxes = solids(o)
    return min(lo[2] for lo, _ in boxes) if boxes else None


def _sunk(a, b) -> bool:
    """Two boxes sunk into each other deeper than DEPTH on every axis."""
    return all(min(a[1][k], b[1][k]) - max(a[0][k], b[0][k]) > DEPTH for k in range(3))


def clash(a: dict, b: dict) -> bool:
    return any(_sunk(pa, pb) for pa in solids(a, True) for pb in solids(b, True))


def supported(o: dict, others: list) -> bool:
    """Something holds it up: the floor, a thing it rests on or is fixed to, or a wall (flat things)."""
    low = bottom(o)
    if low is None or abs(low) <= FLOOR:
        return True
    if low < 0:
        return False
    boxes = solids(o)
    sides = sorted([max(hi[1] for _, hi in boxes) - min(lo[1] for lo, _ in boxes),
                    max(hi[0] for _, hi in boxes) - min(lo[0] for lo, _ in boxes)])
    if sides[0] <= FLAT and sides[1] >= sides[0] * 2.5:   # a socket, a sign, a screen on the wall (not a cup)
        return True
    x0, y0 = min(lo[0] for lo, _ in boxes), min(lo[1] for lo, _ in boxes)
    x1, y1 = max(hi[0] for _, hi in boxes), max(hi[1] for _, hi in boxes)
    for other in others:
        if other is o:
            continue
        for lo, hi in solids(other):
            if lo[0] < x1 and x0 < hi[0] and lo[1] < y1 and y0 < hi[1] and lo[2] - FLOOR <= low <= hi[2] + FLOOR:
                return True
    return False


def _verb(b: dict) -> str:
    return film.SYNONYMS.get(str(b.get("do", "")).lower(), str(b.get("do", "")).lower())


def _related(a: dict, b: dict) -> bool:
    """One sits on, in or with the other by design (a part of it, held by it, the same thing seen again)."""
    links = ("parent", "inside_of", "held_by", "same_as")
    return any(a.get(k) == b["id"] or b.get(k) == a["id"] for k in links)


WIDE_FRAME = 3.0      # a 16:9 frame holds ~3x the width of a 9:16 one at the same height (long-form chapters)


def problems(shots: list, world: dict, lines: list[str], frame: str = "tall", closing: bool = True) -> list[str]:
    """Everything that breaks the habits of a film that works, in words the film writer can act on. A Short is a tall
    phone frame ending on its question (the defaults); a long video's chapter is a wide frame (frame="wide") and only
    the last one closes the video (closing=False on the others)."""
    found: list[str] = []
    places = {p.get("id"): p for p in world.get("places") or [] if isinstance(p, dict)}
    objects = [o for o in world.get("objects") or [] if isinstance(o, dict) and o.get("id")]
    by_id = {o["id"]: o for o in objects}
    cast = {c.get("id"): c for c in world.get("cast") or [] if isinstance(c, dict)}
    others = [c for c in cast if c != "omni"]

    # places: real ones, a few, and an "inside" only of a real thing
    if not MIN_PLACES <= len(places) <= MAX_PLACES:
        found.append(f"{len(places)} places: use {MIN_PLACES}-{MAX_PLACES} real places and return to them")
    for pid, p in places.items():
        kind = p.get("kind", "room")
        if kind == "inside":
            if p.get("of") not in by_id or by_id[p["of"]].get("place") == pid:
                found.append(f"place {pid} is an abstract \"inside\": use a real room, outdoor site or space; \"inside\" "
                             "only for the inside of a real object already shown elsewhere (\"of\": that object's id)")
        elif kind not in GOOD_KINDS:
            found.append(f"place {pid} is kind \"{kind}\": use room, outdoor or space")
        if kind == "outdoor" and not [x for x in p.get("scenery") or [] if x in film.SCENERY]:
            found.append(f"place {pid} is outdoors with no \"scenery\": give 1-3 of {', '.join(film.SCENERY)} for what "
                         "surrounds it far behind the action")
        if kind == "room" and p.get("style") not in film.ROOM_STYLES:
            found.append(f"room {pid} has no \"style\": give it one of {', '.join(sorted(film.ROOM_STYLES))} (its walls, "
                         "floor, windows and furniture come with it) and a \"size\" (small, medium, large)")
    # water you can see, and scores that are earned on screen (2026-12-24: a boat raced on a grey floor; a
    # scoreboard on a pole rolled to 9999 with nothing causing it)
    for o in objects:
        p = places.get(o.get("place")) or {}
        if film.BOAT_WORDS.search(f"{o['id']} {o.get('search', '')}".lower()) and p.get("kind") == "outdoor" \
                and p.get("ground") not in ("water", "shore") and not o.get("float"):
            found.append(f"{o['id']} is a boat in {o.get('place')}, which isn't water: give that place \"ground\": "
                         "\"water\" (or \"shore\" if people stand there)")
    counted = {o.get("counter") for o in objects if o.get("pickup")}
    for si, sh in enumerate(shots):
        for b in [b for x in film.line_shots(sh) for b in (x.get("beats") or []) if isinstance(b, dict)]:
            oid = b.get("id") or b.get("who")
            if b.get("do") in ("change_text", "count_up") and re.search(r"score|point|counter|tally", str(oid)) \
                    and oid not in counted and not (by_id.get(oid) or {}).get("parent"):
                found.append(f"line {si + 1}: {oid} counts up on its own. SHOW what earns it: make the targets "
                             "\"pickup\" with \"counter\": \"" + str(oid) + "\" and float the counter over whoever "
                             "scores (\"parent\")")
                break
    # "errors pile up" acted out, not a board of lamps (2026-12-24)
    for si, sh in enumerate(shots):
        said = lines[si] if si < len(lines) else ""
        if not re.search(r"pile[sd]? up|compound|add(s|ed)? up|snowball|each step|every step|step after step|"
                         r"\d+-step|errors? (grow|stack|build)", said.lower()):
            continue
        dos = {b.get("do") for x in film.line_shots(sh) for b in (x.get("beats") or []) if isinstance(b, dict)}
        if not dos & {"accumulate", "stack"}:
            found.append(f"line {si + 1} is about small errors adding up: act it out with \"accumulate\" (pieces set "
                         "down a little off, the pile leaning more each time, falling at \"fail_at\"), not a sign, "
                         "lamps or a chart")
    looks = {}
    for pid, p in places.items():
        style = film.room_style(p) if p.get("kind", "room") == "room" else None
        if style:
            key = (style, film.room_dims(p))
            if key in looks:
                found.append(f"rooms {looks[key]} and {pid} are both a {p.get('size', '')} {style}: the same room twice "
                             "reads as one place; make one of them a different style or size")
            looks.setdefault(key, pid)

    # things: simple, on the floor, real-sized, with room around them
    for o in objects:
        oid, parts = o["id"], [p for p in o.get("parts") or [] if isinstance(p, dict)]
        if o.get("place") not in places:
            found.append(f"object {oid}: its place \"{o.get('place')}\" doesn't exist")
            continue
        made = film.chart_parts(o["chart"]) if isinstance(o.get("chart"), dict) else \
            film.globe_parts(o["globe"]) if isinstance(o.get("globe"), dict) else None
        if isinstance(o.get("chart"), dict) and not made:
            found.append(f"object {oid}: its chart has no numbers: give \"values\" (real numbers from the facts)")
        if made:                                  # a chart or globe is built from its data, not drawn part by part
            parts = made
            at = [float(v) for v in (list(o.get("at") or [0, 0, 0]) + [0, 0, 0])[:3]]
            half = max(abs(film.part_box(p)[k][0]) for p in made for k in (0, 1)) + 0.3
            hidden = [x["id"] for x in objects if x is not o and x.get("place") == o.get("place") and
                      not x.get("dressing") and not x.get("parent") and
                      abs(float((x.get("at") or [0, 0])[0]) - at[0]) < half and
                      0.2 < float((list(x.get("at") or [0, 0]) + [0, 0])[1]) - at[1] < 3.0]
            if hidden:
                found.append(f"object {oid} (a chart/globe) stands in front of {', '.join(hidden[:3])}: give it its own "
                             "clear spot to the side, so it never hides the line's things")
        least = 1 if single(o) else MIN_PARTS
        if not least <= len(parts) <= MAX_PARTS:
            found.append(f"object {oid} has {len(parts)} parts: build it from {least}-{MAX_PARTS} parts that make "
                         "it recognisable at a glance (use \"repeat\" for rows of the same thing)")
        loose = [n.split(":", 1)[1] for n in film.floating_parts(parts)] \
            if not film._particles(parts) and not made else []
        if loose:
            found.append(f"object {oid}: part{'s' if len(loose) > 1 else ''} {', '.join(loose[:4])} float apart from "
                         "its body: every part touches the rest (a plant ON the table top, a sign ON its post)")
        if SIGNS.search(oid) and not o.get("same_as") and not any(
                isinstance(p, dict) and p.get("shape") == "text" and str(p.get("text", "")).strip() for p in parts):
            found.append(f"object {oid} is a sign/board/screen with nothing on it: give it a \"text\" part saying what it "
                         "shows (\"text\": \"SCORE 9,999\", size z = letter height 0.08-0.25, \"rot\": [90, 0, 0] stands "
                         "it up facing the camera, just in front of the face it's on), or an icon built from parts")
        if symbol(o):
            found.append(f"object {oid} is glowing balls/blobs, a symbol for an idea: show the idea through a real "
                         "thing doing it (a machine, a device, a person at work) instead")
        space = places[o["place"]].get("kind") == "space"
        dims = film.room_dims(places[o["place"]])
        if dims and not _held(o):
            hx, back, front, _ = dims
            x, y = _at(o)[:2]
            if abs(x) > hx - 0.45 or y > back - 0.45 or y < front + 1.2:
                found.append(f"object {oid} at [{x:.1f}, {y:.1f}] is outside its {places[o['place']].get('size', '')} "
                             f"{film.room_style(places[o['place']])} ({o['place']}): its floor is x {-hx + 0.5:.1f}..{hx - 0.5:.1f}, "
                             f"y {front + 1.2:.1f}..{back - 0.5:.1f}")
        mates = [q for q in objects if q.get("place") == o["place"]]
        if parts and not space and not _held(o) and not supported(o, mates):
            low = bottom(o)
            found.append(f"object {oid} {'floats' if low > 0 else 'sinks into the floor'} ({low:+.2f} m): its \"at\" is "
                         "the spot on the floor [x, y, 0] (or the top of the table it stands on) and its parts are "
                         "built up from z=0; only things that really fly get \"float\": true")
    counted = [len([p for p in o.get("parts") or [] if isinstance(p, dict)]) for o in objects
               if not o.get("same_as") and not isinstance(o.get("chart"), dict) and not isinstance(o.get("globe"), dict)]
    if counted and sum(counted) / len(counted) < MIN_AVERAGE_PARTS:
        found.append(f"the models average {sum(counted) / len(counted):.1f} parts: too plain to recognise; the films "
                     f"that worked average 6-9. Give each thing the parts that make it THAT thing (a coffee maker: body, water "
                     "tank, carafe, hot plate, buttons; a robot arm: base, bent upper and lower arm, wrist, gripper "
                     "fingers), at their real angles (\"rot\")")
    for pid in places:
        here = [o for o in objects if o.get("place") == pid and not o.get("far") and not o.get("parent")
                and not o.get("held_by") and not o.get("inside_of") and o.get("parts")]
        for i, a in enumerate(here):
            for b in here[i + 1:]:
                if not _related(a, b) and clash(a, b):
                    found.append(f"{a['id']} and {b['id']} stand in each other in {pid}: move them apart (count "
                                 "their whole size, rows of repeats included); things may touch, never overlap")
    for o in objects:
        twin = next((c for c in cast if c and (o["id"] == c or o["id"].startswith(c + "_") or
                                                c.startswith(o["id"] + "_"))), None)
        if twin:
            found.append(f"object {o['id']} and character {twin} are the same thing twice: keep the character (it "
                         "acts) and drop the object, or the other way round")
    if len(others) > MAX_CAST:
        found.append(f"{len(others)} characters besides OMNI: keep at most {MAX_CAST}, only those the story needs")

    # lines: each a little storyboard (owner, 2026-12-22: "5-10 scenes per 1-2 sentences are also okey if its
    # expressing nicely enough"), each of its shots one clear step of what the line says
    if len(shots) != len(lines):
        found.append(f"{len(shots)} lines of film for {len(lines)} narration lines: write exactly one entry per line, "
                     "in order, each with its \"shots\"")
    flat = []                                          # (tag, shot, line number, its estimated seconds)
    line_places = []
    for n, line in enumerate(shots, 1):
        subs = film.line_shots(line)
        say = lines[n - 1] if n - 1 < len(lines) else ""
        secs = seconds(say)
        if not subs:
            found.append(f"line {n} has no shots")
            line_places.append(set())
            continue
        want, most = shots_wanted(say)
        if frame == "wide":                            # a widescreen chapter may hold a shot a little longer
            want = max(2, want - 1)
        if len(subs) < want:
            found.append(f"line {n} (~{secs:.0f} s) is {len(subs)} shot{'s' if len(subs) > 1 else ''}: break it into at "
                         f"least {want} shots, a storyboard of what it says, each shot ONE clear step with its own camera "
                         "(\"bus arrives > man gets on > walks to the back seat > sits > lights a cigarette > the bus drives "
                         "off > cut: home, he gets off\")")
        elif len(subs) > most:
            found.append(f"line {n} (~{secs:.0f} s) has {len(subs)} shots: at most {most} fit (each at least 0.6 s)")
        shares = [film._vec([x.get("len", 1)], 1, 0.25, 4, 1)[0] for x in subs]
        for k, x in enumerate(subs, 1):
            tag = f"line {n} shot {k}" if len(subs) > 1 else f"line {n}"
            flat.append((tag, x, n, secs * shares[k - 1] / sum(shares)))
        line_places.append({x.get("place") for x in subs})
        # the line is acted out by the story, not by walking about and pulling faces (OMNI never counts)
        doing = [b for x in subs for b in x.get("beats") or [] if isinstance(b, dict) and b.get("who") != MASCOT
                 and ((b.get("id") and _verb(b) not in ACCENTS) or
                      (b.get("who") and _verb(b) not in REACTIONS | TRAVEL | {"enter", "exit"}))]
        if subs and not doing:
            found.append(f"line {n}: nothing in it DOES what the line says (only walking, faces, glows or labels): show "
                         "it as actions, a character using, opening, carrying, kicking, sitting in or driving things, or "
                         "things working (stream, fill, open, shatter, travel)")
        missing = unshown(say, subs)
        if missing:
            found.append(f"line {n} says {', '.join(repr(w) for w in missing[:4])} but no shot of it shows that: give "
                         "each of these a shot of its own where it is SEEN happening (name it in that shot's \"idea\")")
    # places: a film moves around; never three lines in a row in one place
    run, first = 1, 0
    for k in range(1, len(line_places)):
        same = len(line_places[k]) == 1 and line_places[k] == line_places[k - 1]
        run = run + 1 if same else 1
        if run == MAX_RUN + 1:
            found.append(f"lines {k + 1 - MAX_RUN}-{k + 1} all stay in {next(iter(line_places[k]))}: change place at least "
                         f"every {MAX_RUN} lines (another room, a street, a vehicle, a close-up world), even when the "
                         "story is about one room")
    for tag, s, n, secs in flat:
        if not isinstance(s, dict):
            found.append(f"{tag} is not an object")
            continue
        pid = s.get("place")
        if pid not in places:
            found.append(f"{tag}: place \"{pid}\" doesn't exist")
            continue
        here = {o["id"] for o in objects if o.get("place") == pid}
        actors = here | {c for c, v in cast.items() if c != MASCOT and (v.get("place") == pid or
                                                                        c in (s.get("positions") or {}))}
        cam = s.get("camera") if isinstance(s.get("camera"), dict) else {}
        on = cam.get("on") if isinstance(cam.get("on"), list) else []
        # SHOW, never label: a shot about a sign or board that only appears/blinks/glows says nothing a viewer can
        # see happen (owner 2026-12-24: the "CODE FREEZE" board dropping in for "mid code freeze")
        signish = {o["id"] for o in objects if _is_sign(o)}
        if on and all(i in signish for i in on if i in here):
            acts = [b for b in s.get("beats") or [] if isinstance(b, dict)]
            only_shows = all((b.get("id") in signish and _verb(b) in ACCENTS | SHOWS_UP) or
                             (b.get("who") and _verb(b) in REACTIONS) for b in acts)
            if acts and only_shows and any(i in signish for i in on):
                found.append(f"{tag}: it's only a sign/board ({', '.join(i for i in on if i in signish)}) appearing - "
                             "that just repeats the words. SHOW what it means with the story's own things and "
                             "characters (a code freeze = the keyboard frozen in a padlocked ice block, then the robot "
                             "smashes it and types anyway); text only ON a thing in a scene that shows the idea")
        if MASCOT in on or MASCOT in (s.get("positions") or {}) or \
                any(isinstance(b, dict) and MASCOT in (b.get("who"), b.get("to")) for b in s.get("beats") or []):
            found.append(f"{tag}: OMNI is the host OUTSIDE the story (code gives it its own cut-ins): no beats, "
                         "positions or camera for \"omni\" in the story's shots")
        if not any(x in actors for x in on):
            found.append(f"{tag}: camera \"on\" must name the 1-3 things or characters in {pid} the shot is about")
        stray = [x for x in on if x not in actors and x != MASCOT]
        if stray:
            found.append(f"{tag}: camera \"on\" names {', '.join(map(str, stray))}, not in {pid}")
        beats = [b for b in s.get("beats") or [] if isinstance(b, dict)]
        if not str(s.get("idea") or "").strip():
            found.append(f"{tag} has no \"idea\": say in one line what the viewer sees and why it shows the line")
        acts = [b for b in beats if b.get("who") != MASCOT and ((b.get("id") and _verb(b) not in ACCENTS) or
                (b.get("who") and _verb(b) not in REACTIONS))]
        if beats and not acts:
            found.append(f"{tag} only lights up, shakes or reacts ({', '.join(_verb(b) for b in beats)}): give it a "
                         "real action that shows its step of the line (a character sitting, opening, using, carrying, "
                         "kicking; a thing streaming, filling, opening, shattering, driving); glows and faces only accent it")
        if not MIN_BEATS <= len(beats) <= MAX_BEATS:
            found.append(f"{tag} has {len(beats)} beats: give it {MIN_BEATS}-{MAX_BEATS}")
        size = cam.get("shot")
        if size in SPREAD and places[pid].get("kind") != "space" and len(on) > 1:
            # a portrait frame is narrow: the things a medium or close shot is about, side by side as the camera
            # sees them, may be at most about as wide as they are tall, or the shot becomes a view of the room
            spans = []
            for x in on:
                if x in by_id and by_id[x].get("place") == pid and not by_id[x].get("held_by") and not by_id[x].get("far"):
                    cx = _world_xy(by_id[x], by_id)[0]
                    spans.append((cx - _body_r(by_id[x]), cx + _body_r(by_id[x]), _size(by_id[x])[0], x))
                elif x in (s.get("positions") or {}):
                    cx = film._vec(s["positions"][x], 2, -40, 40)[0]
                    spans.append((cx - 0.3, cx + 0.3, 1.15 if (cast.get(x) or {}).get("kind") == "person" else 1.0, x))
            if len(spans) > 1:
                wide_ = max(b for _, b, _, _ in spans) - min(a for a, _, _, _ in spans)
                tall_ = max(max(h for _, _, h, _ in spans), 1.0)
                limit = tall_ * SPREAD[size] * (WIDE_FRAME if frame == "wide" else 1)
                if wide_ > limit:
                    names = sorted(spans, key=lambda t: t[0])
                    what = "even a wide frame holds" if frame == "wide" else "a phone's frame is narrow: at most"
                    found.append(f"{tag}: {names[0][3]} and {names[-1][3]} span {wide_:.1f} m side by side for a "
                                 f"\"{size}\" shot of things {tall_:.1f} m tall ({what} "
                                 f"{limit:.1f} m): move them closer together, or give each its own shot")
        # working at a thing from BEHIND it, the thing above its waist (see WORK_AT)
        for b in beats:
            who, to = b.get("who"), b.get("to")
            if _verb(b) not in WORK_AT or who not in cast or not isinstance(to, str) or to not in by_id:
                continue
            o = by_id[to]
            if DOORISH.search(to) or o.get("held_by") or o.get("parent") or o.get("place") != pid:
                continue
            spot = (s.get("positions") or {}).get(who) or (cast[who].get("at") if cast[who].get("place") == pid else None)
            if not isinstance(spot, (list, tuple)) or len(spot) < 2:
                continue
            look = cast[who].get("look") if isinstance(cast[who].get("look"), dict) else {}
            h_c = (1.46 if cast[who].get("kind") == "person" else 1.1) * float(look.get("size", 1.0) or 1.0)
            h_o = _size(o)[0] + float((_at(o) + [0, 0, 0])[2] or 0)
            if h_o > WAIST * h_c and float(spot[1]) > _world_xy(o, by_id)[1]:
                found.append(f"{tag}: {who} works at {to} from behind it, but {to} is {h_o:.1f} m tall - above "
                             f"{who}'s waist ({WAIST * h_c:.1f} m), so it hides {who}'s body from every front angle and "
                             "the camera ends up behind: make the surface it works at desk height (0.75-0.9 m), or "
                             "stand it beside the thing")
        # xray fades the shell to a ghost: on a thin thing (glasses, a phone) the shell is nearly all of it, its
        # insides were specks, and the shot showed nothing but a stand (2026-12-25)
        for b in beats:
            o = by_id.get(b.get("id")) if _verb(b) == "xray" else None
            if not o:
                continue
            vol = lambda q: max(0.0, float((list(q.get("size") or [0]) + [0, 0, 0])[0])) * \
                float((list(q.get("size") or [0]) + [0, 0, 0])[1]) * float((list(q.get("size") or [0]) + [0, 0, 0])[2])
            parts = [q for q in o.get("parts") or [] if isinstance(q, dict)]
            shells = [q for q in parts if q.get("shell") or q.get("name") == o.get("shell")]
            inner = [q for q in parts if q not in shells and q.get("finish") != "glass"]
            if shells and sum(vol(q) for q in inner) < 0.12 * sum(vol(q) for q in shells):
                found.append(f"{tag}: xray on {o['id']} fades {', '.join(q.get('name', '?') for q in shells[:3])} - nearly "
                             f"all of it - and leaves only specks inside: show its insides with \"extract\" (each part "
                             "comes out, big) or \"explode_view\" instead, or give it bigger insides")
        # a close-up on a thing that stands on a tall stand frames the stand (see STANDS)
        if cam.get("shot") in ("close", "extreme_close"):
            for x in on:
                o = by_id.get(x)
                if not o:
                    continue
                tall_o = _size(o)[0]
                for p in o.get("parts") or []:
                    if isinstance(p, dict) and STANDS.search(str(p.get("name", ""))) and tall_o > 0.3:
                        top = film._box(p)[1][2]
                        if top > 0.55 * tall_o:
                            found.append(f"{tag}: a \"{cam['shot']}\" shot on {x} frames its {p['name']} ({top:.1f} of "
                                         f"its {tall_o:.1f} m): make the {p['name']} its own object and give {x} "
                                         f"\"parent\": that stand, so the close-up frames the thing itself")
                            break
        for b in beats:
            if _verb(b) == "act":
                keys = [k for k in b.get("keys") or [] if isinstance(k, dict) and k.get("pose")]
                bad = sorted({x for k in keys for x in k["pose"] if x not in film.ACT_LIMITS})
                if len(keys) < 2:
                    found.append(f"{tag}: the invented action \"{b.get('name', 'act')}\" needs 2-12 key poses (\"keys\": "
                                 "[{\"t\", \"pose\": {...}}, ...]) that show the move step by step")
                elif bad:
                    found.append(f"{tag}: the invented action \"{b.get('name', 'act')}\" uses unknown controls "
                                 f"{', '.join(bad)}: only {', '.join(film.ACT_LIMITS)}")
        slow = [_verb(b) for b in beats if b.get("who") and _verb(b) in LONG_ACTS]
        if slow and secs < LONG_SECS:
            found.append(f"{tag} ({secs:.1f} s) is too short for {slow[0]}: give that shot a bigger \"len\" "
                         f"(at least ~{LONG_SECS:.1f} s of the line) or split the line differently")
        labels, ends = 0, {}
        for b in beats:
            do = _verb(b)
            who, oid = b.get("who"), b.get("id")
            if who:
                if do not in film.CHARACTER_VERBS:
                    found.append(f"{tag}: \"{do}\" is not a character verb ({who})")
                elif who not in actors and who != MASCOT:
                    found.append(f"{tag}: {who} acts but isn't in {pid}")
            elif oid:
                if do not in film.OBJECT_VERBS:
                    found.append(f"{tag}: \"{do}\" is not an object verb ({oid})")
                elif oid not in here:
                    found.append(f"{tag}: {oid} acts but isn't in {pid} (each place has its own objects; a thing "
                                 "seen again elsewhere is a new object with \"same_as\")")
                elif do in MOVERS and not moves_itself(by_id[oid], places[pid].get("kind", "room")):
                    found.append(f"{tag}: {oid} can't \"{do}\" (only things that move by themselves do: vehicles, "
                                 "balls, flying things, things in space; a \"front\" doesn't make an arm or a machine "
                                 "drive); show it on the spot instead (open, stream, spin a part, shake) or let a "
                                 "character carry or push it")
                if do == "orbit" and isinstance(b.get("to"), str) and b["to"] in by_id:
                    # its circle never runs through something else standing there (2026-12-23: a boat ploughed
                    # through rocks)
                    cx, cy = _world_xy(by_id[b["to"]], by_id)
                    ring = film._vec([b.get("radius", 2.0)], 1, 0.2, 40, 2.0)[0]
                    me_r = _body_r(by_id[oid])
                    for o2 in objects:
                        if o2["id"] in (oid, b["to"]) or o2.get("place") != pid or _held(o2):
                            continue
                        ox_, oy_ = _world_xy(o2, by_id)
                        if abs(math.dist((ox_, oy_), (cx, cy)) - ring) < _body_r(o2) + me_r:
                            found.append(f"{tag}: {oid} orbits {b['to']} at radius {ring:.1f} m straight through "
                                         f"{o2['id']}: change the radius or move {o2['id']} off its circle")
                            break
                if do in TARGETED and b.get("to") is not None:
                    key = str(b["to"])
                    if key in ends and ends[key] != oid:
                        found.append(f"{tag}: {ends[key]} and {oid} both move to {b['to']}: two things never "
                                     "end in one spot")
                    ends[key] = oid
                    if isinstance(b["to"], (list, tuple)) and len(b["to"]) >= 2:
                        tx, ty = film._vec(b["to"], 3, -40, 40)[:2]
                        near = [o["id"] for o in objects if o.get("place") == pid and o["id"] != oid
                                and abs(_at(o)[0] - tx) < SPOT and abs(_at(o)[1] - ty) < SPOT]
                        if near:
                            found.append(f"{tag}: {oid} moves to {b['to']}, onto {near[0]}: end it beside things, "
                                         f"at least {SPOT} m away")
            if b.get("label"):
                labels += 1
                if len(str(b["label"]).split()) > LABEL_WORDS:
                    found.append(f"{tag}: label \"{b['label']}\" is over {LABEL_WORDS} words")
                if CLUTTER.search(str(b["label"])):
                    found.append(f"{tag}: label \"{b['label']}\" carries a date or brackets: just the plain fact "
                                 "(\"+85%\", \"GRID FULL\")")
        if labels > MAX_LABELS:
            found.append(f"{tag} has {labels} labels: at most {MAX_LABELS} per shot")
    # cutting: one shot to the next always changes something (size, side or subject); wides are allowed, not forced
    seq = [s for _, s, _, _ in flat if isinstance(s, dict)]
    tags = [t for t, s, _, _ in flat if isinstance(s, dict)]

    def look_of(s):
        c = s.get("camera") if isinstance(s.get("camera"), dict) else {}
        return (s.get("place"), c.get("shot"), c.get("side"), tuple(sorted(map(str, c.get("on") or []))))
    for k in range(1, len(seq)):
        if look_of(seq[k]) == look_of(seq[k - 1]) and look_of(seq[k])[1]:
            found.append(f"{tags[k - 1]} and {tags[k]} are the same picture (\"{look_of(seq[k])[1]}\" on the same things "
                         "from the same side): change the shot size, the side or what it's on at every cut")
    sizes = [(s.get("camera") or {}).get("shot") if isinstance(s.get("camera"), dict) else None for s in seq]
    if sizes and sum(1 for x in sizes if x in WIDE) < len(sizes) * MIN_WIDE_SHARE:
        found.append(f"only {sum(1 for x in sizes if x in WIDE)} of {len(sizes)} shots are wide or establishing: at least "
                     "one in eight should show the whole place (establish each place wide, then go in)")
    lit = sum(1 for s in seq for b in s.get("beats") or [] if isinstance(b, dict) and _verb(b) == "highlight")
    if lit > MAX_HIGHLIGHTS:
        found.append(f"\"highlight\" is used {lit} times: at most {MAX_HIGHLIGHTS} in a film; show the part working instead "
                     "(stream into it, spin it, open it, heat it)")
    # acting (owner, 2026-12-19: "the actings are very non dramatic ... the bot just pushes the fridge away"): when
    # characters handle things, at least one of those moments is dramatic, and each dramatic one is physically
    # possible (a character can kick, stomp on or lift a thing about its own size, not a building)
    handled = [(t, b) for t, s in zip(tags, seq) for b in s.get("beats") or []
               if isinstance(b, dict) and b.get("who") and _verb(b) in HANDLES]
    if handled and not any(_verb(b) in DRAMATIC for _, b in handled):
        t0, b0 = handled[0]
        found.append(f"{t0}: {b0['who']} only {_verb(b0)}es {b0.get('to')}: make the big moment dramatic — kick it "
                     "away, stomp on it and crush it, or hurl it out of the scene — not a polite push")
    for t, b in handled:
        if _verb(b) in DRAMATIC and isinstance(b.get("to"), str) and b["to"] in by_id:
            tall, wide = _size(by_id[b["to"]])
            if tall > DRAMA_MAX[_verb(b)] or wide > DRAMA_MAX[_verb(b)] * 1.5:
                found.append(f"{t}: {b['who']} can't {_verb(b)} {b['to']} ({tall:.1f} m tall, {wide:.1f} m wide): "
                             f"only things up to about {DRAMA_MAX[_verb(b)]} m; pick a smaller thing or another action")
    # one move at a time, in story order (owner, 2026-12-19: the robot "started walking towards the fridge ... then
    # suddenly turned"): a kick, stomp, hurl, push or pull goes to its thing by itself, so a walk somewhere else
    # just before it is cut short and reads as a glitch
    for t, s in zip(tags, seq):
        bs = sorted([b for b in s.get("beats") or [] if isinstance(b, dict) and b.get("who")],
                    key=lambda b: float(b.get("at", 0) or 0))
        for i, b in enumerate(bs):
            if _verb(b) not in TRAVEL:
                continue
            nxt = next((x for x in bs[i + 1:] if x["who"] == b["who"] and _verb(x) in HANDLES - {"pick_up", "throw"}), None)
            if nxt is not None and nxt.get("to") != b.get("to"):
                found.append(f"{t}: {b['who']} heads for {b.get('to')} and then {_verb(nxt)}s {nxt.get('to')} before "
                             f"getting there: a {_verb(nxt)} goes to its thing by itself — put the trip to {b.get('to')} "
                             "in the shot after it (one move at a time, in story order)")
    if seq and closing:
        last = (seq[-1].get("camera") or {}).get("shot") if isinstance(seq[-1].get("camera"), dict) else None
        if last not in WIDE:
            found.append(f"{tags[-1]} (the closing question's last shot) must be wide or establishing: the subject whole "
                         "in its world")
    return found


def autofix(shots: list, world: dict, closing: bool = True) -> list[str]:
    """The fixes code can make safely, in place, after the repair round. -> notes for the owner's checklist."""
    notes: list[str] = []
    places = {p.get("id"): p for p in world.get("places") or [] if isinstance(p, dict)}
    objects = [o for o in world.get("objects") or [] if isinstance(o, dict) and o.get("id")]
    for o in objects:                                  # grounded: stands on the floor (or on what holds it up)
        low = bottom(o)
        space = places.get(o.get("place"), {}).get("kind") == "space"
        mates = [q for q in objects if q.get("place") == o.get("place")]
        if not space and not _held(o) and low is not None and not supported(o, mates):
            at, lowest = _at(o), low - _at(o)[2]      # the spot goes to the floor, the parts start at z=0
            o["at"] = [at[0], at[1], 0]
            for p in o.get("parts") or []:
                if isinstance(p, dict):
                    q = (list(p.get("at") or [0, 0, 0]) + [0, 0, 0])[:3]
                    p["at"] = [q[0], q[1], round(float(q[2]) - lowest, 3)]
            notes.append(f"{o['id']} was off the floor by {low:+.2f} m: set on it")
    by_id = {o["id"]: o for o in objects}
    chars = {c.get("id") for c in world.get("cast") or [] if isinstance(c, dict)}
    for n, s in enumerate(film.flat_shots(shots), 1):
        pid = s.get("place")
        here = {o["id"] for o in objects if o.get("place") == pid}
        kept, labelled, ends = [], 0, set()
        for b in s.get("beats") or []:
            if not isinstance(b, dict):
                continue
            do = film.SYNONYMS.get(str(b.get("do", "")).lower(), str(b.get("do", "")).lower())
            oid = b.get("id")
            if MASCOT in (b.get("who"), b.get("to")):
                notes.append(f"shot {n}: OMNI's '{do}' left out (it is the host, outside the story)")
                continue
            if oid and oid not in here:
                notes.append(f"shot {n}: {oid} isn't in {pid}; its '{do}' dropped")
                continue
            if oid and do in MOVERS and not moves_itself(by_id[oid], places.get(pid, {}).get("kind", "room")):
                notes.append(f"shot {n}: {oid} can't move by itself; '{do}' became a highlight")
                b = {k: v for k, v in b.items() if k not in ("to", "speed", "dir", "tilt", "radius", "turns", "via")}
                b["do"] = "highlight"
            if oid and do in TARGETED and b.get("to") is not None:
                if str(b["to"]) in ends:
                    notes.append(f"shot {n}: {oid} would end where another thing ends; its '{do}' dropped")
                    continue
                ends.add(str(b["to"]))
            if b.get("label") and CLUTTER.search(str(b["label"])):
                plain_label = re.sub(r"(?:\s+(?:by|in|until|since|of|for|at|to|from))+\s*$", "",
                                     " ".join(CLUTTER.sub("", str(b["label"])).split()), flags=re.I)
                b = {k: v for k, v in b.items() if k != "label"} | ({"label": plain_label} if plain_label else {})
            if b.get("label"):
                if labelled >= MAX_LABELS:
                    b = {k: v for k, v in b.items() if k != "label"}
                labelled += 1
            kept.append(b)
        s["beats"] = kept
        cam = s.get("camera") if isinstance(s.get("camera"), dict) else {}
        if isinstance(cam.get("on"), list):
            mine = [x for x in cam["on"] if x in here or (x in chars and x != MASCOT)]
            if not any(x in here for x in mine):
                mine = (list(dict.fromkeys(b["id"] for b in kept if b.get("id"))) or
                        [o["id"] for o in objects if o.get("place") == pid][:1])
            cam["on"] = mine[:3]
            s["camera"] = cam
    ending = film.line_shots(shots[-1]) if shots and closing else []
    if ending:
        cam = ending[-1].setdefault("camera", {})
        if isinstance(cam, dict) and cam.get("shot") not in ("wide", "establishing"):
            cam["shot"] = "wide"
            notes.append("the closing question's shot widened")
    return notes
