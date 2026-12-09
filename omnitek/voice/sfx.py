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
    rnd = random.Random(7)
    n = int(RATE * 0.5)
    out, lp = [], 0.0
    for i in range(n):
        t = i / n
        cutoff = 0.02 + 0.25 * math.sin(math.pi * t)          # opens then closes
        lp += cutoff * (rnd.uniform(-1, 1) - lp)
        out.append(lp * math.sin(math.pi * t) ** 1.5 * 1.45)        # peaks just under full scale
    return out


def _impact():
    rnd = random.Random(3)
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
    rnd = random.Random(seed)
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
    rnd = random.Random(5)
    n = int(RATE * 0.25)
    out, phase = [], 0.0
    for i in range(n):
        f = 120 - 70 * (i / n)
        phase += 2 * math.pi * f / RATE
        out.append(math.sin(phase) * (1 - i / n) ** 4 * 0.75 + rnd.uniform(-1, 1) * max(0.0, 1 - i / (RATE * 0.02)) * 0.2)
    return out


def _shatter():                                 # glass-y pieces: a crack, then bright bits falling
    rnd = random.Random(9)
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
    rnd = random.Random(17)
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


def track(events: list[tuple[float, str]], seconds: float) -> bytes:
    """One mono 16-bit WAV with every sound at its time."""
    total = int(seconds * RATE) + 1
    buf = array("f", bytes(4 * total))
    cache = {}
    for t, kind in events:
        if kind not in SOUNDS:
            continue
        samples = cache.setdefault(kind, SOUNDS[kind]())
        start = int(t * RATE)
        for i, v in enumerate(samples):
            j = start + i
            if j >= total:
                break
            buf[j] += v
    pcm = array("h", (max(-32767, min(32767, int(v * 32767 * 0.9))) for v in buf))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return out.getvalue()
