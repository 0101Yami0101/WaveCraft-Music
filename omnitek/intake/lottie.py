"""
Lottie animations, cleaned before the renderer sees them.

A Lottie file is JSON, but the player (lottie-web) does more than draw it:
  - expressions are JavaScript, run with eval() by the player;
  - image assets and fonts can point at URLs the browser would fetch;
  - text, audio and camera layers need fonts/players we don't want.
So a file that passed the intake (size, type, virus scan) is rebuilt here
with only drawing data kept: shapes, solids, nulls and precomps. Anything
that can run code or reach the network is removed, and limits stop
oversized or deeply nested files from stalling the render.

    clean(data: bytes) -> (animation dict, notes)   raises Refused
"""
import json

from intake.policy import Refused

MAX_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 60
MAX_LAYERS = 400
MAX_FRAMES = 900            # 30 s at 30 fps
MAX_SIZE = 4096
KEEP_LAYER_TYPES = {0, 1, 3, 4}          # precomp, solid, null, shape
DROP_KEYS = {"fonts", "chars", "markers", "meta", "props", "slots",
             "ln", "cl", "tg",           # element id/class/tag in the SVG/HTML renderers
             "fPath", "fFamily", "u"}            # font/image paths (image assets are dropped whole)


def _depth(obj, limit: int, level: int = 0) -> None:
    if level > limit:
        raise Refused(f"lottie: nested deeper than {limit}")
    if isinstance(obj, dict):
        for v in obj.values():
            _depth(v, limit, level + 1)
    elif isinstance(obj, list):
        for v in obj:
            _depth(v, limit, level + 1)


def _scrub(obj, notes: dict):
    """A copy without expressions and risky keys."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "x" and isinstance(v, str):          # an expression (JavaScript)
                notes["expressions"] = notes.get("expressions", 0) + 1
                continue
            if k in DROP_KEYS:
                continue
            out[k] = _scrub(v, notes)
        return out
    if isinstance(obj, list):
        return [_scrub(v, notes) for v in obj]
    if isinstance(obj, str) and len(obj) > 500:
        return obj[:500]                                    # names only; no long strings (data: URIs etc.)
    return obj


def _layers(layers, kept_assets: set, notes: dict) -> list:
    out = []
    for layer in layers if isinstance(layers, list) else []:
        if not isinstance(layer, dict):
            continue
        kind = layer.get("ty")
        if kind not in KEEP_LAYER_TYPES or (kind == 0 and layer.get("refId") not in kept_assets):
            notes["layers_removed"] = notes.get("layers_removed", 0) + 1
            continue
        out.append(layer)
    return out


def clean(data: bytes) -> tuple[dict, list[str]]:
    if len(data) > MAX_BYTES:
        raise Refused(f"lottie: {len(data)} bytes (max {MAX_BYTES})")
    try:
        anim = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise Refused(f"lottie: not JSON ({type(exc).__name__})")
    if not isinstance(anim, dict) or not isinstance(anim.get("layers"), list):
        raise Refused("lottie: no layers")
    _depth(anim, MAX_DEPTH)
    try:
        w, h, fr = int(anim["w"]), int(anim["h"]), float(anim["fr"])
        ip, op = float(anim.get("ip", 0)), float(anim["op"])
    except (KeyError, TypeError, ValueError):
        raise Refused("lottie: missing size, frame rate or length")
    if not (0 < w <= MAX_SIZE and 0 < h <= MAX_SIZE and 1 <= fr <= 120 and 0 < op - ip <= MAX_FRAMES):
        raise Refused(f"lottie: out of limits ({w}x{h}, {fr} fps, {op - ip} frames)")

    notes: dict = {}
    anim = _scrub(anim, notes)
    assets, kept = [], set()
    for a in anim.get("assets") or []:
        if isinstance(a, dict) and isinstance(a.get("layers"), list):   # precomps only; no images
            assets.append(a)
            kept.add(a.get("id"))
        else:
            notes["assets_removed"] = notes.get("assets_removed", 0) + 1
    for a in assets:
        a["layers"] = _layers(a["layers"], kept, notes)
    total = sum(len(a["layers"]) for a in assets)
    clean_anim = {"v": str(anim.get("v", "5.7.0"))[:20], "fr": fr, "ip": ip, "op": op, "w": w, "h": h,
                  "nm": str(anim.get("nm", ""))[:80], "ddd": 0, "assets": assets,
                  "layers": _layers(anim["layers"], kept, notes)}
    total += len(clean_anim["layers"])
    if total > MAX_LAYERS:
        raise Refused(f"lottie: {total} layers (max {MAX_LAYERS})")
    if not clean_anim["layers"]:
        raise Refused("lottie: nothing drawable left after cleaning")
    return clean_anim, [f"{k.replace('_', ' ')}: {v}" for k, v in sorted(notes.items())]


def as_bytes(anim: dict) -> bytes:
    return json.dumps(anim, separators=(",", ":")).encode("utf-8")
