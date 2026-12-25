"""
The stage's action grammar: small verbs that combine into whatever a sentence describes (owner, 2026-12-07: "every
sentence should be expressed by an object and its corresponding visualisation... actual interactivity and animated
actions, dynamically based on the script, not presets"). "The man pours tea into the cup" becomes

    {"hold": "pot", "by": "man"}, {"pour": "pot", "into": "cup", "stuff": "drops", "color": "#8a5a2b"},
    {"set": "man", "mood": "happy"}

and the renderer (render/src/reel/motion.tsx) animates each verb inside the sentence's time: the man grabs the
pot, it tilts, a brown stream arcs into the cup, the cup fills. Verbs name the thing they act on as their value;
"at" (0-1, when in the sentence it starts) and "dur" (0-1, how long) are optional: unset, the verbs of a sentence
play one after another.

Some verbs leave the stage changed for later sentences (who holds what, fill levels, sizes, open lids, broken
things), kept in video/stage.py.
"""
# verb: (what it does, extra keys it takes, default share of the sentence it lasts)
VERBS = {
    "hold": ("a character picks the thing up; it stays in their hand", ("by",), 0.25),
    "drop": ("the held thing falls out of the hand", (), 0.25),
    "give": ("the held thing is handed to another character", ("to",), 0.35),
    "pour": ("the thing tilts and a stream of `stuff` arcs into `into` (which fills up)", ("into", "stuff", "color"), 0.55),
    "fill": ("a liquid/level rises inside the thing to `level` (0-1)", ("level", "color"), 0.5),
    "drain": ("the level inside the thing empties", (), 0.5),
    "emit": ("`stuff` comes out of the thing: a burst, a jet out of one side (dir: left|right|up|down, e.g. thrust "
             "out of an engine's back), or a stream over to `to`", ("stuff", "to", "dir", "color"), 0.5),
    "absorb": ("`stuff` streams INTO the thing from one side (side: left|right|top|bottom), e.g. air into an intake",
               ("stuff", "side", "color"), 0.5),
    "rain": ("`stuff` rains down onto the thing", ("stuff", "color"), 0.6),
    "grow": ("the thing grows (by: 1.2-3) and stays big", ("by",), 0.3),
    "shrink": ("the thing shrinks (by: 0.3-0.9) and stays small", ("by",), 0.3),
    "spin": ("spins round (turns: 1-5): ONLY when the sentence says it spins, rotates or turns around; to point a "
             "thing out use highlight", ("turns",), 0.35),
    "jump": ("jumps (times: 1-4)", ("times",), 0.4),
    "wobble": ("wobbles like jelly", (), 0.4),
    "float": ("lifts off and hovers", (), 0.6),
    "fall": ("drops and bounces on the floor", (), 0.35),
    "flip": ("flips over: ONLY when the sentence says it flips or turns over", (), 0.3),
    "squash": ("squashes flat and springs back", (), 0.3),
    "open": ("opens up (its lid/door/screen) and stays open", (), 0.3),
    "close": ("closes again", (), 0.3),
    "break": ("cracks and shatters into pieces (then it's gone)", (), 0.45),
    "glow": ("glows and pulses", ("color",), 0.6),
    "hit": ("`by` lunges and hits the thing; it recoils with stars", ("by",), 0.3),
    "collide": ("the thing rushes into `with` and both jolt on impact (use for two things meeting or clashing)", ("with", "color"), 0.45),
    "push": ("`by` shoves the thing; it slides and tips", ("by",), 0.35),
    "run": ("the character runs over to `to`", ("to",), 0.4),
    "walk": ("the character walks deliberately to `to`, with visible footwork", ("to",), 0.45),
    "reach": ("the character reaches toward `to` and grabs its attention", ("to",), 0.3),
    "point": ("the character points at `to` and turns their body toward it", ("by", "to"), 0.3),
    "talk": ("a character speaks; a bubble or glyph packet travels to `to`", ("to", "text", "style"), 0.5),
    "think": ("a thought bubble appears with a visual idea inside", ("text", "stuff"), 0.6),
    "throw": ("the character throws the thing to `to`; it arcs and the receiver recoils", ("by", "to", "stuff", "color"), 0.5),
    "merge": ("two things rush together, fuse, and leave one glowing combined form", ("with", "into"), 0.55),
    "split": ("the thing cracks open and separates into pieces", ("n", "stuff", "color"), 0.5),
    "explode": ("the thing bursts into a readable cloud of particles", ("stuff", "color"), 0.45),
    "scramble": ("letters or glyphs visibly reorder and glitch", ("text", "color"), 0.65),
    "transform": ("poof: the thing turns into `into` (an object name)", ("into",), 0.35),
    "bubble": ("a speech/thought bubble with `text` (1-4 words or an emoji) over the thing", ("text",), 0.55),
    "fly": ("the thing flies along in a direction (dir: left|right|up|down) with speed lines and a trail of `stuff`",
            ("dir", "stuff", "color"), 0.6),
    "orbit": ("the thing circles round `around` (turns: 1-3), like a moon or a satellite", ("around", "turns"), 0.7),
    "launch": ("the thing blasts off upwards on a flame trail and leaves", ("stuff", "color"), 0.5),
    "scan": ("a beam of light sweeps over the thing, top to bottom", ("color",), 0.5),
    "ripple": ("concentric rings radiate from the thing, making its influence or signal visible", ("color",), 0.55),
    "force": ("a bold labelled arrow shows a force acting on the thing (dir: left|right|up|down; label: 1-2 words, e.g. "
              "drag, thrust, gravity, pressure, wind); the thing gives a little that way", ("dir", "label", "color"), 0.7),
}
# How a motion moves (owner, 2026-12-08: "interpolations should match what it's saying: bouncy where needed, other
# kinds where needed, not the same everywhere"). Unset, each verb has its own natural one (render/src/reel/motion.tsx
# VERB_EASE); the script sets one when the words call for it.
EASES = ("smooth", "snap", "slow", "bounce", "elastic", "accelerate", "decelerate", "linear")
# Built-in particles; any other `stuff` (e.g. "fuel droplets", "dollar bills") is drawn for the story like an object.
STUFF = ("drops", "sparks", "smoke", "bubbles", "bits", "coins", "hearts", "notes", "stars", "confetti", "fire",
         "snow", "zaps", "dust", "leaves", "cash", "air", "waves", "light", "heat", "gas")
ALIASES = {"wind": "air", "breeze": "air", "water": "drops", "rain": "drops", "liquid": "drops", "electricity": "zaps",
           "lightning": "zaps", "data": "bits", "binary": "bits", "money": "cash", "radio": "waves", "sound": "waves",
           "signal": "waves", "signals": "waves", "flames": "fire", "flame": "fire", "steam": "smoke", "glitter": "stars",
           "sparkles": "stars", "atmosphere": "air", "oxygen": "air", "music": "notes", "love": "hearts"}
DIRS = ("left", "right", "up", "down")
ENTRANCES = ("left", "right", "top", "bottom")


_TURNING = None


def says_turning(sentence: str) -> bool:
    """Whether a sentence talks about something turning (so a spin or flip shows what it says)."""
    import re
    global _TURNING
    if _TURNING is None:
        _TURNING = re.compile(r"\b(?:spin\w*|spun|rotat\w*|twist\w*|whirl\w*|swirl\w*|flip\w*|tumbl\w*|cartwheel\w*|"
                              r"somersault\w*|pirouett\w*|revolv\w*|upside|roll(?:s|ing|ed)?|"
                              r"turn(?:s|ing|ed)?\s+(?:around|over|round)|round and round|go(?:es)? round)\b", re.I)
    return bool(_TURNING.search(str(sentence or "")))


def builtin_stuff(stuff: str) -> str | None:
    """A built-in particle for `stuff` (directly or by a common alias), or None if it has to be drawn."""
    s = str(stuff or "").strip().lower()
    return s if s in STUFF else ALIASES.get(s)
LASTING = {"hold", "drop", "give", "fill", "drain", "grow", "shrink", "open", "close", "break", "transform", "pour",
           "launch"}


def is_motion(action: dict) -> str | None:
    """The verb of an action, if it's one of these."""
    return next((v for v in VERBS if v in action), None) if isinstance(action, dict) else None


def _num(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _colour(v) -> str | None:
    import re
    v = str(v or "").strip()
    return v if re.fullmatch(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?", v) else None


def clean(action: dict, verb: str) -> dict:
    """One motion as the renderer gets it: only known keys, numbers in range, timing in 0-1."""
    m = {"type": verb, "id": str(action[verb])}
    for key in VERBS[verb][1]:
        if key not in action:
            continue
        v = action[key]
        if key in ("by", "to", "into", "from", "on", "around", "with", "style"):
            m[key] = str(v)
        elif key == "dir":
            if str(v).lower() in DIRS:
                m[key] = str(v).lower()
        elif key == "side":
            if str(v).lower() in ENTRANCES:
                m[key] = str(v).lower()
        elif key == "stuff":
            m[key] = str(v).strip().lower()[:30]
        elif key == "color":
            c = _colour(v)
            if c:
                m[key] = c
        elif key == "text":
            m[key] = " ".join(str(v).split()[:4])[:28]
        elif key == "label":
            m[key] = " ".join(str(v).split()[:2])[:16]
        elif key == "level":
            m[key] = _num(v, 0, 1, 0.8)
        elif key == "n":
            m[key] = int(_num(v, 2, 12, 4))
        elif key == "by" and verb in ("grow", "shrink"):
            m[key] = _num(v, 0.3, 3, 1.5)
        elif key in ("turns", "times"):
            m[key] = int(_num(v, 1, 5, 1))
    if verb in ("grow", "shrink"):
        m["by"] = _num(action.get("by"), 1.1, 3, 1.5) if verb == "grow" else _num(action.get("by"), 0.3, 0.95, 0.6)
    if verb in ("emit", "rain", "absorb") and "stuff" not in m:
        m["stuff"] = {"emit": "sparks", "rain": "drops", "absorb": "air"}[verb]
    if verb == "absorb" and "side" not in m:
        m["side"] = "left"
    if verb == "force" and "dir" not in m:
        m["dir"] = "down"
    if str(action.get("ease", "")).lower() in EASES:
        m["ease"] = str(action["ease"]).lower()
    if "at" in action:
        m["at"] = _num(action["at"], 0, 0.95, 0)
    if "dur" in action:
        m["dur"] = _num(action["dur"], 0.1, 1, VERBS[verb][2])
    return m


def schedule(motions: list[dict]) -> list[dict]:
    """Verbs without "at" play one after another across the sentence (slightly overlapping, like real action);
    every motion ends inside the sentence."""
    cursor = 0.04
    for m in motions:
        dur = m.get("dur", VERBS[m["type"]][2])
        if "at" not in m:
            m["at"] = round(min(cursor, 0.9), 3)
        m["dur"] = round(min(dur, 1 - m["at"]), 3)
        cursor = m["at"] + m["dur"] * 0.75
    return motions


def menu() -> str:
    """The verbs for the script writer."""
    lines = [f'- {{"{v}": id' + "".join(f', "{k}": ...' for k in keys) + f'}}   {what}' for v, (what, keys, _) in VERBS.items()]
    return "\n".join(lines) + (
        f'\n  stuff: a built-in ({", ".join(STUFF)}) or ANY thing named exactly ("fuel droplets", "dollar bills":'
        ' drawn for the story).'
        '\n  Things can also arrive instead of popping in: add "enter": "left"|"right"|"top"|"bottom" on an "add".'
        '\n  Optional on every verb: "at" and "dur" (0-1 of the sentence), and "ease", how it moves, matching the words:'
        ' snap (suddenly, instantly), slow (gradually, drifts), bounce (bounces, lands hard), elastic (pops, springs),'
        ' accelerate (speeds up, gets faster), decelerate (slows, settles), smooth, linear (steady). Unset, each verb'
        ' moves its natural way.'
        '\n  FORCES: when a sentence says something pulls, pushes, drags, presses, lifts or blows (drag pulls it down,'
        ' thrust pushes it forward, gravity, pressure, wind), show the force with "force" (dir + label) next to the'
        ' motion it causes (fall, fly, push, float...).')
