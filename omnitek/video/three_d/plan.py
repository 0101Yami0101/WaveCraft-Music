"""The 3D film plan: Gemini directs, designs and stages the whole Short as data; this module writes its brief and
checks what comes back, so the Blender builder (video/three_d/build.py) only ever sees a valid plan.

Pure Python (no bpy): runs in the pipeline and in tests."""
import math
import re

OBJECT_VERBS = {
    "appear", "grow_in", "drop_in", "slide_in", "rise_up", "vanish", "fade_in", "fade_out", "move_to", "hop_to", "fly_to",
    "spin", "shake", "wobble", "bounce", "grow", "shrink", "squash", "open", "pop_off", "explode_view", "assemble",
    "shatter", "xray", "glow", "pulse", "flash", "blink", "dim", "heat", "overheat", "cool", "melt", "charge", "fill",
    "fire", "stream", "connect", "beam", "disconnect", "collide", "knock_over", "count_up", "orbit", "smoke", "sparks",
    "follow", "travel", "extract", "put_back", "highlight", "burn", "drag", "change_text", "chart_up", "pin_drop",
    "measure", "stack", "accumulate",
}
CHARACTER_VERBS = {
    "enter", "exit", "walk_to", "run_to", "look_at", "point_at", "tap", "present", "push", "pull", "pick_up", "put_down",
    "throw", "kick", "stomp", "hurl", "jump", "celebrate", "dizzy", "surprised", "scared", "cheer", "shrug", "think", "facepalm", "wipe_sweat",
    "hot", "tired", "wave", "talk", "sit", "type", "hold_up", "crouch", "point_up", "xray",
    # everyday story actions (acts.py, owner 2026-12-22: "every action every movement should express what is meant")
    "sit_on", "stand_up", "lie_down", "sleep", "get_in", "get_out", "open", "use", "phone", "drink", "eat", "smoke",
    "light", "give", "fall", "run_away", "chase", "climb_on", "hide", "knock", "nod", "shake_head", "laugh", "cry",
    "angry", "read", "write", "dance", "glance", "show_on_face",
    "act",    # LAYER 4 (owner, 2026-12-23): an action the film invents itself, as timed key poses (see ACT_LIMITS)
}
SYNONYMS = {"pop_in": "appear", "show": "appear", "fall_in": "drop_in", "disappear": "vanish", "light_up": "glow",
            "explode": "shatter", "break": "shatter", "send": "stream", "flow": "stream", "zap": "fire", "spike": "fire",
            "crash_into": "collide", "hit": "collide", "topple": "knock_over", "fall_over": "knock_over",
            "power_down": "dim", "go_to": "walk_to", "carry": "pick_up", "grab": "pick_up", "drop": "put_down",
            "release": "put_down", "point": "point_at", "touch": "tap", "rattle": "shake", "lift_lid": "open",
            "x_ray": "xray", "reveal_inside": "xray", "sweat": "wipe_sweat", "shiver": "scared", "fan": "hot",
            "drive": "travel", "fly": "travel", "cruise": "travel", "sail": "travel", "roll": "travel",
            "revolve": "orbit", "circle": "orbit", "take_out": "extract", "lift_out": "extract", "pull_out": "extract",
            "come_out": "extract", "focus": "highlight", "spotlight": "highlight", "see_through": "xray",
            "transparent": "xray", "put_in": "put_back", "go_back": "put_back", "incinerate": "burn",
            "burn_up": "burn", "reentry": "burn", "re_enter": "burn", "catch_fire": "burn", "wind": "drag",
            "air_drag": "drag", "airflow": "drag", "air_flow": "drag", "blow": "drag",
            "punt": "kick", "kick_away": "kick", "boot": "kick", "crush": "stomp", "jump_on": "stomp",
            "stomp_on": "stomp", "flatten": "stomp", "toss": "hurl", "yeet": "hurl", "throw_out": "hurl",
            "fling": "hurl", "chuck": "hurl",
            "sit_down": "sit_on", "take_a_seat": "sit_on", "get_up": "stand_up", "lie": "lie_down", "nap": "sleep",
            "board": "get_in", "get_into": "get_in", "climb_in": "get_in", "alight": "get_out", "get_off": "get_out",
            "climb_out": "get_out", "operate": "use", "press": "use", "call": "phone", "sip": "drink", "bite": "eat",
            "puff": "smoke", "ignite": "light", "hand_over": "give", "pass": "give", "trip": "fall",
            "flee": "run_away", "escape": "run_away", "pursue": "chase", "climb": "climb_on", "knock_on": "knock",
            "giggle": "laugh", "sob": "cry", "rage": "angry", "yes": "nod", "no": "shake_head"}
# What makes a sentence move (owner, 2026-12-17: "very less activity ... just showing the objects with some slight
# glow or slight animations"): a sentence needs at least one of these; glows, pulses and wobbles only accent them.
MOTION = {"travel", "orbit", "move_to", "hop_to", "fly_to", "follow", "collide", "knock_over", "extract", "put_back",
          "open", "pop_off", "explode_view", "assemble", "shatter", "stream", "fire", "drop_in", "slide_in", "rise_up",
          "xray", "highlight", "melt", "charge", "fill", "count_up", "connect", "beam", "spin", "grow", "shrink",
          "walk_to", "run_to", "enter", "exit", "push", "pull", "pick_up", "put_down", "throw", "jump", "tap", "burn",
          "drag", "kick", "stomp", "hurl", "chart_up", "pin_drop", "stack"}
SHAPES = {"box", "round_box", "cylinder", "sphere", "ellipsoid", "capsule", "cone", "torus", "plane", "blob", "tube", "text", "lathe", "extrude"}
FINISHES = {"matte", "plastic", "metal", "chrome", "rubber", "glass", "glow", "screen", "organic", "blink", "earth"}
PLACE_KINDS = {"room", "inside", "outdoor", "void", "space"}
# what an outdoor place's far surroundings are made of (kit.scenery builds them, low-poly, well behind the action)
SCENERY = ("hills", "mountains", "forest", "city", "street", "industrial", "power_lines", "sea", "desert", "farmland",
           "snow")
# Rooms are real interiors (owner, 2026-12-22: five places "looked like a single scene": every room was the same 18 m
# hall). A room has a style (its walls, floor, ceiling, windows, door and built-in furniture: rooms.py) and a size.
# size: (half width x, back wall y, front wall y, ceiling height) in metres from the place's centre
ROOM_SIZES = {"small": (4.4, 4.6, -5.6, 3.0), "medium": (6.6, 6.8, -8.4, 3.6), "large": (9.0, 9.0, -13.0, 8.0)}
# style: (default size, words that name it in a place's id or dressing)
ROOM_STYLES = {
    "office": ("medium", ("office", "workspace", "startup", "cubicle", "desk", "dev_", "coworking", "meeting")),
    "living_room": ("medium", ("living", "lounge", "home", "apartment", "flat", "house_inside", "sofa")),
    "kitchen": ("small", ("kitchen", "pantry")),
    "bedroom": ("small", ("bedroom", "bed_room", "dorm")),
    "bathroom": ("small", ("bathroom", "toilet", "restroom", "washroom")),
    "lab": ("medium", ("lab", "laborator", "research", "clean_room", "cleanroom")),
    "server_room": ("large", ("server", "data_cent", "datacent", "data_hall", "rack")),
    "control_room": ("medium", ("control", "mission", "ops_room", "command", "monitoring", "newsroom")),
    "warehouse": ("large", ("warehouse", "depot", "storage", "fulfil", "stockroom")),
    "factory": ("large", ("factory", "plant_floor", "assembly", "fab", "workshop_floor", "mill", "foundry")),
    "garage": ("medium", ("garage", "workshop", "repair", "mechanic")),
    "classroom": ("medium", ("class", "school", "lecture", "university")),
    "shop": ("medium", ("shop", "store", "supermarket", "market", "grocery", "mall", "bank")),
    "cafe": ("medium", ("cafe", "coffee", "restaurant", "diner", "bar_", "canteen")),
    "hospital": ("medium", ("hospital", "clinic", "ward", "doctor", "surgery")),
    "bus_interior": ("small", ("bus_inside", "inside_bus", "bus_interior", "bus_cabin", "on_bus")),
    "train_interior": ("small", ("train_inside", "inside_train", "train_interior", "carriage", "metro_car", "subway_car")),
    "plane_cabin": ("small", ("plane_inside", "cabin", "inside_plane", "aircraft_interior")),
    "studio": ("small", ("studio",)),
    "hall": ("large", ("hall", "arena", "gym", "hangar")),
}
VEHICLE_ROOMS = {"bus_interior", "train_interior", "plane_cabin"}     # long and narrow: an aisle down the middle


def room_style(place: dict) -> str | None:
    """A room's style: as given, else guessed from its id and dressing, else None (the old plain hall)."""
    if place.get("kind", "room") != "room":
        return None
    if place.get("style") in ROOM_STYLES:
        return place["style"]
    words = (str(place.get("id", "")) + " " + str(place.get("dressing", ""))).lower()
    for style, (_, names) in ROOM_STYLES.items():
        if any(n in words for n in names):
            return style
    return None


def room_dims(place: dict) -> tuple[float, float, float, float] | None:
    """(half width, back y, front y, ceiling) of a styled room, else None. A vehicle's inside is narrow and long."""
    style = room_style(place)
    if not style:
        return None
    size = place.get("size") if place.get("size") in ROOM_SIZES else ROOM_STYLES[style][0]
    if style in VEHICLE_ROOMS:
        return (1.5 if style != "plane_cabin" else 1.8, 7.0, -7.5, 2.4)
    return ROOM_SIZES[size]


SHOTS = {"extreme_close", "close", "medium", "wide", "establishing"}
MOVES = {"push_in", "pull_out", "orbit", "crane_up", "track", "dive_into", "zoom_to", "reveal", "static",
         "crash_zoom", "dolly_zoom"}
CUTS = {"whip", "wipe", "match"}          # how a shot comes in, beyond a plain cut (camera "cut")
SPOTS = {"head", "chest", "hand", "body"}
ANGLES = {"eye", "high", "low", "top", "pov", "ots"}
SIDES = {"left", "right", "side", "front"}
FACES = {"normal", "wide", "happy", "squint", "angry", "sad", "closed", "dizzy", "wink"}
MAX_INSTANCES = 2600          # parts after repeats, across the film: keeps a render inside a few minutes
MAX_EXTRAS = 16               # background characters across the film
EXTRA_ACTIVITIES = {"wander", "work", "carry_loop", "walk_path", "cheer"}
GEAR = {"hardhat", "cap", "antenna", "backpack", "goggles", "toolbelt", "scarf", "crate_back", "headset", "badge"}

BRIEF = """You are the director, set designer and animator of a 3D animated explainer Short: a stylised, soft-lit
low-poly toy world (think a premium mobile-game / Pixar short look). The narration is fixed; you decide what the
viewer SEES, second by second. The film is built from your plan by code, so follow the format exactly.

TITLE: {title}
NARRATION ({n} sentences, with how long each one is on screen):
{lines}

WHAT MAKES IT GOOD (this is the whole job): a little MOVIE of the script, not objects on display.
1. EVERY SENTENCE IS A MOVING SHOT THAT ACTS OUT WHAT IT SAYS. Each sentence has at least one real MOTION that
   carries its meaning and runs through most of the sentence: things travel, orbit, open up, come apart, come out,
   turn see-through, collide, get carried, flow along a path. Glow, pulse, blink, dim, wobble and shake are only
   accents ON TOP of a motion, never the whole sentence. A sentence of things sitting still and glowing is rejected.
2. SHOW THINGS IN THEIR REAL WORLD, DOING WHAT THEY REALLY DO, then go in on the detail. Like a documentary camera:
   - satellites: a globe with several satellites ORBITING it (orbit, tilt, turns) -> the camera zooms to the one we
     talk about (move "zoom_to", "end_on": its id) -> close on its parts doing their job (its scoop takes in air:
     a stream of particles into it; its thruster fires) -> next idea.
   - the brain: never a brain lying on a table. A PERSON whose head glows: the brain is "inside_of" that person
     ("spot": "head"); the person turns see-through (character verb xray) so the glowing brain shows; the camera
     pushes in; the brain is lifted OUT (extract) and turns in front of us so its parts can be shown (highlight).
   - a car engine: a car DRIVES along a road (travel) -> the camera follows it (move "track") -> the hood opens
     (open) or turns see-through (xray) -> the engine part we explain lights up while the rest turns to glass
     (highlight) -> the part comes out to the viewer (extract) -> it works in front of us (spin, fire, stream).
   Keep the story flowing from sentence to sentence with the same things: the satellite from the wide shot is the
   one we go inside later.
2a. WHO DOES IT: the subject of each line is the thing that acts in its sentence. "It", "they", "this" mean what
   the lines before were about (in a Short about a satellite, "it cleans up its own debris by burning it" is THAT
   satellite, at the end of its life, sinking and burning up). Never hand the action to an unrelated stand-in prop
   floating nearby. If a line is unclear, show its plain, literal meaning about the subject of the Short.
2b. CAUSE, THEN EFFECT, ALWAYS VISIBLE, AND PHYSICS IS REAL. Show WHY something happens before WHAT happens:
   debris burning up = the piece sinks into the air -> "drag" (air streaks rushing over it) -> "burn" (it glows,
   trails real fire and burns away to nothing); never pieces simply breaking and hanging there. Things obey their
   place: in rooms and outdoors pieces fall and land; in space they keep drifting; only the upper air burns things.
   Effects are real fire, smoke, air streaks and embers (the builder makes them): never stand-in cubes or circles.
3. ACCURATE AND MEANINGFUL: make abstract ideas concrete with ONE clear visual metaphor per idea, built from real-looking things, and keep it
   consistent when it returns. Show the MECHANISM, not a mood ("training follows the slope" is a ball rolling down
   a hill into a valley). Never decorative symbols, random blocks, or props that explain nothing.
4. Real things look like real things. You DESIGN each object in words (a modeller builds it): shape, the parts that
   make it recognisable, materials and colours, e.g. "a tall matte-black server cabinet: perforated front door,
   8 rows of tiny blinking green LEDs, side vents, blue cables out the top". Name the parts your verbs use
   ("parts_named": wheels, hood, intake_scoop, thruster...); wheels, rotors and fans spin by themselves when the
   thing travels. TRUE SCALE: every object is its real size next to the 1 m robot and 1.15 m person (a CPU 4-5 cm,
   a phone 15 cm, a brain 15 cm, a car 4.5 m). Never enlarge a thing to make it visible: frame it with a close shot,
   extract it, or go inside it. The one exception is a GLOBE: a planet is a 2-4 m globe that small things orbit.
5. Depth: foreground, middle and background in every place; repeat things for scale (rows of racks, a field of
   neurons, traffic on a road). Props stand on floors, tables, shelves; nothing hangs in mid-air unless it flies or
   orbits. Things never stand inside each other: leave space between them.
6. Journeys of scale: dive INTO things (move "dive_into"), then play the next sentence in a place of kind "inside"
   that is that thing's interior at character scale. Come back out later.
7. CHARACTERS ONLY WHERE THEY BELONG. People and robots work in labs, streets, control rooms, factories; in SPACE
   only astronauts in suits (a robot or a lab coat floating by a satellite is absurd). OMNI, the channel's mascot
   (cast id "omni", a small robot with a glowing infinity face), is in EVERY film: it greets the viewer in the
   first sentence, reacts at 1-2 key moments (surprised, think, point, cheer: give "face" too: happy, wide, squint,
   closed) and waves goodbye on the last line. It may go anywhere, space included (it wears its space helmet
   there). It stays at the side of the action, never in front of it; most shots are about the things. Other roles
   get their own character looking like what they are (a researcher in a lab coat, a mechanic in overalls).
   Use 1-4 cast characters, and "extras" with an activity to make places alive.
8. Camera tells the story: establish wide, then go in; vary shots and sides; never the same shot twice in a row.
   "track" follows a moving subject. "zoom_to" starts on a group ("on") and ends close on one of them ("end_on").
   "reveal" starts close on the first id in "on" and pulls back to show the rest (cause -> consequence, a part ->
   the whole). Don't always push in: when two things interact, frame them together; leave "move" out and the
   camera picks a varied one. Frame generously: shots are never cramped; when many things act, the shot is wider.
9. EFFECTS READ AT A GLANCE: particles, atoms and data are small COLOURED glowing bits (cyan, green, violet),
   never white (white dots are stars); a stream into a machine goes in its intake (name that part) and out its
   exhaust. Shakes and shudders are short and gentle accents.
   Text: at most one tiny label in a sentence (<=3 words, numbers welcome: "20 W"), only where it adds a fact.
   Speech bubbles ("say", <=4 words) at most twice in the film.
10. The LAST sentence asks the viewer a question: show the subject whole in its world again (wide), e.g. the
   satellite orbiting Earth, the car driving off, so the viewer has something to think about.
11. Characters handle things for real: a phone is held in a hand ("held_by"), a crate is picked up and carried,
   a ball rolls along its track ("follow"), a heart sits in a chest ("inside_of", "spot": "chest").

WORLD RULES: metres; Z is up; each place's floor is z=0; the robot is 1 m tall, a person 1.15 m — size everything
relative to them. In a place, x runs -4..4 (left..right on screen), y runs -3 (near the camera) .. 6 (far). The
camera looks from -y towards +y. An object's "at" is its centre; its parts' "at" are relative to that centre.
In an outdoor place about a street or road, the road runs left-right along x from y=2 to y=7 (lanes near y=3.3 and
y=5.7) and the pavement is y<1.9: vehicles drive ON the road (travel dir left|right), people walk on the pavement.

JSON FORMAT (output ONLY this JSON):
{{
 "places": [{{"id": "server_hall", "kind": "room"|"inside"|"outdoor"|"space"|"void" (space: orbit, re-entry,
             anything above the sky: stars, Earth's curve below, nothing stands on a floor), "floor": "#hex", "wall": "#hex",
             "sky": "#hex (background colour)", "light": "#hex (key light tint)", "accent": "#hex (rim light / glow)",
             "fog": 0.0-1.0, "dressing": "what surrounds the action",
             "time": "day"|"golden"|"dusk"|"night"|"overcast" (its light and sky: a night city glows, a golden hour
             is warm; rooms by day get sunbeams with dust through their windows),
             "weather": "clear"|"rain"|"snow"|"fog" (outdoors: real falling rain or snow, a wet glossy street),
             "ground": "land"|"water"|"shore" (outdoors: "water" is a real, moving water surface everywhere, for a
             lake, sea, river or boat race: boats float and bob on it and leave a wake; "shore" is land in front
             (y < 2.2, where people stand) and water beyond. Anything on water MUST be in a water or shore place)}}],
 "mood": "hopeful"|"scary"|"funny"|"serious"|"mysterious"|"epic"|"calm" (the whole film's colour grade),
 "objects": [{{"id": "rack", "place": "server_hall", "at": [x,y,z], "turn": degrees about Z,
              "size": [x,y,z] (its overall box in metres), "design": "how it looks, part by part (see rule 3)",
              "search": "2-4 plain words to find a ready-made 3D model of it, e.g. 'human brain', 'street lamp';
                         \"\" for abstract or invented things (graphs, paths, data blocks, metaphors)",
              "parts_named": ["door", "charge_meter"] (parts your verbs target by name: open/pop_off/charge/count_up),
              "same_as": "id of an earlier object that is the SAME real thing" (the Earth seen as a globe and then
                         as the planet below a satellite; the same car in two places): reused, never modelled twice.
                         Only things meant to differ (two different cars to compare) get their own designs,
              "front": "+x"|"-x"|"+y"|"-y" (anything that travels or orbits: which way its nose points in its design;
                       it always moves nose first. Name nose parts intake/nose/cockpit/hood and tail parts
                       thruster/exhaust/tail too: streams go IN the intake and OUT the exhaust),
              "far": true|false (a body far away in the sky: the Sun, a moon seen from a planet, a distant
                     planet, mountains on the horizon. It is moved out to a believable distance and size, in the
                     direction of its "at", and is backdrop the camera never frames on. The Sun is always far unless
                     something travels to it; false keeps it near, e.g. two planets side by side to compare sizes),
              "shell": "which part is the outer casing that xray fades (if you use xray)",
              "parent": "other object id (optional: then 'at' is relative to it)", "float": true (only if it flies),
              "encases": "character id" (optional: this thing holds that character INSIDE it - frozen in a block of
                         ice, trapped in a glass tube, caged; give it the character's spot as its "at"),
              "pickup": "+100" (optional: a target, coin, ring or power-up. Whatever passes THROUGH it makes it pop
                        with this text and a ding, then it comes back a moment later: points being scored SHOWN),
              "counter": "object id (optional, with pickup: the score/meter whose number goes up by the pickup's
                         amount at every pop. Parent that counter to whoever earns it, floating over it, rather
                         than putting it on a board somewhere else)",
              "held_by": "character id (optional: it sits in that character's hand)",
              "inside_of": "character or object id (optional: it sits INSIDE it, shrunk to fit: a brain in a head,
                            an engine under a hood, a battery in a phone)", "spot": "head"|"chest"|"hand" (for a
                            character host)}}],
 "cast": [{{"id": "omni", "kind": "robot"|"person", "place": "server_hall", "at": [x,y], "role": "what it is/does",
           "frozen": true (optional: it stands frozen still in its first pose the whole film - no habits, no
           blinks, no head turns: time stopped, a crowd turned to ice, everyone holding their breath),
           "look": {{ROBOT: "body": "box"|"round"|"tall"|"cube", "head": "box"|"round"|"dome", "face": "screen"|"visor"|
                    "cyclops", "color": "#hex", "trim": "#hex", "eyes": "#hex", "size": 0.4-1.5,
                    PERSON: "outfit": "shirt"|"labcoat"|"hoodie"|"suit"|"vest", "hair_style": "short"|"long"|"bun"|
                    "curly"|"bald", "hair": "#hex", "skin": "#hex", "pants": "#hex", "glasses": true|false, "size",
                    BOTH: "gear": ["hardhat","cap","antenna","backpack","goggles","toolbelt","scarf","crate_back",
                    "headset","badge"]}}}}],
 "extras": [{{"id": "couriers", "place": "chip_city", "kind": "robot"|"person", "count": 1-6, "look": {{...as cast}},
             "activity": "wander"|"work"|"carry_loop"|"walk_path"|"cheer", "gag": "trip"|"nap"|"dance"|"argue"
             (optional: one of them plays a little background story of its own — a quiet joke for the rewatch),
             "area": [x0,y0,x1,y1] (keep them out of
             the main action: sides |x|>3 or behind y>3), "at": "object id they work at (work)",
             "from": "object id", "to": "object id" (carry_loop: they carry loads from one to the other and back),
             "carry_color": "#hex"}}],
 "sentences": [{{"n": 1, "idea": "one line: what the viewer sees and why it shows the sentence",
                "place": "server_hall", "positions": {{"omni": [x,y]}} (where characters start this sentence),
                "camera": {{"shot": SHOT, "on": ["ids the shot is about"], "move": MOVE, "angle": ANGLE, "side": SIDE,
                           "end_on": ["id"] (zoom_to only: what the shot ends close on)}},
                "beats": [{{"at": 0.0-0.95 (when, as a share of the sentence), "dur": seconds,
                           "id": "object id" OR "who": "character id", "do": VERB, ...verb fields}}]}}]
}}
Places: also give each place "dressing": what fills it around the action for depth (background walls of racks,
  shelves, pipes, plants, windows; low foreground things) — the modeller builds that too.
COLOURS: places are deep, calm and desaturated (navy, charcoal, slate, plum, dark teal); hero objects carry the
  saturated colour and the light. One accent colour per place.
SHOT: extreme_close, close, medium, wide, establishing.   MOVE: push_in, pull_out, orbit, crane_up, track, dive_into,
  zoom_to, static, crash_zoom (holds, then slams in on the subject: a shock, a reveal), dolly_zoom (the subject stays
  the same size while the world behind it stretches: the moment someone realises something awful).
  ANGLE: eye, high, low, top, pov (we see through a character's eyes: add "from": its id), ots (over a character's
  shoulder at what it faces: add "from": its id).   SIDE: left, right, side, front.
  CUT (how the shot comes in): true (a plain cut), "whip" (a fast whip pan from the last shot: energy, a jump in
  time), "wipe" (a colour bar sweeps across: a new place or a new chapter), "match" (the same framing as the last
  shot on a new subject that echoes it: the old rack becomes the new rack). Use them sparingly, each where it means
  something; a film of nothing but whips is as dull as one with none.

OBJECT VERBS ("id" is the object; "to" is another id or [x,y,z] in the place):
 entrances: appear, drop_in, slide_in (from: left|right), rise_up, assemble (parts fly together), fade_in
 exits: vanish, fade_out, pop_off (part: name — e.g. a lid flies off), shatter (bursts apart under real physics:
   the pieces fall and land in a room, drift off in space, burn away if it was burning)
 motion: travel (to: an id or [x,y,z], or dir: left|right|away|toward|up; speed: m/s — drives, flies, sails at a
   steady speed, facing where it goes, wheels turning; with no "dur" it keeps going all sentence),
   orbit (to: what it circles; tilt: 0-70 degrees; turns; radius — with no "dur" it circles all sentence),
   move_to (to, how: beside|onto|into), hop_to (to), fly_to (to), spin (turns; "hold": true spins all sentence),
   shake, wobble, bounce (times), grow (factor), shrink (factor), squash, follow (via: a tube object's id — it
   rolls/slides along that path; until: 0-1 to stop part-way, e.g. stuck)
 physics: collide (to: it rushes into the other, which gets knocked back/tips), knock_over
 inside: open (part: a lid/door/hood swings open), explode_view (parts spread apart to show how it's built), xray
   (the 'shell' parts go see-through), highlight (part: that component lights up while the rest turns to glass),
   extract (part: that component comes out towards the viewer, bigger, and turns slowly; with no part the whole
   thing comes out of what it is "inside_of"), put_back (part: it goes back in)
 burning and air: burn (it glows white-hot, trails real fire behind its motion, sheds embers and burns away to
   nothing: re-entry, a meteor, incineration), drag (air streaks rush over it from ahead: drag, wind, thin air;
   dir: left|right|up|down for a wind, strength)
 energy: glow (power), pulse, flash, blink, dim, heat (glows red-hot and smokes), overheat (catches fire, embers),
   cool, melt, charge (part: a meter part fills up; level 0-1), fire (to, via: a tube id — a bright spike shoots along
   it to the target, which lights up)
 links: stream (to, count, kind, color — what flows from one thing to the other, drawn as ITSELF: kind "electricity"
   races along a cable and crackles at the end, "liquid" fills a pipe and bubbles along it, "air" blows in soft
   streaks, "gas" (steam, smoke) drifts in puffs, "heat" shimmers, "data" (code) flies as glowing green 0s and 1s,
   "signal" (radio, wifi, frequency) ripples in grey waves, "words" (text: a text's own letters leave it and travel
   into the other thing - crawling, hopping, swarming, marching or dripping, picked per stream or by "style": a
   hidden instruction getting into a robot, a rumour spreading, spam pouring into an inbox); the kind owns the
   colour family (color only picks a shade inside it); give the kind,
   never let power, water and data look the same; back_and_forth: true for data going both ways),
   connect (to — a cable grows between them), beam (to — a laser), disconnect (to)
 counting: count_up (part: a repeated part — its copies appear one by one)
 explaining (an object made from data, not drawn by hand — give it instead of "parts"):
   "chart": {{"kind": "bar"|"line", "values": [12, 40, 85], "labels": ["2020", "2024", "2028"], "unit": "%",
             "title": "≤20 chars"}} — real numbers from the facts; verb chart_up: it builds itself bar by bar.
             The bars must go the way the line says: "errors pile up" = rising bars (show the failures growing),
             "it drops" = falling. Give the chart its own clear spot, never standing in front of the line's things.
   "globe": {{"radius": 1.0, "pins": [{{"label": "Virginia", "lat": 38.9, "lon": -77.4}}]}} — the real Earth with
             pins on real places (true latitude / longitude); verb pin_drop (label: one place, else all in turn)
   measure (text: "40 m", else its real height): a ruler grows up beside a thing with its size on top — put
     two things side by side and measure both to show a real scale (a fridge vs a data centre)
 piles: stack — a pile, tower or heap builds itself up piece by piece from the bottom ("the boxes mount up")
   accumulate (part: the repeated piece, by: who places them (a robot arm, a worker), error: 0.03-0.15 how far
   off each piece lands, fail_at: the piece at which it all comes down, counter: an object whose number counts the
   pieces) — SMALL ERRORS ADDING UP, shown: each piece is brought and set down a little off, always the same way,
   so the tower visibly leans more and more, then topples and scatters at fail_at ("errors compound", "each step
   95% right, the job still fails", "tiny mistakes snowball"). Give the thing 12-20 small repeated pieces
 signs: change_text (text: "the new words"; part: which text part, else its first) — a sign, screen or scoreboard
   changes what it says: SAFE -> DANGER, 12 -> 9999 (numbers roll up), ON -> OFF; style flip|pop|glitch|roll
 effects: smoke, sparks
 any object beat may add "label": "≤3 words" (a small tag above it).
CHARACTER VERBS ("who" is the character; "to" an id or [x,y]):
 show_on_face (text: up to 12 characters, color, style glitch|type|static|grow, hold): a robot's face
 screen stops being a face and shows words or a symbol (what it now obeys, a warning), eyes out; others get a
 small sign over the head. Building blocks like this and "words" streams are for pictures YOU invent - combine
 them differently each film.
 EVERYDAY ACTIONS (act the line out literally, one step per shot): sit_on (to: a chair, sofa, bench, bed or seat
 object: walks to it, turns and sits on its seat), stand_up, lie_down (to: a bed, sofa or nothing: the floor),
 sleep (lies down, eyes shut, "Zzz"), get_in (to: a car, bus, van, booth: walks to its door and gets in; with windows
 it is seen sitting inside and rides along wherever the vehicle then travels, else out of sight), get_out (to: the
 vehicle: steps out of its door, wherever it has driven to), open (to: a thing, part: its
 door/lid/hood: walks up and opens it by hand), use (to: a machine, computer, ATM, panel: works it, its screen
 lights), phone (a phone call: hand to the ear, talking; give the phone "held_by" the character), drink, eat (hand
 to the mouth: sips / bites and chews; the cup or food "held_by" it), smoke (a drag, then blows smoke), light (to: a
 stove, candle, fuse: a flame lights it; no "to": lights a cigarette at its mouth), give (to: a character: hands
 over what it carries, after pick_up), fall (trips and falls flat on its face, gets up dizzy; "hold": stays down),
 run_away (to: what it flees: scared, runs off), chase (to: a character or thing: runs after it), climb_on (to: a
 table, box, car roof: climbs up and stands on top), hide (to: hides crouched behind it, peeking), knock (to: a door
 or thing: knocks three times), nod, shake_head, laugh, cry (tears), angry (fists up, shaking), read (holds it up
 and reads), write (on a board or paper), dance.
 MOVES AND STUNTS: enter (from: left|right), exit, walk_to (to, side: front), run_to, look_at, point_at, tap (it lights up), present,
 push (to, by: metres — both move), pull, pick_up (to: a small object, then it is carried), put_down (to), throw (to),
 kick (to, by: metres, default 3 — it flies off tumbling, lands and bounces; stops against anything in the way),
 stomp (to — leaps on top of it and crushes it flat, then hops off), hurl (to, side: left|right or toward: id —
 lifts it overhead and throws it out of the scene; in a room it smashes out through the wall like a window),
 jump, celebrate, surprised, scared, cheer, shrug, think, facepalm, wipe_sweat, hot, tired, dizzy, wave, talk, sit,
 type, hold_up, crouch, point_up, xray (part: head|body — the character turns see-through so what is "inside_of" it
 shows).
 any character beat may add "face": normal|wide|happy|squint|angry|sad|closed, and "say": "≤4 words".
 Faces now have eyebrows and a mouth, so a face READS: pick the face that sells the moment. A reaction can carry
 "emote": a cartoon symbol over the head: "!" | "?" | "!?" | anger | sweat | bulb | heart | sparkle | stars | zz
 ("none" for none). Reactions get a fitting one by themselves; name one when it makes the joke (a bulb on the idea,
 sweat on the panic, zz on the boring part). Hits, crushes and landings flash with a cartoon impact star and flying
 things leave speed lines on their own: plan the hit, the engine draws the comic-book part.
 glance: a character turns and looks straight at us, deadpan, after something absurd (the comic "did you see
 that?"): a pause the joke lands in. Use it once or twice a film at most.
 CARTOON PHYSICS happens by itself: kicked and landing things squash and stretch, antennas whip and wobble after a
 jolt. Plan the hit; the bounce is drawn for you.
 SOUND is made for you, from what happens: footsteps on each place's own floor (carpet, wood, tile, concrete,
 grass, sand, metal), hits that ring like what they're made of, whooshes on whip pans, a riser into slow motion and
 a record scratch on a freeze. A character's "say" is spoken in its own cartoon voice (gibberish, its own pitch).
 A beat can add "sting": tada (a win) | fail (the sad trombone) | shock (dun-DUN) | scratch (record scratch) — a comic
 music hit. One or two a film, on the moment that earns it.
 OMNI (the host) greets and says goodbye from its own corner by itself. It reacts in a quick cut-in ONLY where a
 shot asks with "omni": laugh|facepalm|surprised|shrug|cheer|scared|think — on the line's punchline, fitting what
 the narrator just said (a facepalm after a dumb mistake, a laugh after a joke). At most two a film; none is fine.
 TIME: the film's hardest hits get slow motion, a freeze frame or a speed ramp by themselves (about one per 20 s,
 never added time). A beat can ask for one with "time": slowmo|freeze|ramp, or refuse it with "none". Save it for the
 moment the whole line is about; never two close together.
 "hold": true keeps the pose to the end of the sentence.
 INVENT AN ACTION when no verb above fits the line ("act"): {{"who", "do": "act", "name": "shakes fist at the sky",
 "dur": seconds, "keys": [2-12 key poses in time order: {{"t": 0-1 (share of dur), "pose": {{any of aF aO aB aT (arm A,
 the arm on our right when it faces us: forward swing -60..200, out to the side 0..170, elbow bend 0..150, forearm twist), bF bO
 bB bT (the other arm), lAF lAB lBF lBB (legs: swing forward -60..120, knee bend 0..140), lean (-40 back..45 forward),
 pitch (head down +/up -), yaw (head turn -80..80), tilt (-30..30), bob (body up/down, m), squash (0.7-1.3)}},
 "face": normal|wide|happy|squint|angry|sad|closed, "move": [forward m, left m] (a step from where it stands), "hop":
 height m, "turn": degrees}}]}}. All controls start from standing (0, arms hanging). Example, a fist shaken at the
 sky: t 0 {{aF 40, aB 120, lean -5, face angry}} -> t 0.25 {{aF 150, aO 20, aB 90, pitch -25}} -> t 0.4 {{aF 165, aB 60}}
 -> t 0.55 {{aF 150, aB 90}} -> t 0.7 {{aF 165, aB 60}} -> t 1 {{aF 10, aB 15, pitch 0}}.
 EVERY BEAT PLAYS ITS OWN WAY: "energy" 0-1 (how hard, how big, how fast: fit it to the line's mood) and, for
 these verbs, a "style": kick toe|spin|run_up|back|lazy; hurl overhead|spin|shot_put|backward; stomp leap|double|butt;
 push shove|shoulder|struggle; appear pop|spin|unfold|bounce|flicker; drop_in thud|bounce|float|spin; slide_in
 skid|glide|wobble; rise_up smooth|pop|spiral; vanish shrink|spin|poof; surprised jump|lean_back|double_take; cheer
 fist_pump|jump|spin|arms_up; facepalm one_hand|both_hands|head_shake; scared cower|jump_back|shake; wave big|small|both.
 Never the same style twice in a film for the same verb when another fits.

SIZE OF THE FILM: at least 4 places (3-5 sentences per place at most), 8-16 designed objects, and 3-6 beats in
every sentence, at least one of them a real MOTION (rule 1). A thin or static plan is rejected.
STAGING RULES: 3-6 beats per sentence, in time order, spread across the sentence: setup → action → consequence →
reaction. One character does one thing at a time. Things that appear later must not be visible earlier (give them an
entrance verb). Objects used by a sentence must be in that sentence's place. Keep ids short snake_case.
A thing on display on a stand or post is its own object with "parent": the stand. A character working at something
from behind it keeps that surface desk height (0.75-0.9 m), below its waist.

EXAMPLE of the thinking (another topic): "Cold weather drains your phone's battery faster." -> place
"snowy_street" (outdoor, dressing: snowdrifts, lamp posts, dark shop fronts, cars parked); a person in a winter coat
walks along the street (walk_to) holding "phone" (held_by; size [0.075,0.01,0.15]; design: rounded black body, glass
screen; parts_named ["battery", "charge_bar"]; shell "screen glass and back"). Beats: the person walks, shivering
(scared, face squint) -> the phone goes see-through (xray) -> the battery is highlighted -> the charge_bar drains
(charge level 0.2). Camera: wide track along with the person, then zoom_to the phone. Next sentence: the battery
comes out (extract) and its cold, slow chemistry is shown inside it.
"""


OBJECT_BRIEF = """You are the 3D modeller for a stylised, soft-lit low-poly animated Short (premium toy look). Build ONE
object from simple shapes, in DETAIL, so it is instantly recognisable on a phone screen. Output ONLY JSON.

OBJECT: {oid}
SIZE: {size} metres [x (width), y (depth), z (height)] — stay inside this box.
DESIGN: {design}
PARTS THAT MUST EXIST BY NAME: {named}   OUTER CASING ("shell": true): {shell}
SETTING: {place}

BUILD IT WELL: {minimum}+ parts. Start with the main body, then layer what makes it THAT thing: panels, trims,
bevelled edges, buttons, screws, vents and grilles (repeat), LED rows (repeat, finish "blink"), screens (finish
"screen"), cables and pipes (tube with points), feet, handles, hinges, little coloured plates. Real proportions.
Parts touch or overlap a little; nothing floats loose. 2-4 colours: a darker base, one saturated accent, lit bits.
Coordinates are metres from the object's centre; Z up; the front faces -Y (towards the camera).
Every part means something: build the real thing faithfully, no random decoration. Anything that depicts
information (a graph, a diagram, a symbol) depicts the real one, accurately.

EXAMPLE of the detail expected (a desk fan, 0.4 x 0.25 x 0.5 m), shortened:
[{{"name":"base","shape":"cylinder","size":[0.3,0.22,0.04],"at":[0,0,-0.23],"color":"#2b2f3a","finish":"plastic"}},
 {{"shape":"cylinder","size":[0.03,0.03,0.26],"at":[0,0,-0.08],"color":"#c9ced6","finish":"metal"}},
 {{"shape":"round_box","size":[0.07,0.09,0.07],"at":[0,0.03,0.07],"color":"#2b2f3a","finish":"plastic"}},
 {{"name":"cage","shape":"torus","size":[0.34,0.34,0.02],"at":[0,-0.04,0.1],"rot":[90,0,0],"color":"#d9dde3","finish":"chrome"}},
 {{"shape":"tube","size":[0.006,0,0],"at":[0,-0.04,0.1],"points":[[-0.16,0,0],[0,-0.03,0],[0.16,0,0]],"color":"#d9dde3","finish":"chrome","repeat":{{"grid":[1,7],"step":[0,0,0.04]}}}},
 {{"name":"blades","shape":"ellipsoid","size":[0.12,0.015,0.05],"at":[0.06,-0.05,0.1],"color":"#5eead4","finish":"plastic"}},
 {{"shape":"ellipsoid","size":[0.12,0.015,0.05],"at":[-0.06,-0.05,0.1],"color":"#5eead4","finish":"plastic"}},
 {{"shape":"sphere","size":[0.05,0.03,0.05],"at":[0,-0.06,0.1],"color":"#2b2f3a","finish":"plastic"}},
 {{"shape":"box","size":[0.02,0.01,0.01],"at":[-0.06,-0.11,-0.22],"color":"#22c55e","finish":"glow"}},
 {{"shape":"cylinder","size":[0.03,0.03,0.015],"at":[0.06,-0.1,-0.205],"color":"#e5e7eb","finish":"plastic","repeat":{{"grid":[3,1],"step":[0.035,0,0]}}}}, ...]

PART FORMAT: {{"name": "optional", "shape": SHAPE, "size": [x,y,z], "at": [x,y,z], "rot": [x,y,z degrees],
 "color": "#hex", "finish": FINISH, "shell": true|false, "points": [[x,y,z],...] (tube: relative to "at"; size[0] =
 thickness), "lumpy": 0-1 (blob), "folds": 0-1 (blob/sphere/ellipsoid: ridged folds, e.g. a brain's gyri, coral,
 bark), "repeat": {{"grid": [nx, ny], "step": [dx, dy, dz]}}}}
SHAPE: box, round_box, cylinder, sphere, ellipsoid, cone, torus, plane, blob, tube,
 lathe ("points": a side profile [[radius, z], ...] spun round the vertical axis: bulbs, bottles, lenses, vases,
 bolts, chess pieces; curved silhouettes come out smooth and exact),
 extrude ("points": a flat outline [[x, y], ...] given the thickness size[2]: gears, leaves, logos, arrows, chip
 outlines, map shapes, anything with an exact flat silhouette).
FINISH: matte, plastic, metal, chrome, rubber, glass, glow, screen, organic, blink.
FIRST list the real thing's components (everything that makes it recognisable and complete: a cat has a body,
head, 2 ears, 2 eyes, nose, 4 legs and a tail; a laptop has a base, keyboard, screen lid, display, hinge). THEN build
every component, giving each part the component's name. A component with no part is rejected.
OUTPUT: {{"components": ["body", "head", ...], "parts": [PART with "name" = its component, ...]}}
"""

DRESSING_BRIEF = """You are the set dresser for a stylised, soft-lit low-poly animated Short. Dress this place so it
feels deep and real around the action, without blocking it. Output ONLY JSON.

PLACE: {place}
THE ACTION happens in x -3..3, y -1.5..2.5 — keep that clear (floor-level items under 0.3 m are fine).

Make 5-8 dressing objects: background (y 3.5..7, any x), sides (|x| 3.5..6), and one low foreground piece
(y -2.8..-1.8, height ≤ 0.5). Each object 6-25 parts; use repeats for rows (racks, shelves, pillars, windows,
lamps, plants, pipes). Calm, darker colours than the hero objects; a few small lit accents (glow/blink).

PART FORMAT: {{"name": "optional", "shape": SHAPE, "size": [x,y,z], "at": [x,y,z], "rot": [x,y,z degrees],
 "color": "#hex", "finish": FINISH, "points": [[x,y,z],...] (tube), "repeat": {{"grid": [nx, ny], "step": [dx, dy, dz]}}}}
SHAPE: box, round_box, cylinder, sphere, ellipsoid, cone, torus, plane, blob, tube.
FINISH: matte, plastic, metal, chrome, rubber, glass, glow, screen, organic, blink.
OUTPUT: {{"dressing": [{{"id": "...", "at": [x,y,z] (z = its centre height), "turn": degrees, "parts": [PART, ...]}}]}}
"""


def _place_line(place: dict) -> str:
    return (f"{place.get('id')} ({place.get('kind', 'room')}; floor {place.get('floor')}, walls {place.get('wall')}, "
            f"accent {place.get('accent')}). {place.get('dressing', '')}")


def min_parts(obj: dict) -> int:
    """How detailed a model must be: hero-sized things need more parts."""
    size = max(_vec(obj.get("size") or [0.5] * 3, 3, 0.01, 30, 0.5))
    return 18 if size >= 0.6 else 10


def object_brief(place: dict, obj: dict, too_simple: int = 0) -> str:
    text = OBJECT_BRIEF.format(oid=obj.get("id"), size=obj.get("size"), design=obj.get("design", ""),
                               named=obj.get("parts_named") or "none", shell=obj.get("shell") or "none",
                               place=_place_line(place), minimum=min_parts(obj))
    if isinstance(too_simple, list) and too_simple and str(too_simple[0]).startswith("FLOAT:"):
        text += (f"\nYOUR LAST TRY HAD PARTS FLOATING LOOSE, touching nothing: "
                 f"{', '.join(t[6:] for t in too_simple)}. Every part must touch or sit inside the part it belongs to "
                 f"(a lamp shade on its arm, a head on its neck). Build it again, all connected.")
    elif isinstance(too_simple, list) and too_simple:
        text += (f"\nYOUR LAST TRY LISTED THESE COMPONENTS BUT BUILT NONE OF THEM: {', '.join(too_simple)}. "
                 f"Build the whole thing, every component.")
    elif too_simple:
        text += (f"\nYOUR LAST TRY HAD ONLY {too_simple} PARTS — far too plain. Build it again with at least "
                 f"{min_parts(obj)} parts and real detail.")
    return text


def missing_components(reply: dict) -> list[str]:
    """Components the modeller listed but built no part for (by name), e.g. a cat's 'hind legs'."""
    names = " ".join(str(p.get("name", "")).lower() for p in reply.get("parts") or [] if isinstance(p, dict))
    out = []
    for c in reply.get("components") or []:
        words = [w for w in re.split(r"[^a-z]+", str(c).lower()) if len(w) > 2 and w not in ("the", "and", "with")]
        if words and not any(w in names or w.rstrip("s") in names for w in words):
            out.append(str(c))
    return out


def _box(p: dict) -> tuple[list[float], list[float]]:
    """A part's rough box (rotation ignored, so a little generous)."""
    at = (list(p.get("at") or [0, 0, 0]) + [0, 0, 0])[:3]
    size = (list(p.get("size") or [0.1] * 3) + [0.1] * 3)[:3]
    if p.get("shape") == "tube" and p.get("points") and len(p["points"][0]) >= 3:
        pts = [[at[k] + (list(q) + [0, 0, 0])[k] for k in range(3)] for q in p["points"]]
        r = size[0] / 2
        return [min(q[k] for q in pts) - r for k in range(3)], [max(q[k] for q in pts) + r for k in range(3)]
    try:
        half = [float(v) / 2 for v in size]
        at = [float(v) for v in at]
    except (TypeError, ValueError):
        return [0, 0, 0], [0, 0, 0]
    if p.get("rot"):
        m = max(half)
        half = [max(h, m * 0.7) for h in half]
    return [at[k] - half[k] for k in range(3)], [at[k] + half[k] for k in range(3)]


def part_box(p: dict) -> tuple[list[float], list[float]]:
    """A part's box relative to its object's spot, by its real shape: a lathe by its profile, an extrude by its
    outline and thickness, a tube by its points, text by its letters; any rotation applied exactly."""
    pts = p.get("points") or []
    at = _vec(p.get("at") or [0, 0, 0], 3, -40, 40)
    size = _vec(p.get("size") or [0.1] * 3, 3, 0.003, 30, 0.1)
    if p.get("shape") == "lathe" and len(pts) >= 2:
        prof = [(list(q) + [0, 0])[:2] for q in pts]
        r = max(abs(float(q[0])) for q in prof)
        lo, hi = [-r, -r, min(float(q[1]) for q in prof)], [r, r, max(float(q[1]) for q in prof)]
    elif p.get("shape") == "extrude" and len(pts) >= 3:
        flat = [(list(q) + [0, 0])[:2] for q in pts]
        lo = [min(float(q[0]) for q in flat), min(float(q[1]) for q in flat), -size[2] / 2]
        hi = [max(float(q[0]) for q in flat), max(float(q[1]) for q in flat), size[2] / 2]
    elif p.get("shape") == "tube":
        return _box(p)                              # its points are already where it runs
    elif p.get("shape") == "text":                  # letters lie in their own x-y plane, h tall, a little thick
        h = size[2]
        w = max(h, len(str(p.get("text", ""))) * 0.6 * h)
        lo, hi = [-w / 2, -h / 2, -h * 0.06], [w / 2, h / 2, h * 0.06]
    else:
        lo, hi = [-v / 2 for v in size], [v / 2 for v in size]
    corners = [[(lo, hi)[i >> k & 1][k] for k in range(3)] for i in range(8)]
    world = [_shifted(at, p.get("rot") or [0, 0, 0], c) for c in corners]
    return [min(c[k] for c in world) for k in range(3)], [max(c[k] for c in world) for k in range(3)]


def _part_groups(parts: list):
    """The model's main body (the biggest group of touching parts) and the loose groups. -> (main, [group, ...]) as
    lists of indices into parts."""
    boxes = [part_box(p) for p in parts]
    n = len(boxes)
    ext = max(max(hi[k] for _, hi in boxes) - min(lo[k] for lo, _ in boxes) for k in range(3))
    tol = max(0.012, ext * 0.04)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            (a0, a1), (b0, b1) = boxes[i], boxes[j]
            if all(a0[k] - tol <= b1[k] and b0[k] - tol <= a1[k] for k in range(3)):
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    main = max(groups.values(), key=lambda g: (len(g), sum(_vec(parts[i].get("size") or [0.1] * 3, 3, 0, 30, 0.1)[0] *
                                                          _vec(parts[i].get("size") or [0.1] * 3, 3, 0, 30, 0.1)[2] for i in g)))
    return main, [g for g in groups.values() if g is not main]


def floating_parts(parts: list) -> list[str]:
    """Parts (or groups of parts) that touch nothing of the main body: a lamp shade hanging in the air.
    -> their names (or shapes), prefixed FLOAT: for the modeller's redo."""
    named = [p for p in parts if isinstance(p, dict)]
    if len(named) < 3:
        return []
    _, loose = _part_groups(named)
    return [f"FLOAT:{named[i].get('name') or named[i].get('shape')}" for g in loose
            if not all(named[i].get("shape") == "tube" for i in g) for i in g]      # a cable may run off on its own


def _particles(parts: list) -> bool:
    """A cloud of small glowing bits (air atoms, stars, sparks): its pieces are apart on purpose."""
    glow = [p for p in parts if p.get("finish") in ("glow", "blink") and max(_vec(p.get("size") or [0.1] * 3, 3, 0, 30, 0.1)) < 0.25]
    return len(parts) >= 3 and len(glow) * 10 >= len(parts) * 6


def snap_floating(parts: list) -> list[str]:
    """Parts hanging apart from a model's body (a plant floating beside a table, text a hand's width in front of its
    sign) are moved the shortest way until they touch it, each loose group as one piece (a monitor with its screen and
    its lettering stays together) (2026-12-23: "parts float nearby their body"). In place; -> their names."""
    parts = [p for p in parts if isinstance(p, dict)]
    if len(parts) < 3 or _particles(parts):
        return []
    moved = []
    for _round in range(3):                         # the nearest real part each time, until nothing is loose
        main, loose = _part_groups(parts)
        if not loose:
            break
        body = [part_box(parts[i]) for i in main]
        for g in loose:
            if all(parts[i].get("shape") == "tube" for i in g):
                continue                                # a cable may run off to something else
            gb = [part_box(parts[i]) for i in g]
            lo = [min(b_[0][k] for b_ in gb) for k in range(3)]
            hi = [max(b_[1][k] for b_ in gb) for k in range(3)]

            def gap_to(box):
                sh = [0.0, 0.0, 0.0]
                for k in range(3):
                    if lo[k] > box[1][k]:
                        sh[k] = box[1][k] - lo[k]
                    elif hi[k] < box[0][k]:
                        sh[k] = box[0][k] - hi[k]
                return sh
            shift = min((gap_to(bx) for bx in body), key=lambda v: sum(x * x for x in v))
            if any(abs(v) > 1e-4 for v in shift):
                for i in g:
                    parts[i]["at"] = [round(a_ + d, 4) for a_, d in zip(parts[i].get("at") or [0, 0, 0], shift)]
                    moved.append(str(parts[i].get("name") or parts[i].get("shape")))
    return list(dict.fromkeys(moved))


SCREEN_WORDS = ("screen", "display", "monitor", "lcd", "panel_screen")


def seat_screen_text(parts: list) -> list[str]:
    """Text meant for a screen sits ON the screen: centred on its face, tilted with it, a hair in front (2026-12-23:
    "IGNORE YOUR RULES" showed under the laptop's keyboard). Only text that isn't already within the screen. In
    place; -> what moved."""
    screens = [p for p in parts if p.get("shape") != "text" and (p.get("finish") == "screen" or
               any(w in str(p.get("name", "")).lower() for w in SCREEN_WORDS))]
    if not screens:
        return []
    moved = []
    for t in [p for p in parts if p.get("shape") == "text"]:
        tlo, thi = _box(t)
        tc = [(a + b) / 2 for a, b in zip(tlo, thi)]
        on = [s for s in screens if all(part_box(s)[0][k] - tol <= tc[k] <= part_box(s)[1][k] + tol
                                         for k, tol in ((0, 0.02), (1, 0.05), (2, 0.02)))]
        if on:                                      # already on a screen's face: just stood up with its tilt
            rx = float((list(on[0].get("rot") or [0, 0, 0]) + [0])[0])
            want = [90 + rx, float((list(on[0].get("rot") or [0, 0, 0]) + [0, 0])[1]),
                    float((list(on[0].get("rot") or [0, 0, 0]) + [0, 0, 0])[2])]
            s0 = on[0]
            depth = _vec(s0.get("size") or [0.1] * 3, 3, 0, 30, 0.1)[1]
            loc = _local_of(list(s0.get("at") or [0, 0, 0]), list(s0.get("rot") or [0, 0, 0]),
                            _vec(t.get("at") or [0, 0, 0], 3, -40, 40))
            onto = _shifted(list(s0.get("at") or [0, 0, 0]), list(s0.get("rot") or [0, 0, 0]),
                            [loc[0], -depth / 2 - 0.004, loc[2]])       # flat on its face, never floating off it
            old = [list(t.get("rot") or [0, 0, 0]), _vec(t.get("at") or [0, 0, 0], 3, -40, 40)]
            t["rot"], t["at"] = want, onto
            if [round(v) for v in (old[0] + [0, 0, 0])[:3]] != [round(v) for v in want] or \
                    max(abs(a - b) for a, b in zip(old[1], onto)) > 0.003:
                moved.append(str(t.get("text", "text")))
            continue
        s = min(screens, key=lambda s: sum(((a + b) / 2 - c) ** 2 for a, b, c in zip(*part_box(s), tc)))
        rot = list(s.get("rot") or [0, 0, 0])
        depth = _vec(s.get("size") or [0.1] * 3, 3, 0, 30, 0.1)[1]
        t["at"] = _shifted(list(s.get("at") or [0, 0, 0]), rot, [0, -depth / 2 - 0.004, 0])
        t["rot"] = [90 + rot[0], rot[1], rot[2]]
        moved.append(str(t.get("text", "text")))
    return moved


LETTER_W = 0.66              # a letter's width as a share of its height in the film's font (with room to spare)


def fit_text(parts: list) -> list[str]:
    """Words fit the board, sign or screen they're on (2026-12-23: SHUTDOWN, CODE FREEZE and the laptop's text ran
    past their edges): a standing text is shrunk until it is at most 88% of its backing's width and 75% of its
    height, and moved inside it sideways. In place; -> what shrank."""
    out = []
    for t in [p for p in parts if p.get("shape") == "text" and str(p.get("text", "")).strip()]:
        rot = list(t.get("rot") or [0, 0, 0]) + [0, 0, 0]
        if not (55 <= float(rot[0]) <= 125 and abs(float(rot[2])) < 25):
            continue                                       # lying flat or turned: no backing to fit
        tlo, thi = part_box(t)
        tc = [(a + b) / 2 for a, b in zip(tlo, thi)]
        best = None
        for b in parts:
            if b is t or b.get("shape") in ("text", "tube"):
                continue
            lo, hi = part_box(b)
            if not (lo[0] - 0.02 <= tc[0] <= hi[0] + 0.02 and lo[2] - 0.02 <= tc[2] <= hi[2] + 0.02):
                continue
            gap = lo[1] - tc[1]                            # its front face just behind the letters
            if -0.05 <= gap <= 0.3 and (best is None or gap < best[0]):
                best = (gap, lo, hi)
        if not best:
            continue
        _, lo, hi = best
        size = _vec(t.get("size") or [0.1] * 3, 3, 0.003, 30, 0.1)
        h = size[2]
        n = max(1, len(str(t["text"])))
        room_w, room_h = 0.88 * (hi[0] - lo[0]), 0.75 * (hi[2] - lo[2])
        new_h = min(h, room_w / (n * LETTER_W), room_h)
        if new_h < h * 0.98:
            size[2] = max(0.004, math.floor(new_h * 10000) / 10000)        # rounded down: never a hair over
            t["size"] = size
            out.append(str(t["text"]))
        w = n * LETTER_W * size[2]
        at = _vec(t.get("at") or [0, 0, 0], 3, -40, 40)
        mid = (lo[0] + hi[0]) / 2
        if abs(at[0] - mid) + w / 2 > (hi[0] - lo[0]) / 2:  # inside it sideways
            at[0] = round(mid, 4)
            t["at"] = at
    return out


HANDLED = {"pick_up", "carry", "grab", "give", "hold_up", "throw", "toss", "phone", "drink", "eat", "smoke", "light",
           "read", "write"}
READABLE = 0.18          # metres: anything handled is at least this big (a bank card at its real 8.5 cm was a sliver)


def readable_props(objects: list, sentences: list) -> list[str]:
    """Things picked up, handed over or held up are cartoon-sized so they read on a phone. -> what grew"""
    used = {b.get("to") for s in sentences for b in s.get("beats") or [] if b.get("do") in HANDLED}
    grew = []
    for o in objects:
        if o["id"] not in used or not o.get("parts") or o.get("asset"):
            continue
        ext = max(_extents(o["parts"]) or [0])
        if 0 < ext < READABLE:
            _scale_parts(o["parts"], READABLE / ext)
            grew.append(o["id"])
    return grew


def _lum(h: str) -> float:
    try:
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    except (TypeError, ValueError, IndexError):
        return 0.5
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _shade(h: str, k: float) -> str:
    """Darker (k < 1) or lighter (k > 1) in brightness, same hue."""
    import colorsys
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hh, ss, vv = colorsys.rgb_to_hsv(r, g, b)
    vv = vv * k if k < 1 else vv + (1 - vv) * (k - 1)
    r, g, b = colorsys.hsv_to_rgb(hh, ss, max(0.0, min(1.0, vv)))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def _vol(p: dict) -> float:
    sz = (list(p.get("size") or [0.1] * 3) + [0.1] * 3)[:3]
    g = (p.get("repeat") or {}).get("grid", [1, 1])
    return abs(sz[0] * sz[1] * sz[2]) * max(1, g[0]) * max(1, g[1] if len(g) > 1 else 1)


BACKINGS = re.compile(r"(^|_)(screen|board|sign|display|panel|banner|face|page|plate|card|label|monitor|tag)s?($|_|\d)")


def seat_text(objects: list) -> list[str]:
    """Words sit ON their sign (owner, 2026-12-24: PERMISSIONS floated above a small sign hidden behind a rail): a
    text part with a sign/board/panel part in the same thing is moved onto that board's front face (towards -y, the
    camera), centred, and the board grows to fit the words at a readable height. Only for upright, unturned boards.
    -> notes"""
    notes = []
    for o in objects:
        parts = [p for p in o.get("parts") or [] if isinstance(p, dict)]
        boards = [p for p in parts if p.get("shape") != "text" and BACKINGS.search(str(p.get("name", "")))
                  and not any(abs(float(v)) > 1 for v in (p.get("rot") or [0, 0, 0]))
                  and _vec(p.get("size") or [1, 1, 1], 3, 0.001, 50, 1)[1] <= min(
                      _vec(p.get("size") or [1, 1, 1], 3, 0.001, 50, 1)[0], _vec(p.get("size") or [1, 1, 1], 3, 0.001, 50, 1)[2])]
        # (upright boards only: a card lying flat has its "front" on top, not facing the camera)
        for t in (p for p in parts if p.get("shape") == "text" and p.get("text")):
            if not boards or any(abs(float(v)) > 1 for v in (t.get("rot") or [90, 0, 0])[1:]):
                continue
            ta = _vec(t.get("at") or [0, 0, 0], 3, -50, 50, 0)
            bd = min(boards, key=lambda p: sum((a - b) ** 2 for a, b in zip(_vec(p.get("at") or [0, 0, 0], 3, -50, 50, 0), ta)))
            ba = _vec(bd.get("at") or [0, 0, 0], 3, -50, 50, 0)
            bs = _vec(bd.get("size") or [0.4, 0.03, 0.25], 3, 0.001, 50, 0.1)
            h = _vec(t.get("size") or [0.1, 0.1, 0.1], 3, 0.001, 10, 0.1)[2]
            n = max(1, len(str(t["text"])))
            h = max(h, 0.06)
            need_w, need_h = n * h * 0.62 + h * 0.8, h * 1.8
            need_w = n * h * 0.72 + h * 0.8               # (bold capitals run wider than 0.62 per letter)
            on_it = abs(ta[2] - ba[2]) <= bs[2] / 2 and abs(ta[0] - ba[0]) <= bs[0] / 2
            alone = sum(1 for q in parts if q.get("shape") == "text") == 1
            centred = abs(ta[2] - ba[2]) < bs[2] * 0.15 and abs(ta[0] - ba[0]) < bs[0] * 0.15
            if on_it and bs[0] >= need_w * 0.95 and bs[2] >= need_h * 0.9 and (centred or not alone):
                continue
            # (the monitor's DELETE ALL sat at its screen's bottom edge and ran off it, 2026-12-24)
            bd["size"] = [max(bs[0], need_w), bs[1], max(bs[2], need_h)]
            t["at"] = [ba[0], ba[1] - bs[1] / 2 - 0.006, ba[2]]
            t["size"] = [h, h, h]
            t["rot"] = [90.0, 0.0, 0.0]
            notes.append(f"{o['id']}: its words put onto its {bd.get('name', 'sign')}, sized to fit")
    return notes


def contrast(objects: list) -> list[str]:
    """Things read against what they stand on, and words against what they're written on (owner, 2026-12-24: a
    pale laptop on a white table looked sunk into it; red words on a lilac screen couldn't be read).
    - a thing resting on another (its "parent"): if its body is about as light as the surface, the body is made
      darker (on a light surface) or lighter (on a dark one)
    - a text part: if it is too close in lightness to the screen or board behind it (same thing or its parent), a
      glowing screen goes dark behind bright words, else the words go dark or light. -> notes"""
    notes = []
    by_id = {o["id"]: o for o in objects}
    solid = lambda p: p.get("shape") != "text" and p.get("finish") not in ("glow", "screen", "blink", "glass")
    for o in objects:
        parts = [p for p in o.get("parts") or [] if isinstance(p, dict)]
        host = by_id.get(o.get("parent"))
        body = max((p for p in parts if solid(p)), key=_vol, default=None)
        top = max((p for p in (host or {}).get("parts") or [] if isinstance(p, dict) and solid(p)), key=_vol, default=None)
        if body and top and body.get("color") and top.get("color"):
            lb, lt = _lum(body["color"]), _lum(top["color"])
            if abs(lb - lt) < 0.25:                    # pale grey on white is lost too (the laptop)
                k = 0.42 if lt > 0.35 else 1.8
                old = body["color"]
                for p in parts:
                    if solid(p) and p.get("color") == old:
                        p["color"] = _shade(old, k)
                notes.append(f"{o['id']}: body made {'darker' if k < 1 else 'lighter'} to stand out on {host['id']}")
        backs = [p for p in parts + ((host or {}).get("parts") or []) if isinstance(p, dict) and p.get("shape") != "text"
                 and BACKINGS.search(str(p.get("name", ""))) and p.get("color")]
        for t in (p for p in parts if p.get("shape") == "text" and p.get("color")):
            if not backs:
                break
            bg = max(backs, key=lambda p: (p.get("finish") == "screen", _vol(p)))   # the screen it's shown on first
            lt, lg = _lum(t["color"]), _lum(bg["color"])
            if abs(lt - lg) >= 0.3:
                continue
            if bg.get("finish") in ("screen", "glow") or t.get("finish") == "glow":
                bg["color"] = "#0b1220" if lt > 0.08 else "#e2e8f0"
                if 0.08 < lt < 0.3:                     # dim words on a now dark screen: brighten the words too
                    t["color"] = _shade(t["color"], 1.6)
            else:
                t["color"] = "#0f172a" if lg > 0.4 else "#f8fafc"
            notes.append(f"{o['id']}: words made readable on {bg.get('name', 'its backing')}")
    return notes


def refit_changing_text(objects: list, sentences: list) -> None:
    """A sign whose words change (change_text) is sized for the longest words it will ever show: "12" fitted the
    scoreboard, then "9,999" ran off it."""
    by_id = {o["id"]: o for o in objects}
    for s in sentences:
        for b in s.get("beats") or []:
            o = by_id.get(b.get("id"))
            if b.get("do") != "change_text" or not o or not b.get("text"):
                continue
            texts = [p for p in o.get("parts") or [] if p.get("shape") == "text"]
            named = [p for p in texts if p.get("name") == b.get("part")]
            t = (named or texts or [None])[0]
            if t is None or len(str(b["text"])) <= len(str(t.get("text", ""))):
                continue
            old = t["text"]
            t["text"] = str(b["text"])                # fitted as the longer words...
            fit_text(o["parts"])
            t["text"] = old                           # ...but it still starts with its own


def _turned(v, deg):
    a = math.radians(deg)
    return [v[0] * math.cos(a) - v[1] * math.sin(a), v[0] * math.sin(a) + v[1] * math.cos(a), v[2]]


def stick_text_to_screens(objects: list) -> list[str]:
    """A thing made only of words (a message, hidden text) standing at a screen is put ON that screen, fitted:
    the laptop's "IGNORE YOUR RULES" floated above the lid as its own object (2026-12-23). The object keeps its id
    (its beats still act on it); it just takes the screen's spot and tilt."""
    moved = []
    by_id = {o["id"]: o for o in objects}
    for o in objects:
        parts = o.get("parts") or []
        texts = [p for p in parts if p.get("shape") == "text"]
        host = by_id.get(o.get("parent"))
        if texts and host and host.get("parts") and not o.get("asset"):   # words made as a child of the screen's
            tmp = [dict(p) for p in host["parts"]]                       # thing: same spot, so seat them on it
            mine = [dict(t) for t in texts]
            seated, fitted = seat_screen_text(tmp + mine), fit_text(tmp + mine)   # both, always
            if seated or fitted:
                for t, m in zip(texts, mine):
                    t.update(m)
                moved.append(o["id"])
            continue
        if not texts or len(texts) != len(parts) or o.get("parent") or o.get("asset"):
            continue
        at = _vec(o.get("at") or [0, 0, 0], 3, -40, 40)
        hosts = [h for h in objects if h is not o and h.get("place") == o.get("place") and h.get("parts") and any(
            p.get("shape") != "text" and (p.get("finish") == "screen" or any(w in str(p.get("name", "")).lower()
                                                                             for w in SCREEN_WORDS)) for p in h["parts"])]
        near = [h for h in hosts if math.dist(_vec(h.get("at") or [0, 0, 0], 3, -40, 40)[:2], at[:2]) < 0.8]
        if not near:
            continue
        h = min(near, key=lambda h: math.dist(_vec(h.get("at") or [0, 0, 0], 3, -40, 40)[:2], at[:2]))
        hat, hturn = _vec(h.get("at") or [0, 0, 0], 3, -40, 40), float(h.get("turn", 0) or 0)
        rel = _turned([at[k] - hat[k] for k in range(3)], -hturn)
        tmp = [dict(p) for p in h["parts"]]
        mine = []
        for t in texts:
            q = dict(t)
            q["at"] = [a + b for a, b in zip(rel, _turned(_vec(t.get("at") or [0, 0, 0], 3, -40, 40),
                                                       float(o.get("turn", 0) or 0) - hturn))]
            mine.append(q)
        seat_screen_text(tmp + mine)
        fit_text(tmp + mine)
        o["at"], o["turn"], o["parts"] = list(hat), hturn, mine
        moved.append(o["id"])
    return moved


# real sizes (largest dimension, metres) of common things; the robot is 1 m. A model may be up to 2.5x this
# (cartoon readability); beyond that it is shrunk back, unless it lives in an "inside" place (a world of its parts).
REAL_SIZE = {"chip": 0.05, "cpu": 0.05, "processor": 0.05, "gpu": 0.28, "phone": 0.16, "smartphone": 0.16,
             "laptop": 0.34, "brain": 0.16, "bulb": 0.12, "cat": 0.5, "dog": 0.7, "mug": 0.1, "cup": 0.1,
             "book": 0.25, "keyboard": 0.45, "mouse": 0.11, "watch": 0.05, "coin": 0.03, "battery": 0.07,
             "ram": 0.14, "ssd": 0.1, "usb": 0.06, "camera": 0.15, "headphones": 0.2, "tablet": 0.25,
             "pen": 0.15, "pencil": 0.18, "apple": 0.09, "egg": 0.06, "bottle": 0.25,
             "monitor": 0.6, "router": 0.25, "drone": 0.4, "bird": 0.3, "fish": 0.3}


def _real_size(oid: str) -> float | None:
    words = [w for w in re.split(r"[^a-z]+", str(oid).lower()) if w and not w.isdigit()]
    if not words:                       # the head noun names the thing: "cpu_tower" is a tower, "neuro_chip" a chip
        return None
    w = words[-1]
    return REAL_SIZE.get(w) or REAL_SIZE.get(w.rstrip("s"))


def _extents(parts: list) -> list[float]:
    boxes = [_box(p) for p in parts if isinstance(p, dict)]
    if not boxes:
        return [0.5] * 3
    return [max(hi[k] for _, hi in boxes) - min(lo[k] for lo, _ in boxes) for k in range(3)]


def _extent(parts: list) -> float:
    boxes = [_box(p) for p in parts if isinstance(p, dict)]
    if not boxes:
        return 0.0
    return max(max(hi[k] for _, hi in boxes) - min(lo[k] for lo, _ in boxes) for k in range(3))


def _scale_parts(parts: list, s: float) -> None:
    for p in parts:
        p["at"] = [v * s for v in p["at"]]
        if p["shape"] == "tube":
            p["size"] = [p["size"][0] * s] + p["size"][1:]
        else:
            p["size"] = [v * s for v in p["size"]]
        if p.get("points"):
            p["points"] = [[v * s for v in q] for q in p["points"]]
        if p.get("repeat") and p["repeat"].get("step"):
            p["repeat"]["step"] = [v * s for v in p["repeat"]["step"]]


def dressing_brief(place: dict) -> str:
    return DRESSING_BRIEF.format(place=_place_line(place))


def _norm(text) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def identities(objects: list) -> dict:
    """object id -> the id of the first object that is the SAME real thing (owner, 2026-12-17: one Earth in a film, not
    two; reuse what we already have, add more only when the script needs more than one). Same thing = the director
    said so ("same_as"), or it is searched for by the same words. Things meant to differ (two cars to compare) have
    their own designs and search words, so they stay separate."""
    objs = [o for o in objects if isinstance(o, dict) and o.get("id") and not o.get("dressing")]
    ids = {o["id"] for o in objs}
    lead, by_search = {}, {}
    for o in objs:
        src = o.get("same_as")
        seen = set()
        while src in ids and src not in seen:          # a chain of same_as ends at the first one
            seen.add(src)
            nxt = next((q.get("same_as") for q in objs if q["id"] == src), None)
            if nxt not in ids:
                break
            src = nxt
        if src in ids and src != o["id"]:
            lead[o["id"]] = lead.get(src, src)
            continue
        key = _norm(o.get("search"))
        if key:
            lead[o["id"]] = by_search.setdefault(key, o["id"])
        else:
            lead[o["id"]] = o["id"]
    return lead


def merge(director: dict, parts: dict, dressing: dict) -> dict:
    """The director's plan with modelled parts (object id -> parts) and each place's dressing (place id -> objects).
    Every appearance of the same thing gets the same model (fitted to its own size later, in check)."""
    lead = identities(director.get("objects") or [])
    out = {**director, "objects": [{**o, "parts": parts.get(o.get("id")) or parts.get(lead.get(o.get("id"))) or
                                    o.get("parts") or []}
                                   for o in director.get("objects") or [] if isinstance(o, dict)]}
    for pid, items in dressing.items():
        for i, d in enumerate(items or []):
            if isinstance(d, dict):
                out["objects"].append({**d, "id": f"set_{pid}_{d.get('id') or i}", "place": pid, "dressing": True})
    return out


def thin(plan: dict, n_sentences: int) -> str:
    """Why a director's plan is too thin to make a rich film ('' if it's fine)."""
    why = []
    places = [p for p in plan.get("places") or [] if isinstance(p, dict)]
    objects = [o for o in plan.get("objects") or [] if isinstance(o, dict)]
    beats = sum(len(s.get("beats") or []) for s in plan.get("sentences") or [] if isinstance(s, dict))
    if len(places) < 3:
        why.append(f"only {len(places)} places (need 4+)")
    if len(objects) < 7:
        why.append(f"only {len(objects)} objects (need 8-16)")
    if beats < 3 * n_sentences:
        why.append(f"only {beats} beats for {n_sentences} sentences (need 3-6 each)")
    if len(plan.get("sentences") or []) < n_sentences:
        why.append("sentences missing")
    still = static_sentences(plan)
    if len(still) > max(1, n_sentences // 6):
        why.append(f"sentences {', '.join(map(str, still))} only glow, pulse or wobble things where they stand: give "
                   "each one a real MOTION that shows its idea (travel, orbit, extract, open, xray, collide, follow...)")
    lost = in_space_without_suits(plan)
    if lost:
        why.append(f"{', '.join(lost)} stand around in space: only astronauts (and machines) belong in orbit; show "
                   "the others on the ground (a lab, mission control) or leave them out of space scenes")
    return "; ".join(why)


def static_sentences(plan: dict) -> list[int]:
    """Sentences where nothing really moves (only glows, pulses, wobbles, labels): numbered from 1."""
    out = []
    for i, s in enumerate(plan.get("sentences") or [], 1):
        if not isinstance(s, dict):
            continue
        cam = s.get("camera") if isinstance(s.get("camera"), dict) else {}
        verbs = {SYNONYMS.get(str(b.get("do", "")).lower(), str(b.get("do", "")).lower())
                 for b in s.get("beats") or [] if isinstance(b, dict)}
        if not verbs & MOTION and cam.get("move") not in ("dive_into", "zoom_to"):
            out.append(i)
    return out


def in_space_without_suits(plan: dict) -> list[str]:
    """Characters acting in a space place who aren't astronauts (a robot or a lab-coated person floating by a
    satellite looks absurd)."""
    space = {p.get("id") for p in plan.get("places") or [] if isinstance(p, dict) and p.get("kind") == "space"}
    roles = {c.get("id"): str(c.get("role", "")) + " " + str(c.get("look", "")) for c in plan.get("cast") or []
             if isinstance(c, dict)}
    out = []
    for s in plan.get("sentences") or []:
        if not isinstance(s, dict) or s.get("place") not in space:
            continue
        for b in s.get("beats") or []:
            who = b.get("who") if isinstance(b, dict) else None
            if who in roles and who != "omni" and \
                    not re.search(r"astronaut|space ?suit|cosmonaut|spacewalk", roles[who], re.I) \
                    and who not in out:
                out.append(who)
    return out


def brief(title: str, sentences: list[str], seconds: list[float]) -> str:
    lines = "\n".join(f"{i + 1}. ({s:.1f}s) {t}" for i, (t, s) in enumerate(zip(sentences, seconds)))
    return BRIEF.format(title=title, n=len(sentences), lines=lines)


# --- a line's shots -------------------------------------------------------------------------------------------------
# Owner, 2026-12-22: "it looks like its one scene per 1-2 sentences with same items... 5-10 scenes per 1-2 sentences
# are also okay if its expressing nicely enough": a line is a little STORYBOARD now, not one camera. Its film is either
# one shot (the older format) or {"shots": [shot, shot, ...]}: each shot one clear step of the action, with its own
# place, camera, positions and beats ("at" is a share of THAT shot) and an optional "len" (its share of the line,
# relative to the others; default 1). check() turns every shot into a segment of its own: from there on the builder,
# the camera and the crowd treat a segment exactly as they treated a sentence, so a line cuts as often as it needs.
MAX_SHOTS = 8                    # per line
MIN_SHOT_FRAMES = 18             # 0.6 s: shorter than this a shot is a flicker, not a picture


# What flows in a "stream" (owner, 2026-12-22: "electricity or water or air shouldn't move same way like this"): each
# kind is drawn as itself by verbs.stream: electricity races along a cable and crackles, a liquid fills a pipe and
# bubbles along it, air blows in soft streaks, gas drifts in puffs, heat shimmers, data flies as little packets.
STREAM_KINDS = ("data", "signal", "electricity", "liquid", "air", "gas", "heat", "words")
_KIND_WORDS = (
    ("liquid", ("coolant", "water", "liquid", "fuel", "oil", "pump", "pipe", "tank", "tap", "river", "rain", "blood",
                "milk", "coffee", "juice", "sea", "ocean", "lake", "chiller", "cooling_loop", "drink")),
    ("electricity", ("power", "pylon", "grid", "socket", "plug", "battery", "transformer", "generator", "reactor", "smr",
                     "substation", "cable", "panel", "solar", "turbine", "charger", "outlet", "wire", "electric", "meter",
                     "lightning", "dynamo")),
    ("gas", ("steam", "smoke", "exhaust", "chimney", "gas", "fumes", "vapour", "vapor", "cooling_tower", "stack")),
    ("air", ("air", "wind", "fan", "vent", "atmosphere", "breath", "lung", "sky", "blower", "intake")),
    ("heat", ("heat", "fire", "flame", "oven", "furnace", "stove", "sun", "radiator")),
    ("signal", ("signal", "radio", "wifi", "antenna", "frequency", "wave", "broadcast", "radar", "satellite_dish",
                "cell_tower", "transmitter", "sonar")),
    ("data", ("data", "internet", "fiber", "fibre", "server", "network", "router", "phone", "laptop", "code",
              "screen", "chat", "computer", "cloud_service", "packet", "message", "email", "app")),
)


def stream_kind(b: dict, src: str = "", tgt: str = "") -> str:
    """What a stream carries: as the film says ("kind"), else from what it flows between, else data."""
    if b.get("kind") in STREAM_KINDS:
        return b["kind"]
    for ids in ((str(src) + " " + str(tgt)).lower(), str(tgt).lower(), str(src).lower()):
        for kind, words in _KIND_WORDS:
            if any(w in ids for w in words):
                return kind
    return "data"


# --- the GOLDEN LINE (owner, 2026-12-23): every video uniquely animated from its own script, nothing templated -----
# Every action has several STYLES and an ENERGY (0-1); every character a PERSONALITY. The film may name them; else they
# come from the line's mood ("feel"), the character's role and a seed of the film's own, so the same verb never plays
# the same way twice. The engine (verbs.py, acts.py, rig.py) reads b["style"], b["energy"] and the cast's personality.
STYLES = {
    # no whirling styles for a body (2026-12-23: a "hammer throw" spun the robot round and round with the server and
    # read as a glitch; a spin kick and a spinning cheer are the same fast whirl)
    "kick": ("toe", "run_up", "back", "lazy"), "hurl": ("overhead", "shot_put"),
    "stomp": ("leap", "double", "butt"), "push": ("shove", "shoulder", "struggle"), "pull": ("tug", "lean_back"),
    "appear": ("pop", "spin", "unfold", "bounce", "flicker"), "grow_in": ("pop", "spin", "unfold", "bounce"),
    "drop_in": ("thud", "bounce", "float", "spin"), "slide_in": ("skid", "glide", "wobble"),
    "rise_up": ("smooth", "pop", "spiral"), "vanish": ("shrink", "spin", "poof"),
    "surprised": ("jump", "lean_back", "double_take"), "cheer": ("fist_pump", "jump", "arms_up"),
    "celebrate": ("jump", "dance"), "facepalm": ("one_hand", "both_hands", "head_shake"),
    "scared": ("cower", "jump_back", "shake"), "wave": ("big", "small", "both"),
}
CALM_STYLES = {"lazy", "smooth", "glide", "float", "small", "one_hand", "lean_back", "shove", "tug", "shrink", "pop"}
WILD_STYLES = {"spin", "run_up", "double", "butt", "bounce", "jump", "double_take", "dance", "jump_back", "both",
               "backward", "shoulder", "poof", "spiral"}
PERSONALITIES = ("energetic", "calm", "nervous", "clumsy", "grumpy", "proud", "robotic")
_ROLE_PERSONALITY = (("nervous", ("nervous", "anxious", "scared", "intern", "new ")), ("calm", ("lazy", "tired", "sleepy", "old")),
                     ("grumpy", ("angry", "grumpy", "boss", "guard", "critic")), ("proud", ("ceo", "executive", "king", "chef", "star")),
                     ("clumsy", ("clumsy", "kid", "puppy", "toddler")), ("energetic", ("athlete", "fan", "racer", "kid")))
_FEEL_ENERGY = ((0.9, ("punchy", "dramatic", "angry", "furious", "excited", "shock", "intense", "explosive", "turn",
                       "disbelief", "urgent", "alarm", "brisk", "wild", "panic", "hype")),
                (0.35, ("deadpan", "dry", "calm", "quiet", "ominous", "matter-of-fact", "smug", "reassur", "gentle",
                        "serious", "inviting", "sad", "slow", "soft")))


def energy_of(feel: str) -> float:
    """How much energy a line's mood carries (0.2 sleepy .. 1.0 explosive); 0.6 when it says nothing."""
    f = str(feel or "").lower()
    for level, words in _FEEL_ENERGY:
        if any(w in f for w in words):
            return level
    return 0.6


def personality_of(c: dict, seed: str) -> str:
    """A character's personality: as given, else from its role, else picked by the film's own seed."""
    if c.get("personality") in PERSONALITIES:
        return c["personality"]
    role = str(c.get("role", "")).lower()
    for p, words in _ROLE_PERSONALITY:
        if any(w in role for w in words):
            return p
    import random
    pool = ("energetic", "calm", "robotic", "grumpy") if c.get("kind") == "robot" else \
        ("energetic", "calm", "nervous", "proud", "clumsy")
    return random.Random(f"{seed}|{c.get('id')}").choice(pool)


EXTRA_GAGS = ("trip", "nap", "dance", "argue")    # background micro-stories (crowd.py)


# cartoon symbols over a head (verbs.EMOTE_KINDS): a beat's "emote"
EMOTE_KINDS = ("!", "?", "!?", "anger", "sweat", "bulb", "heart", "sparkle", "stars", "zz")


def vary(sentences: list, title: str) -> None:
    """Gives every beat an energy and (where the verb has styles) a style of its own, from its line's feel, its own
    position in the film and the film's seed: the same verb plays differently line to line and film to film. What
    the film named is kept. In place."""
    import random
    for s in sentences:
        base = energy_of(s.get("feel"))
        for k, b in enumerate(s.get("beats") or []):
            rr = random.Random(f"{title}|{s.get('n')}|{s.get('shot')}|{k}|{b.get('do')}|{b.get('id') or b.get('who')}")
            if not isinstance(b.get("energy"), (int, float)):
                b["energy"] = round(min(1.0, max(0.15, base + rr.uniform(-0.12, 0.12))), 2)
            if b.get("time") is not None and b.get("time") not in ("slowmo", "freeze", "ramp", "none"):
                b.pop("time")
            if b.get("sting") is not None and b.get("sting") not in ("tada", "fail", "shock", "scratch"):
                b.pop("sting")
            em = b.get("emote")
            if em is not None and em not in EMOTE_KINDS + ("none",):
                b.pop("emote")                  # an unknown symbol is dropped; the reaction picks its own
            styles = STYLES.get(b.get("do"))
            if styles and b.get("style") not in styles:
                e = b["energy"]
                weights = [(3 if st in CALM_STYLES else 1) * (1.3 - e) + (3 if st in WILD_STYLES else 1) * e
                           for st in styles]
                b["style"] = rr.choices(styles, weights=weights)[0]


# LAYER 4 of the golden line: when no verb fits the line, the film writes the action itself ("act": a name and 2-12
# timed key poses). The body's controls and how far each may go (degrees; bob in metres; squash a factor):
ACT_LIMITS = {"aF": (-60, 200), "aO": (0, 170), "aB": (0, 150), "aT": (-180, 180), "bF": (-60, 200), "bO": (0, 170),
              "bB": (0, 150), "bT": (-180, 180), "lAF": (-60, 120), "lAB": (0, 140), "lBF": (-60, 120), "lBB": (0, 140),
              "lean": (-40, 45), "pitch": (-40, 40), "yaw": (-80, 80), "tilt": (-30, 30), "bob": (-0.5, 0.6),
              "squash": (0.7, 1.3)}
ACT_MAX_KEYS = 12


def act_keys(keys) -> list[dict]:
    """An invented action's key poses, cleaned: times 0-1 in order, every control within its limit, unknown ones
    dropped, steps at most 2 m, hops at most 1.2 m, turns at most 360 degrees."""
    out = []
    for k in (keys or [])[:ACT_MAX_KEYS]:
        if not isinstance(k, dict):
            continue
        pose = {}
        for name, v in (k.get("pose") or {}).items():
            if name in ACT_LIMITS and isinstance(v, (int, float)):
                lo, hi = ACT_LIMITS[name]
                pose[name] = round(min(hi, max(lo, float(v))), 3)
        q = {"t": round(min(1.0, max(0.0, float(k.get("t", 0)) if isinstance(k.get("t"), (int, float)) else 0.0)), 3),
             "pose": pose}
        if k.get("face") in FACES:
            q["face"] = k["face"]
        mv = k.get("move")
        if isinstance(mv, (list, tuple)) and len(mv) >= 2:
            q["move"] = [round(min(2.0, max(-2.0, float(mv[0]))), 2), round(min(2.0, max(-2.0, float(mv[1]))), 2)]
        if isinstance(k.get("hop"), (int, float)):
            q["hop"] = round(min(1.2, max(0.0, float(k["hop"]))), 2)
        if isinstance(k.get("turn"), (int, float)):
            q["turn"] = round(min(360.0, max(-360.0, float(k["turn"]))), 1)
        out.append(q)
    out.sort(key=lambda q: q["t"])
    return out


def line_shots(line) -> list[dict]:
    """A line's shots, in order: its "shots" list, or the line itself as its one shot."""
    if not isinstance(line, dict):
        return []
    subs = line.get("shots")
    if isinstance(subs, list):
        out = [x for x in subs if isinstance(x, dict)]
        if out:
            return out
        line = {k: v for k, v in line.items() if k != "shots"}
    return [line] if any(k in line for k in ("place", "beats", "camera")) else []


def flat_shots(lines) -> list[dict]:
    """Every shot of every line, in order (for checks that look at shots, not lines)."""
    return [sh for line in lines or [] for sh in line_shots(line)]


# --- checking -------------------------------------------------------------------------------------------------------
def _slug(s, fallback):
    s = re.sub(r"[^a-z0-9_]+", "_", str(s or "").lower()).strip("_")
    return s[:40] or fallback


def _hex(v, default):
    return v if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else default


def _vec(v, n=3, lo=-40.0, hi=40.0, default=0.0):
    out = []
    for i in range(n):
        try:
            x = float(v[i])
            x = x if x == x else default
        except (TypeError, ValueError, IndexError):
            x = default
        out.append(min(hi, max(lo, x)))
    return out


def _local_of(at: list, rot: list, point: list) -> list:
    """The inverse of _shifted: where `point` sits in a part's own (unturned) frame."""
    x, y, z = (float(point[k]) - float(at[k]) for k in range(3))
    rx, ry, rz = (math.radians(float(v)) for v in (list(rot or [0, 0, 0]) + [0, 0, 0])[:3])
    x, y = x * math.cos(-rz) - y * math.sin(-rz), x * math.sin(-rz) + y * math.cos(-rz)
    x, z = x * math.cos(-ry) + z * math.sin(-ry), -x * math.sin(-ry) + z * math.cos(-ry)
    y, z = y * math.cos(-rx) - z * math.sin(-rx), y * math.sin(-rx) + z * math.cos(-rx)
    return [x, y, z]


def _shifted(at: list, rot: list, local: list) -> list:
    """`at` moved by a part-local offset (turned by the part's rotation, XYZ Euler degrees)."""
    x, y, z = local
    rx, ry, rz = (math.radians(float(v)) for v in (list(rot or [0, 0, 0]) + [0, 0, 0])[:3])
    y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
    x, z = x * math.cos(ry) + z * math.sin(ry), -x * math.sin(ry) + z * math.cos(ry)
    x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
    return [round(at[0] + x, 4), round(at[1] + y, 4), round(at[2] + z, 4)]


CHART_COLORS = ("#38bdf8", "#f472b6", "#facc15", "#a3e635", "#fb923c", "#c084fc", "#34d399", "#f87171")


def _num(v):
    try:
        return float(str(v).replace(",", "").replace("%", "").split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def chart_parts(c):
    """A bar or line chart as parts: a dark base, one bar (or dot on a rising line) per value with its number above
    and its label in front, all in proportion (brainstorm #27). c: {kind, values, labels, unit, title, color,
    height}. Bars are named bar0.., values val0.., labels lab0.. (verbs.chart_up grows them)."""
    vals = [_num(v) for v in (c.get("values") or [])][:8]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    labels = [str(x)[:12] for x in (c.get("labels") or [])][:len(vals)]
    unit = str(c.get("unit") or "")[:4]
    # tall and narrow: it is watched on a phone held upright (a wide chart had to be filmed from far away, small)
    H = min(3.2, max(0.8, float(_num(c.get("height")) or 2.6)))
    top = max(max(vals), 1e-6)
    w, gap = 0.4, 0.16
    n = len(vals)
    span = n * w + (n - 1) * gap
    x0 = -span / 2 + w / 2
    line = c.get("kind") == "line"
    base_c = "#1e293b"
    parts = [{"shape": "round_box", "size": [span + 0.5, 0.9, 0.08], "at": [0, 0, 0.04], "color": base_c,
              "finish": "plastic", "name": "base"}]
    pts = []
    for i, v in enumerate(vals):
        h = max(0.04, H * max(0.0, v) / top)
        x = x0 + i * (w + gap)
        col = c.get("color") if isinstance(c.get("color"), str) and c["color"].startswith("#") else CHART_COLORS[i % 8]
        if line:
            pts.append([x, 0, 0.08 + h])
            parts.append({"shape": "sphere", "size": [0.16, 0.16, 0.16], "at": [x, 0, 0.08 + h], "color": col,
                          "finish": "glow", "name": f"dot{i}"})
        else:
            parts.append({"shape": "round_box", "size": [w, w * 0.8, h], "at": [x, 0, 0.08 + h / 2], "color": col,
                          "finish": "plastic", "name": f"bar{i}"})
        num = f"{v:,.0f}" if abs(v) >= 100 else (f"{v:g}")
        parts.append({"shape": "text", "text": f"{num}{unit}"[:10], "size": [0.6, 0.04, 0.2],
                      "at": [x, -0.05, 0.08 + h + 0.2], "rot": [90, 0, 0], "color": "#f8fafc", "finish": "glow",
                      "name": f"val{i}"})
        if i < len(labels):
            parts.append({"shape": "text", "text": labels[i], "size": [0.7, 0.04, 0.14], "at": [x, -0.47, 0.06],
                          "rot": [90, 0, 0], "color": "#e2e8f0", "finish": "glow", "name": f"lab{i}"})
    if line and len(pts) >= 2:
        parts.append({"shape": "tube", "points": pts, "size": [0.05, 0.05, 0.05], "at": [0, 0, 0],
                      "color": c.get("color") or "#38bdf8", "finish": "glow", "name": "line"})
    if c.get("title"):
        parts.append({"shape": "text", "text": str(c["title"])[:20], "size": [span, 0.04, 0.22],
                      "at": [0, 0, 0.08 + H + 0.45], "rot": [90, 0, 0], "color": "#f8fafc", "finish": "glow",
                      "name": "title"})
    return parts


def globe_dir(lat, lon):
    """A place's direction from the globe's centre, matching the Earth picture's spherical projection (kit)."""
    la, lo = math.radians(lat), math.radians(lon)
    return [-math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)]


def globe_parts(g):
    """The real Earth (its picture, kit finish "earth") on a stand, with a pin and a label on each real place
    (brainstorm #28). g: {radius, pins: [{label, lat, lon}]}. Pins are pin<i>, pinhead<i>, pinlab<label>."""
    R = min(3.0, max(0.4, float(_num(g.get("radius")) or 1.0)))
    cz = R + 0.35
    parts = [{"shape": "sphere", "size": [2 * R] * 3, "at": [0, 0, cz], "color": "#1d4ed8", "finish": "earth",
              "name": "globe"},
             {"shape": "cylinder", "size": [0.9 * R, 0.9 * R, 0.08], "at": [0, 0, 0.04], "color": "#334155",
              "finish": "metal", "name": "stand"},
             {"shape": "cylinder", "size": [0.08, 0.08, 0.35], "at": [0, 0, 0.2], "color": "#475569",
              "finish": "metal", "name": "post"}]
    for i, p in enumerate([p for p in (g.get("pins") or []) if isinstance(p, dict)][:6]):
        lat, lon = _num(p.get("lat")), _num(p.get("lon"))
        if lat is None or lon is None:
            continue
        d = globe_dir(max(-89, min(89, lat)), lon)
        th, ph = math.degrees(math.acos(max(-1, min(1, d[2])))), math.degrees(math.atan2(d[0], -d[1]))
        stick = [cz * 0 + d[k] * (R + 0.09) for k in range(3)]
        head = [d[k] * (R + 0.2) for k in range(3)]
        lab = [d[k] * (R + 0.45) for k in range(3)]
        stick[2] += cz
        head[2] += cz
        lab[2] += cz + 0.1
        name = re.sub(r"[^a-z0-9]+", "_", str(p.get("label", f"pin{i}")).lower()).strip("_")[:16] or f"p{i}"
        parts += [{"shape": "cylinder", "size": [0.035, 0.035, 0.2], "at": stick, "rot": [th, 0, ph],
                   "color": "#e2e8f0", "finish": "metal", "name": f"pin{i}"},
                  {"shape": "sphere", "size": [0.17, 0.17, 0.17], "at": head, "color": "#ef4444", "finish": "glow",
                   "name": f"pinhead{i}"},
                  {"shape": "text", "text": str(p.get("label", ""))[:14], "size": [0.9, 0.03, 0.2], "at": lab,
                   "rot": [90, 0, 0], "color": "#f8fafc", "finish": "glow", "name": f"pinlab{name}"}]
    return parts


def _part(p, notes, oid):
    shape = p.get("shape", "box")
    if shape not in SHAPES:
        notes.append(f"{oid}: shape '{shape}' became a box")
        shape = "box"
    q = {"shape": shape, "size": _vec(p.get("size", [0.2] * 3), 3, 0.004, 30.0, 0.2),
         "at": _vec(p.get("at", [0, 0, 0]), 3, -30, 30), "rot": _vec(p.get("rot", [0, 0, 0]), 3, -360, 360),
         "color": _hex(p.get("color"), "#8a8f9c"),
         "finish": p.get("finish") if p.get("finish") in FINISHES else "matte"}
    if p.get("name"):
        q["name"] = _slug(p["name"], "part")
    if p.get("shell"):
        q["shell"] = True
    if shape == "tube":
        pts = [_vec(x, 3, -40, 40) for x in (p.get("points") or [])[:24] if isinstance(x, (list, tuple))]
        if len(pts) < 2:
            notes.append(f"{oid}: a tube without points became a box")
            q["shape"] = "box"
        else:
            q["points"] = pts
            length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
            thick = min(q["size"][0], 0.5, max(0.004, length * 0.25))     # a tube is a pipe or wire, never a wall
            if thick < q["size"][0]:
                notes.append(f"{oid}: tube {q['size'][0]:.2f} m thick became {thick:.2f} m")
            q["size"][0] = thick
    if q["finish"] in ("glow", "blink", "screen") and max(q["size"]) > 3.0 and shape != "tube":
        q["finish"] = "matte"                        # a glowing slab that size floods the frame: lit trim only
        notes.append(f"{oid}: a {max(q['size']):.0f} m glowing part made matte")
    if shape == "text":
        q["text"] = str(p.get("text", ""))[:24]
        q["size"] = [min(v, 0.25) for v in q["size"]]     # lettering is a detail, never a wall of text
    if shape == "blob":
        q["lumpy"] = min(1.0, max(0.0, float(p.get("lumpy", 0.3) or 0.3)))
    if shape in ("blob", "sphere", "ellipsoid", "capsule") and p.get("folds"):
        q["folds"] = min(1.0, max(0.0, float(p.get("folds") or 0)))
    if shape in ("lathe", "extrude"):                   # profile / outline, re-centred on "at"; size from it
        pts = [_vec(x, 2, -30, 30) for x in (p.get("points") or [])[:128] if isinstance(x, (list, tuple))]
        if len(pts) < (2 if shape == "lathe" else 3):
            notes.append(f"{oid}: a {shape} without enough points became a box")
            q["shape"] = "box"
        elif shape == "lathe":
            pts = [[abs(a), b] for a, b in pts]
            mid = (min(b for _, b in pts) + max(b for _, b in pts)) / 2
            q["points"] = [[a, b - mid, 0.0] for a, b in pts]
            r = max(a for a, _ in pts)
            q["size"] = [2 * r, 2 * r, max(b for _, b in pts) - min(b for _, b in pts)]
            q["at"] = _shifted(q["at"], q["rot"], [0.0, 0.0, mid])    # where its points say (a profile from z 0
        else:                                                         # up stands on "at", it doesn't sink half in)
            cx = (min(a for a, _ in pts) + max(a for a, _ in pts)) / 2
            cy = (min(b for _, b in pts) + max(b for _, b in pts)) / 2
            q["points"] = [[a - cx, b - cy, 0.0] for a, b in pts]
            q["size"] = [max(a for a, _ in pts) - min(a for a, _ in pts), max(b for _, b in pts) - min(b for _, b in pts),
                         q["size"][2]]
            q["at"] = _shifted(q["at"], q["rot"], [cx, cy, 0.0])
    rep = p.get("repeat")
    if isinstance(rep, dict):
        grid = rep.get("grid") or [rep.get("count", 1), 1]
        gx = int(min(40, max(1, _vec(grid, 1, 1, 40, 1)[0])))
        gy = int(min(40, max(1, _vec(grid[1:] or [1], 1, 1, 40, 1)[0])))
        if gx * gy > 1:
            q["repeat"] = {"grid": [gx, gy], "step": _vec(rep.get("step", [0.3, 0, 0]), 3, -20, 20)}
    return q


def _look(look: dict) -> dict:
    """A character's look, cleaned: known options only, colours as #hex, size in a sane range."""
    out = {}
    for k in ("color", "trim", "hair", "pants", "skin", "eyes", "shoes"):
        if _hex(look.get(k), None):
            out[k] = look[k]
    for k, allowed in (("body", {"box", "round", "tall", "cube"}), ("head", {"box", "round", "dome"}),
                       ("face", {"screen", "visor", "cyclops"}), ("outfit", {"shirt", "labcoat", "hoodie", "suit", "vest"}),
                       ("hair_style", {"short", "long", "bun", "curly", "bald"}), ("hat", {"hardhat", "none"})):
        if look.get(k) in allowed:
            out[k] = look[k]
    if look.get("glasses"):
        out["glasses"] = True
    if look.get("size") is not None:
        out["size"] = _vec([look["size"]], 1, 0.35, 1.6, 1.0)[0]
    gear = [g for g in (look.get("gear") or []) if g in GEAR]
    if gear:
        out["gear"] = gear[:3]
    return out


def _calm(h, top):
    """Background colours stay deep and soft: saturation and brightness capped."""
    import colorsys
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hh, ss, vv = colorsys.rgb_to_hsv(r, g, b)
    r, g, b = colorsys.hsv_to_rgb(hh, min(ss, 0.55), min(vv, top))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def _fit(parts: list[dict], size: list[float]) -> None:
    """Scale and centre an object's parts so its overall box matches the size the director gave it."""
    lo, hi = [1e9] * 3, [-1e9] * 3
    for p in parts:
        g = (p.get("repeat") or {}).get("grid", [1, 1])
        st = (p.get("repeat") or {}).get("step", [0, 0, 0])
        span = [st[0] * (g[0] - 1), st[1] * ((g[1] if g[1] > 1 else g[0]) - 1), st[2] * (g[0] - 1)]
        pts = p.get("points") or [p["at"]]
        for k in range(3):
            half = p["size"][k] / 2 if p["shape"] != "tube" else p["size"][0] / 2
            vals = [(p["at"][k] + q[k] if p["shape"] == "tube" else p["at"][k]) for q in pts]
            lo[k] = min(lo[k], min(vals) - half + min(0, span[k]))
            hi[k] = max(hi[k], max(vals) + half + max(0, span[k]))
    ext = [max(hi[k] - lo[k], 1e-3) for k in range(3)]
    s = max(size) / max(ext)
    if not 0.2 < s < 5:
        s = min(max(s, 0.2), 5)
    c = [(lo[k] + hi[k]) / 2 for k in range(3)]
    for p in parts:
        p["at"] = [(p["at"][k] - c[k]) * s for k in range(3)]
        p["size"] = [v * s for v in p["size"]]
        if p.get("points"):
            p["points"] = [[q[k] * s for k in range(3)] for q in p["points"]]
        if p.get("repeat"):
            p["repeat"]["step"] = [v * s for v in p["repeat"]["step"]]


def repeat_offsets(part: dict) -> list[tuple[float, float, float]]:
    """Where a part's repeat copies sit, relative to the part (the first is (0, 0, 0)). "grid": [n1, n2] with "step":
    [dx, dy, dz]: the first count runs along the step (a row of fans, a diagonal of steps); the second count runs
    along y when dy is set, else UP along z (a rack's 8 trays: grid [1, 8], step [0, 0, 0.2]; LEDs in 7 columns and
    6 rows: grid [7, 6], step [0.9, 0, 0.25]). Before 2026-12-18 the height only followed the first count, so
    [1, 8] stacked all 8 trays in one spot and [7, 6] made one diagonal."""
    rep = part.get("repeat") or {}
    try:
        dx, dy, dz = [float(v) for v in (list(rep.get("step", [0.3, 0, 0])) + [0, 0, 0])[:3]]
        grid = rep.get("grid") or [int(rep.get("count", 1)), 1]
        nx = max(1, min(int(grid[0]), 40))
        ny = max(1, min(int(grid[1] if len(grid) > 1 else 1), 40))
    except (TypeError, ValueError):
        return [(0.0, 0.0, 0.0)]
    if ny == 1:
        first, second = (dx, dy, dz), (0.0, 0.0, 0.0)
    elif dy:
        first, second = (dx, 0.0, dz), (0.0, dy, 0.0)
    else:
        first, second = (dx, 0.0, 0.0), (0.0, 0.0, dz)
    return [tuple(gx * f + gy * s for f, s in zip(first, second)) for gx in range(nx) for gy in range(ny)]


ENTRANCES = {"appear", "grow_in", "drop_in", "slide_in", "rise_up", "assemble", "fade_in"}   # as verbs.ENTRY
SHOVED = {"push", "pull", "kick", "stomp", "hurl"}
JITTERS = {"shake", "wobble"}


def _footprint(o: dict) -> tuple[float, float, float, float] | None:
    """(x0, y0, x1, y1) of an object in its place, repeats included (turn ignored: a little generous)."""
    boxes = []
    for p in o.get("parts") or []:
        lo, hi = _box(p)
        for off in repeat_offsets(p):
            boxes.append((lo[0] + off[0], lo[1] + off[1], hi[0] + off[0], hi[1] + off[1]))
    if not boxes:
        return None
    x, y = (list(o.get("at") or [0, 0, 0]) + [0, 0])[:2]
    return (x + min(b[0] for b in boxes), y + min(b[1] for b in boxes), x + max(b[2] for b in boxes),
            y + max(b[3] for b in boxes))


def clear_entrances(sentences: list, objects: list) -> list[str]:
    """Things that slide in never pass through what already stands there (owner, 2026-12-19: three data centres slid
    in from the left one by one, the 2nd and 3rd straight through the 1st). Each slide_in comes from the side that is
    clear of everything already in the place at that moment; with neither side clear it drops in from above. In place;
    -> notes."""
    notes = []
    by_id = {o["id"]: o for o in objects}
    enters = {b.get("id") for s in sentences for b in s.get("beats") or [] if b.get("do") in ENTRANCES}
    present = {o["id"] for o in objects if o["id"] not in enters}
    for s in sentences:
        for b in sorted(s.get("beats") or [], key=lambda q: q.get("at", 0)):
            oid = b.get("id")
            if b.get("do") == "slide_in" and oid in by_id:
                mine = _footprint(by_id[oid])
                if mine:
                    x0, y0, x1, y1 = mine
                    reach = 4 * max(x1 - x0, y1 - y0) / 2 + 2.5            # where verbs.slide_in starts it from
                    others = [_footprint(by_id[k]) for k in present
                              if k != oid and by_id[k].get("place") == by_id[oid].get("place")
                              and not any(by_id[k].get(f) for f in ("far", "parent", "held_by", "inside_of"))]
                    others = [f for f in others if f and min(y1, f[3]) - max(y0, f[1]) > 0.1]     # in its lane

                    def clear(side):
                        a, z = (x0 - reach, x0) if side == "left" else (x1, x1 + reach)
                        return not any(min(z, f[2]) - max(a, f[0]) > 0.05 for f in others)
                    want = b.get("from") if b.get("from") in ("left", "right") else "left"
                    other = "right" if want == "left" else "left"
                    if not clear(want):
                        if clear(other):
                            b["from"] = other
                            notes.append(f"sentence {s.get('n')}: {oid} slides in from the {other} (the {want} is taken)")
                        else:
                            b["do"] = "drop_in"
                            b.pop("from", None)
                            notes.append(f"sentence {s.get('n')}: {oid} drops in (both sides are taken)")
            if b.get("do") in ENTRANCES and oid:
                present.add(oid)
    return notes


LABEL_CLUTTER = re.compile(r"\((?:[^)]*)\)|\b(?:1[89]|20)\d\d\b|\bQ[1-4]\b")   # brackets, years, quarters
LABEL_TAIL = re.compile(r"\s+(?:by|in|on|at|of|for|from|to|since|until)$", re.I)


def clean_labels(sentences: list) -> list[str]:
    """A label is a few big words the eye reads in a glance: dates and brackets go (the voice says them)."""
    notes = []
    for i, s in enumerate(sentences, 1):
        for b in s.get("beats") or []:
            lab = b.get("label")
            if not isinstance(lab, str):
                continue
            new = LABEL_TAIL.sub("", " ".join(LABEL_CLUTTER.sub("", lab).split())).strip(" -,:")
            if new and new != lab:
                b["label"] = new
                notes.append(f"sentence {i}: label {lab!r} -> {new!r}")
    return notes


def calm_shoves(sentences: list) -> list[str]:
    """A thing being pushed or pulled doesn't shake or wobble while it moves (owner, 2026-12-19: the pushed fridge
    "jittered": the push and a shake/wobble on the fridge played at once). Those beats go. In place; -> notes."""
    notes = []
    for s in sentences:
        beats = s.get("beats") or []
        moved = [(b.get("to"), b.get("at", 0)) for b in beats if b.get("do") in SHOVED and isinstance(b.get("to"), str)]
        keep = []
        for b in beats:
            if b.get("do") in JITTERS and any(b.get("id") == t and abs(b.get("at", 0) - at) <= 0.45 for t, at in moved):
                notes.append(f"sentence {s.get('n')}: {b['id']}'s {b['do']} dropped (it is being pushed then)")
                continue
            keep.append(b)
        s["beats"] = keep
    return notes


def fit_in_rooms(places: list, objects: list, cast: list, sentences: list) -> list[str]:
    """Everything in a styled room stands inside its walls (a small bedroom is 8.8 m wide, not the old 18 m hall):
    things and characters past a wall are moved in. In place; -> notes."""
    notes = []
    dims = {p["id"]: room_dims(p) for p in places}

    def inside(xy, pid, half=0.0):
        d = dims.get(pid)
        if not d:
            return xy, False
        hx, back, front, _ = d
        x = min(max(xy[0], -hx + 0.45 + half), hx - 0.45 - half)
        y = min(max(xy[1], front + 1.2 + half), back - 0.45 - half)
        return [round(x, 2), round(y, 2)] + list(xy[2:]), (x, y) != tuple(xy[:2])
    for o in objects:
        if o.get("parent") or o.get("far") or o.get("held_by") or o.get("inside_of"):
            continue
        ex = _extents(o.get("parts") or [])
        half = min(1.5, max(ex[0], ex[1]) / 2) if ex else 0.0
        o["at"], moved = inside(o["at"], o.get("place"), half)
        if moved:
            notes.append(f"{o['id']} stood past a wall of {o.get('place')}: moved inside the room")
    for c in cast:
        c["at"], moved = inside(c["at"], c.get("place"))
    for s in sentences:
        for k, xy in list(s.get("positions", {}).items()):
            s["positions"][k], _ = inside(xy, s.get("place"))
    return notes


STREET_WORDS = ("street", "road", "city", "town", "avenue", "traffic", "downtown", "crossing", "bus_stop", "highway")
VEHICLE_IDS = re.compile(r"(?:^|_)(?:car|cars|truck|bus|van|taxi|tram|bike|scooter|lorry|vehicle)(?:_|$|s?\d*$)", re.I)
LANES = {"near": 3.3, "far": 5.7}            # the road (kit._street) runs along x from y 2 to 7


def has_street(place: dict) -> bool:
    """An outdoor place with a road through it (its scenery says "street", or nothing is said and its name does)."""
    if place.get("kind") != "outdoor":
        return False
    sc = place.get("scenery") or []
    words = (str(place.get("id", "")) + " " + str(place.get("dressing", ""))).lower()
    return "street" in sc or (not sc and any(w in words for w in STREET_WORDS))


def busy_streets(places: list, objects: list, extras: list) -> list[str]:
    """Streets are alive (owner, 2026-12-22: "busier outdoor places"): traffic drives along the road in the lanes the
    story's own vehicles leave free, and people walk along the far pavement (unless the film gave that place its own
    extras). In place; -> notes."""
    notes = []
    for p in places:
        if not has_street(p):
            continue
        mine = [o for o in objects if o.get("place") == p["id"] and VEHICLE_IDS.search(o["id"])]
        taken = {k for o in mine for k, y in LANES.items() if abs(float((o.get("at") or [0, 0])[1]) - y) < 1.2}
        lanes = [k for k in LANES if k not in taken]
        if lanes:
            p["traffic"] = lanes
            notes.append(f"{p['id']}: traffic in the {' and '.join(lanes)} lane{'s' if len(lanes) > 1 else ''}")
        if not any(g.get("place") == p["id"] for g in extras) and sum(g["count"] for g in extras) <= MAX_EXTRAS - 3:
            extras.append({"id": f"walkers_{p['id']}"[:40], "place": p["id"], "kind": "person", "count": 3,
                           "look": {}, "activity": "walk_path", "area": [-11.0, 7.7, 11.0, 8.5]})
            notes.append(f"{p['id']}: people walk along the far pavement")
    return notes


def _instances(o):
    return sum((p.get("repeat", {}).get("grid", [1, 1])[0] * p.get("repeat", {}).get("grid", [1, 1])[1]) for p in o["parts"])


GROUNDS = ("land", "water", "shore")
WATER_WORDS = ("lake", "sea", "ocean", "river", "harbour", "harbor", "pond", "beach", "bay", "marina", "canal",
               "coast", "water", "lagoon", "regatta", "boat_race")
BOAT_WORDS = re.compile(r"boat|ship|yacht|kayak|canoe|ferry|vessel|sailboat|speedboat|raft|submarine|jet_?ski|tanker")


def water_grounds(places, objects, cast, p_raw=()):
    """Water you can see (owner, 2026-12-24: "the lake" was a grey floor and the race boat drove on concrete). An
    open place on the water gets a real water surface: all of it ("water") when nobody stands there, else land in
    front and water beyond ("shore"). A place where a boat floats gets water even when the plan forgot to say so.
    Pickups and counters that point nowhere are dropped."""
    notes = []
    ids = {o["id"] for o in objects}
    for o in objects:
        if o.get("counter") and o["counter"] not in ids:
            notes.append(f"{o['id']}: its counter {o['counter']} doesn't exist; dropped")
            o.pop("counter")
    for p in places:
        if p["kind"] != "outdoor" or p.get("ground"):
            continue
        raw = next((r for r in p_raw if _slug(r.get("id"), "") == p["id"]), {})
        words = f"{p['id']} {raw.get('dressing', '')}".lower()
        boats = [o["id"] for o in objects if o.get("place") == p["id"] and BOAT_WORDS.search(
            f"{o['id']} {o.get('search', '')} {o.get('design', '')[:60]}".lower())]
        if "sea" in p.get("scenery", []) or any(w in words for w in WATER_WORDS) or boats:
            walkers = [c["id"] for c in cast if c.get("place") == p["id"]]
            p["ground"] = "shore" if walkers else "water"
            notes.append(f"{p['id']}: on the water, so its ground is {p['ground']}")
    return notes


def check(plan: dict, n_sentences: int) -> tuple[dict, list[str]]:
    """A plan the builder can always build: unknown things dropped or mended, every sentence present.
    -> (plan, notes about what was changed)"""
    notes: list[str] = []
    places = []
    for i, p in enumerate(plan.get("places") or []):
        pid = _slug(p.get("id"), f"place{i}")
        if any(q["id"] == pid for q in places):
            continue
        places.append({"id": pid, "kind": p.get("kind") if p.get("kind") in PLACE_KINDS else "room",
                       "floor": _calm(_hex(p.get("floor"), "#3b4252"), 0.38), "wall": _calm(_hex(p.get("wall"), "#2e3440"), 0.32),
                       "sky": _calm(_hex(p.get("sky"), "#0b1020"), 0.28), "light": _hex(p.get("light"), "#ffe2c0"),
                       "accent": _hex(p.get("accent"), "#38bdf8"),
                       "fog": min(1.0, max(0.0, float(p.get("fog", 0.4) or 0))),
                       "scenery": [s for s in (p.get("scenery") or []) if s in SCENERY][:3]})
        if p.get("time") in ("day", "golden", "dusk", "night", "overcast"):
            places[-1]["time"] = p["time"]
        if p.get("weather") in ("clear", "rain", "snow", "fog"):
            places[-1]["weather"] = p["weather"]
        if p.get("ground") in GROUNDS:
            places[-1]["ground"] = p["ground"]
        style = room_style({**p, "id": pid, "kind": places[-1]["kind"]})
        if style:
            places[-1]["style"] = style
            places[-1]["size"] = p.get("size") if p.get("size") in ROOM_SIZES else ROOM_STYLES[style][0]
        if p.get("moving"):                           # a vehicle's inside on the move: the view slides past
            places[-1]["moving"] = True
        if isinstance(p.get("dressing"), str):
            places[-1]["dressing"] = p["dressing"][:200]
    if not places:
        places = [{"id": "stage", "kind": "void", "floor": "#334155", "wall": "#1e293b", "sky": "#0b1020",
                   "light": "#ffe2c0", "accent": "#38bdf8", "fog": 0.3}]
        notes.append("no places: a plain stage was used")
    pids = {p["id"] for p in places}
    objects, ids = [], set()
    for i, o in enumerate(plan.get("objects") or []):
        oid = _slug(o.get("id"), f"obj{i}")
        if oid in ids:
            notes.append(f"duplicate object id {oid} dropped")
            continue
        made = None
        if isinstance(o.get("chart"), dict):        # a data chart: built from its numbers, not drawn by hand
            made = chart_parts(o["chart"])
        elif isinstance(o.get("globe"), dict):      # the real Earth with pins on real places
            made = globe_parts(o["globe"])
        if made:
            o = {**o, "parts": made, "size": None}
        parts = [_part(p, notes, oid) for p in (o.get("parts") or [])[:60] if isinstance(p, dict)]
        for nm in seat_screen_text(parts):
            notes.append(f"{oid}: text \"{nm}\" put onto its screen")
        for nm in fit_text(parts):
            notes.append(f"{oid}: \"{nm}\" made smaller to fit the board it's on")
        for nm in ([] if made else snap_floating(parts)):     # a chart's numbers float above its bars on purpose
            notes.append(f"{oid}: part {nm} was floating apart from it: moved to touch it")
        asset = o.get("asset") if isinstance(o.get("asset"), dict) and o["asset"].get("path") else None
        if not parts and not asset:
            notes.append(f"{oid} has no parts: dropped")
            continue
        if o.get("size") and not o.get("dressing"):
            _fit(parts, _vec(o["size"], 3, 0.02, 30, 0.5))
        real, kind = _real_size(oid), next((p.get("kind") for p in places if p["id"] == o.get("place")), "room")
        ext = _extent(parts)
        if real and kind != "inside" and ext > real * 2.5:        # true scale: never a giant chip on a desk
            _scale_parts(parts, real * 1.6 / ext)
            notes.append(f"{oid} was {ext:.2f} m; shrunk to its real size ({real * 1.6:.2f} m)")
        q = {"id": oid, "place": o.get("place") if o.get("place") in pids else places[0]["id"],
             "at": _vec(o.get("at", [0, 0, 0]), 3, -40, 40), "turn": _vec([o.get("turn", 0)], 1, -360, 360)[0],
             "parts": parts}
        if isinstance(o.get("search"), str):
            q["search"] = o["search"][:60]
        if o.get("same_as"):
            q["same_as"] = _slug(o["same_as"], "")
        if isinstance(o.get("design"), str):          # kept: the model picker compares candidates against it
            q["design"] = o["design"][:300]
        if asset:                       # a ready-made model, sized to the director's (true-scale) size
            size = _vec(o.get("size") or [_extent(parts) or 0.5] * 3, 3, 0.02, 30, 0.5)
            real = _real_size(oid)
            if real and kind != "inside" and max(size) > real * 2.5:
                size = [v * real * 1.6 / max(size) for v in size]
            q["asset"], q["size"] = asset, size
        if made and isinstance(o.get("chart"), dict):
            q["chart"] = {"kind": "line" if o["chart"].get("kind") == "line" else "bar", "n": sum(
                1 for p in parts if p.get("name", "").startswith(("bar", "dot")) and p["name"][3:].isdigit())}
        if made and isinstance(o.get("globe"), dict):
            q["globe"] = {"pins": [p["name"][6:] for p in parts if p.get("name", "").startswith("pinlab")]}
        if o.get("parent"):
            q["parent"] = _slug(o["parent"], "")
        if o.get("float"):
            q["float"] = True
        if o.get("encases"):         # an ice block, a glass tube, a cage MEANT to hold a character (never pushed apart)
            q["encases"] = _slug(o["encases"], "")
        if o.get("pickup"):          # it pops (and comes back) when something passes through it (water.py)
            txt = o["pickup"] if isinstance(o["pickup"], str) else "+10"
            q["pickup"] = str(txt).strip()[:8] or "+10"
            if o.get("counter"):
                q["counter"] = _slug(o["counter"], "")
        if o.get("held_by"):
            q["held_by"] = _slug(o["held_by"], "")
        if str(o.get("front", "")).lower() in ("+x", "-x", "+y", "-y"):
            q["front"] = str(o["front"]).lower()
        if isinstance(o.get("far"), bool):
            q["far"] = o["far"]
        if o.get("inside_of"):
            q["inside_of"] = _slug(o["inside_of"], "")
            q["spot"] = o.get("spot") if o.get("spot") in SPOTS else "head"
        objects.append(q)
        ids.add(oid)
    for oid in stick_text_to_screens(objects):
        notes.append(f"{oid}: its words put onto the screen they were meant for")
    for o in objects:
        if o.get("parent") and (o["parent"] not in ids or o["parent"] == o["id"]):
            notes.append(f"{o['id']}: unknown parent {o['parent']} ignored")
            o.pop("parent")
    total = sum(_instances(o) for o in objects)
    while total > MAX_INSTANCES:                      # thin the biggest repeat until the film fits
        o, p = max(((o, p) for o in objects for p in o["parts"] if p.get("repeat")),
                   key=lambda op: op[1]["repeat"]["grid"][0] * op[1]["repeat"]["grid"][1], default=(None, None))
        if not p:
            break
        g = p["repeat"]["grid"]
        if g[0] >= g[1]:
            g[0] = max(1, g[0] * 2 // 3)
        else:
            g[1] = max(1, g[1] * 2 // 3)
        total = sum(_instances(o) for o in objects)
        notes.append(f"{o['id']}: fewer copies to keep the render fast")
    cast = []
    for i, c in enumerate(plan.get("cast") or []):
        cid = _slug(c.get("id"), f"char{i}")
        if cid in ids:
            continue
        look = c.get("look") if isinstance(c.get("look"), dict) else {}
        if cid == "omni":                           # the channel's mascot always looks the same
            look = {}
        look = _look(look)
        if cid == "omni":
            look = {"mascot": True}
        cast.append({"id": cid, "kind": "robot" if cid == "omni" else ("person" if c.get("kind") == "person" else "robot"),
                     "place": c.get("place") if c.get("place") in pids else places[0]["id"],
                     "at": _vec(c.get("at", [0, 0]), 2, -40, 40) + [0.0],
                     "role": str(c.get("role", ""))[:80], "look": look,
                     "personality": "energetic" if cid == "omni" else personality_of(c, str(plan.get("title", "")))})
        if c.get("frozen") and cid != "omni":
            cast[-1]["frozen"] = True
        ids.add(cid)
    raw_places = [s.get("place") for s in flat_shots(plan.get("sentences") or [])]
    if "omni" not in {c["id"] for c in cast} and "omni" not in ids:   # the mascot is in every film
        home = raw_places[0] if raw_places and raw_places[0] in pids else places[0]["id"]
        cast.append({"id": "omni", "kind": "robot", "place": home,
                     "at": _mascot_spot(objects, home, []) + [0.0], "role": "OmniteK's mascot, the viewer's guide",
                     "look": {"mascot": True}})
        notes.append("omni: the mascot joined the cast")
    chars = {c["id"] for c in cast}
    for o in objects:
        if o.get("inside_of") and (o["inside_of"] == o["id"] or o["inside_of"] not in ids):
            notes.append(f"{o['id']}: unknown host {o['inside_of']} ignored")
            o.pop("inside_of")
            o.pop("spot", None)
    extras = []
    for i, g in enumerate(plan.get("extras") or []):
        if not isinstance(g, dict):
            continue
        gid = _slug(g.get("id"), f"extras{i}")
        if gid in ids or gid in chars or any(e["id"] == gid for e in extras):
            continue
        q = {"id": gid, "place": g.get("place") if g.get("place") in pids else places[0]["id"],
             "kind": "person" if g.get("kind") == "person" else "robot",
             "count": int(min(6, max(1, _vec([g.get("count", 3)], 1, 1, 6, 3)[0]))),
             "look": _look(g.get("look") if isinstance(g.get("look"), dict) else {}),
             "activity": g.get("activity") if g.get("activity") in EXTRA_ACTIVITIES else "wander",
             "area": _vec(g.get("area") or [-6, 3.5, 6, 7], 4, -12, 12)}
        for k in ("at", "from", "to"):
            if g.get(k) in ids:
                q[k] = g[k]
        if g.get("gag") in EXTRA_GAGS:
            q["gag"] = g["gag"]
        if q["activity"] == "carry_loop" and not (q.get("from") and q.get("to")):
            q["activity"] = "wander"
        if g.get("carry_color"):
            q["carry_color"] = _hex(g["carry_color"], "#f472b6")
        extras.append(q)
    while sum(e["count"] for e in extras) > MAX_EXTRAS:           # keep the render light
        max(extras, key=lambda e: e["count"])["count"] -= 1
    sentences = []
    space = {p["id"] for p in places if p["kind"] == "space"}
    grounded = {c["id"] for c in cast if c["id"] != "omni" and not re.search(r"astronaut|space ?suit|cosmonaut|spacewalk",
                                                          c["role"] + " " + str(c["look"]), re.I)}
    raw = [s for s in (plan.get("sentences") or []) if isinstance(s, dict)]
    for i in range(n_sentences):
        subs = line_shots(raw[i])[:MAX_SHOTS] if i < len(raw) else []
        if not subs:
            notes.append(f"sentence {i + 1} was missing: it holds the previous shot")
            prev = sentences[-1] if sentences else {}
            subs = [{"place": prev.get("place"), "camera": dict(prev.get("camera") or {}, cut=False), "beats": [],
                     "idea": "the goodbye" if i == n_sentences - 1 else "holds the previous shot"}]
        feel = raw[i].get("feel") if i < len(raw) else ""
        for j, s in enumerate(subs):
            sentences.append(_segment({**s, "feel": s.get("feel") or feel}, i, j, sentences, pids, places, chars, ids,
                                      space, grounded, objects, notes, cast))
    sentences = [s for s in sentences if s]
    notes += water_grounds(places, objects, cast, p_raw=plan.get("places") or [])
    notes += fit_in_rooms(places, objects, cast, sentences)
    notes += busy_streets(places, objects, extras)
    notes += clear_entrances(sentences, objects)
    notes += calm_shoves(sentences)
    notes += clean_labels(sentences)
    vary(sentences, str(plan.get("title", "")))
    if sentences and "omni" in chars:
        chap = plan.get("chapter") if isinstance(plan.get("chapter"), dict) else {}
        sentences, more = host_inserts(sentences, n_sentences, hello=chap.get("n", 1) == 1,
                                       bye=chap.get("n", 1) == chap.get("of", 1))
        notes += more
        if any(s["place"] == HOST_PLACE for s in sentences) and HOST_PLACE not in pids:
            places.append(host_place())
        omni = next(c for c in cast if c["id"] == MASCOT)
        omni["place"], omni["at"] = HOST_PLACE, [0.0, HOST_SPOT[1], 0.0]
    refit_changing_text(objects, sentences)
    notes += seat_text(objects)
    notes += contrast(objects)
    for oid in readable_props(objects, sentences):
        notes.append(f"{oid}: made bigger so it reads when it's picked up or handed over")
    out = {"title": str(plan.get("title", "")), "places": places, "objects": objects, "cast": cast,
           "extras": extras, "sentences": sentences}
    if plan.get("mood") in ("hopeful", "scary", "funny", "serious", "mysterious", "epic", "calm"):
        out["mood"] = plan["mood"]
    return out, notes


def _segment(s, i, j, sentences, pids, places, chars, ids, space, grounded, objects, notes, cast):
    """One shot of line i (its j-th) checked into a segment the builder can always build."""
    place = s.get("place") if s.get("place") in pids else (sentences[-1]["place"] if sentences else places[0]["id"])
    beats = []
    for b in (s.get("beats") or [])[:10]:
        if not isinstance(b, dict):
            continue
        do = SYNONYMS.get(str(b.get("do", "")).lower(), str(b.get("do", "")).lower())
        who = b.get("who") or (b.get("id") if b.get("id") in chars else None)
        q = {k: v for k, v in b.items() if k in ("to", "how", "from", "part", "level", "count", "back_and_forth",
                                                "color", "color_back", "via", "factor", "times", "turns", "by",
                                                "side", "power", "label", "say", "face", "hold", "arc", "until",
                                                "above", "spin", "speed", "dir", "tilt", "radius", "dim_rest",
                                                "face_path", "float", "strength", "size", "kind", "style", "name",
                                                "emote", "time", "text", "sting", "error", "fail_at", "after",
                                                "counter")}
        if "text" in q:
            q["text"] = " ".join(str(q["text"]).split())[:20]
        q["at"] = min(0.95, max(0.0, _vec([b.get("at", 0)], 1, 0, 1)[0]))
        if isinstance(b.get("energy"), (int, float)):
            q["energy"] = min(1.0, max(0.0, float(b["energy"])))
        if b.get("dur") is not None:
            q["dur"] = min(6.0, max(0.2, _vec([b.get("dur")], 1, 0.2, 6)[0]))
        q["do"] = do
        if who in chars and do in CHARACTER_VERBS and who in grounded and place in space:
            notes.append(f"sentence {i + 1}: {who} isn't an astronaut, so it doesn't act in space")
            continue
        if who in chars and do in CHARACTER_VERBS:
            q["who"] = who
        elif b.get("id") in ids and do in OBJECT_VERBS:
            q["id"] = b["id"]
        else:
            notes.append(f"sentence {i + 1}: beat '{do}' on '{who or b.get('id')}' dropped")
            continue
        if isinstance(q.get("to"), str) and q["to"] not in ids and q["to"] not in chars:
            notes.append(f"sentence {i + 1}: '{q['to']}' doesn't exist, '{do}' lost its target")
            q.pop("to")
        elif isinstance(q.get("to"), (list, tuple)):
            q["to"] = _vec(q["to"], 3, -40, 40)
        if q.get("face") not in FACES:
            q.pop("face", None)
        if do == "stream":
            q["kind"] = stream_kind(b, b.get("id", ""), b.get("to") if isinstance(b.get("to"), str) else "")
        if do == "act":
            q["keys"] = act_keys(b.get("keys"))
            if len(q["keys"]) < 2:
                notes.append(f"sentence {i + 1}: an invented action without key poses dropped")
                continue
            q["name"] = str(b.get("name", "act"))[:40]
        for k in ("label", "say"):
            if k in q:
                q[k] = " ".join(str(q[k]).split()[:4])[:22]
        beats.append(q)
    beats.sort(key=lambda b: b["at"])
    cam = cam_in = s.get("camera") if isinstance(s.get("camera"), dict) else {}
    on = cam.get("on") if isinstance(cam.get("on"), list) else [cam.get("on")]
    cam = {"shot": cam.get("shot") if cam.get("shot") in SHOTS else "medium",
           "on": [x for x in on if x in ids or x in chars] or
                 list(dict.fromkeys(b.get("who") or b.get("id") for b in beats))[:3],
           "move": cam.get("move") if cam.get("move") in MOVES else None,     # None: the camera picks
           "angle": cam.get("angle") if cam.get("angle") in ANGLES else None,
           "side": cam.get("side") if cam.get("side") in SIDES else None}
    end_on = cam_in.get("end_on") if isinstance(cam_in.get("end_on"), list) else [cam_in.get("end_on")]
    end_on = [x for x in end_on if x in ids or x in chars]
    if cam["move"] == "zoom_to":
        if end_on:
            cam["end_on"] = end_on
        else:
            cam["move"] = "push_in"
    if not cam["on"]:
        cam["on"] = [o["id"] for o in objects if o["place"] == place][:2] or [c["id"] for c in cast if c["place"] == place][:1]
    pos = {k: _vec(v, 2, -40, 40) for k, v in (s.get("positions") or {}).items()
           if k in chars and not (place in space and k in grounded)}
    cut_in = cam_in.get("cut", j > 0)
    cam["cut"] = cut_in if cut_in in CUTS else bool(cut_in)   # a new shot of a line is a cut (unless it says not)
    if cam["angle"] in ("pov", "ots"):        # seen through / over the shoulder of a character in this place
        frm = cam_in.get("from")
        if frm in chars and frm not in cam["on"]:
            cam["from"] = frm
        else:
            cam["angle"] = None
    return {"n": i + 1, "shot": j + 1, "share": min(4.0, max(0.25, _vec([s.get("len", 1)], 1, 0.25, 4, 1)[0])),
            "idea": str(s.get("idea", ""))[:240], "place": place, "positions": pos, "camera": cam, "beats": beats,
            "feel": str(s.get("feel", ""))[:80], **({"omni": s["omni"]} if s.get("omni") in OMNI_REACTS else {})}


MASCOT = "omni"
FAR_WORDS = re.compile(r"\b(?:sun|stars?)\b|(?:^|_)(?:sun|stars?)(?:_|$)", re.I)


def _mascot_spot(objects: list, place: str, taken: list) -> list[float]:
    """A free spot at the side of the action, towards the camera: OMNI watches the story, never stands in it."""
    occ = []
    for o in objects:
        if o.get("place") != place or o.get("parent") or o.get("far") or FAR_WORDS.search(f"{o['id']} {o.get('search', '')}"):
            continue
        ex = _extents(o.get("parts") or [])
        at = (list(o.get("at") or [0, 0]) + [0, 0])[:2]
        occ.append((float(at[0]), float(at[1]), max(0.3, min(6.0, max(ex[0], ex[1]) / 2))))
    occ += [(float(x), float(y), 0.6) for x, y in taken]
    if not occ:
        return [-1.4, -0.8]
    cx = sum(x for x, _, _ in occ) / len(occ)
    cy = sum(y for _, y, _ in occ) / len(occ)
    reach = max(math.hypot(x - cx, y - cy) + r for x, y, r in occ)
    # front-left first (between the story and the camera, off to one side), so OMNI is big enough to read in the
    # shot without covering the subject; further out only if that spot is taken
    for grow in (-0.35, 0.2, 0.9, 1.6):
        for deg in (-120, -60, -140, -40, -160, -20, 180, 0):
            a = math.radians(deg)
            x, y = cx + math.cos(a) * (reach * 0.8 + grow), cy + math.sin(a) * (reach * 0.8 + grow)
            if all(math.hypot(x - ox, y - oy) - r >= 0.75 for ox, oy, r in occ):
                return [round(x, 2), round(y, 2)]
    return [round(cx - reach - 2.5, 2), round(cy - 1.0, 2)]


# --- OMNI, the host, outside the story ---------------------------------------------------------------------------
# Owner, 2026-12-22: "The mascot is a complete different character outside the scene so it shouldn't be considered
# something happening even if it is." OMNI no longer stands at the side of the story's shots (where it walked about and
# pulled faces while the line itself wasn't shown): it has its own little set, a host corner, and appears only in
# quick cut-ins of its own: it greets the viewer as line 2 begins, reacts to the film's biggest moments (at most two:
# a gasp after the crash, a facepalm after the fail) and waves goodbye over the closing "subscribe" line. The story's
# shots are the story's alone, and its beats never count as a line being acted out.
HOST_PLACE = "omni_studio"
HOST_SPOT = [0.0, 0.6]
HOST_SECS = {"hello": 1.1, "react": 0.85, "bye": 2.4}
MAX_REACTIONS = 2
OMNI_REACTS = {"laugh": "happy", "facepalm": "closed", "surprised": "wide", "shrug": "squint", "cheer": "happy",
               "scared": "wide", "think": "squint"}   # a shot's "omni": OMNI's cut-in reaction after it (and its face)
WRECKS = {"shatter", "collide", "knock_over", "kick", "stomp", "hurl", "explode_view", "pop_off"}
FIRES = {"burn", "overheat", "fire", "melt"}


def host_place() -> dict:
    """OMNI's own corner: a small dark studio in the channel's colours (kit builds it by its style)."""
    return {"id": HOST_PLACE, "kind": "room", "style": "studio", "size": "small", "floor": "#0f172a", "wall": "#131c33",
            "sky": "#0b1020", "light": "#e0f2fe", "accent": "#22d3ee", "fog": 0.15, "scenery": []}


def _host_shot(n: int, kind: str, beats: list, shot: str = "medium", move: str = "static") -> dict:
    return {"n": n, "shot": 0, "share": 1.0, "secs": HOST_SECS[kind], "host": kind,
            "idea": {"hello": "OMNI, the host, waves hello from its corner",
                     "react": "OMNI reacts to what just happened", "bye": "OMNI waves goodbye"}[kind],
            "place": HOST_PLACE, "positions": {MASCOT: list(HOST_SPOT)},
            "camera": {"shot": shot, "on": [MASCOT], "move": move, "angle": "eye", "side": "front", "cut": True},
            "beats": beats}


def host_inserts(sentences: list, n_lines: int, hello: bool = True, bye: bool = True) -> tuple[list, list[str]]:
    """OMNI out of the story's shots, and into its own cut-ins (see above). -> (segments, notes)
    A long video's chapters: only the first says hello and only the last waves goodbye (hello/bye False otherwise)."""
    notes = []
    for s in sentences:                       # the story's shots are the story's: OMNI isn't in them
        if s.get("host"):
            continue
        before = len(s["beats"])
        s["beats"] = [b for b in s["beats"] if b.get("who") != MASCOT and b.get("to") != MASCOT]
        s["positions"].pop(MASCOT, None)
        on = [x for x in s["camera"].get("on") or [] if x != MASCOT]
        if len(on) != len(s["camera"].get("on") or []):
            s["camera"]["on"] = on or list(dict.fromkeys(b.get("who") or b.get("id") for b in s["beats"]))[:3]
            if s["camera"].get("end_on") == [MASCOT]:
                s["camera"].pop("end_on")
                s["camera"]["move"] = None
        if len(s["beats"]) < before:
            notes.append(f"line {s['n']}: OMNI's beats moved out of the story (it has its own cut-ins)")
    out, reacted = [], 0
    last = n_lines
    for i, s in enumerate(sentences):
        first_of_line = i == 0 or sentences[i - 1]["n"] != s["n"]
        if hello and first_of_line and s["n"] == (2 if n_lines > 2 else 1):
            out.append(_host_shot(s["n"], "hello", [{"who": MASCOT, "do": "wave", "at": 0.0, "face": "happy", "dur": 1.0}]))
            notes.append(f"line {s['n']}: OMNI greets the viewer from its corner")
        goodbye_hold = s["n"] == last and not s["beats"] and s.get("idea") in ("the goodbye", "holds the previous shot")
        if goodbye_hold and bye:
            continue                                   # the closing "subscribe" line is OMNI's own
        out.append(s)
        verbs = {b.get("do") for b in s["beats"]}
        end_of_line = i == len(sentences) - 1 or sentences[i + 1]["n"] != s["n"]
        # OMNI reacts ONLY where the film asks for it (a shot's "omni"), on the joke it fits: an automatic gasp
        # after every crash came on lines like "way too literally" and "not doing the job" (2026-12-23: "those
        # scenes aren't making sense")
        want = s.get("omni")
        if want in OMNI_REACTS and reacted < MAX_REACTIONS and end_of_line and 1 < s["n"] < last:
            prev = out[-2] if len(out) > 1 else None
            if not (prev and prev.get("host")):
                out.append(_host_shot(s["n"], "react", [{"who": MASCOT, "do": want, "at": 0.0,
                                                         "face": OMNI_REACTS[want], "dur": 0.8}], shot="close"))
                reacted += 1
                notes.append(f"line {s['n']}: OMNI {want} in a cut-in, as the film asked")
        if bye and end_of_line and s["n"] == last:
            out.append(_host_shot(s["n"], "bye", [{"who": MASCOT, "do": "wave", "at": 0.05, "face": "wink", "dur": 2.0}],
                                  move="push_in"))
            notes.append(f"line {s['n']}: OMNI waves goodbye from its corner")
    if bye and not any(x.get("host") == "bye" for x in out):   # the last line was only the goodbye hold
        out.append(_host_shot(last, "bye", [{"who": MASCOT, "do": "wave", "at": 0.05, "face": "wink", "dur": 2.0}],
                              move="push_in"))
        notes.append(f"line {last}: OMNI waves goodbye from its corner")
    for s in out:
        if s.get("host"):
            s["host_secs"] = s.pop("secs")
    return out, notes



def _split(frames: int, shares: list[float], fixed: list[int | None]) -> list[int]:
    """A line's frames over its shots: fixed-length shots (OMNI's cut-ins) first, the rest by share, none shorter than
    MIN_SHOT_FRAMES; whole frames that add up exactly."""
    take = [min(f, max(MIN_SHOT_FRAMES, frames * 0.45)) if f else None for f in fixed]
    free = [k for k, t in enumerate(take) if t is None]
    short = MIN_SHOT_FRAMES * len(free) - (frames - sum(t for t in take if t))
    if short > 0:                                       # the story's shots come first: OMNI's cut-ins give way
        spare = sum(t - MIN_SHOT_FRAMES for t in take if t) or 1.0
        take = [max(MIN_SHOT_FRAMES, t - short * (t - MIN_SHOT_FRAMES) / spare) if t else None for t in take]
    left = max(0.0, frames - sum(t for t in take if t))
    tot = sum(shares[k] for k in free) or 1.0
    want = [t if t is not None else left * shares[k] / tot for k, t in enumerate(take)]
    for _ in range(4):                                  # lift the too-short ones, taking from the long ones
        short = [k for k in free if want[k] < MIN_SHOT_FRAMES]
        if not short:
            break
        need = sum(MIN_SHOT_FRAMES - want[k] for k in short)
        for k in short:
            want[k] = MIN_SHOT_FRAMES
        rich = [k for k in free if want[k] > MIN_SHOT_FRAMES]
        spare = sum(want[k] - MIN_SHOT_FRAMES for k in rich) or 1.0
        for k in rich:
            want[k] -= need * (want[k] - MIN_SHOT_FRAMES) / spare
    out, acc, edge = [], 0.0, 0
    for w in want:
        acc += w
        nxt = round(acc * frames / max(1e-6, sum(want)))
        out.append(nxt - edge)
        edge = nxt
    return out


def with_timing(plan: dict, timeline: dict) -> dict:
    """The voice's real timing: each segment's first frame and length (30 fps). A line with several shots is split
    over them (by their "share"; OMNI's cut-ins by their own length); a line too short for all its shots keeps the
    ones that fit (the smallest go)."""
    scenes = timeline["scenes"]
    fps = timeline.get("fps", 30)
    segs = plan.get("sentences") or []
    if not any("shot" in s for s in segs):             # one shot per line (plans made before 2026-12-22)
        return {**plan, "timing": {"fps": fps, "total_frames": int(timeline["total_frames"]),
                                   "sentences": [{"start": int(s["start_frame"]), "frames": int(s["frames"])}
                                                 for s in scenes]}}
    kept, timing = [], []
    for li, sc in enumerate(scenes, 1):
        start, frames = int(sc["start_frame"]), int(sc["frames"])
        mine = [s for s in segs if s.get("n") == li]
        most = max(1, frames // MIN_SHOT_FRAMES)
        while len(mine) > most:                         # never the line's first shot, never OMNI's goodbye
            drop = min((k for k in range(1, len(mine)) if mine[k].get("host") != "bye"),
                       key=lambda k: (0 if mine[k].get("host") == "react" else 1, mine[k].get("share", 1.0)),
                       default=len(mine) - 1)
            print(f"line {li}: {frames} frames can't hold {len(mine)} shots; shot {mine[drop].get('shot')} left out")
            mine.pop(drop)
        fixed = [round(s["host_secs"] * fps) if s.get("host_secs") else None for s in mine]
        lengths = _split(frames, [float(s.get("share", 1.0)) for s in mine], fixed)
        at = start
        for s, n in zip(mine, lengths):
            if n <= 0:
                continue
            kept.append(s)
            timing.append({"start": at, "frames": n})
            at += n
    return {**plan, "sentences": kept,
            "timing": {"fps": fps, "total_frames": int(timeline["total_frames"]), "sentences": timing}}


# --- the poster (the film's thumbnail) --------------------------------------------------------------------------
# Owner, 2026-12-18: thumbnails are their own design, never a frame of the video. The film's hero object and OMNI are
# rendered alone (cut-outs, film_cloud.cutout_job) and laid out by render/src/FilmThumb.tsx. OMNI points at a spot to
# its side at shoulder height (the clearest pointing silhouette, found by eye), wide-eyed, looking into its lens.
POSTER_SPOT = [3.4, -0.2, 1.05]
POSTER_OMNI_CAM = {"pos": [0.35, -3.1, 0.95], "at": [0.0, 0.0, 0.78], "lens": 45}
POSTER_SKIP = re.compile(r"cloud|stream|particle|packet|atom|spark|smoke|fire|dust|beam|label|arrow|path|lane",
                         re.I)


def hero_of(plan: dict) -> str | None:
    """The film's main thing: the object that acts and is filmed most (not a far body, a particle cloud or a part)."""
    score = {}
    objs = {o["id"]: o for o in plan.get("objects", [])}
    for o in objs.values():
        if o.get("far") or o.get("parent") or o.get("dressing") or o.get("inside_of") or \
                FAR_WORDS.search(f"{o['id']} {o.get('search', '')}") or POSTER_SKIP.search(o["id"]):
            continue
        score[o["id"]] = 0.0
    for s in plan.get("sentences", []):
        hook = 3.0 if s.get("n") == 1 else 1.0          # the hook's thing is what the title is about (2026-12-23:
        for b in s.get("beats", []):                    # "AI PANICKED" got the lake's race boat, filmed most)
            if b.get("id") in score:
                score[b["id"]] += 1.0 * hook
            if isinstance(b.get("to"), str) and b["to"] in score:     # what is thrown, kicked, used
                score[b["to"]] += 1.0 * hook
        for x in (s.get("camera") or {}).get("on", []):
            if x in score:
                score[x] += 2.0 * hook
    return max(score, key=lambda k: (score[k], k), default=None)


# the thumbnail is never the same picture twice (owner, 2026-12-23: "different poses, angles and stuff and not same
# exact thing with a new object"): OMNI's reaction fits the film's mood, both cut-outs are shot from angles of their
# own, OMNI stands on either side, and the burst takes the mood's colour. All seeded by the title: one film always
# gets the same poster, two films never the same.
POSTER_POSES = {"scary": ("scared", "surprised", "point_at"), "funny": ("facepalm", "shrug", "surprised", "point_at"),
                "epic": ("point_at", "cheer", "surprised"), "hopeful": ("cheer", "point_at", "wave"),
                "mysterious": ("think", "point_at", "shrug"), "serious": ("point_at", "think", "surprised"),
                "calm": ("wave", "point_at", "think")}
POSTER_FACE = {"scared": "wide", "surprised": "wide", "facepalm": "closed", "shrug": "squint", "cheer": "happy",
               "think": "squint", "wave": "happy", "point_at": "wide"}
POSTER_GLOW = {"scary": "#f43f5e", "funny": "#22d3ee", "epic": "#f59e0b", "hopeful": "#facc15",
               "mysterious": "#a78bfa", "serious": "#38bdf8", "calm": "#34d399"}


def poster_mood(plan: dict) -> str:
    m = plan.get("mood")
    if m in POSTER_POSES:
        return m
    text = " ".join(str(s.get("feel", "")) for s in plan.get("sentences", [])).lower()
    for mood, words in (("scary", "scar|danger|fear|threat|dark"), ("funny", "funny|silly|absurd|joke"),
                        ("hopeful", "hope|win|better|future"), ("mysterious", "myster|secret|strange|weird"),
                        ("epic", "huge|massive|epic|giant")):
        if re.search(words, text):
            return mood
    return "funny"


def poster(plan: dict, pose: str | None = None) -> dict | None:
    """A one-shot plan that renders the hero and OMNI as cut-outs (plan["cutouts"]), posed and shot its own way
    (see POSTER_POSES); "look" carries the layout choices for render/src/FilmThumb.tsx."""
    import copy
    import random
    hero = hero_of(plan)
    if not hero:
        return None
    rr = random.Random(f"poster|{plan.get('title', '')}|{hero}")
    mood = poster_mood(plan)
    pose = pose if pose in POSTER_FACE else rr.choice(POSTER_POSES[mood])
    side = rr.choice((1, -1))                       # OMNI on the left pointing right, or the mirror of it
    spot = [POSTER_SPOT[0] * side, POSTER_SPOT[1], POSTER_SPOT[2]]
    o = copy.deepcopy(next(x for x in plan["objects"] if x["id"] == hero))
    for k in ("parent", "inside_of", "held_by", "same_as", "spot"):
        o.pop(k, None)
    o.update(place="studio", float=True, at=list(spot), turn=float(o.get("turn", 0)) + rr.uniform(-35, 35))
    ext = max(_extents(o.get("parts") or []) or [0]) if o.get("parts") else 0
    if isinstance(o.get("size"), (list, tuple)) and o["size"]:
        ext = max(ext, max(float(v) for v in o["size"]))
    ext = max(0.3, min(12.0, ext or 1.5))
    omni = next((c for c in plan.get("cast", []) if c["id"] == MASCOT),
                {"id": MASCOT, "kind": "robot", "role": "OmniteK's mascot", "look": {"mascot": True}})
    omni = {**copy.deepcopy(omni), "place": "studio", "at": [0.0, 0.0, 0.0]}
    az = math.radians(rr.uniform(20, 60) * rr.choice((1, -1)))      # the hero from its own angle: a side, a corner
    el = rr.uniform(-0.3, 0.35)                                       # from below (bigger) or a little above
    d = [math.sin(az), -math.cos(az), el]
    n = math.sqrt(sum(v * v for v in d))
    dist = ext * rr.uniform(1.8, 2.3) + 0.6
    cam = [spot[i] + d[i] / n * dist for i in range(3)]
    ocam = {"pos": [POSTER_OMNI_CAM["pos"][0] * side * rr.uniform(0.7, 1.7), POSTER_OMNI_CAM["pos"][1] * rr.uniform(0.9, 1.05),
                    POSTER_OMNI_CAM["pos"][2] + rr.uniform(-0.15, 0.25)],
            "at": list(POSTER_OMNI_CAM["at"]), "lens": round(rr.uniform(40, 50))}
    beat = {"who": MASCOT, "do": pose, "at": 0.0, "face": POSTER_FACE[pose], "dur": 3.0}
    if pose == "point_at":
        beat["to"] = hero
    return {"title": plan.get("title", ""), "hero": hero,
            "places": [{"id": "studio", "kind": "void", "light": "#e0f2fe", "accent": "#22d3ee"}],
            "objects": [o], "cast": [omni], "extras": [],
            "sentences": [{"n": 1, "idea": "poster", "place": "studio", "positions": {MASCOT: [0.0, 0.0]},
                           "camera": {"shot": "medium", "on": [hero], "move": "static"},
                           "beats": [beat]}],
            "timing": {"fps": 30, "total_frames": 90, "sentences": [{"start": 0, "frames": 90}]},
            "still_camera": dict(ocam),
            "cutouts": [{"name": "subject", "only": [hero], "frame": 48, "lens": rr.choice((28, 32, 36)), "pos": cam,
                         "at": list(spot)},
                        {"name": "mascot", "only": [MASCOT], "frame": 48, **ocam}],
            "look": {"flip": side < 0, "pose": pose, "glow": POSTER_GLOW[mood], "tilt": round(rr.uniform(-3, 3), 1),
                     "arrow": pose == "point_at", "heroScale": round(rr.uniform(0.92, 1.12), 2)}}


def _fit_cutout(box: list, cx: float, cy: float, bw: float, bh: float, most: float) -> dict | None:
    """Where a cut-out (box = its picture's x0, y0, x1, y1 in the 1080x1920 cut-out) lands, centred on (cx, cy) and
    fitted inside bw x bh: {"x", "y", "scale"} with the image drawn 1080 * scale wide."""
    if not box or len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
        return None
    x0, y0, x1, y1 = box
    scale = min(bw / (x1 - x0), bh / (y1 - y0), most)
    return {"x": round(cx - (x0 + x1) / 2 * scale), "y": round(cy - (y0 + y1) / 2 * scale), "scale": round(scale, 3)}


def poster_layout_wide(box: list, mascot_box: list | None = None, look: dict | None = None) -> dict:
    """FilmThumbWide's placement (a long video's 1280x720 thumbnail, render/src/FilmThumb.tsx): the same two cut-outs
    as a Short's poster, laid out sideways - the hero big on one half, the words over the other with OMNI under
    them (OMNI's side from the poster's own "flip", so the layouts vary like the Shorts')."""
    look = look or {}
    flip = bool(look.get("flip"))
    hero_x = 330 if flip else 950                      # OMNI and the words on the other half
    k = float(look.get("heroScale", 1.0))
    sub = _fit_cutout(box, hero_x, 380, 560 * k, 560 * k, 2.0)
    if not sub:
        return {}
    out = {"subjectAt": sub, "burst": {"x": hero_x, "y": 380},
           **{k: look[k] for k in ("flip", "glow", "tilt") if k in look}}
    mas = _fit_cutout(mascot_box, 1280 - 250 if flip else 250, 520, 320, 320, 1.2) if mascot_box else None
    if mas:
        out["mascotAt"] = mas
    return out


def poster_layout(box: list, mascot_hand=(610, 1370), look: dict | None = None) -> dict:
    """FilmThumb's placement for the hero cut-out: its picture (box = x0, y0, x1, y1 in the 1080x1920 cut-out)
    fitted into the space under the words and above OMNI, centred on the light burst, with the arrow to it."""
    if not box or len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
        return {}
    look = look or {}
    x0, y0, x1, y1 = box
    cx, cy, bw, bh = 540, 870, 900, 520
    scale = min(bw / (x1 - x0), bh / (y1 - y0), 2.2) * float(look.get("heroScale", 1.0))
    if look.get("flip"):                              # OMNI on the right: its hand is on the other side
        mascot_hand = (1080 - mascot_hand[0], mascot_hand[1])
    left, top = cx - (x0 + x1) / 2 * scale, cy - (y0 + y1) / 2 * scale
    bottom = top + y1 * scale
    return {"subjectAt": {"x": round(left), "y": round(top), "scale": round(scale, 3)}, "burst": {"x": cx, "y": cy},
            "arrow": {"from": list(mascot_hand), "to": [cx + (-60 if look.get("flip") else 60),
                                                         round(min(bottom + 18, mascot_hand[1] - 160))]}
            if look.get("arrow", True) else False,
            **{k: look[k] for k in ("flip", "glow", "tilt") if k in look}}
