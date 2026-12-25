"""
Sound effects, synthesized in code (nothing downloaded): pop, whoosh, impact,
ding, buzz, and for the action verbs (owner, 2026-12-08, growth plan step 3:
"sound that sells the motion") swish, boing, thud, shatter, hiss, trickle,
rumble, zap, shimmer, click, rise, fall. `cues` reads the reel's beats and
times a sound to each visible event (something appearing, a big camera move,
a slam or stamp, and each action at the moment it lands: a fall's thud on the
floor, a break's shatter at the crack); `track` renders them into one quiet
WAV that mix.py lays under the voice.

Pure Python (the render container has no numpy), at 24 kHz mono.
"""
import io
import math
import random
import wave
from array import array

RATE = 24000
MAX_POPS_PER_BEAT = 4
NEW_ACTOR_DELAY, NEW_ACTOR_STEP = 4, 7       # must match render/src/reel/Reel.tsx (when things pop in)
OPENING_HEADSTART = 6                         # the opening's things are already popping at frame 0 (Reel.tsx)
FX_AT = 6                                     # effects land this many frames into their beat (render/src/reel/fx.tsx)
CHECK_START, CHECK_STEP = 14, 12              # red-pen marks: first at, then every (render/src/reel/acts.tsx)


def send_timing(style: str, frames: int) -> tuple[int, int]:
    """(starts moving, arrives) in frames from the beat start; must match sendTiming in render/src/reel/acts.tsx."""
    if style == "haul":                        # pulled out for 16 frames, then a heavy drag
        start = FX_AT + 16
        return start, start + max(30, min(75, round(frames * 0.45)))
    if style == "throw":
        return FX_AT + 8, FX_AT + 34
    if style == "stream":
        return FX_AT, FX_AT + 30
    return FX_AT + 4, FX_AT + 20               # fly


_VARIANT = [0]                                # which take of a sound is being made (track sets it per event)


def _rng(seed):
    return random.Random(seed * 7919 + _VARIANT[0])


def _env(i, n, attack=0.01):
    t = i / n
    a = min(1.0, t / attack) if attack else 1.0
    return a * (1 - t) ** 2


def _pop():
    n = int(RATE * 0.09)
    out, phase = [], 0.0
    for i in range(n):
        f = 950 - 550 * (i / n)
        phase += 2 * math.pi * f / RATE
        out.append(math.sin(phase) * _env(i, n, 0.05) * 0.55)
    return out


def _whoosh():
    rnd = _rng(7)
    n = int(RATE * 0.5)
    out, lp = [], 0.0
    for i in range(n):
        t = i / n
        cutoff = 0.02 + 0.25 * math.sin(math.pi * t)          # opens then closes
        lp += cutoff * (rnd.uniform(-1, 1) - lp)
        out.append(lp * math.sin(math.pi * t) ** 1.5 * 1.45)        # peaks just under full scale
    return out


def _impact():
    rnd = _rng(3)
    n = int(RATE * 0.42)
    out, phase = [], 0.0
    for i in range(n):
        f = 85 - 45 * (i / n)
        phase += 2 * math.pi * f / RATE
        body = math.sin(phase) * (1 - i / n) ** 3
        crack = rnd.uniform(-1, 1) * max(0.0, 1 - i / (RATE * 0.035))
        out.append(body * 0.72 + crack * 0.28)                     # peaks just under full scale
    return out


def _ding():
    n = int(RATE * 0.7)
    return [(math.sin(2 * math.pi * 1320 * i / RATE) + 0.45 * math.sin(2 * math.pi * 1980 * i / RATE))
            * math.exp(-5 * i / n) * 0.38 for i in range(n)]


def _buzz():
    n = int(RATE * 0.28)
    out = []
    for i in range(n):
        sq = 1.0 if math.sin(2 * math.pi * 110 * i / RATE) > 0 else -1.0
        out.append(sq * (0.6 + 0.4 * math.sin(2 * math.pi * 18 * i / RATE)) * _env(i, n, 0.03) * 0.3)
    return out


def _sweep(f0: float, f1: float, seconds: float, level: float, shape: str = "sine", attack: float = 0.04):
    n = int(RATE * seconds)
    out, phase = [], 0.0
    for i in range(n):
        f = f0 + (f1 - f0) * (i / n)
        phase += 2 * math.pi * f / RATE
        v = math.sin(phase) if shape == "sine" else (2 * ((phase / (2 * math.pi)) % 1) - 1)
        out.append(v * _env(i, n, attack) * level)
    return out


def _noise(seconds: float, level: float, seed: int, cutoff=lambda t: 0.2, shape=lambda t: math.sin(math.pi * t)):
    rnd = _rng(seed)
    n = int(RATE * seconds)
    out, lp = [], 0.0
    for i in range(n):
        t = i / n
        lp += cutoff(t) * (rnd.uniform(-1, 1) - lp)
        out.append(lp * shape(t) * level)
    return out


def _swish():                                   # a quick swipe: spins, flips, grabs
    return _noise(0.22, 1.4, 11, cutoff=lambda t: 0.08 + 0.4 * t, shape=lambda t: math.sin(math.pi * t) ** 2)


def _boing():                                   # a spring: jumps, squashes, wobbles
    n = int(RATE * 0.38)
    out, phase = [], 0.0
    for i in range(n):
        t = i / n
        f = 220 + 160 * math.sin(2 * math.pi * 7 * t) * (1 - t) + 120 * t
        phase += 2 * math.pi * f / RATE
        out.append(math.sin(phase) * (1 - t) ** 1.5 * 0.34)
    return out


def _thud():                                    # something landing on the floor
    rnd = _rng(5)
    n = int(RATE * 0.25)
    out, phase = [], 0.0
    for i in range(n):
        f = 120 - 70 * (i / n)
        phase += 2 * math.pi * f / RATE
        out.append(math.sin(phase) * (1 - i / n) ** 4 * 0.75 + rnd.uniform(-1, 1) * max(0.0, 1 - i / (RATE * 0.02)) * 0.2)
    return out


def _shatter():                                 # glass-y pieces: a crack, then bright bits falling
    rnd = _rng(9)
    n = int(RATE * 0.6)
    out = [0.0] * n
    for i in range(int(RATE * 0.03)):
        out[i] += rnd.uniform(-1, 1) * (1 - i / (RATE * 0.03)) * 0.55
    for k in range(14):
        start, f = int(rnd.uniform(0.01, 0.45) * RATE), rnd.uniform(2400, 5200)
        for i in range(int(RATE * 0.07)):
            if start + i < n:
                out[start + i] += math.sin(2 * math.pi * f * i / RATE) * math.exp(-i / (RATE * 0.012)) * 0.16
    return out


def _hiss():                                    # air or gas streaming (emit, absorb, rain)
    return _noise(0.8, 0.55, 13, cutoff=lambda t: 0.35, shape=lambda t: math.sin(math.pi * t) ** 0.7)


def _trickle():                                 # a liquid pouring
    rnd = _rng(17)
    n = int(RATE * 0.7)
    out, phase = [], 0.0
    for i in range(n):
        t = i / n
        f = 500 + 260 * math.sin(2 * math.pi * 23 * t) + rnd.uniform(-60, 60)
        phase += 2 * math.pi * f / RATE
        out.append(math.sin(phase) * math.sin(math.pi * t) * (0.55 + 0.45 * math.sin(2 * math.pi * 31 * t)) * 0.16)
    return out


def _rumble():                                  # a launch: a low roar that builds
    return _noise(1.1, 2.2, 19, cutoff=lambda t: 0.015 + 0.02 * t, shape=lambda t: min(1.0, t * 3) * (1 - t) ** 0.5)


def _zap():                                     # electricity, a scan beam
    return _sweep(1800, 260, 0.22, 0.2, "saw", 0.02)


def _shimmer():                                 # something lighting up
    n = int(RATE * 0.7)
    return [sum(math.sin(2 * math.pi * f * i / RATE) * math.exp(-4 * max(0, i - d) / n) * (i >= d)
                for f, d in ((1568, 0), (2093, int(RATE * 0.06)), (2637, int(RATE * 0.12)))) * 0.11 for i in range(n)]


def _click():                                   # a lid or door
    return _noise(0.05, 0.9, 23, cutoff=lambda t: 0.7, shape=lambda t: (1 - t) ** 3)


def _rise():                                    # growing, filling up, floating
    return _sweep(330, 720, 0.35, 0.22)


def _fall():                                    # shrinking, draining
    return _sweep(720, 300, 0.35, 0.22)


SOUNDS = {"pop": _pop, "whoosh": _whoosh, "impact": _impact, "ding": _ding, "buzz": _buzz, "swish": _swish,
          "boing": _boing, "thud": _thud, "shatter": _shatter, "hiss": _hiss, "trickle": _trickle, "rumble": _rumble,
          "zap": _zap, "shimmer": _shimmer, "click": _click, "rise": _rise, "fall": _fall}

# Each action verb's sound, and when in the motion it plays (0 = as it starts, 0.6 = 60% in: e.g. a fall lands).
# The landing moments match render/src/reel/motion.tsx bodyMotion.
VERB_SOUNDS = {
    "hold": ("swish", 0.0), "give": ("swish", 0.2), "drop": ("thud", 0.6), "pour": ("trickle", 0.15),
    "fill": ("rise", 0.0), "drain": ("fall", 0.0), "emit": ("hiss", 0.0), "absorb": ("hiss", 0.0), "rain": ("hiss", 0.0),
    "grow": ("rise", 0.0), "shrink": ("fall", 0.0), "spin": ("swish", 0.0), "jump": ("boing", 0.0),
    "wobble": ("boing", 0.0), "float": ("rise", 0.0), "fall": ("thud", 0.6), "flip": ("swish", 0.0),
    "squash": ("boing", 0.0), "open": ("click", 0.0), "close": ("click", 0.8), "break": ("shatter", 0.25),
    "glow": ("shimmer", 0.0), "hit": ("impact", 0.45), "push": ("whoosh", 0.4), "run": ("swish", 0.0),
    "transform": ("whoosh", 0.25), "bubble": ("pop", 0.0), "fly": ("whoosh", 0.0), "orbit": ("whoosh", 0.0),
    "launch": ("rumble", 0.1), "scan": ("zap", 0.0), "force": ("whoosh", 0.0),
    "collide": ("impact", 0.45), "ripple": ("shimmer", 0.0),
    "walk": ("swish", 0.0), "reach": ("swish", 0.2), "point": ("ding", 0.3), "talk": ("pop", 0.0), "think": ("ding", 0.1),
    "throw": ("whoosh", 0.3), "merge": ("shimmer", 0.4), "split": ("shatter", 0.3), "explode": ("impact", 0.3), "scramble": ("buzz", 0.0),
}
# What streams out decides how an emit sounds.
STUFF_SOUNDS = {"sparks": "zap", "zaps": "zap", "fire": "rumble", "bubbles": "pop", "drops": "trickle", "coins": "ding",
                "cash": "swish", "notes": "shimmer", "stars": "shimmer", "hearts": "shimmer", "confetti": "pop"}
MAX_ACTION_SOUNDS = 4          # per sentence: enough to sell the action, not a sound effects reel


def cues(beats: list[dict], fps: int, outro_at: float | None = None) -> list[tuple[float, str]]:
    """(seconds, sound) for each visible event in the reel's beats (props["beats"]), plus the end card's."""
    out = []
    if outro_at is not None:                     # the logo card sweeps in, then lands
        out += [(outro_at, "whoosh"), (outro_at + 0.45, "ding")]
    prev = None
    for n, b in enumerate(beats):
        st, f0 = b["state"], b["start_frame"]
        before = prev["actors"] if prev else {}
        fresh = [a for a in st["actors"] if a not in before]
        for k, _ in enumerate(fresh[:MAX_POPS_PER_BEAT]):
            delay = k * NEW_ACTOR_STEP - OPENING_HEADSTART if n == 0 else NEW_ACTOR_DELAY + k * NEW_ACTOR_STEP
            out.append((max(0.0, f0 + delay) / fps, "pop"))
        if prev:
            c0, c1 = prev["camera"], st["camera"]
            moved = abs(c1["x"] - c0["x"]) * c1["zoom"] > 900
            zoomed = max(c1["zoom"] / c0["zoom"], c0["zoom"] / c1["zoom"]) > 1.35
            if moved or zoomed:
                out.append((f0 / fps, "whoosh"))
        for fx in st.get("fx", []):
            at = (f0 + 6) / fps
            if fx["type"] in ("slam", "stamp"):
                out.append((at, "impact"))
            if fx["type"] == "stamp":
                out.append((at + 0.08, "ding" if fx.get("mark") == "yes" else "buzz"))
            elif fx["type"] == "burst":
                out.append((at, "ding"))
            elif fx["type"] == "glitch":
                out.append((at, "buzz"))
        for act in st.get("acts", []):
            if act["type"] == "send":
                start, arrive = send_timing(act["style"], b.get("frames", 90))
                out.append(((f0 + start) / fps, "whoosh"))
                out.append(((f0 + arrive) / fps, "impact" if act["style"] in ("haul", "throw") else "pop"))
            elif act["type"] == "check":
                for i, mark in enumerate(act["marks"]):
                    out.append(((f0 + CHECK_START + i * CHECK_STEP) / fps, "pop" if mark == "yes" else "buzz"))
        if st.get("bigtext"):
            out.append(((f0 + 4) / fps, "impact"))
        out += _action_cues(st.get("motions", []), f0, b.get("frames", 90), fps)
        prev = st
    out.sort()
    kept, last = [], {}
    for t, kind in out:                          # never stack the same sound within 0.1 s
        if t - last.get(kind, -1) >= 0.1:
            kept.append((round(t, 3), kind))
            last[kind] = t
    return kept


def _action_cues(motions: list[dict], f0: int, frames: int, fps: int) -> list[tuple[float, str]]:
    """A sound for each action, at the moment it visibly happens (windowOf in render/src/reel/motion.tsx)."""
    out = []
    for m in motions[:MAX_ACTION_SOUNDS]:
        sound, when = VERB_SOUNDS.get(m.get("type"), (None, 0.0))
        if not sound:
            continue
        if m.get("type") in ("emit", "rain") and m.get("stuff") in STUFF_SOUNDS:
            sound = STUFF_SOUNDS[m["stuff"]]
        start = round(float(m.get("at", 0)) * frames)
        end = max(start + 8, round((float(m.get("at", 0)) + float(m.get("dur", 0.5))) * frames))
        out.append(((f0 + start + when * (end - start)) / fps, sound))
    return out


def _crackle():                                 # fire: soft roar with popping embers
    rnd = _rng(23)
    n = int(RATE * 1.1)
    out, lp = [], 0.0
    for i in range(n):
        t = i / n
        lp += 0.05 * (rnd.uniform(-1, 1) - lp)
        v = lp * 0.9 * math.sin(math.pi * t) ** 0.6
        if rnd.random() < 0.0016:                  # a pop: a tiny bright click
            v += rnd.uniform(0.25, 0.5) * (1 if rnd.random() < 0.5 else -1)
        out.append(v)
    return out


def _wind():                                    # air rushing past (drag, thin air, wind)
    rnd = _rng(29)
    n = int(RATE * 1.3)
    out, lp, lp2 = [], 0.0, 0.0
    for i in range(n):
        t = i / n
        c = 0.015 + 0.05 * (0.5 + 0.5 * math.sin(2 * math.pi * (t * 1.7 + rnd.random() * 0.002)))
        lp += c * (rnd.uniform(-1, 1) - lp)
        lp2 += 0.3 * (lp - lp2)
        out.append(lp2 * 2.2 * math.sin(math.pi * t) ** 1.2)
    return out


def _hum():                                     # a machine cruising: a soft engine drone that passes
    n = int(RATE * 0.9)
    base = 70 + 30 * _rng(31).random()
    return [(math.sin(2 * math.pi * base * i / RATE) + 0.35 * math.sin(2 * math.pi * base * 2.01 * i / RATE))
            * math.sin(math.pi * i / n) ** 1.5 * 0.22 for i in range(n)]


SOUNDS.update({"crackle": _crackle, "wind": _wind, "hum": _hum})

# --- film sounds (brainstorm E, owner 2026-12-23): footsteps by floor, camera whooshes and risers, comic stings,
# cartoon voices. Every one is made per event from its own seed, so no two are the same.

def _tone(freqs, seconds, level, decay=4.0, shape="sine", vib=0.0, attack=0.01):
    n = int(RATE * seconds)
    out = []
    ph = [0.0] * len(freqs)
    for i in range(n):
        t = i / RATE
        v = 0.0
        for k, f in enumerate(freqs):
            ph[k] += 2 * math.pi * f * (1 + vib * math.sin(2 * math.pi * 5.5 * t)) / RATE
            v += math.sin(ph[k]) if shape == "sine" else (2 * ((ph[k] / (2 * math.pi)) % 1) - 1) * 0.6
        a = min(1.0, (i / n) / attack) if attack else 1.0
        out.append(v / len(freqs) * a * math.exp(-decay * t) * level)
    return out


def _cat(*parts, gap=0.0):
    out = []
    for p in parts:
        out += p + [0.0] * int(RATE * gap)
    return out


def _mixin(a, b, at=0.0):
    start = int(RATE * at)
    out = list(a) + [0.0] * max(0, start + len(b) - len(a))
    for i, v in enumerate(b):
        out[start + i] += v
    return out


def _step():                                    # placeholder: footsteps are made in take() from the floor
    return _noise(0.05, 0.3, 21, cutoff=lambda t: 0.3)


def _whip():                                    # a whip pan: a fast airy sweep high to low
    return _noise(0.32, 1.1, 23, cutoff=lambda t: 0.5 - 0.42 * t, shape=lambda t: math.sin(math.pi * t) ** 0.7)


def _riser():                                   # tension building into a moment
    n = 1.4
    tone = _sweep(180, 720, n, 0.16, shape="saw", attack=0.9)
    hiss = _noise(n, 0.7, 29, cutoff=lambda t: 0.03 + 0.35 * t, shape=lambda t: t ** 2)
    return _mixin(tone, hiss)


def _boom():                                    # a low cinematic hit (slow motion lands)
    body = _sweep(70, 34, 1.1, 0.75, attack=0.002)
    return _mixin(body, _noise(0.25, 0.5, 31, cutoff=lambda t: 0.05, shape=lambda t: (1 - t) ** 2))


def _zoom_hit():                                # a crash zoom: a short suck-in then a punch
    x = _mixin(_noise(0.18, 1.2, 37, cutoff=lambda t: 0.05 + 0.5 * t, shape=lambda t: t ** 1.5), _impact(), 0.16)
    peak = max(abs(v) for v in x) or 1.0
    return [v * 0.95 / peak for v in x] if peak > 0.95 else x


def _scratch():                                 # a record scratch: the freeze frame
    n = int(RATE * 0.42)
    rnd = _rng(41)
    out, lp, ph = [], 0.0, 0.0
    for i in range(n):
        t = i / n
        f = 300 + 900 * abs(math.sin(math.pi * 2.2 * t))
        ph += 2 * math.pi * f / RATE
        lp += 0.35 * (rnd.uniform(-1, 1) - lp)
        out.append((lp * 0.8 + math.sin(ph) * 0.25) * math.sin(math.pi * t) * 0.9)
    return out


def _tada():                                    # a little brass "ta-daa"
    return _cat(_tone((523, 659, 784), 0.12, 0.42, 6, "saw"), _tone((659, 784, 1046), 0.55, 0.42, 2.5, "saw", 0.01))


def _fail():                                    # the sad trombone: wah, wah, wah, waaah
    notes = (311, 293, 277, 262)
    return _cat(*[_tone((f,), 0.28 if k < 3 else 0.8, 0.45, 2.2, "saw", 0.04 if k == 3 else 0.0, 0.05)
                  for k, f in enumerate(notes)], gap=0.03)


def _shock():                                   # a dissonant stab: dun-DUN
    return _cat(_tone((98, 104, 147), 0.22, 0.5, 4, "saw"), _tone((92, 98, 139), 0.9, 0.55, 1.6, "saw"), gap=0.08)


def _blip_up():                                 # "!" : a quick rising chirp
    return _sweep(600, 1500, 0.12, 0.35, attack=0.05)


def _question():                                # "?" : two curious notes, up
    return _cat(_tone((660,), 0.1, 0.3, 8), _tone((880,), 0.16, 0.3, 6), gap=0.04)


def _grumble():                                 # anger: a low grumbling buzz
    n = int(RATE * 0.45)
    return [((1.0 if math.sin(2 * math.pi * (90 + 25 * math.sin(2 * math.pi * 7 * i / RATE)) * i / RATE) > 0 else -1.0)
             * _env(i, n, 0.08) * 0.18) for i in range(n)]


def _snore():                                   # Zz: a soft rising and falling snore
    return _noise(1.0, 1.0, 43, cutoff=lambda t: 0.02 + 0.04 * math.sin(math.pi * t), shape=lambda t: math.sin(math.pi * t) ** 2)


def _babble():                                  # placeholder: voices are made in take() from the character
    return _tone((300,), 0.1, 0.2)


SOUNDS.update({"step": _step, "whip": _whip, "riser": _riser, "boom": _boom, "zoom_hit": _zoom_hit,
               "scratch": _scratch, "tada": _tada, "fail": _fail, "shock": _shock, "blip_up": _blip_up,
               "question": _question, "grumble": _grumble, "snore": _snore, "babble": _babble})
# a beat's "sting" (a comic music hit) -> the sound
STINGS = {"tada": "tada", "fail": "fail", "shock": "shock", "scratch": "scratch"}
# symbol over a head -> its little sound
EMOTE_SOUNDS = {"!": "blip_up", "!?": "blip_up", "?": "question", "anger": "grumble", "sweat": "fall", "bulb": "ding",
                "heart": "shimmer", "sparkle": "shimmer", "stars": "boing", "zz": "snore"}
# floor -> (thump level, tick brightness, tick level, ring: (freq, decay, level) or None, length s)
FLOORS = {"wood": (0.55, 0.3, 0.25, (210, 30, 0.18), 0.09), "concrete": (0.3, 0.6, 0.35, None, 0.06),
          "tile": (0.25, 0.75, 0.4, (1700, 45, 0.1), 0.06), "carpet": (0.35, 0.08, 0.06, None, 0.08),
          "metal": (0.3, 0.5, 0.3, (520, 14, 0.22), 0.12), "grass": (0.1, 0.45, 0.3, None, 0.13),
          "asphalt": (0.3, 0.55, 0.38, None, 0.07), "sand": (0.15, 0.18, 0.35, None, 0.14)}
VOWELS = ((730, 1090), (530, 1840), (270, 2290), (570, 840), (300, 870), (660, 1700))


def _footstep(info, rnd):
    floor = info.get("floor") or "concrete"
    thump, bright, tick, ring, length = FLOORS.get(floor, FLOORS["concrete"])
    heavy = float(info.get("speed") or 1.0)
    n = int(RATE * length * rnd.uniform(0.85, 1.2))
    f0 = rnd.uniform(70, 110)
    lp = 0.0
    out = []
    for i in range(n):
        t = i / RATE
        body = math.sin(2 * math.pi * f0 * t) * math.exp(-60 * t) * thump
        lp += bright * (rnd.uniform(-1, 1) - lp)
        if floor in ("grass", "sand"):                     # a rustle or crunch of grains rather than a tap
            grit = lp * (0.6 + 0.4 * rnd.random()) * math.sin(math.pi * i / n)
        else:
            grit = lp * math.exp(-90 * t)
        v = body + grit * tick
        if ring:
            v += math.sin(2 * math.pi * ring[0] * rnd.uniform(0.95, 1.05) * t) * math.exp(-ring[1] * t) * ring[2]
        out.append(v * min(1.6, heavy) * 0.9)
    if info.get("stuff") == "metal":                       # a robot's feet clank a little
        out = _mixin(out, [math.sin(2 * math.pi * 1250 * i / RATE) * math.exp(-30 * i / RATE) * 0.07
                           for i in range(int(RATE * 0.12))])
    return out


def _voice(info, rnd):
    """Cartoon gibberish in this character's own voice: the same character always sounds like itself (its seed),
    robots bleep in square waves, people murmur through vowel formants; one syllable per ~0.1 s."""
    vr = random.Random(int(info.get("voice", 0)))
    base = vr.uniform(150, 260) if info.get("robot") else vr.uniform(170, 330)
    words = max(1, int(info.get("words", 2)))
    syl = max(2, min(12, words * 2 + rnd.randint(-1, 1)))
    out = []
    for k in range(syl):
        d = rnd.uniform(0.06, 0.11)
        f = base * rnd.uniform(0.85, 1.25) * (1.15 if k == syl - 1 and info.get("ask") else 1.0)
        n = int(RATE * d)
        seg = []
        ph = 0.0
        f1, f2 = rnd.choice(VOWELS)
        y1 = y2 = 0.0
        for i in range(n):
            ph += 2 * math.pi * f / RATE
            if info.get("robot"):
                v = (1.0 if math.sin(ph) > 0 else -1.0) * 0.5
            else:
                src = 2 * ((ph / (2 * math.pi)) % 1) - 1
                y1 += 0.12 * (src - y1) * (f1 / 700)
                y2 += 0.2 * (src - y2) * (f2 / 1800)
                v = y1 * 1.2 + y2 * 0.5
            seg.append(v * math.sin(math.pi * i / n) * 0.32)
        out += seg + [0.0] * int(RATE * rnd.uniform(0.01, 0.04))
    return out


# How a contact rings for each kind of stuff: (partial ratios, decay per second, level). A knock on metal rings,
# glass chimes high, plastic is a short dull tock, organic things barely ring at all.
RING = {"metal": ((1.0, 2.76, 5.4), 7.0, 0.32), "glass": ((1.0, 2.32, 4.25), 11.0, 0.26),
        "plastic": ((1.0, 1.58), 38.0, 0.16), "organic": ((1.0,), 60.0, 0.06)}
CONTACT = {"impact", "thud", "click", "shatter"}
TONAL = {"ding", "shimmer", "rise", "fall", "zap", "buzz", "hum", "boing"}
# The video's sound style, from what it's about: digital things sound a little electronic, space airy and low,
# living things soft and warm, machines mechanical. Nothing about the style repeats a take: it only colours them.
STYLES = {
    "digital": {"words": r"\b(ai|chip|computer|code|software|data|robot|internet|quantum|processor|gpu|cpu|app|"
                         r"network|cyber|algorithm|neural|model|llm|byte|pixel|screen|phone)\b",
                "pitch": 1.06, "bright": 0.55, "crush": 0.3, "room": 0.0},
    "cosmic": {"words": r"\b(space|satellite|orbit|planet|star|rocket|moon|mars|galaxy|nasa|astronaut|sun|"
                        r"telescope|cosmic|universe|asteroid)\b",
               "pitch": 0.92, "bright": 0.38, "crush": 0.0, "room": 0.18},
    "organic": {"words": r"\b(brain|body|cell|gene|dna|plant|animal|blood|heart|virus|bacteria|food|sleep|"
                         r"muscle|bone|skin|ocean|forest|bio)\b",
                "pitch": 0.96, "bright": 0.3, "crush": 0.0, "room": 0.1},
    "mechanical": {"words": r"\b(car|engine|motor|machine|factory|gear|turbine|battery|train|plane|jet|"
                            r"bridge|steel|metal|physics|energy|power)\b",
                   "pitch": 1.0, "bright": 0.45, "crush": 0.0, "room": 0.08},
}
NEUTRAL = {"pitch": 1.0, "bright": 0.45, "crush": 0.0, "room": 0.06}
PLACE_ROOM = {"room": 0.22, "inside": 0.3, "outdoor": 0.04, "void": 0.12, "space": 0.0}
FIRST_WORD = 0.35        # seconds at the start of each sentence's first word that effects keep quiet for


def style_for(text: str) -> dict:
    """The sound style that fits a video, from its title/topic text (the best-matching family, else neutral)."""
    import re
    text = (text or "").lower()
    best, hits = None, 0
    for name, st in STYLES.items():
        n = len(re.findall(st["words"], text))
        if n > hits:
            best, hits = name, n
    return {"name": best or "neutral", **(STYLES[best] if best else NEUTRAL)}


def first_words(timeline: dict) -> list[float]:
    """When each sentence's voice starts (seconds), from the timeline: effects stay out of the first word."""
    fps = timeline.get("fps", 30) or 30
    return [float(s["audio_start"]) if s.get("audio_start") is not None else s.get("start_frame", 0) / fps
            for s in timeline.get("scenes", [])]


def _resample(x, rate):
    """Played back `rate` times faster (higher and shorter) or slower (lower and longer)."""
    if abs(rate - 1) < 1e-3 or not x:
        return list(x)
    n = max(2, int(len(x) / rate))
    out = []
    last = len(x) - 1
    for i in range(n):
        p = i * rate
        k = int(p)
        if k >= last:
            break
        f = p - k
        out.append(x[k] * (1 - f) + x[k + 1] * f)
    return out


def _lowpass(x, a):
    y, out = 0.0, []
    for v in x:
        y += a * (v - y)
        out.append(y)
    return out


def _room(x, amount, rnd):
    """A small room's echo: two feedback delays that differ every time (never the same tail twice)."""
    if amount <= 0.01:
        return x
    d1, d2 = int(RATE * rnd.uniform(0.029, 0.041)), int(RATE * rnd.uniform(0.047, 0.067))
    tail = int(RATE * (0.15 + amount * 0.8))
    y = list(x) + [0.0] * tail
    for i in range(len(y)):
        if i >= d1:
            y[i] += y[i - d1] * amount * 0.9
        if i >= d2:
            y[i] += y[i - d2] * amount * 0.6
    return y


def _ring(stuff, size, rnd):
    ratios, decay, level = RING.get(stuff, RING["plastic"])
    seconds = min(0.9, 5.0 / decay)                                # rings as long as the stuff really rings
    base = min(2400.0, max(110.0, 520.0 / max(0.08, size) ** 0.6)) * rnd.uniform(0.9, 1.12)   # small = high
    n = int(RATE * seconds)
    phases = [rnd.uniform(0, 6.28) for _ in ratios]
    return [sum(math.sin(2 * math.pi * base * r * i / RATE + ph) / (k + 1) for k, (r, ph) in enumerate(zip(ratios, phases)))
            * math.exp(-decay * i / RATE) * level for i in range(n)]


def take(kind: str, info: dict | None = None, style: dict | None = None, seed: int = 0) -> list[float]:
    """One take of a sound, made for this event: the base sound with its own texture, pitched and stretched by the
    size and speed of what makes it, ringing like the stuff it's made of, echoing like the place it's in, coloured
    by the video's style; softened (gentle attack, no harsh highs)."""
    info, style = info or {}, style or NEUTRAL
    _VARIANT[0] = seed
    rnd = random.Random(seed * 31 + 7)
    if kind == "step":
        x = _footstep(info, rnd)
    elif kind == "babble":
        x = _voice(info, rnd)
    else:
        x = SOUNDS[kind]()
    size = float(info.get("size") or 0.5)
    speed = float(info.get("speed") or 0.0)
    rate = style.get("pitch", 1.0) * rnd.uniform(0.88, 1.13) * min(1.3, max(0.7, (0.5 / max(size, 0.05)) ** 0.18))
    if kind in ("whoosh", "swish", "wind") and speed > 0:
        rate *= min(1.25, max(0.85, 0.9 + speed * 0.04))           # faster things swish higher and shorter
    x = _resample(x, rate)
    stuff = info.get("stuff")
    if stuff and kind in CONTACT:
        r = _ring(stuff, size, rnd)
        x = [a + (r[i] if i < len(r) else 0.0) for i, a in enumerate(x)] + r[len(x):]
    if style.get("crush") and kind in TONAL:                       # a light digital edge on tones
        steps = 24.0
        x = [v * (1 - style["crush"]) + round(v * steps) / steps * style["crush"] for v in x]
    place = info.get("place")
    bright = style.get("bright", 0.45) * rnd.uniform(0.85, 1.1)
    if place == "space":                                           # no air: muffled, close, no echo
        bright *= 0.45
    x = _lowpass(x, min(0.9, bright))
    x = _room(x, max(PLACE_ROOM.get(place, 0.06), style.get("room", 0.0) if place != "space" else 0.0), rnd)
    attack = int(RATE * 0.006)                                     # never a hard click at the start
    for i in range(min(attack, len(x))):
        x[i] *= i / attack
    gain = rnd.uniform(0.82, 1.0) * (0.85 if place == "space" else 1.0) * min(1.15, max(0.75, size ** 0.12))
    gain *= LEVEL.get(kind, 1.0)
    return [v * gain for v in x]


LEVEL = {"step": 0.42, "babble": 0.85, "riser": 0.7, "snore": 0.6, "whip": 0.8}   # some sit further back


def track(events: list, seconds: float, style: dict | None = None, quiet: list[float] = ()) -> bytes:
    """One mono 16-bit WAV with every sound at its time. events: (seconds, kind) or (seconds, {"kind", "stuff",
    "size", "speed", "place", "seed"}). Every event is its own take (no sound is ever played twice the same way);
    `style` colours them all for the video; inside `quiet` (each sentence's first word) they keep down so the
    word is heard."""
    total = int(seconds * RATE) + 1
    buf = array("f", bytes(4 * total))
    last = {}
    for n, (t, ev) in enumerate(sorted(events, key=lambda e: float(e[0]))):
        info = ev if isinstance(ev, dict) else {"kind": ev}
        kind = info.get("kind")
        if kind not in SOUNDS or float(t) - last.get(kind, -9.0) < (0.07 if kind == "step" else 0.12):
            continue
        last[kind] = float(t)
        seed = int(info.get("seed", 0)) * 101 + n * 7 + int(float(t) * 1000)
        samples = take(kind, info, style, seed)
        duck = 1.0
        for w in quiet:
            if w - 0.12 <= t <= w + FIRST_WORD:
                duck = 0.35
                break
        start = int(float(t) * RATE)
        for i, v in enumerate(samples):
            j = start + i
            if j >= total:
                break
            buf[j] += v * duck
    pcm = array("h", (max(-32767, min(32767, int(v * 32767 * 0.9))) for v in buf))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return out.getvalue()
