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
TRIES = 3
PASS = 7                            # the picture check's score (1-10) a drawing needs
MAX_BYTES = 30_000
MAX_ELEMENTS = 140
DRAW_BUDGET = 150                   # seconds one drawing may take (Gemini's retries included)
STEP_BUDGET = 8 * 60                # the whole object step; what isn't drawn by then uses its fallback icon
MAX_NEW = 8                         # new drawings per video (one check sheet: 4 x 2 cells)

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
- Only these elements: svg, g, path, rect, circle, ellipse, polygon, polyline, line, defs, linearGradient,
  radialGradient, stop. At most 80 shapes."""

EXAMPLES = {
    "padlock": """<svg viewBox="0 0 200 200"><path d="M62 92 V66 a38 38 0 0 1 76 0 V92" fill="none" stroke="#1b2130" stroke-width="22" stroke-linecap="round"/><path d="M62 92 V66 a38 38 0 0 1 76 0 V92" fill="none" stroke="#b9c2d3" stroke-width="12" stroke-linecap="round"/><rect x="42" y="88" width="116" height="92" rx="20" fill="#ffbe3d" stroke="#1b2130" stroke-width="5"/><rect x="42" y="150" width="116" height="30" rx="14" fill="#d99a1f"/><rect x="54" y="98" width="60" height="16" rx="8" fill="#ffffff" opacity="0.3"/><circle cx="100" cy="128" r="13" fill="#1b2130"/><rect x="94" y="132" width="12" height="26" rx="5" fill="#1b2130"/></svg>""",
    "money bag": """<svg viewBox="0 0 200 200"><path d="M76 52 L66 30 Q100 18 134 30 L124 52 Z" fill="#a8743f" stroke="#1b2130" stroke-width="5" stroke-linejoin="round"/><path d="M76 52 Q24 96 34 146 Q44 186 100 186 Q156 186 166 146 Q176 96 124 52 Z" fill="#c98b4f" stroke="#1b2130" stroke-width="5" stroke-linejoin="round"/><path d="M44 150 Q60 180 100 180 Q140 180 156 150 Q140 168 100 168 Q60 168 44 150 Z" fill="#a8743f"/><rect x="70" y="50" width="60" height="12" rx="6" fill="#ffd166" stroke="#1b2130" stroke-width="4"/><ellipse cx="78" cy="96" rx="16" ry="26" fill="#ffffff" opacity="0.28"/><circle cx="104" cy="124" r="24" fill="#ffd166" stroke="#1b2130" stroke-width="5"/><circle cx="104" cy="124" r="13" fill="none" stroke="#d99a1f" stroke-width="5"/></svg>""",
}

_SCHEMA = {"type": "OBJECT", "properties": {"plan": {"type": "STRING"}, "svg": {"type": "STRING"}},
           "required": ["plan", "svg"]}
_REVIEW_SCHEMA = {"type": "OBJECT", "properties": {"items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"}, "score": {"type": "INTEGER"}, "shows_it": {"type": "BOOLEAN"},
    "problem": {"type": "STRING"}}, "required": ["n", "score", "shows_it", "problem"]}}}, "required": ["items"]}

TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line", "defs", "linearGradient",
        "radialGradient", "stop"}
ATTRS = {"d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "fx", "fy", "width", "height", "points",
         "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "opacity",
         "fill-opacity", "stroke-opacity", "fill-rule", "transform", "id", "offset", "stop-color", "stop-opacity",
         "gradientUnits", "gradientTransform", "viewBox"}
_SAFE_VALUE = re.compile(r"^[\w\s#.,%()+\-/]*$")


class Unsafe(ValueError):
    """A drawing that can't be cleaned into plain shapes."""


def slug(concept: str) -> str:
    words = re.findall(r"[a-z0-9]+", str(concept or "").lower())[:5]
    return "-".join(words)[:60] or "thing"


def sanitize(svg: str, name: str) -> str:
    """Only whitelisted shapes and attributes survive; ids get the object's name as a prefix (so two drawings on
    one stage can't clash) and url() may only point at them. Raises Unsafe when nothing usable is left."""
    from intake.text import parse_xml

    text = str(svg or "").strip()
    text = re.sub(r"^```(?:svg|xml)?|```$", "", text).strip()
    text = text[:text.rfind("</svg>") + 6] if "</svg>" in text else text      # chatter after the drawing
    text = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)   # stray ampersands
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    if not text.startswith("<svg") or len(text) > MAX_BYTES:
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
        if count > MAX_ELEMENTS:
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
    root.set("viewBox", "0 0 200 200")
    root.set("xmlns", "http://www.w3.org/2000/svg")
    return ET.tostring(root, encoding="unicode")


def draw(concept: str, chat_json, feedback: str = "") -> str:
    """Gemini's drawing of one object (raw; sanitize() it)."""
    examples = "\n\n".join(f"EXAMPLE, {name}:\n{svg}" for name, svg in EXAMPLES.items())
    retry = f"\nTHE LAST DRAWING WAS REJECTED: {feedback}\nFix that.\n" if feedback else ""
    reply = chat_json(f"""Draw ONE object as an SVG for a tech explainer video: {concept}
It must be instantly recognisable as "{concept}" on a phone screen, from its shape alone (no text).
{retry}
FIRST PLAN IT ("plan", 2-3 sentences): what does "{concept}" look like in photos, logos or pop culture? Pick its
most ICONIC look. An abstract idea becomes the concrete object most people would picture for it (a container,
tool, machine or symbol that stands for it), and something invisible gets the visual cue cartoons use for it.
Name the silhouette and the 2-3 details that make it unmistakable, and where they go in the 200x200 box.
THEN draw exactly that.

{STYLE}

{examples}

Return ONLY JSON: {{"plan": "...", "svg": "<svg ...>...</svg>"}}""", temperature=0.6, schema=_SCHEMA, budget=DRAW_BUDGET)
    return str((reply or {}).get("svg") or "")


def review(concepts: list[str], sheet_png: bytes, see_json) -> dict[int, dict]:
    """Gemini looks at the rendered drawings (one numbered cell each) -> {cell number: {score, shows_it, problem}}."""
    listing = "\n".join(f"{n}. should show: {c}" for n, c in enumerate(concepts, 1))
    reply = see_json(f"""This sheet shows {len(concepts)} drawings in numbered cells, for a cartoon tech explainer.
For each one: does it CLEARLY show what it should, at a glance, without any text? Is it a clean flat cartoon
drawing (bold shapes, outline, no broken, stray or overlapping-wrong parts, nothing cut off)? Score 1-10
(7 = good enough to put in a video), and name the main problem in a few words ("" if none).

{listing}

Return ONLY JSON: {{"items": [{{"n": 1, "score": 8, "shows_it": true, "problem": ""}}]}}""",
                     [("image/png", sheet_png)], schema=_REVIEW_SCHEMA)
    out = {}
    for item in (reply or {}).get("items", []):
        try:
            out[int(item["n"])] = {"score": int(item.get("score", 0)), "shows_it": bool(item.get("shows_it")),
                                   "problem": str(item.get("problem", ""))[:200]}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def needed(beats: list[dict]) -> list[str]:
    """Every object a script names ("thing" on an add or set, or a send's "thing"), in order, once each."""
    seen, out = set(), []
    for b in beats:
        for action in b.get("do") or []:
            if isinstance(action, dict) and action.get("thing"):
                c = " ".join(str(action["thing"]).split())[:60]
                if slug(c) not in seen:
                    seen.add(slug(c))
                    out.append(c)
    return out


def ensure(concepts: list[str], chat_json, see_json, render_sheet, load, save, notes: list | None = None,
           budget: float = STEP_BUDGET) -> dict:
    """{slug: svg} for every concept: from the library (load(slug) -> svg or None), else drawn, checked and saved
    (save(slug, svg, meta)). render_sheet([(name, svg)]) -> PNG of numbered cells. A concept that never passes is
    left out (the stage falls back to an icon) and noted."""
    notes = notes if notes is not None else []
    ready, todo = {}, []
    for c in concepts:
        have = load(slug(c))
        if have:
            ready[slug(c)] = have
        else:
            todo.append(c)
    if len(todo) > MAX_NEW:                         # one check sheet holds MAX_NEW; the rest keep their icons
        notes.append(f"{len(todo) - MAX_NEW} more objects than can be drawn at once; they use icons")
        todo = todo[:MAX_NEW]
    import time

    deadline = time.monotonic() + budget
    feedback = {c: "" for c in todo}
    for attempt in range(1, TRIES + 1):
        if not todo or time.monotonic() > deadline:
            break
        drawn = []
        for c in todo:
            if time.monotonic() > deadline:
                feedback[c] = feedback[c] or "ran out of time"
                continue
            try:
                drawn.append((c, sanitize(draw(c, chat_json, feedback[c]), slug(c))))
            except Exception as exc:
                feedback[c] = f"it couldn't be used ({str(exc)[:80]}); return one valid svg"
        if not drawn:
            continue
        try:
            verdicts = review([c for c, _ in drawn], render_sheet([(slug(c), svg) for c, svg in drawn]), see_json)
        except Exception as exc:                        # can't look at it: don't keep an unchecked drawing
            notes.append(f"object check failed ({type(exc).__name__}); drawings not kept this time")
            break
        still = []
        for n, (c, svg) in enumerate(drawn, 1):
            v = verdicts.get(n, {"score": 0, "shows_it": False, "problem": "not reviewed"})
            if v["shows_it"] and v["score"] >= PASS:
                ready[slug(c)] = svg
                save(slug(c), svg, {"concept": c, "score": v["score"], "tries": attempt})
            else:
                feedback[c] = v["problem"] or f"score {v['score']}/10, not clear enough"
                still.append(c)
        drawn_names = {c for c, _ in drawn}
        todo = still + [c for c in todo if c not in drawn_names]
    for c in todo:
        notes.append(f"no good drawing of '{c}' after {TRIES} tries ({feedback[c]}); used an icon")
    return ready


def store_load(name: str) -> str | None:
    from services import store
    p = store.path(f"{LIB}/{name}.svg")
    return p.read_text(encoding="utf-8") if p.is_file() else None


def store_save(name: str, svg: str, meta: dict) -> None:
    from services import store
    store.path(f"{LIB}/{name}.svg").parent.mkdir(parents=True, exist_ok=True)
    store.path(f"{LIB}/{name}.svg").write_text(svg, encoding="utf-8")
    store.write(f"{LIB}/{name}.json", meta)


def menu(limit: int = 300) -> str:
    """Objects already in the library (reused as they are), for the script writer."""
    from services import store
    names = sorted(p.stem for p in store.listing(LIB, "*.svg"))[:limit]
    return ", ".join(n.replace("-", " ") for n in names) or "(none yet)"
