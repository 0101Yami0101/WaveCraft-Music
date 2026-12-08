"""
The visual scene types a script may ask for, and their checks.

The script writer fills in DATA for these types; it never writes rendering
code. Each type has required fields with limits, so a malformed scene is
repaired (or becomes an animated character with a short caption) instead of
breaking the render.

OmniteK's look is animated infographics: characters, icons and motion
carry the picture while the narration carries the information. So most
scenes use the MOTION templates (explain, flow, count, versus, meter,
orbit, character); text cards are capped at about 1 in 6 scenes, and the
code converts any surplus into motion templates (enforce_text_cap). On-screen
words are short labels (LABEL_WORDS).

Each type carries an exact JSON example: in the first real run, 4 of 22
visuals came back with fields missing when the prompt only described them.
"""
import re

LABEL_WORDS = 4
TEXT_TYPES = {"title", "bullets", "quote", "stat", "code"}
TEXT_SHARE = 1 / 6
MAX_AI_CLIPS = 3
MAX_CODE_LINES = 12
POSES = ["talk", "point", "wave", "think", "celebrate", "shrug", "walk", "pull", "write", "facepalm", "flex", "throw",
         "hold", "pour"]

# Lucide icon names (MIT) the renderer draws; kebab-case as in Lucide.
ICONS = sorted("""
trash-2 cpu server database brain bot cloud lock key shield zap rocket globe wifi smartphone laptop monitor
hard-drive memory-stick circuit-board code terminal file-text files folder image video music mic camera
eye search message-square mail send users user building factory car plane satellite battery sun leaf atom
flask-conical microscope dna heart-pulse gauge timer clock hourglass trending-up trending-down chart-bar
chart-pie dollar-sign coins wallet shopping-cart package truck layers network share-2 link git-branch puzzle
settings wrench hammer lightbulb sparkles star flag target trophy circle-check circle-x triangle-alert bug
download upload refresh-cw repeat shuffle scale book book-open graduation-cap newspaper megaphone gamepad-2
headphones watch tv radio router fingerprint scan-face cog box boxes calculator hand thumbs-up thumbs-down
pencil eraser languages type list-checks binary blocks bolt flame snowflake droplet wind mountain tree-pine
house hospital school store landmark map map-pin compass navigation
""".split())

SCENE_TYPES = {
    # type: (required props, what it is, exact example)
    # --- motion templates: use these for most scenes ---
    "explain":    (["items"], "a character presenting 1-3 icons that pop in with short labels",
                   '{"type": "explain", "pose": "point", "items": [{"icon": "bot", "label": "small model"}, '
                   '{"icon": "zap", "label": "guesses fast"}]}'),
    "flow":       (["steps"], "2-5 icons in a row joined by arrows, with little icons travelling along them",
                   '{"type": "flow", "steps": [{"icon": "bot", "label": "draft"}, {"icon": "brain", "label": "check"}, '
                   '{"icon": "circle-check", "label": "keep"}], "particle": "coins"}'),
    "count":      (["icon", "to"], "an icon multiplying from `from` to `to` copies while a counter runs",
                   '{"type": "count", "icon": "coins", "from": 1, "to": 5, "label": "tokens per step"}'),
    "versus":     (["left", "right"], "two sides facing off; the winner grows (winner: left, right or none)",
                   '{"type": "versus", "left": {"icon": "hourglass", "label": "one by one"}, '
                   '"right": {"icon": "zap", "label": "in parallel"}, "winner": "right"}'),
    "meter":      (["value", "label"], "a gauge sweeping to a value from 0-100",
                   '{"type": "meter", "value": 85, "label": "memory busy"}'),
    "orbit":      (["center", "satellites"], "a hub icon with 2-6 icons orbiting it",
                   '{"type": "orbit", "center": {"icon": "brain", "label": "big model"}, '
                   '"satellites": [{"icon": "file-text", "label": "drafts"}, {"icon": "circle-check", "label": "checks"}]}'),
    "character":  (["pose"], "a character acting out the moment, with optional floating props and a 2-4 word caption",
                   '{"type": "character", "pose": "think", "props": ["hourglass", "cpu"], "caption": "waiting on memory"}'),
    # --- explanatory graphics (icons welcome on nodes) ---
    "diagram":    (["nodes", "edges"], "boxes and arrows (kind: flow, layers or hub); nodes may have an icon",
                   '{"type": "diagram", "kind": "flow", "nodes": [{"id": "d", "label": "Draft model", "icon": "bot"}, '
                   '{"id": "t", "label": "Target model", "icon": "brain"}], "edges": [["d", "t", "5 guesses"]]}'),
    "compare":    (["left_title", "right_title", "rows"], "a two-column comparison",
                   '{"type": "compare", "left_title": "Normal", "right_title": "Speculative", '
                   '"rows": [["tokens per step", "1", "up to 5"], ["output", "same", "same"]]}'),
    "timeline":   (["events"], "2-6 dated events",
                   '{"type": "timeline", "events": [{"when": "2018", "what": "Blockwise decoding"}, {"when": "2022", "what": "Speculative decoding"}]}'),
    "chart":      (["labels", "values"], "a simple bar chart (numbers from the fact sheet)",
                   '{"type": "chart", "labels": ["T5-XXL", "Chinchilla"], "values": [3, 2.5], "unit": "x faster"}'),
    # --- pictures ---
    "ai_image":   (["prompt"], "an illustration for a scene the templates can't show (no text, logos or real people)",
                   '{"type": "ai_image", "prompt": "a small robot passing notes to a giant robot, warm light"}'),
    "ai_clip":    (["prompt"], "an animated hero illustration (max 3 per episode; no real people)",
                   '{"type": "ai_clip", "prompt": "glowing tokens racing along a circuit"}'),
    "screenshot": (["url", "caption"], "a screenshot of one of the SOURCE pages (url copied from the sources)",
                   '{"type": "screenshot", "url": "<a source url>", "caption": "The original paper"}'),
    "broll":      (["query"], "stock footage, a 2-5 word search",
                   '{"type": "broll", "query": "server room lights"}'),
    # --- text cards: rare (about 1 scene in 6) ---
    "title":      (["text"], "a big title card", '{"type": "title", "text": "Speculative decoding"}'),
    "bullets":    (["heading", "items"], "a heading and 2-4 short items",
                   '{"type": "bullets", "heading": "Two phases", "items": ["Draft", "Verify"]}'),
    "stat":       (["value", "label"], "one big number from the fact sheet",
                   '{"type": "stat", "value": "2-3x", "label": "faster"}'),
    "quote":      (["text", "who"], "a short quote from a source", '{"type": "quote", "text": "...", "who": "Google Research"}'),
    "code":       (["language", "code"], "a short code snippet (max 12 lines)",
                   '{"type": "code", "language": "python", "code": "draft = small.generate(5)"}'),
}

# Types the model invents, mapped to the closest real one.
ALIASES = {"animation": "ai_image", "image": "ai_image", "illustration": "ai_image", "photo": "ai_image",
           "video": "broll", "footage": "broll", "graph": "chart", "bar_chart": "chart", "table": "compare",
           "comparison": "compare", "list": "bullets", "text": "title", "heading": "title", "number": "stat",
           "flowchart": "flow", "process": "flow", "steps": "flow", "vs": "versus", "gauge": "meter",
           "hub": "orbit", "person": "character", "mascot": "character"}

# Words -> icons, for converting text cards and filling in missing icons.
KEYWORD_ICONS = [
    ("memory", "memory-stick"), ("ram", "memory-stick"), ("gpu", "cpu"), ("chip", "cpu"), ("processor", "cpu"),
    ("speed", "zap"), ("fast", "zap"), ("faster", "zap"), ("slow", "hourglass"), ("wait", "hourglass"),
    ("time", "clock"), ("model", "brain"), ("ai", "bot"), ("robot", "bot"), ("token", "coins"), ("word", "type"),
    ("text", "file-text"), ("data", "database"), ("server", "server"), ("cloud", "cloud"), ("secure", "shield"),
    ("security", "shield"), ("privacy", "lock"), ("password", "key"), ("network", "network"), ("internet", "globe"),
    ("phone", "smartphone"), ("code", "code"), ("bug", "bug"), ("error", "triangle-alert"), ("check", "circle-check"),
    ("correct", "circle-check"), ("wrong", "circle-x"), ("reject", "circle-x"), ("cost", "dollar-sign"),
    ("money", "coins"), ("energy", "battery"), ("power", "bolt"), ("search", "search"), ("image", "image"),
    ("video", "video"), ("audio", "music"), ("voice", "mic"), ("people", "users"), ("user", "user"),
    ("research", "microscope"), ("science", "atom"), ("idea", "lightbulb"), ("growth", "trending-up"),
    ("parallel", "layers"), ("step", "list-checks"), ("learn", "graduation-cap"), ("book", "book-open"),
]


def guess_icon(text: str, default: str = "sparkles") -> str:
    low = f" {text.lower()} "
    for word, icon in KEYWORD_ICONS:
        if re.search(rf"\b{re.escape(word)}s?\b", low):
            return icon
    return default


def _icon(name, context: str = "") -> str:
    name = str(name or "").strip().lower().replace("_", "-").replace(" ", "-")
    return name if name in ICONS else guess_icon(context or name)


def _label(text, words: int = LABEL_WORDS) -> str:
    parts = str(text or "").split()
    return " ".join(parts[:words])


def _item(obj, fallback_text: str = "") -> dict:
    if isinstance(obj, str):
        return {"icon": guess_icon(obj), "label": _label(obj)}
    obj = obj if isinstance(obj, dict) else {}
    label = obj.get("label") or obj.get("text") or fallback_text
    return {"icon": _icon(obj.get("icon"), label), "label": _label(label)}


def prompt_menu() -> str:
    lines = [f"  - {name}: {desc}. Example: {example}" for name, (_, desc, example) in SCENE_TYPES.items()]
    return ("\n".join(lines)
            + f'\n  "type" must be exactly one of: {", ".join(SCENE_TYPES)}. Nothing else.'
            + f"\n  Poses: {', '.join(POSES)}."
            + f"\n  Icons (use these names only): {', '.join(ICONS)}.")


def _key_line(narration: str, limit: int = 70) -> str:
    """The scene's first sentence, cut at a word boundary."""
    first = narration.split(". ")[0].strip().rstrip(".")
    if len(first) <= limit:
        return first
    return first[:limit].rsplit(" ", 1)[0] + "…"


def _fallback(visual: dict, narration: str) -> dict:
    """An animated character acting the scene out, with a few words (never a wall of text)."""
    return {"type": "character", "pose": "talk", "props": [guess_icon(narration)],
            "caption": _label(_key_line(narration), 5),
            "repaired_from": visual.get("type", "unknown") if isinstance(visual, dict) else "unknown"}


def clean_visual(visual: dict, narration: str, source_urls: set, clip_budget: list) -> dict:
    """A valid visual spec for this scene (repaired, or an animated character if it can't be)."""
    if not isinstance(visual, dict):
        return _fallback({}, narration)
    kind = visual.get("type")
    if kind in ALIASES:
        visual = {**visual, "type": ALIASES[kind], "aliased_from": kind}
        kind = visual["type"]
        if kind in ("ai_image", "broll") and not visual.get("prompt") and not visual.get("query"):
            text = visual.get("description") or visual.get("caption") or _key_line(narration)
            visual["prompt" if kind == "ai_image" else "query"] = text
    if kind not in SCENE_TYPES:
        return _fallback(visual, narration)
    required = SCENE_TYPES[kind][0]
    if any(visual.get(field) in (None, "", [], {}) for field in required):
        return _fallback(visual, narration)

    v = dict(visual)
    try:
        if kind == "explain":
            v["items"] = [_item(i) for i in v["items"]][:3]
            v["pose"] = v.get("pose") if v.get("pose") in POSES else "point"
        elif kind == "flow":
            v["steps"] = [_item(s) for s in v["steps"]][:5]
            if len(v["steps"]) < 2:
                return _fallback(visual, narration)
            v["particle"] = _icon(v.get("particle"), narration) if v.get("particle") else "sparkles"
        elif kind == "count":
            v["icon"] = _icon(v["icon"], v.get("label", ""))
            v["from"] = max(0, min(int(v.get("from", 1)), 50))
            v["to"] = max(1, min(int(v["to"]), 50))
            v["label"] = _label(v.get("label", ""))
        elif kind == "versus":
            v["left"], v["right"] = _item(v["left"]), _item(v["right"])
            v["winner"] = v.get("winner") if v.get("winner") in ("left", "right") else "none"
        elif kind == "meter":
            v["value"] = max(0.0, min(float(str(v["value"]).rstrip("%")), 100.0))
            v["label"] = _label(v["label"])
        elif kind == "orbit":
            v["center"] = _item(v["center"])
            v["satellites"] = [_item(s) for s in v["satellites"]][:6]
            if len(v["satellites"]) < 2:
                return _fallback(visual, narration)
        elif kind == "character":
            v["pose"] = v.get("pose") if v.get("pose") in POSES else "talk"
            v["props"] = [_icon(p, narration) for p in (v.get("props") or [])][:3]
            v["caption"] = _label(v.get("caption", ""), 5)
        elif kind == "bullets":
            v["items"] = [_label(i, 6) for i in v["items"]][:4]
            if len(v["items"]) < 2:
                return _fallback(visual, narration)
        elif kind == "screenshot" and v["url"] not in source_urls:
            return _fallback(visual, narration)           # only pages we actually researched
        elif kind == "code":
            v["code"] = "\n".join(str(v["code"]).splitlines()[:MAX_CODE_LINES])
        elif kind == "chart":
            v["values"] = [float(x) for x in v["values"]]
            if len(v["values"]) != len(v["labels"]) or not 2 <= len(v["values"]) <= 8:
                return _fallback(visual, narration)
        elif kind == "diagram":
            ids = {str(n.get("id")) for n in v["nodes"] if isinstance(n, dict)}
            v["nodes"] = [{**n, "label": _label(n.get("label", ""), 3),
                           "icon": _icon(n.get("icon"), n.get("label", ""))} for n in v["nodes"] if isinstance(n, dict)]
            v["edges"] = [e for e in v["edges"] if isinstance(e, list) and len(e) >= 2
                          and str(e[0]) in ids and str(e[1]) in ids]
            if len(ids) < 2 or not v["edges"]:
                return _fallback(visual, narration)
        elif kind == "ai_clip":
            if clip_budget[0] <= 0:
                v = {"type": "ai_image", "prompt": v["prompt"]}      # over the clip budget: a still instead
            else:
                clip_budget[0] -= 1
    except (TypeError, ValueError):
        return _fallback(visual, narration)
    return v


def as_motion(visual: dict, narration: str) -> dict:
    """A text card turned into a motion template that shows the same thing."""
    kind = visual.get("type")
    if kind == "bullets":
        items = [_item(i) for i in visual.get("items", [])][:3]
        return {"type": "explain", "pose": "point", "items": items or [_item(narration)], "converted_from": kind}
    if kind == "stat":
        digits = re.findall(r"\d+(?:\.\d+)?", str(visual.get("value", "")))
        if digits and float(digits[-1]) <= 50 and float(digits[-1]) >= 1:
            return {"type": "count", "icon": guess_icon(f"{visual.get('label', '')} {narration}"),
                    "from": 1, "to": int(float(digits[-1])), "label": _label(visual.get("label", "")),
                    "converted_from": kind}
        return {"type": "character", "pose": "celebrate", "props": [guess_icon(narration)],
                "caption": _label(f"{visual.get('value', '')} {visual.get('label', '')}", 5), "converted_from": kind}
    return {"type": "character", "pose": "talk", "props": [guess_icon(narration)],
            "caption": _label(visual.get("text") or _key_line(narration), 5), "converted_from": kind}


def enforce_text_cap(scenes: list[dict]) -> int:
    """Convert text cards beyond TEXT_SHARE of the scenes (keeping the first); returns how many changed."""
    allowed = max(1, int(len(scenes) * TEXT_SHARE))
    seen, changed = 0, 0
    for s in scenes:
        if s["visual"].get("type") in TEXT_TYPES:
            seen += 1
            if seen > allowed:
                s["visual"] = as_motion(s["visual"], s["narration"])
                changed += 1
    return changed
