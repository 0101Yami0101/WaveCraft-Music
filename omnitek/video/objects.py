"""
Objects drawn on the fly: whatever a script needs (a stolen-data bag, a quantum computer, a browser window) is drawn
as an SVG in the channel's style when the library doesn't have it yet, checked, and kept for every later video.

Owner, 2026-12-05: the stage used whatever premade icon was closest ("stolen data" became a shopping cart), and
asked for "svgs on the fly with quality checks" instead of relying on presets. So, for every thing a script names:
  1. the library (on the Volume) has it -> reuse it;
  2. else Gemini draws it, following STYLE and two hand-drawn examples;
  3. the code cleans the drawing (only plain shapes survive: no scripts, links, text or outside files);
  4. it's rendered and Gemini LOOKS at the picture: does it clearly show the thing, in our flat cartoon style, with
     nothing broken? Below PASS it's redrawn with that feedback (up to TRIES times);
  5. a drawing that passes goes into the library; one that never passes falls back to the closest icon.
Drawing and checking run on the free Gemini key. Nothing here runs code from the model: SVG is data, and only
whitelisted elements and attributes are kept.
"""
import json
import re
import xml.etree.ElementTree as ET

LIB = "objects"                     # store folder: objects/<slug>.svg + objects/<slug>.json
TRIES = 4
KEEP_MIN = 1                        # a drawing that never passes is still used (any real drawing beats an icon:
                                    # owner, 2026-12-10 "Don't use icons ... Icons ugly")
PASS = 7                            # the picture check's score (1-10) a drawing needs
MAX_BYTES = 30_000
MAX_ELEMENTS = 140
DRAW_BUDGET = 150                   # seconds one drawing may take (Gemini's retries included)
STEP_BUDGET = 12 * 60               # the whole object step; what isn't drawn by then uses its fallback icon
DRAW_CHUNK = 5                      # drawings asked for in one call
SHEET_CELLS = 8                     # drawings on one check sheet (4 x 2 cells)
MAX_NEW = 16                        # new drawings per video (one check sheet: 4 x 2 cells)

PALETTE = {"cyan": "#00e8f5", "amber": "#ffbe3d", "coral": "#ff7a8a", "violet": "#9b8cff", "blue": "#5aa9ff",
           "green": "#2ee6a6", "red": "#ff4d6d", "gold": "#ffd166", "white": "#f3f8ff", "silver": "#b9c2d3",
           "slate": "#3a4258", "dark": "#1b2130", "skin": "#f1c49e", "brown": "#a8743f"}

STYLE = f"""HOUSE STYLE (every object on the channel looks like this):
- Flat cartoon illustration, like a modern animated explainer: bold simple shapes, rounded corners, friendly.
- viewBox "0 0 200 200"; the object centred and filling about 80% of it; transparent background (no backdrop rect).
- Colours from this palette only: {", ".join(f"{k} {v}" for k, v in PALETTE.items())}. 2-4 main colours.
- Each main shape: its base colour, a slightly darker shade along the bottom or one side (depth), and one soft
  light highlight (white at 20-35% opacity) near the top-left.
- A dark outline ({PALETTE["dark"]}, stroke-width 5, round joins) around the main silhouette and key parts.
- Readable at small size: one clear silhouette, a few telling details, no clutter, no tiny lines.
- NO words, letters or numbers. A simple symbol that IS the object's identity may be drawn as shapes (the
  bitcoin "B" with two strokes, a dollar sign, an @, a check mark, a power symbol). No filters, masks, images, scripts, styles, fonts or links.
- MOVING PARTS: if the object has a part that can move, wrap just that part in a group with one of these ids so it
  can be animated: <g id="lid"> (also top, cap, hatch: swings open), <g id="door"> (cover, flap), <g id="screen">
  (light, window, glow: lights up), <g id="wheel-1">, <g id="wheel-2">... (fan, propeller, gear: spins): ONE group
  per wheel, holding just that wheel (tyre, hub, spokes) centred on its own axle, never the body. Only for parts
  the object really has.
- Only these elements: svg, g, path, rect, circle, ellipse, polygon, polyline, line, defs, linearGradient,
  radialGradient, stop. At most 80 shapes."""

EXAMPLES = {
    "padlock": """<svg viewBox="0 0 200 200"><path d="M62 92 V66 a38 38 0 0 1 76 0 V92" fill="none" stroke="#1b2130" stroke-width="22" stroke-linecap="round"/><path d="M62 92 V66 a38 38 0 0 1 76 0 V92" fill="none" stroke="#b9c2d3" stroke-width="12" stroke-linecap="round"/><rect x="42" y="88" width="116" height="92" rx="20" fill="#ffbe3d" stroke="#1b2130" stroke-width="5"/><rect x="42" y="150" width="116" height="30" rx="14" fill="#d99a1f"/><rect x="54" y="98" width="60" height="16" rx="8" fill="#ffffff" opacity="0.3"/><circle cx="100" cy="128" r="13" fill="#1b2130"/><rect x="94" y="132" width="12" height="26" rx="5" fill="#1b2130"/></svg>""",
    "money bag": """<svg viewBox="0 0 200 200"><path d="M76 52 L66 30 Q100 18 134 30 L124 52 Z" fill="#a8743f" stroke="#1b2130" stroke-width="5" stroke-linejoin="round"/><path d="M76 52 Q24 96 34 146 Q44 186 100 186 Q156 186 166 146 Q176 96 124 52 Z" fill="#c98b4f" stroke="#1b2130" stroke-width="5" stroke-linejoin="round"/><path d="M44 150 Q60 180 100 180 Q140 180 156 150 Q140 168 100 168 Q60 168 44 150 Z" fill="#a8743f"/><rect x="70" y="50" width="60" height="12" rx="6" fill="#ffd166" stroke="#1b2130" stroke-width="4"/><ellipse cx="78" cy="96" rx="16" ry="26" fill="#ffffff" opacity="0.28"/><circle cx="104" cy="124" r="24" fill="#ffd166" stroke="#1b2130" stroke-width="5"/><circle cx="104" cy="124" r="13" fill="none" stroke="#d99a1f" stroke-width="5"/></svg>""",
}

SCENE_STYLE = f"""HOUSE STYLE FOR SCENES (the backdrop behind the characters):
- A flat cartoon PLACE, like the set of a modern animated explainer. No characters, no words, letters or numbers.
- viewBox "0 0 1920 1080", filled edge to edge (start with a full-size background rect).
- Mid-tone, not dark: walls and floor in calm mid blues/greys (#3b5578, #4a6488, #2f405e), the furniture of the
  place in softened palette colours, plus 3-5 glowing lights (lamps, screens, windows, signs) in palette colours.
  Lower contrast than the characters, no big white areas.
- Phones show only the MIDDLE THIRD (x 640 to 1280, full height), so the place must be recognisable INSIDE that
  band: put its telling features there, above and beside where the characters stand (in the upper part y 80-560
  and at the band's sides). Keep the very centre (x 760-1160, y 600-980) calm for the characters. Beyond the band,
  continue the place.
- GROUND ONLY WHERE THE PLACE HAS ONE. Rooms, streets, fields, stations: a floor or ground line around y 840, made
  of the real material (floorboards, tiles, grass, tarmac, rails). OPEN places have NO floor, NO horizontal band and
  NO horizon line across the middle: space and orbit (deep gradient, stars of a few sizes, a planet's curved edge or
  a distant moon), the sky (gradient, layered clouds), underwater (light rays, bubbles, seabed only at the very
  bottom), inside a machine or a computer (its parts all around).
- Every big shape must be a recognisable PART of the place (a hill with grass and a path, a bridge with railings,
  a building with windows). Never a plain abstract triangle, band, block or blob standing in for something.
- Big simple shapes, soft depth (back things darker and smaller), at most 150 shapes, no tiny details.
- Only these elements: svg, g, path, rect, circle, ellipse, polygon, polyline, line, defs, linearGradient,
  radialGradient, stop. No filters, masks, images, scripts, styles, fonts or links."""

SCENE_EXAMPLES = {
    "a simple office (its telling features INSIDE the phone band x 640-1280)": """<svg viewBox="0 0 1920 1080"><rect width="1920" height="1080" fill="#26324a"/><rect y="840" width="1920" height="240" fill="#1d2638"/><rect y="830" width="1920" height="14" fill="#33415e"/><rect x="180" y="250" width="300" height="220" rx="12" fill="#2c3a55"/><rect x="1440" y="200" width="280" height="420" rx="10" fill="#2a3752"/><rect x="660" y="170" width="260" height="300" rx="10" fill="#30405e"/><rect x="678" y="188" width="224" height="264" fill="#3b5578"/><path d="M678 452 V380 H720 V340 H760 V400 H800 V320 H840 V390 H902 V452Z" fill="#33496a"/><line x1="790" y1="188" x2="790" y2="452" stroke="#30405e" stroke-width="10"/><rect x="1030" y="230" width="230" height="16" rx="6" fill="#3b5578"/><rect x="1050" y="186" width="30" height="44" fill="#4a6488"/><rect x="1090" y="198" width="24" height="32" fill="#3f8a6a"/><rect x="1180" y="184" width="50" height="46" rx="6" fill="#4a6488"/><rect x="1030" y="330" width="230" height="16" rx="6" fill="#3b5578"/><rect x="1060" y="290" width="70" height="40" rx="6" fill="#ffbe3d" opacity="0.55"/><circle cx="1145" cy="450" r="44" fill="#30405e" stroke="#4a6488" stroke-width="8"/><line x1="1145" y1="450" x2="1145" y2="420" stroke="#ffd166" stroke-width="6"/><rect x="600" y="640" width="150" height="200" rx="10" fill="#2f3d59"/><rect x="612" y="556" width="126" height="78" rx="8" fill="#5ad8ff" opacity="0.28"/><rect x="1190" y="700" width="60" height="140" rx="10" fill="#2f3d59"/><ellipse cx="1220" cy="680" rx="60" ry="45" fill="#3f8a6a"/><circle cx="960" cy="120" r="90" fill="#ffd166" opacity="0.08"/></svg>""",
    "orbit above the earth (an OPEN place: no floor)": """<svg viewBox="0 0 1920 1080"><defs><linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0d1630"/><stop offset="1" stop-color="#1c2c52"/></linearGradient><radialGradient id="air" cx="0.5" cy="1" r="0.7"><stop offset="0.78" stop-color="#5ad8ff" stop-opacity="0"/><stop offset="0.86" stop-color="#5ad8ff" stop-opacity="0.35"/><stop offset="1" stop-color="#5ad8ff" stop-opacity="0"/></radialGradient></defs><rect width="1920" height="1080" fill="url(#sky)"/><circle cx="700" cy="140" r="3" fill="#ffffff" opacity="0.7"/><circle cx="1180" cy="260" r="4" fill="#ffffff" opacity="0.6"/><circle cx="880" cy="420" r="2" fill="#ffffff" opacity="0.5"/><circle cx="1240" cy="520" r="3" fill="#ffffff" opacity="0.5"/><circle cx="300" cy="300" r="3" fill="#ffffff" opacity="0.6"/><circle cx="1600" cy="180" r="2" fill="#ffffff" opacity="0.6"/><circle cx="1050" cy="110" r="46" fill="#c9cfdc" opacity="0.35"/><circle cx="960" cy="2400" r="1560" fill="url(#air)"/><circle cx="960" cy="2420" r="1500" fill="#2f6aa8"/><path d="M560 960 Q700 900 860 940 Q980 970 1080 930 Q1200 890 1360 950 L1360 1080 L560 1080Z" fill="#3f8a6a" opacity="0.8"/><path d="M700 1010 Q820 985 960 1000 Q1100 1015 1220 990" stroke="#ffffff" stroke-width="18" stroke-linecap="round" fill="none" opacity="0.35"/></svg>""",
}

# Per kind: library folder, the drawing box, size limits, style brief and examples.
KINDS = {
    "object": {"lib": "objects", "box": "0 0 200 200", "bytes": 30_000, "elements": 140, "style": STYLE, "cells": 8,
               "examples": EXAMPLES, "what": "object"},
    "scene": {"lib": "scenes", "box": "0 0 1920 1080", "bytes": 60_000, "elements": 260, "style": SCENE_STYLE, "cells": 4,
              "examples": SCENE_EXAMPLES, "what": "scene"},
}


_SCHEMA = {"type": "OBJECT", "properties": {"plan": {"type": "STRING"}, "svg": {"type": "STRING"}},
           "required": ["plan", "svg"]}
_REVIEW_SCHEMA = {"type": "OBJECT", "properties": {"items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"}, "score": {"type": "INTEGER"}, "shows_it": {"type": "BOOLEAN"},
    "problem": {"type": "STRING"}, "parts_ok": {"type": "BOOLEAN"}}, "required": ["n", "score", "shows_it", "problem"]}}},
    "required": ["items"]}

TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line", "defs", "linearGradient",
        "radialGradient", "stop"}
ATTRS = {"d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "fx", "fy", "width", "height", "points",
         "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "opacity",
         "fill-opacity", "stroke-opacity", "fill-rule", "transform", "id", "offset", "stop-color", "stop-opacity",
         "gradientUnits", "gradientTransform", "viewBox"}
_SAFE_VALUE = re.compile(r"^[\w\s#.,%()+\-/]*$")


PARTS_CHECK = (" A cell may also have a small dashed inset in its corner: the same object with its moving parts moved"
               " (wheels turned, lids and doors opened). Every part there must still sit where it belongs on the object"
               " (wheels on their axles, a lid hinged on its box). Set parts_ok false if any part floats off, swings"
               " away from the object or makes it look broken (true when fine or when there is no inset); judge the"
               " score on the main drawing only.")
SCENE_CHECK = (" For a scene, judge the tall PHONE panel beside it: that is all a viewer sees. Does the phone view"
               " read as that PLACE on its own? Is it muted enough to sit behind characters, with a calm centre for"
               " them? Low score if the phone view is mostly empty or one plain shape, if an open place (space,"
               " sky, underwater) has a floor band or a flat strip across it, or if a big shape is an abstract"
               " block, triangle or band instead of a real part of the place.")


class Unsafe(ValueError):
    """A drawing that can't be cleaned into plain shapes."""


def slug(concept: str) -> str:
    words = re.findall(r"[a-z0-9]+", str(concept or "").lower())[:5]
    return "-".join(words)[:60] or "thing"


def sanitize(svg: str, name: str, kind: str = "object") -> str:
    """Only whitelisted shapes and attributes survive; ids get the object's name as a prefix (so two drawings on
    one stage can't clash) and url() may only point at them. Raises Unsafe when nothing usable is left."""
    from intake.text import parse_xml

    text = str(svg or "").strip()
    text = re.sub(r"^```(?:svg|xml)?|```$", "", text).strip()
    text = text[:text.rfind("</svg>") + 6] if "</svg>" in text else text      # chatter after the drawing
    text = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)   # stray ampersands
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    if not text.startswith("<svg") or len(text) > KINDS[kind]["bytes"]:
        raise Unsafe("not an svg, or too big")
    try:
        root = parse_xml(text)
    except Exception as exc:
        raise Unsafe(f"unreadable svg ({type(exc).__name__})")
    prefix = re.sub(r"[^a-z0-9]", "", name.lower())[:20] or "o"
    count = 0

    def tag(el):
        return el.tag.split("}")[-1] if isinstance(el.tag, str) else ""

    def clean(el):
        nonlocal count
        count += 1
        if count > KINDS[kind]["elements"]:
            raise Unsafe("too many shapes")
        for k in list(el.attrib):
            local = k.split("}")[-1]
            v = el.attrib.pop(k)
            if local not in ATTRS or not _SAFE_VALUE.match(v) or "javascript" in v.lower():
                continue
            if "url(" in v:
                v = re.sub(r"url\(\s*#([\w-]+)\s*\)", lambda m: f"url(#{prefix}-{m.group(1)})", v)
                if re.search(r"url\((?!#)", v):
                    continue
            if local == "id":
                v = f"{prefix}-{v}"
            el.set(local, v)
        el.tag = tag(el)
        for child in list(el):
            if tag(child) not in TAGS:
                el.remove(child)
            else:
                clean(child)
        el.text = el.tail = None

    if tag(root) != "svg":
        raise Unsafe("root isn't svg")
    clean(root)
    if count < 3:
        raise Unsafe("almost empty")
    root.attrib = {k: v for k, v in root.attrib.items() if k not in ("width", "height", "x", "y", "transform")}
    try:
        mark_parts(root, KINDS[kind]["box"])
    except Exception:                                    # odd geometry: the parts just stay still
        pass
    root.set("viewBox", KINDS[kind]["box"])
    root.set("xmlns", "http://www.w3.org/2000/svg")
    return ET.tostring(root, encoding="unicode")


# ---------------------------------------------------------------- moving parts move like the real thing
# (owner, 2026-12-08: a train's wheels, drawn in one <g id="wheels">, all orbited one point and swung off the train;
# "make sure no video has this kind of bug, not only trains but any object"). Every named moving part is measured
# here and handed to the renderer (render/src/reel/heroes.tsx withParts) with its own pivot:
#   spinning parts (wheels, fans, propellers, gears...): one group per wheel, data-spin="cx cy", turning round its
#     own axle; pieces spanning several wheels (an axle bar, a track) stay still;
#   hinged parts (lids, doors, hatches, flaps...): one group per separate piece, data-hinge="lid|door l|r hx hy",
#     swinging on its own outer edge (double doors open both ways).
# A "part" as big as the whole drawing is the body, not a part: it stays still. The review sheet shows every drawing
# with its parts moved too, so a part that comes off looking wrong is caught and redrawn.
SPIN_WORDS = ("wheel", "tyre", "tire", "fan", "blade", "propeller", "prop", "rotor", "gear", "cog", "sprocket",
              "turbine", "impeller", "spinner", "roller", "pulley", "reel", "drum", "disc", "disk", "spool")
HINGE_WORDS = {"lid": ("lid", "top", "cap", "hatch"), "door": ("door", "cover", "flap", "gate", "shutter", "panel-door")}
MAX_SPIN = 0.6           # a piece covering (this share of the width)² of the drawing is the body: nothing moves
MAX_HINGE = 0.92
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_PATH_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}
_SHAPES = ("g", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line")


def _word_in(part_id: str, words) -> bool:
    """Whether an id ("train-front-wheels", "fan2", "wheel_rear") names one of these parts."""
    bits = re.split(r"[-_\s]+|(?<=[a-z])(?=\d)", part_id.lower())
    return any(b.rstrip("s") in words or b in words for b in bits if b)


def part_kind(part_id: str) -> str | None:
    if _word_in(part_id, SPIN_WORDS):
        return "spin"
    for kind, words in HINGE_WORDS.items():
        if _word_in(part_id, words):
            return kind
    return None


def _mul(m, n):
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def _matrix(transform: str | None):
    """An SVG transform attribute as an affine matrix (a, b, c, d, e, f); skews are ignored."""
    import math
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in re.findall(r"(matrix|translate|scale|rotate)\s*\(([^)]*)\)", transform or ""):
        v = [float(x) for x in re.findall(_NUM, args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0] if v else 0, v[1] if len(v) > 1 else 0)
        elif name == "scale":
            sx = v[0] if v else 1
            t = (sx, 0, 0, v[1] if len(v) > 1 else sx, 0, 0)
        elif name == "rotate":
            a = math.radians(v[0] if v else 0)
            t = (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)
            if len(v) >= 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        else:
            continue
        m = _mul(m, t)
    return m


def _arc_points(x1, y1, rx, ry, phi, large, sweep, x2, y2, steps=12) -> list:
    """Points along an SVG elliptical arc (endpoint form -> centre form, SVG spec F.6.5)."""
    import math
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry or (x1 == x2 and y1 == y2):
        return [(x2, y2)]
    p = math.radians(phi)
    cp, sp = math.cos(p), math.sin(p)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    k = math.sqrt(max(0.0, num / den)) if den else 0.0
    if bool(large) == bool(sweep):
        k = -k
    cxp, cyp = k * rx * y1p / ry, -k * ry * x1p / rx
    cx, cy = cp * cxp - sp * cyp + (x1 + x2) / 2, sp * cxp + cp * cyp + (y1 + y2) / 2

    def angle(ux, uy, vx, vy):
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    t1 = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    out = []
    for i in range(1, steps + 1):
        t = t1 + dt * i / steps
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        out.append((cp * ex - sp * ey + cx, sp * ex + cp * ey + cy))
    return out


def _path_points(d: str) -> list:
    """The points a path passes through or bends towards (enough for its bounding box)."""
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + _NUM, d or "")
    pts, x, y, sx, sy, cmd, i = [], 0.0, 0.0, 0.0, 0.0, None, 0
    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                x, y = sx, sy
                continue
        if cmd is None or cmd in "Zz":
            break
        n = _PATH_ARGS[cmd.upper()]
        args = toks[i:i + n]
        if len(args) < n or any(a.isalpha() for a in args):
            break
        v = [float(a) for a in args]
        i += n
        rel, up = cmd.islower(), cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if up == "H":
            x = v[0] + ox
        elif up == "V":
            y = v[0] + oy
        elif up == "A":
            nx, ny = v[5] + ox, v[6] + oy
            pts.extend(_arc_points(x, y, v[0], v[1], v[2], v[3], v[4], nx, ny))
            x, y = nx, ny
        else:
            for k in range(0, n - 2, 2):
                pts.append((v[k] + ox, v[k + 1] + oy))
            x, y = v[n - 2] + ox, v[n - 1] + oy
        if up == "M":
            sx, sy = x, y
            cmd = "l" if rel else "L"                    # more pairs after a moveto are lines
        pts.append((x, y))
    return pts


def _f(v, default=0.0) -> float:
    try:
        return float(re.match(_NUM, str(v).strip()).group(0))
    except Exception:
        return default


def _points(el) -> list:
    """An element's outline points in its parent's coordinates (its own transform applied)."""
    t, g = el.tag, el.get
    if t == "circle":
        cx, cy, r = _f(g("cx")), _f(g("cy")), _f(g("r"))
        pts = [(cx - r, cy - r), (cx + r, cy + r), (cx - r, cy + r), (cx + r, cy - r)]
    elif t == "ellipse":
        cx, cy, rx, ry = _f(g("cx")), _f(g("cy")), _f(g("rx")), _f(g("ry"))
        pts = [(cx - rx, cy - ry), (cx + rx, cy + ry), (cx - rx, cy + ry), (cx + rx, cy - ry)]
    elif t == "rect":
        x, y, w, h = _f(g("x")), _f(g("y")), _f(g("width")), _f(g("height"))
        pts = [(x, y), (x + w, y + h), (x, y + h), (x + w, y)]
    elif t == "line":
        pts = [(_f(g("x1")), _f(g("y1"))), (_f(g("x2")), _f(g("y2")))]
    elif t in ("polygon", "polyline"):
        v = [float(n) for n in re.findall(_NUM, g("points") or "")]
        pts = list(zip(v[0::2], v[1::2]))
    elif t == "path":
        pts = _path_points(g("d"))
    elif t == "g":
        pts = [p for child in el for p in _points(child)]
    else:
        pts = []
    if pts and g("transform"):
        m = _matrix(g("transform"))
        pts = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in pts]
    return pts


def _box(pts):
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _size(b):
    return max(b[2] - b[0], b[3] - b[1])


def _bodylike(b, width: float, share: float) -> bool:
    """A piece covering as much as the object's body (by area: a long thin axle or track is not a body)."""
    return (b[2] - b[0]) * (b[3] - b[1]) > (width * share) ** 2


def _centre(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _inside(pt, b, slack=0.0):
    return b[0] - slack <= pt[0] <= b[2] + slack and b[1] - slack <= pt[1] <= b[3] + slack


def _touch(a, b, slack):
    return a[0] - slack <= b[2] and b[0] - slack <= a[2] and a[1] - slack <= b[3] and b[1] - slack <= a[3]


def _pieces(g):
    """The drawable children of a part group, through plain wrapper groups, with their bounding boxes."""
    while len(g) == 1 and g[0].tag == "g" and not g[0].get("transform"):
        g = g[0]
    kids = [(k, _box(_points(k))) for k in g if k.tag in _SHAPES]
    return g, [(k, b) for k, b in kids if b]


def _regroup(g, owner: dict, attrs: dict) -> int:
    """Move each owned child of g into a new group per owner key (attrs[key] = its attributes), in drawing order."""
    groups, order = {}, []
    for k in list(g):
        n = owner.get(id(k))
        if n is None:
            order.append(k)
            continue
        if n not in groups:
            groups[n] = ET.Element("g", attrs[n])
            order.append(groups[n])
        groups[n].append(k)
    for k in list(g):
        g.remove(k)
    for k in order:
        g.append(k)
    return len(groups)


def _clusters(kids, slack=2.0) -> list:
    """Pieces grouped by touching: [{"items": [elements], "box": bbox}], e.g. the two doors of a cupboard."""
    clusters = []
    for k, b in kids:
        merged = {"items": [k], "box": b}
        for c in [c for c in clusters if _touch(c["box"], b, slack)]:
            clusters.remove(c)
            merged["items"] += c["items"]
            cb, mb = c["box"], merged["box"]
            merged["box"] = (min(cb[0], mb[0]), min(cb[1], mb[1]), max(cb[2], mb[2]), max(cb[3], mb[3]))
        clusters.append(merged)
    return clusters


def _round_centre(el, b):
    """The centre of a piece that is truly round (a circle, an ellipse, a path made of arcs, or a group whose
    outline is one of those), else None. Only these anchor a wheel: a blade that merely fits in a square box
    must not become an axle (owner, 2026-12-08: a fan's blades swung round the wrong point)."""
    square = 0.8 <= (b[2] - b[0]) / max(1e-6, b[3] - b[1]) <= 1.25
    if el.tag in ("circle", "ellipse"):
        return _centre(b) if square else None
    if el.tag == "path" and square and re.search(r"[Aa]", el.get("d") or ""):
        return _centre(b)
    if el.tag == "g" and not el.get("transform"):
        rings = [(c, _box(_points(c))) for c in el.iter() if c.tag in ("circle", "ellipse") and c is not el]
        rings = [(c, rb) for c, rb in rings if rb and _size(rb) >= _size(b) * 0.85]
        if rings:
            return _centre(rings[0][1])
    return None


def _shared_point(kids):
    """The point several pieces start from (fan or propeller blades drawn out of their hub), else None."""
    starts = []
    for k, _ in kids:
        m = re.match(r"\s*[Mm]\s*(" + _NUM + r")[\s,]*(" + _NUM + ")", k.get("d") or "") if k.tag == "path" else None
        if m:
            starts.append((float(m.group(1)), float(m.group(2))))
    for x, y in starts:
        if sum(1 for a, b in starts if abs(a - x) <= 3 and abs(b - y) <= 3) >= 2:
            return x, y
    return None


def _spin(g, width: float) -> int:
    g, kids = _pieces(g)
    if not kids or any(_bodylike(b, width, MAX_SPIN) for _, b in kids):
        return 0                                         # it holds the body: wrongly named, so nothing in it moves
    owner, attrs = {}, {}
    # wheels: truly round pieces, biggest first; a round piece inside another (a hub in a tyre) is the same wheel
    rounds = sorted(((k, b, _round_centre(k, b)) for k, b in kids), key=lambda r: -_size(r[1]))
    wheels = []
    for k, b, c in rounds:
        if c and not any(_inside(c, wb) for _, wb, _ in wheels):
            wheels.append((k, b, c))
    if wheels:
        for n, (_, _, c) in enumerate(wheels):
            attrs[n] = {"data-spin": "%.1f %.1f" % c}
        hub = _shared_point(kids)
        for k, b in kids:
            mine = [n for n, (w, _, _) in enumerate(wheels) if w is k]
            homes = [n for n, (_, wb, _) in enumerate(wheels) if _inside(_centre(b), wb, _size(wb) * 0.1)]
            if mine:
                owner[id(k)] = mine[0]
            elif len(homes) == 1 and _size(b) <= _size(wheels[homes[0]][1]) * 1.2:
                owner[id(k)] = homes[0]                  # a spoke or a hub cap inside its tyre
            elif len(wheels) == 1 and (_touch(b, wheels[0][1], 1) or hub):
                owner[id(k)] = 0                         # a blade growing out of the one hub
            # else: spans several wheels (an axle, a track) or sits elsewhere: stays still
        if len(wheels) == 1 and hub and _inside(hub, wheels[0][1]):
            attrs[0] = {"data-spin": "%.1f %.1f" % hub}
    else:                                                # nothing round: a propeller or gear drawn as paths
        hub = _shared_point(kids)
        groups = [{"items": [k for k, _ in kids], "box": _box([p for _, b in kids for p in (b[:2], b[2:])])}] \
            if hub else _clusters(kids)
        for n, c in enumerate(groups):
            b = c["box"]
            square = 0.7 <= (b[2] - b[0]) / max(1e-6, b[3] - b[1]) <= 1.43
            if not hub and not square:
                continue                                 # not round, no hub: turning it would look wrong
            attrs[n] = {"data-spin": "%.1f %.1f" % (hub or _centre(b))}
            for k in c["items"]:
                owner[id(k)] = n
    return _regroup(g, owner, attrs)


def _hinge(g, kind: str, width: float, middle_x: float) -> int:
    g, kids = _pieces(g)
    if not kids or any(_bodylike(b, width, MAX_HINGE) for _, b in kids):
        return 0                                         # it holds the body: wrongly named, so nothing in it moves
    clusters = _clusters(kids)              # separate pieces (two doors of a cupboard) each swing on their own
    allbox = _box([p for c in clusters for p in (c["box"][:2], c["box"][2:])])
    split_x = _centre(allbox)[0] if len(clusters) > 1 else middle_x
    owner, attrs = {}, {}
    for n, c in enumerate(clusters):
        b = c["box"]
        if _bodylike(b, width, MAX_HINGE):
            continue                                     # as big as the whole thing: the body, not a lid
        side = "r" if _centre(b)[0] > split_x + width * 0.04 else "l"
        hx = b[2] if side == "r" else b[0]
        hy = b[3] if kind == "lid" else _centre(b)[1]
        attrs[n] = {"data-hinge": f"{kind} {side} {hx:.1f} {hy:.1f}"}
        for k in c["items"]:
            owner[id(k)] = n
    return _regroup(g, owner, attrs)


def still_parts(svg: str) -> str:
    """The drawing with its moving parts frozen (the marks removed; the shapes stay exactly where they are)."""
    return re.sub(r'\s(?:data-spin|data-hinge)="[^"]*"', "", svg)


def mark_parts(root, box: str = "0 0 200 200") -> int:
    """Measure every named moving part and mark its pivot (see above). Returns how many parts were marked."""
    v = [float(n) for n in re.findall(_NUM, box)] or [0, 0, 200, 200]
    width, middle_x = v[2], v[0] + v[2] / 2
    made, done = 0, set()
    for g in [el for el in root.iter("g") if part_kind(el.get("id", ""))]:
        if id(g) in done:                                # inside a part already marked: it would move twice
            continue
        done.update(id(e) for e in g.iter())
        kind = part_kind(g.get("id", ""))
        made += _spin(g, width) if kind == "spin" else _hinge(g, kind, width, middle_x)
    return made


_MANY_SCHEMA = {"type": "OBJECT", "properties": {"items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"}, "plan": {"type": "STRING"}, "svg": {"type": "STRING"}},
    "required": ["n", "plan", "svg"]}}}, "required": ["items"]}


def draw_many(concepts: list[str], chat_json, feedback: dict | None = None, kind: str = "object") -> dict[str, str]:
    """Gemini's drawings of several objects in ONE call (owner, 2026-12-06: fewer, bigger Gemini calls; the free
    tier counts requests, not size) -> {concept: raw svg} (sanitize() each). A redraw passes the check's feedback."""
    feedback = feedback or {}
    k = KINDS[kind]
    examples = "\n\n".join(f"EXAMPLE, {name}:\n{svg}" for name, svg in k["examples"].items())
    listing = "\n".join(f"{n}. {c}" + (f"  (THE LAST DRAWING WAS REJECTED: {feedback[c]}. Fix that.)" if feedback.get(c) else "")
                         for n, c in enumerate(concepts, 1))
    reply = chat_json(f"""Draw each of these {k["what"]}s as its own SVG for a tech explainer video. Each must be
instantly recognisable on a phone screen from its shapes alone (no text).

{listing}

For EACH one, FIRST PLAN IT ("plan", 2-3 sentences): what does it look like in photos, logos or pop culture? Pick
its most ICONIC look. An abstract idea becomes the concrete object most people would picture for it (a container,
tool, machine or symbol that stands for it), and something invisible gets the visual cue cartoons use for it.
Name the silhouette and the 2-3 details that make it unmistakable, and where they go in the drawing.
THEN draw exactly that. Every drawing is complete on its own.

{k["style"]}

{examples}

Return ONLY JSON: {{"items": [{{"n": 1, "plan": "...", "svg": "<svg ...>...</svg>"}}]}}""",
                      temperature=0.6, schema=_MANY_SCHEMA, budget=DRAW_BUDGET + 30 * len(concepts))
    out = {}
    for item in (reply or {}).get("items", []):
        try:
            n = int(item["n"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= n <= len(concepts) and item.get("svg"):
            out[concepts[n - 1]] = str(item["svg"])
    return out


def draw(concept: str, chat_json, feedback: str = "") -> str:
    """One object's drawing (raw; sanitize() it)."""
    return draw_many([concept], chat_json, {concept: feedback}).get(concept, "")


def review(concepts: list[str], sheet_png: bytes, see_json, kind: str = "object") -> dict[int, dict]:
    """Gemini looks at the rendered drawings (one numbered cell each) -> {cell number: {score, shows_it, problem}}."""
    listing = "\n".join(f"{n}. should show: {c}" for n, c in enumerate(concepts, 1))
    reply = see_json(f"""This sheet shows {len(concepts)} drawings in numbered cells, for a cartoon tech explainer.
For each one: does it CLEARLY show what it should, at a glance, without any text? Is it a clean flat cartoon
drawing (bold shapes, no broken, stray or overlapping-wrong parts, nothing cut off)?{SCENE_CHECK if kind == "scene" else ""}{PARTS_CHECK if kind == "object" else ""} Score 1-10
(7 = good enough to put in a video), and name the main problem in a few words ("" if none).

{listing}

Return ONLY JSON: {{"items": [{{"n": 1, "score": 8, "shows_it": true, "problem": "", "parts_ok": true}}]}}""",
                     [("image/png", sheet_png)], schema=_REVIEW_SCHEMA)
    out = {}
    for item in (reply or {}).get("items", []):
        try:
            out[int(item["n"])] = {"score": int(item.get("score", 0)), "shows_it": bool(item.get("shows_it")),
                                   "problem": str(item.get("problem", ""))[:200],
                                   "parts_ok": item.get("parts_ok") is not False}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def concept_for(action: dict) -> str:
    """What an action's thing should be drawn as: its "thing"; for a plain item added without one ("kind" icon) or a
    send without one, its label or id (owner, 2026-12-10: no icons, every item is drawn)."""
    if action.get("thing"):
        return " ".join(str(action["thing"]).split())[:60]
    if "add" in action and action.get("kind", "icon") == "icon":
        return " ".join(str(action.get("label") or action["add"]).replace("_", " ").split())[:60]
    if "send" in action:
        return " ".join(str(action.get("label") or action["send"]).replace("_", " ").split())[:60]
    return ""


def needed(beats: list[dict]) -> list[str]:
    """Every object a script names ("thing" on an add or set, a send's "thing", what something transforms "into",
    and every plain item added without a "thing", by its label), in order, once each."""
    seen, out = set(), []
    for b in beats:
        for action in b.get("do") or []:
            if not isinstance(action, dict):
                continue
            from video import motions
            names = [concept_for(action) or (action.get("into") if "transform" in action else None)]
            if action.get("stuff") and not motions.builtin_stuff(action["stuff"]):
                names.append(action["stuff"])                # particles that are real things ("fuel droplets")
            for name in names:
                if not name:
                    continue
                c = " ".join(str(name).split())[:60]
                if slug(c) not in seen:
                    seen.add(slug(c))
                    out.append(c)
    return out


def ensure(concepts: list[str], chat_json, see_json, render_sheet, load=None, save=None, notes: list | None = None,
           budget: float = STEP_BUDGET, kind: str = "object") -> dict:
    """{slug: svg} for every concept, drawn fresh for this video (owner, 2026-12-07: "always create new... for each
    video and dispose of it afterwards; no reuse or fallback that looks ugly"): drawn in batches, checked by eye in
    sheets, redrawn with the check's feedback (the last try asks for the simplest clear version). One that never
    passes still uses its best attempt if that was at least KEEP_MIN; only when nothing usable came back does the
    stage fall back to an icon. `load`/`save` are optional (a library; the daily videos don't use one)."""
    import time

    notes = notes if notes is not None else []
    ready, todo = {}, []
    for c in concepts:
        have = load(slug(c)) if load else None
        if have:
            ready[slug(c)] = have
        else:
            todo.append(c)
    if len(todo) > MAX_NEW:
        notes.append(f"{len(todo) - MAX_NEW} more {kind}s than one video draws; the first {MAX_NEW} are drawn")
        todo = todo[:MAX_NEW]
    deadline = time.monotonic() + budget
    feedback = {c: "" for c in todo}
    best: dict[str, tuple[int, str]] = {}
    for attempt in range(1, TRIES + 1):
        if not todo or time.monotonic() > deadline:
            break
        if attempt == TRIES:                             # last chance: simpler beats wrong
            for c in todo:
                feedback[c] = (feedback[c] + "; " if feedback[c] else "") + "draw the SIMPLEST clear version this time"
        drawn = []
        for i in range(0, len(todo), DRAW_CHUNK):        # several per call, not so many the reply gets cut off
            batch = todo[i:i + DRAW_CHUNK]
            try:
                raw = draw_many(batch, chat_json, feedback, kind)
            except Exception as exc:
                raw = {}
                for c in batch:
                    feedback[c] = f"no drawing came back ({type(exc).__name__})"
            for c in batch:
                if c not in raw:
                    feedback[c] = feedback[c] or "no drawing came back for it; return one valid svg"
                    continue
                try:
                    drawn.append((c, sanitize(raw[c], slug(c), kind)))
                except Exception as exc:
                    feedback[c] = f"it couldn't be used ({str(exc)[:80]}); return one valid svg"
        passed = set()
        cells = KINDS[kind].get("cells", SHEET_CELLS)   # objects 4 x 2 a sheet, scenes 2 x 2 (with their phone view)
        for i in range(0, len(drawn), cells):
            sheet = drawn[i:i + cells]
            try:
                verdicts = review([c for c, _ in sheet], render_sheet([(slug(c), svg) for c, svg in sheet]), see_json, kind)
            except Exception as exc:
                notes.append(f"{kind} check failed ({type(exc).__name__})")
                verdicts = {}
            for n, (c, svg) in enumerate(sheet, 1):
                v = verdicts.get(n, {"score": 0, "shows_it": False, "problem": "not reviewed"})
                if not v.get("parts_ok", True) and "data-" in svg:
                    svg = still_parts(svg)               # its moving parts moved wrongly: they stay still instead
                    notes.append(f"'{c}': its moving parts looked wrong when moved, so they stay still")
                if v["score"] > best.get(c, (-1, ""))[0]:
                    best[c] = (v["score"], svg)
                if v["shows_it"] and v["score"] >= PASS:
                    ready[slug(c)] = svg
                    passed.add(c)
                    if save:
                        save(slug(c), svg, {"concept": c, "score": v["score"], "tries": attempt})
                else:
                    feedback[c] = v["problem"] or f"score {v['score']}/10, not clear enough"
        todo = [c for c in todo if c not in passed]
    for c in todo:
        score, svg = best.get(c, (0, ""))
        if svg and score >= KEEP_MIN:
            ready[slug(c)] = svg
            notes.append(f"'{c}': used its best drawing ({score}/10)")
        else:
            notes.append(f"no usable drawing of '{c}' ({feedback[c]}); "
                         + ("used an icon" if kind == "object" else "used a standard set"))
    return ready


def store_load(name: str, kind: str = "object") -> str | None:
    from services import store
    p = store.path(f"{KINDS[kind]['lib']}/{name}.svg")
    return p.read_text(encoding="utf-8") if p.is_file() else None


def store_save(name: str, svg: str, meta: dict, kind: str = "object") -> None:
    from services import store
    lib = KINDS[kind]["lib"]
    store.path(f"{lib}/{name}.svg").parent.mkdir(parents=True, exist_ok=True)
    store.path(f"{lib}/{name}.svg").write_text(svg, encoding="utf-8")
    store.write(f"{lib}/{name}.json", meta)


def menu(limit: int = 300) -> str:
    """Objects already in the library (reused as they are), for the script writer."""
    from services import store
    names = sorted(p.stem for p in store.listing(LIB, "*.svg"))[:limit]
    return ", ".join(n.replace("-", " ") for n in names) or "(none yet)"


def needed_scenes(beats: list[dict]) -> list[str]:
    """Every place a script names as a backdrop (beyond the standard sets), in order, once each."""
    from video.stage import SETS
    seen, out = set(), []
    for b in beats:
        for action in b.get("do") or []:
            place = action.get("backdrop") if isinstance(action, dict) else None
            if place and str(place) not in SETS:
                c = " ".join(str(place).split())[:80]
                if slug(c) not in seen:
                    seen.add(slug(c))
                    out.append(c)
    return out

