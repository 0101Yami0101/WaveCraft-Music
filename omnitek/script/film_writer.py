"""The 3D film for a Short, written by Gemini the way the Claude-written film that came out right was written
(owner, 2026-12-18: "make Gemini write exactly like ours... make it follow your footsteps").

Why the two came out so differently (episodes 2026-12-18 and 2026-12-18-2): the Claude film was written in ONE pass by
one author who knew the engine: the words, every shot and every object together, simple models standing on the floor,
things acting where they stand, real places only. Gemini's went through four blind steps (2D script -> director ->
a modeller per object -> a set dresser), each guessing what the others meant: abstract "inside" spaces, 16 of 20
things floating, busy 13-part models stuck in each other, a robot arm gliding across the room, three boxes sent to
one spot (a black frame).

So here Gemini writes the whole film in one go, in the exact format of the hand-written 3D scripts (script/custom.py,
format 3), copying a finished film that worked (film_examples/), then video/three_d/lint.py checks it against the
same habits: repair rounds with the exact problems (Gemini fixes its own film), then the safe fixes code makes itself. The result is a
script record with "film" on every line and "film_world", which modal_app._film_manual builds directly, like the
owner's own 3D scripts."""
import json
import re
from pathlib import Path

from script import pictures
from video.three_d import lint
from video.three_d import plan as film

EXAMPLES = Path(__file__).parent / "film_examples"        # finished films that came out right, in the owner's format
EXAMPLE = EXAMPLES / "ai-power.txt"
SAME_TOPIC = 0.20                                # an example sharing this much of the Short's words is its own topic
SHOT_KEYS = ("place", "idea", "positions", "camera", "beats", "len", "omni")

FILM_BRIEF = """You are the director and the modeller of an OmniteK 3D Short: a soft-lit, low-poly toy world of real
things. The narration below is final. You write its whole film in one go: the world (places, objects built from
simple shapes, cast) and, for every line, a STORYBOARD of shots. Code builds it exactly as written.

The EXAMPLES further down are finished films that came out right. Copy their METHOD, their level of detail and their
JSON shape exactly. Never their topics, objects or places.

THE METHOD (what makes a film work):
1. STORYBOARD EVERY LINE, LITERALLY. A line is not one picture: it is a little sequence of shots, one clear step
   each, cut together like a film, so the viewer SEES exactly what is said. "I take the bus, sit on the back seat,
   light a cigarette and go home" is: the bus pulls in (street, wide) > he gets in (medium) > cut inside: he walks to
   the last seat (bus_interior) > sits down (close) > lights a cigarette (close) > blows smoke at the window while
   the view slides past (medium) > cut: the bus pulls up at his house, he gets out (street, wide) > the bus drives
   off. A line gets one shot every ~1-1.8 seconds (a 4-second line: 3-4 shots; 5-10 shots over two lines is fine
   when each one shows something); a shot is never shorter than ~0.6 s. Every thing and every action the line names
   is SEEN in one of its shots (name it in that shot's "idea"); abstract words get one concrete picture ("panicked"
   is the robot running in circles and hiding). INVENT THE PICTURE: for every abstract idea (a hack, a risk, a
   trend, a law, a bug) think of three different concrete pictures built from things and actions in THIS story's
   world, then use the most surprising one that still reads instantly; never the first stock picture that comes to
   mind, and never one from the RECENT PICTURES list below (a hijack can be letters crawling off the page into the
   robot's head, a giant cursor dragging it about, a gift box with a tiny pilot inside: each film its own). Name
   each line's main picture in its "picture" (up to 8 words). MEANWHILE: a line may cut between
   places (the man smokes; meanwhile outside the bus drives away). Give a shot that must play out longer a bigger
   "len" (its share of the line; default 1): a kick, a get_in, a sit_on, a give need ~1.5 s.
2. SOMETHING HAPPENS IN EVERY SHOT, done by the story's own characters and things: never a shot of someone just
   walking about or pulling a face, never a label instead of an action. SHOW, NEVER LABEL: with the sound off, a
   viewer must understand each beat, definitively. A sign or board that only appears and repeats the narration's
   words is NOT a visual ("mid code freeze" as a red CODE FREEZE sign dropping in = wrong; the keyboard frozen in a
   padlocked block of ice tagged NO CHANGES, then the robot smashes it and types anyway = right). Every abstract
   term (a code freeze, a ban, latency, inflation) gets a concrete physical picture of it AND what happens to it;
   words only ever appear ON a thing inside a scene that already shows the idea. CAUSE AND EFFECT: when a number
   changes (points, a score, a bill, a count), SHOW what changes it, in the same shot: the targets the boat loops
   through pop ("pickup": "+100") and its score floating over it ("counter", parented to the boat) ticks up at each
   pop. A scoreboard on a pole that just rolls to 9999 shows nothing. Stage a place on the water as water
   ("ground": "water" or "shore"): boats float, bob and leave wakes; the finish line, goal or exit they ignore must
   stand in plain view, close enough to see it being ignored (rivals crossing it while ours loops). Keep the
   frame clean: only what the line is about, no random props. NUMBERS ARE ACTED OUT: odds, percentages and
   "errors add up" are shown by the things doing it ("accumulate": the robot stacks the job's 20 steps as crates,
   each set down a little off, the tower leans more with every one and comes down at step 14, a STEP 14/20 tag
   riding on the robot), never a board of lamps or a bar chart standing alone. The EVERYDAY ACTIONS below (sit_on, get_in,
   open, use, phone, drink, give, fall, chase, hide...) and the things' own verbs (stream, fill, open, travel,
   shatter...) are how a line is acted. OMNI, the channel's mascot, is NOT in the story: it is the host outside it
   (code cuts to it in its own corner to greet, react and say goodbye), so never give "omni" beats, positions or
   camera; nothing OMNI does counts as the line being shown.
3. REAL THINGS IN REAL PLACES. An abstract idea gets ONE physical picture built from real objects (a share of
   electricity = a meter filling; waiting years = a clock spinning above buildings in a queue) and keeps it when it
   returns. Never abstract spaces of glowing lines, floating cubes, data ribbons, tiles, or glowing balls standing
   for software, a "model" or a "brain": software is shown by the real machine it runs or by characters using it.
4. PLACES: {min_places}-{max_places} places (kind "room", "outdoor" or "space"); the film moves around: NEVER three lines in
   a row in one place, even when the story is about one room (cut to the street outside, the office next door, the
   inside of the car, the server it runs on). Every room has a "style" and a "size" and is built as that real
   interior, walls, floor, windows, door and furniture included: style one of {styles}; size small (a bedroom,
   kitchen, bathroom: floor x -3.9..3.9, y -4.4..4.1), medium (an office, lab, classroom: x -6.1..6.1, y -7.2..6.3) or
   large (a warehouse, factory, server room: x -8.5..8.5, y -11.8..8.5). Two rooms of a film are never the same style
   and size. The inside of a vehicle is a place too (bus_interior, train_interior, plane_cabin: a narrow aisle x
   -0.4..0.4 between rows of seats; "moving": true when it drives, so the view slides past the windows). Outdoor
   places name their "scenery". A street ("scenery" with "street") comes alive by itself: traffic drives along its
   road (x, from y 2 to 7) and people walk the far pavement; put the story's own car or bus IN a lane (y 3.3 near,
   5.7 far) and its people on the near pavement (y below 1.9). Someone who gets into a vehicle with windows is seen
   sitting inside and rides along when it travels. Kind "inside" only for the inside of a real object already shown
   in another place.
5. EVERYTHING STANDS ON SOMETHING: an object's "at" is the spot on the floor under it, [x, y, 0], and its parts are
   built UP from z=0 (a 2 m cabinet: its body part "at" [0, 0, 1.0], "size" z 2.0). A thing on a table or counter
   stands at the table top's height, inside the table's footprint (or "parent": the table's id). Only things that
   really fly get "float": true. The room's own furniture stands along its walls: put the story's things in the
   middle of the floor. A thing ON DISPLAY on a stand, pedestal or post (evidence, a trophy, a sign) is its own object
   with "parent": the stand's id, so a close-up frames the thing, not the stand. A character who works at something
   from BEHIND it (a judge at the bench, a clerk at a counter, someone at a desk) keeps that surface desk height
   (0.75-0.9 m), below its waist: taller, it hides the body and the camera can only film its back.
6. DETAILED, RECOGNISABLE MODELS: {min_parts}-{max_parts} parts each, about 6-9 on average like the examples: the parts that
   make the thing recognisable at a glance (a fridge: body, door seam, two handles, a small display; a coffee maker:
   body, water tank, carafe, hot plate, buttons; a robot arm: base, upper arm and forearm BENT at the elbow with
   "rot", wrist, two gripper fingers). Parts at their real angles, never a pile of boxes stacked straight up. Rows of
   the same thing are ONE part with "repeat" ("grid": [columns, rows], "step": [dx, dy, dz]; rows go up when dy is 0:
   8 trays up a rack = grid [1, 8], step [0, 0, 0.2]). A SIGN, BOARD, SCREEN, SCOREBOARD OR DISPLAY SAYS WHAT IT IS in
   real letters: a "text" part ("text": "SCORE 9,999", "size" z = letter height 0.08-0.25, "rot": [90, 0, 0] stands it
   up facing the camera, a hair in front of the face it's on), never a blank panel. Real sizes next to the 1 m robot
   and the 1.15 m person. The same kind of thing in another place is a new object with the SAME parts.
7. ROOM TO BREATHE: in one place things never stand inside each other: count each thing's whole size (rows of
   repeats included) and leave space. Keep the things one shot is about close together, so the camera frames them
   from inside the room. Things entering one after another into a row come in from the side that is still open (the
   far end first) or drop in: nothing slides in through what already stands there.
8. THINGS ACT WHERE THEY STAND: glow, pulse, flash, dim, blink, heat, overheat, cool, smoke, sparks, stream (what
   flows from one thing to another, with its "kind", each drawn as itself: "electricity" races along a cable and
   crackles, "liquid" fills a pipe and bubbles along it, "air" blows in soft streaks, "gas" drifts in puffs, "heat"
   shimmers, "data" (code, files) flies as glowing GREEN 0s and 1s like a terminal, "signal" (radio, wifi,
   frequency waves) ripples in GREY waves; the kind owns the colour - a "color" only picks a shade inside its family;
   power, water, air, data and signals never look the same), connect, fill or charge (a named meter part rises: "part", "level" 0-1), grow,
   shrink, shake, wobble, spin, highlight, open, drop_in, slide_in, rise_up. Moving verbs (travel, orbit, follow,
   fly_to, hop_to) only for things that move by themselves: vehicles (named car, truck, bus, drone, satellite...),
   aircraft, balls, things with wheels or thrusters, anything in space. A "front" does not make an arm, a machine or
   furniture drive. A thing being pushed or pulled never shakes or wobbles in the same moment.
   ACT BIG: when a character deals with a thing, play it like a cartoon, not a chore: "kick" it away (it flies,
   tumbles and lands with a thud; "by": metres), "stomp" on it (leaps on top and crushes it flat), or "hurl" it
   (lifts it overhead and throws it out of the scene; indoors it smashes out through the wall; "side": left|right).
   At least one such moment per film when a character handles something; the reaction after it (cheer, facepalm,
   dizzy, laugh) sells it. Only things up to ~2 m: a fridge, a server box, a battery, a chair; never a building. Leave
   about 1 m of clear floor on one side of the thing (the kicker stands there) and open floor on the other, so it
   flies sideways across the frame. One move at a time, in story order: a kick, stomp, hurl, push, sit_on or get_in
   goes to its thing by itself, so never send the character walking somewhere else just before it.
9. EACH SHOT: an "idea" (one line: what the viewer sees, in plain words naming the things and the action) and 1-5
   beats spread over the shot ("at" 0.0-0.95 is a share of THAT shot): setup -> action -> result. "highlight" at most
   3 times in the film. At most 2 labels per shot, at most 4 words each, numbers only as the narration says them,
   never a date or brackets.
10. CAMERA, PER SHOT: "on" names the 1-3 things or characters the shot is about. Every cut changes the picture: a new
   shot size, side or subject (never the same picture twice in a row). It's watched on a PHONE: things are BIG in
   the frame; most shots are medium and close, a wide to establish a new place or show something huge. LINE 1 IS THE
   HOOK: its first shot is "medium" or "close" on ONE or TWO striking things already moving in the very first frame
   (the strangest picture of the whole story), never an establishing view. COLOUR: the thing a shot is about is
   bright, saturated or glowing against a deep, dark place. The LAST line's last shot (the question to the viewer)
   is "wide" or "establishing": the subject whole in its world. EDITING: a few shots per film earn a special move
   or cut (crash_zoom on a shock, dolly_zoom on a dawning horror, pov / ots to see through a character, a "whip",
   "wipe" or "match" cut between places), each chosen for what that moment means, never the same trick twice in a
   row and never on every shot.
   COMEDY: one CALLBACK per film — something from early on comes back near the end as a payoff (the kicked fridge
   lands in the final shot, the same confused robot reappears with the answer, the sign that said SAFE now says
   OOPS). A sign or screen that CHANGES what it says (change_text) is a cheap, readable joke. A character may
   "glance" at the camera after something absurd. Background people can have a "gag" of their own. A comic "sting"
   (tada | fail | shock | scratch) can punctuate the moment that earns it, once or twice a film.
   EXPLAIN WITH REAL THINGS: when the line gives a number, a trend or a place, SHOW it: a "chart" object built
   from the real numbers (chart_up), a "globe" with pins on the real places (pin_drop), two things side by side
   with "measure" for a real scale. One or two a film, where the fact is the point. A chart goes the way the
   line says (errors that pile up = bars that rise) and stands on its own clear spot, never in front of the
   line's things. Things that "pile up", "stack up" or "mount up" build themselves up with "stack".
   STAGING ON A CUT: a shot that opens with someone acting on a thing (throwing it, using it, opening it) begins
   with them already beside it - no sliding across the room. If the story needs them to cross the room, give that
   shot a walk_to (or run_to) first, so we see them get there. Someone using a thing (typing at a computer, opening a door) is
   filmed from the side, so we see their face and the thing - never from behind with their back hiding it.
   THE ACTION ITSELF: "use" puts the hand ON the thing - a button or switch is pressed, keys are typed on - so give
   such a thing a part named for where the hand goes ("button", "switch", "lever", "keyboard"); when it has two
   (APPROVE and DENY), say which: {{"do": "use", "to": "panel", "part": "approve"}}. Size what a character works for
   THAT character: a button, switch or keyboard sits about its chest height (our people and robots are small - their
   shoulders are near 0.8 m), never above its head; then it reaches it standing up, without bending over. Handing something over ("give" to a character) is face to face: the two stand side by side across the
   frame, never one behind the other. Small flat things (a card, a letter, a phone) are held up facing out, so make
   them big enough to read (about a hand's size) and give them their words or picture.
   LOOK: give the film a "mood" (its colour grade) and each place a "time" of day and, outdoors, "weather" that
   suit the story: a scary story at night in the rain, a hopeful one in golden light. Vary them between places.
11. CAST: at most 5 characters besides OMNI, only those the story needs, dressed for their role ("look"), each
   with a "personality" that fits it (energetic|calm|nervous|clumsy|grumpy|proud|robotic): it changes how it walks,
   how it reacts and what it does while it waits (a nervous one taps its foot, a proud one puts its hands on its hips,
   a robotic one scans the room). Pick the one that makes the character funnier. A robot or person that acts is a character, never also an object.
11b. CARTOON ACTING: faces have eyebrows and a mouth; every reaction beat should carry the face that sells it, and a
"emote" symbol (! ? !? anger sweat bulb heart sparkle stars zz) where it lands the joke. Not on every beat: a symbol
on everything means nothing. Big hits get a comic impact star and speed lines by themselves. The hardest hit of a stretch
gets slow motion, a freeze frame or a speed ramp ("time": slowmo|freeze|ramp|none on that beat to choose or refuse):
keep it for the moment the line is about.
12. NO TWO MOMENTS ALIKE (the channel's golden rule): every video is animated from its own script. Give big moves a
   "style" and an "energy" that fit the line's mood (a furious kick: run_up, energy 0.95; a bored one: lazy, 0.3),
   vary entrances (pop, unfold, bounce, flicker, float down...) and reactions, and never reuse the same style of the
   same verb in one film when another fits. When the line needs a move no verb has (shaking a fist at the sky,
   slipping on a banana, a victory dance, tiptoeing, bowing), INVENT it with "act": 3-8 key poses that show exactly
   that move, step by step (see INVENT AN ACTION below).

WORLD: metres; Z up; each place's floor is z=0. x runs left..right on screen, y from near the camera (-3) to far
(7); the camera looks from -y towards +y. A part's "at" is its centre, relative to its object's "at".
PART: {{"name", "shape", "size": [x, y, z], "at": [x, y, z], "rot": [x, y, z degrees], "color": "#hex", "finish",
 "shell": true (an outer casing xray fades), "points" (tube: [[x,y,z],...] relative to "at", size[0] = thickness;
 lathe: a side profile [[radius, z],...] spun round z; extrude: a flat outline [[x, y],...], thickness size[2]),
 "text" (text shape only: the letters, up to 24), "repeat": {{"grid": [n1, n2], "step": [dx, dy, dz]}}}}
SHAPE: {shapes}.   FINISH: {finishes}.
PLACE: {{"id", "kind", "style" (rooms: see rule 4), "size" (rooms: small|medium|large), "moving" (a vehicle's inside
 on the move), "floor", "wall", "sky", "light", "accent" (all "#hex"; deep calm colours, one accent), "fog": 0-1,
 "scenery": outdoor places only, 1-3 of {scenery}: the real surroundings far behind the action, e.g. a power
 yard ["industrial", "power_lines"], a nuclear plant ["farmland", "hills"], a city street ["street", "city"]}}
OBJECT: {{"id", "place", "at", "turn" (degrees about z), "parts", "front" ("+x"|"-x"|"+y"|"-y", for things that move),
 "float", "same_as", "held_by" (a character's id: in its hand), "parent" (another object's id: "at" relative to it),
 "inside_of" + "spot" (a thing inside another or inside a character: "head"|"chest"|"hand")}}
 Seats, beds and sofas a character uses get a part named "seat" (or "mattress", "cushion"); a vehicle someone gets
 into gets a part named "door"; a thing someone opens names its "door"/"lid"/"hood" part.
CAST: {{"id", "kind": "robot"|"person", "place", "at": [x, y], "role", "personality", "look": {{PERSON: "outfit" shirt|labcoat|hoodie|
 suit|vest, "hair_style" short|long|bun|curly|bald, "hair", "skin", "pants", "glasses"; ROBOT: "body" box|round|tall|
 cube, "head" box|round|dome, "face" screen|visor|cyclops, "color", "trim", "eyes"; BOTH: "gear": [{gear}]}}}}
EXTRAS (optional): {{"id", "place", "kind", "count" 1-6, "look", "activity" {activities}, "area": [x0, y0, x1, y1] (away
 from the action)}}
SHOT: {{"place", "idea" (what the viewer sees), "len" (its share of the line, default 1), "positions" ({{character id:
 [x, y]}}: where characters stand as it starts), "camera": {{"shot", "on", "move", "angle", "side", "end_on" (zoom_to
 only)}}, "beats": [{{"at", "dur", "id" (an object in THIS place) or "who" (a character), "do", "style", "energy",
 ...the verb's fields}}]}}
LINE: {{"picture": "its main picture, up to 8 words", "shots": [SHOT, SHOT, ...]}} (in story order)
SHOT SIZES: {shots}.  MOVES: {moves}.  ANGLES: {angles}.  SIDES: {sides}.

{verbs}

EXAMPLES (finished films for other topics, in the owner's script format: each numbered line, its "film:" storyboard,
then the "Film:" world). Copy their method, never their content:
{example}

RECENT PICTURES (other films already used these; invent different ones):
{recent}

NOW THE FILM FOR THIS SHORT.
TITLE: {title}
NARRATION ({n} lines; write exactly {n} LINEs, in order, each a storyboard of shots):
{lines}

Return ONLY JSON: {{"lines": [LINE, ... one per narration line], "world": {{"places": [...], "objects": [...],
"cast": [...], "extras": [...], "mood": "hopeful|scary|funny|serious|mysterious|epic|calm"}}}}"""

REPAIR = """Your 3D film plan below breaks these rules of the method (the code that builds it found them):
{problems}

Fix exactly these, changing as little else as possible (same ids, same story, same number of lines: {n}; add or
split shots where a line needs more). Remember: an object's "at" is the floor spot [x, y, 0] (or a table top) and its
parts are built up from z=0; things never stand inside each other; only things that move by themselves travel; camera
"on" names things in that shot's place; OMNI is never in the story.

THE PLAN:
{plan}

Return ONLY the whole fixed JSON, in the same shape: {{"lines": [{{"shots": [...]}}, ...], "world": {{...}}}}"""


def _verbs() -> str:
    """The verb menu, straight from the director's brief (so it always matches what the engine can do)."""
    text = film.BRIEF
    start, end = text.index("OBJECT VERBS"), text.index("SIZE OF THE FILM")
    return text[start:end].strip().replace("{{", "{").replace("}}", "}")


_STOP = set("""about after again also because been before being between both could does doing down each even every
from have here into just like made make many more most much never only other over same should since some such than
that their them then there these they this those through under until very want were what when where which while
will with would your you're it's that's""".split())


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3 and w not in _STOP}


def pick_examples(title: str, lines: list[str]) -> list[Path]:
    """Every example film except any about the Short's own topic (owner, 2026-12-18: test Gemini on the AI-power topic;
    with its own finished film in the prompt it would only copy it). At least one is always kept: the furthest."""
    mine = _words(title + " " + " ".join(lines))
    scored = []
    for path in sorted(EXAMPLES.glob("*.txt")):
        theirs = _words(path.read_text(encoding="utf-8").split("\nFilm:\n")[0])
        scored.append((len(mine & theirs) / max(1, min(len(mine), len(theirs))), path))
    keep = [p for score, p in scored if score < SAME_TOPIC]
    return keep or [min(scored)[1]]


def example(path: Path = EXAMPLE) -> str:
    """One example film in the owner's script format, compact: the narration lines, their shots, the world."""
    from script import custom
    parsed = custom.parse(path.read_text(encoding="utf-8"))
    out = [f"=== {parsed['title'] or path.stem}"]
    for i, b in enumerate(parsed["beats"], 1):
        out.append(f"{i}. {b['say']}")
        if b.get("film"):
            out.append("   film: " + json.dumps(b["film"], ensure_ascii=False, separators=(",", ":")))
    out += ["Film:", json.dumps(parsed["film"], ensure_ascii=False, separators=(",", ":"))]
    return "\n".join(out)


def brief(title: str, lines: list[str]) -> str:
    return FILM_BRIEF.format(
        min_places=lint.MIN_PLACES, max_places=lint.MAX_PLACES, min_parts=lint.MIN_PARTS, max_parts=lint.MAX_PARTS,
        shapes=", ".join(sorted(film.SHAPES)), finishes=", ".join(sorted(film.FINISHES)), scenery=", ".join(film.SCENERY),
        styles=", ".join(sorted(s_ for s_ in film.ROOM_STYLES if s_ not in ("studio", "hall"))),
        gear=", ".join(sorted(film.GEAR)), activities="|".join(sorted(film.EXTRA_ACTIVITIES)),
        shots=", ".join(sorted(film.SHOTS)), moves=", ".join(sorted(film.MOVES)), angles=", ".join(sorted(film.ANGLES)),
        sides=", ".join(sorted(film.SIDES)), verbs=_verbs(),
        example="\n\n".join(example(p) for p in pick_examples(title, lines)), title=title, n=len(lines),
        lines="\n".join(f"{i}. {t}" for i, t in enumerate(lines, 1)),
        recent="\n".join(f"- {p}" for p in pictures.recent()[:40]) or "- (none yet)")


def _take(reply) -> tuple[list, dict]:
    """(shots, world) from a reply, whatever wrapping it came in."""
    if not isinstance(reply, dict):
        return [], {}
    world = reply.get("world") if isinstance(reply.get("world"), dict) else {
        k: reply.get(k) for k in ("places", "objects", "cast", "extras", "mood") if reply.get(k) is not None}
    shots = []                                    # one entry per narration line: {"shots": [...]} or one shot
    for s in reply.get("lines") or reply.get("shots") or reply.get("sentences") or []:
        if not isinstance(s, dict):
            continue
        if isinstance(s.get("shots"), list):
            subs = [{k: x[k] for k in SHOT_KEYS if k in x} for x in s["shots"] if isinstance(x, dict)]
            shots.append({"shots": subs, **({"picture": str(s["picture"])[:80]} if s.get("picture") else {})})
        else:
            shots.append({k: s[k] for k in SHOT_KEYS if k in s})
    return shots, {k: world.get(k) or [] for k in ("places", "objects", "cast", "extras")}


def _ask(prompt: str, **kw):
    from services import llm
    return llm.gemini_json(prompt, tier="film", **kw)


REPAIR_ROUNDS = 3                                 # Gemini fixes its own film until it passes (owner: "do every fix")
REFERENCE_MODELS = ("ai_rack", "fridge", "transformer", "us_meter", "reactor", "smr_one", "tower_a", "house", "air_sat",
                    "cubesat", "power_box")
MODELS = """You are the 3D modeller of an OmniteK Short: a soft-lit, low-poly toy world of real things. These objects of
its film came out too plain to recognise (a bare box or cylinder). Rebuild each one in detail, like the REFERENCE
MODELS below (real models from finished films that came out right), keeping its id, its size and its job in the story.

FOR EACH OBJECT: 4-10 parts that make it THAT thing at a glance (a coffee maker: body, water tank, carafe, hot plate,
buttons; a power meter: base, glass tube, glowing level, rings, cap). Real proportions, real angles ("rot"), rows of
the same thing as ONE part with "repeat" ("grid": [columns, rows], "step": [dx, dy, dz]; rows go up when dy is 0).
Its spot is the floor point under it: parts are built UP from z=0 and stay inside its size box. Parts touch; none
float. Keep every part name listed under "needs parts": the film's beats use them.
PART: {{"name", "shape", "size": [x, y, z], "at": [x, y, z], "rot": [x, y, z degrees], "color": "#hex", "finish",
 "points" (tube/lathe/extrude, as in the references), "repeat"}}
SHAPE: {shapes}.   FINISH: {finishes}.

THE OBJECTS:
{objects}

REFERENCE MODELS:
{references}

Return ONLY JSON: {{"objects": [{{"id": "...", "parts": [PART, ...]}}, ...]}}"""


REVIEW = """You are the editor of an OmniteK 3D Short. Its narration is final; below, each line has the storyboard
of shots the director planned for it. Check every line, word by word, the way a film editor checks a storyboard:

- Is every THING the line names SEEN in one of its shots (a fridge, a bus, a database, a country, a company)?
- Is every ACTION the line says SEEN happening, literally, in order (deleted -> something is thrown away or wiped;
  panicked -> someone runs in circles and hides; waits years -> a clock spins in a queue)? Abstract words need one
  concrete picture each.
- Does every shot DO something with the story's own characters and things (not walking about, not faces, not a
  label instead of an action)? OMNI (the host) is never in the story.
- With the sound OFF, would a viewer understand each shot exactly? A sign or board that just appears and repeats the
  words fails: redraw it as the idea happening (a code freeze = keyboard frozen in a padlocked ice block, smashed).
- Is each step short and clear (one action per shot, about 1-1.8 s each), cause before effect?

For each line that falls short, write its whole storyboard again so it shows all of it: SHOTs in the same format,
using the ids in WORLD (or new objects/characters you add, fully built like the others). Leave good lines out.

WORLD (ids you can use): places {places}; objects {objects}; characters {cast}.
CHARACTER VERBS: {cverbs}.
OBJECT VERBS: {overbs}.
SHOT: {{"place", "idea", "len", "positions", "camera": {{"shot", "on", "move", "angle", "side"}}, "beats": [{{"at", "dur",
 "id" or "who", "do", ...}}]}}

THE STORYBOARD:
{board}

Return ONLY JSON: {{"fixes": [{{"line": n, "missing": ["what wasn't shown"], "shots": [SHOT, ...]}}],
"objects": [new OBJECTs, same format as the film's], "cast": [new characters]}}"""


def _board(shots: list, lines: list[str]) -> str:
    out = []
    for n, (line, say) in enumerate(zip(shots, lines), 1):
        out.append(f"{n}. \"{say}\"")
        for k, x in enumerate(film.line_shots(line), 1):
            acts = ", ".join(f"{b.get('who') or b.get('id')} {b.get('do')}" + (f" {b['to']}" if isinstance(b.get("to"), str) else "")
                             for b in x.get("beats") or [] if isinstance(b, dict))
            out.append(f"   shot {k} [{x.get('place')}, {(x.get('camera') or {}).get('shot')}]: {x.get('idea', '')} | {acts}")
    return "\n".join(out)


def review(shots: list, world: dict, lines: list[str], ask=None) -> list[str]:
    """Gemini checks the storyboard against the narration, word by word (owner, 2026-12-22: "a pass that checks the
    storyboard against the line"), and redraws the lines that leave something unseen. In place; -> notes."""
    ask = ask or _ask
    objs = [o for o in world.get("objects") or [] if isinstance(o, dict) and o.get("id")]
    try:
        reply = ask(REVIEW.format(
            places=", ".join(f"{p.get('id')} ({p.get('style') or p.get('kind')})" for p in world.get("places") or []
                             if isinstance(p, dict)),
            objects=", ".join(f"{o['id']} ({o.get('place')})" for o in objs),
            cast=", ".join(f"{c.get('id')} ({c.get('role', '')})" for c in world.get("cast") or []
                           if isinstance(c, dict) and c.get("id") != film.MASCOT),
            cverbs=", ".join(sorted(film.CHARACTER_VERBS)), overbs=", ".join(sorted(film.OBJECT_VERBS)),
            board=_board(shots, lines)), temperature=0.4, budget=600)
    except Exception as exc:                           # noqa: BLE001 - the lint repair rounds still follow
        return [f"storyboard review failed ({type(exc).__name__})"]
    if not isinstance(reply, dict):
        return []
    ids = {o["id"] for o in objs} | {c.get("id") for c in world.get("cast") or [] if isinstance(c, dict)}
    for o in reply.get("objects") or []:
        if isinstance(o, dict) and o.get("id") and o["id"] not in ids and o.get("parts"):
            world.setdefault("objects", []).append(o)
            ids.add(o["id"])
    for c in reply.get("cast") or []:
        if isinstance(c, dict) and c.get("id") and c["id"] not in ids:
            world.setdefault("cast", []).append(c)
            ids.add(c["id"])
    fixed = []
    for fx in reply.get("fixes") or []:
        if not isinstance(fx, dict):
            continue
        try:
            n = int(fx.get("line"))
        except (TypeError, ValueError):
            continue
        new = [{k: x[k] for k in SHOT_KEYS if k in x} for x in fx.get("shots") or [] if isinstance(x, dict)]
        if 1 <= n <= len(shots) and new:
            shots[n - 1] = {"shots": new}
            fixed.append(f"{n} ({', '.join(map(str, fx.get('missing') or []))[:80]})")
    print(f"  film: storyboard review redrew line(s): {'; '.join(fixed) or 'none'}")
    return []


def _references() -> str:
    """Detailed models from the example films, as the modeller's reference."""
    from script import custom
    out = []
    for path in sorted(EXAMPLES.glob("*.txt")):
        for o in (custom.parse(path.read_text(encoding="utf-8"))["film"] or {}).get("objects") or []:
            if o.get("id") in REFERENCE_MODELS:
                out.append(json.dumps({"id": o["id"], "parts": o["parts"]}, ensure_ascii=False, separators=(",", ":")))
    return "\n".join(out)


def plain(world: dict) -> list[dict]:
    """The objects to rebuild when the film's models are too plain: those of 3 parts or fewer (paths, glass shells
    and flat plates are rightly simple)."""
    objs = [o for o in world.get("objects") or [] if isinstance(o, dict) and o.get("id") and not o.get("same_as")]
    counts = [len(o.get("parts") or []) for o in objs]
    if not counts or (sum(counts) / len(counts) >= lint.MIN_AVERAGE_PARTS and min(counts) >= lint.MIN_PARTS):
        return []
    return [o for o in objs if len(o.get("parts") or []) <= 3 and not lint.single(o)]


def detail(shots: list, world: dict, ask=None) -> list[str]:
    """Gemini rebuilds the too-plain objects only (a much smaller job than repairing the whole film, which left them
    plain on 2026-12-18), shown the detailed models of the example films. In place; -> notes."""
    ask = ask or _ask
    todo = plain(world)
    if not todo:
        return []
    places = {p.get("id"): p for p in world.get("places") or [] if isinstance(p, dict)}
    lines = []
    flat = film.flat_shots(shots)
    for o in todo:
        uses = [b for s in flat for b in s.get("beats") or [] if b.get("id") == o["id"]]
        needs = sorted({str(b["part"]) for b in uses if b.get("part")} | {str(p.get("name")) for p in o.get("parts") or []
                                                                         if p.get("shell")})
        ideas = [s.get("idea", "") for s in flat if o["id"] in json.dumps(s)][:2]
        size = [round(v, 2) for v in film._extents(o.get("parts") or [])]
        lines.append(f"- {o['id']}: in {o.get('place')} ({places.get(o.get('place'), {}).get('kind', 'room')}); size "
                     f"{size} m; now only: {[p.get('name') or p.get('shape') for p in o.get('parts') or []]}; needs parts: "
                     f"{needs or 'none'}; does: {sorted({b.get('do') for b in uses}) or 'stands there'}; seen in: {ideas}")
    try:
        reply = ask(MODELS.format(shapes=", ".join(sorted(film.SHAPES - {"text"})), finishes=", ".join(sorted(film.FINISHES)),
                                  objects="\n".join(lines), references=_references()), temperature=0.5, budget=900)
    except Exception as exc:                           # noqa: BLE001 - the repair rounds still see the plain models
        return [f"model detail pass failed ({type(exc).__name__})"]
    built = {o.get("id"): o.get("parts") for o in (reply or {}).get("objects") or [] if isinstance(o, dict)}
    done = []
    for o in todo:
        parts = [p for p in built.get(o["id"]) or [] if isinstance(p, dict) and p.get("shape")]
        names = {str(p.get("name")) for p in parts}
        needed = {str(b["part"]) for s in flat for b in s.get("beats") or []
                  if b.get("id") == o["id"] and b.get("part")}
        if len(parts) > len(o.get("parts") or []) and needed <= names:
            o["parts"] = parts
            done.append(o["id"])
    print(f"  film: models rebuilt in detail: {', '.join(done) or 'none'} (of {len(todo)})")
    return []




def repair(shots: list, world: dict, lines: list[str], ask=None, checks: dict | None = None
           ) -> tuple[list, dict, list[str]]:
    """Gemini fixes its own film: each round gets the exact problems the checks found, up to REPAIR_ROUNDS, stopping
    when it passes or a round stops helping; then code makes the safe fixes. -> (shots, world, notes)
    `checks` passes lint's frame/closing options (a long video's chapter); a Short leaves it out."""
    ask = ask or _ask
    checks = checks or {}
    notes = detail(shots, world, ask)                 # too-plain models first: a focused job of their own
    used = pictures.recent()

    def check(sh, wo):                         # the method's checks + pictures a recent film already used
        return lint.problems(sh, wo, lines, **checks) + [
            f"line {i}'s picture is one a recent film used (\"{old}\"): invent a different concrete picture for it"
            for i, old in pictures.repeats(sh, used)]
    found = check(shots, world)
    for round_no in range(1, REPAIR_ROUNDS + 1):
        if not found:
            break
        print(f"  film: {len(found)} problem(s), repair round {round_no}:", *found[:12], sep="\n    ")
        try:
            plan = json.dumps({"lines": shots, "world": world}, ensure_ascii=False, separators=(",", ":"))
            fixed_shots, fixed_world = _take(ask(REPAIR.format(problems="\n".join(f"- {p}" for p in found), n=len(lines),
                                                               plan=plan), temperature=0.3, budget=900))
        except Exception as exc:                       # noqa: BLE001 - the film so far still goes on, fixed by code
            notes.append(f"film repair round {round_no} failed ({type(exc).__name__}); code fixed what it could")
            break
        left = check(fixed_shots, fixed_world) if fixed_shots and fixed_world.get("objects") else found
        if len(left) >= len(found):
            break                                      # this round didn't help: keep the better film
        shots, world, found = fixed_shots, fixed_world, left
    notes += lint.autofix(shots, world, closing=checks.get("closing", True))
    notes += [f"film: {p}" for p in lint.problems(shots, world, lines, **checks)]
    return shots, world, notes


def write(lines: list[str], title: str, ask=None) -> tuple[list, dict, list[str]]:
    """(shots, world, notes) for the narration `lines` (the closing "Subscribe for more!" left out). Raises when no
    usable film came back (the runner tries again in an hour and tells the owner)."""
    ask = ask or _ask
    print("  film examples:", ", ".join(p.stem for p in pick_examples(title, lines)))
    shots, world = _take(ask(brief(title, lines), temperature=0.7, budget=900))
    if not shots or not world.get("objects"):
        raise RuntimeError("Gemini's film came back empty (no shots or no objects)")
    review_notes = review(shots, world, lines, ask)          # the storyboard checked against the words first
    shots, world, notes = repair(shots, world, lines, ask)
    notes = review_notes + notes
    if len(shots) < len(lines) / 2:
        raise RuntimeError(f"Gemini's film has {len(shots)} shots for {len(lines)} lines")
    return shots, world, notes


def add_film(script: dict, ask=None) -> list[str]:
    """A Short's script record gets its film: "film" on every spoken line and "film_world" (the format of the owner's
    own 3D scripts, so the film is built directly). -> notes for the owner's checklist."""
    from script import reel_writer
    spoken = [b for b in script["beats"] if not reel_writer._is_cta(b)]
    shots, world, notes = write([b["say"] for b in spoken], script["title"], ask)
    for b, shot in zip(spoken, shots):
        b["film"] = shot
    script["film_world"] = world
    pictures.remember(script["title"], shots)
    return notes[:12]
