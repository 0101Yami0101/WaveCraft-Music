"""
Sound effects, synthesized in code (nothing downloaded): pop, whoosh, impact,
ding, buzz. `cues` reads the reel's beats and times a sound to each visible
event (something appearing, a big camera move, a slam or stamp...);
`track` renders them into one quiet WAV that mix.py lays under the voice.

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
        out.append(lp * math.sin(math.pi * t) ** 1.5 * 1.6)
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
        out.append(body * 0.9 + crack * 0.35)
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


SOUNDS = {"pop": _pop, "whoosh": _whoosh, "impact": _impact, "ding": _ding, "buzz": _buzz}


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
        prev = st
    out.sort()
    kept, last = [], {}
    for t, kind in out:                          # never stack the same sound within 0.1 s
        if t - last.get(kind, -1) >= 0.1:
            kept.append((round(t, 3), kind))
            last[kind] = t
    return kept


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
