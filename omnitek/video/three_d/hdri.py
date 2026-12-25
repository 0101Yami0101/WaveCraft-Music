"""Real surroundings for the film's open places: Poly Haven HDRIs (CC0, no key), one per place, closest match.

Owner, 2026-12-19: "it still is far from the scene so the entire set is visible ... can we use a real background
(multiples if we can, at low cost), like an HDRI in Blender, from free sources, closest matches". Our outdoor sets were
a floor, painted hills and fog: any wide or high shot showed where they ended. An HDRI is the whole world around the
place (sky, horizon, distant city or fields) and its light.

Runs in the planner's Modal container (never on the PC). Only Radiance .hdr image data is downloaded (checked by its
header, size-capped), cached on the Volume, so a background used once is free from then on. Rooms keep their walls.
Pure Python (no bpy); the builder (kit.py / build.py) puts the picked file in the world."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests

CACHE = Path("/data/assets/hdri")
UA = {"User-Agent": "omnitek-film/1.0"}
RES = "2k"                          # soft enough behind a stylised scene, sharp enough at 1080x1920
MAX_BYTES = 40 * 1024 * 1024
KINDS = ("outdoor", "void")         # the open places; rooms keep their walls, space its stars and planet
SHORTLIST = 10
_INDEX: dict = {}

PICK = """You choose the real background (an HDRI panorama: sky, horizon, distant surroundings) for each place of a
stylised 3D explainer Short. The things of the story stand on our own ground in front of it, so pick the panorama
whose SURROUNDINGS match the place best: the kind of location (city street, industrial site, countryside, coast,
desert), the time of day and mood the place has (its light and sky colours are given), and nothing that fights the
story (no crowds of cars in a quiet field, no beach for a power plant). Prefer clean, uncluttered, believable ones.

PLACES (each with its candidate panoramas: id: name [categories] tags):
{places}

Return ONLY JSON: {{"pick": {{"<place id>": "<panorama id>", ...}}}}"""


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.split(r"[^a-z0-9]+", str(text).lower()) if len(w) > 2}


def catalogue() -> dict:
    """{id: {"name", "categories", "tags"}} of every Poly Haven HDRI (cached a day on the Volume)."""
    if _INDEX:
        return _INDEX
    idx = CACHE / "index.json"
    if idx.is_file() and time.time() - idx.stat().st_mtime < 86400:
        _INDEX.update(json.loads(idx.read_text(encoding="utf-8")))
        return _INDEX
    r = requests.get("https://api.polyhaven.com/assets", params={"type": "hdris"}, headers=UA, timeout=30)
    r.raise_for_status()
    for hid, a in r.json().items():
        _INDEX[hid] = {"name": a.get("name", hid), "categories": a.get("categories", [])[:8], "tags": a.get("tags", [])[:12]}
    CACHE.mkdir(parents=True, exist_ok=True)
    idx.write_text(json.dumps(_INDEX), encoding="utf-8")
    return _INDEX


def _brightness(hexcol: str) -> float:
    h = str(hexcol or "#000000").lstrip("#")
    try:
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return 0.5
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def describe(place: dict, raw: dict | None = None) -> str:
    """The words a place is matched by: its id, kind, backdrop, dressing and whether its sky is night or day."""
    raw = raw or {}
    sky = raw.get("sky") or place.get("sky")
    night = _brightness(sky) < 0.2
    return " ".join(str(x) for x in (place.get("id", "").replace("_", " "), place.get("kind", ""),
                                     raw.get("backdrop", ""), raw.get("dressing", ""), raw.get("idea", ""),
                                     "night dark" if night else "day sunny clear sky")).strip()


def candidates(words: str, kind: str = "outdoor", n: int = SHORTLIST) -> list[tuple[str, dict]]:
    """The HDRIs whose name, categories and tags share the most words with the place (outdoor ones for open places)."""
    want = _words(words)
    night = bool(want & {"night", "dark", "evening"})
    scored = []
    for hid, a in catalogue().items():
        cats = {c.lower() for c in a["categories"]}
        if kind in KINDS and "outdoor" not in cats:
            continue
        theirs = _words(" ".join([a["name"], *a["categories"], *a["tags"]]))
        score = len(want & theirs) * 2 + (2 if night == bool(cats & {"night"}) else 0)
        if score:
            scored.append((score, hid, a))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [(hid, a) for _, hid, a in scored[:n]]


def choose(places: list[dict], raws: dict, ask=None) -> dict:
    """{place id: HDRI id} for the open places: Gemini picks among each place's shortlist; without an answer, the
    best-scoring one."""
    shortlist = {}
    for p in places:
        if p.get("kind") in KINDS:
            c = candidates(describe(p, raws.get(p["id"])), p.get("kind"))
            if c:
                shortlist[p["id"]] = c
    if not shortlist:
        return {}
    pick = {pid: c[0][0] for pid, c in shortlist.items()}
    if ask:
        text = "\n".join(f"- {pid}: {describe(next(p for p in places if p['id'] == pid), raws.get(pid))}\n" +
                         "\n".join(f"    {hid}: {a['name']} {a['categories']} {a['tags'][:8]}" for hid, a in c)
                         for pid, c in shortlist.items())
        try:
            reply = ask(PICK.format(places=text), temperature=0.3)
            for pid, hid in ((reply or {}).get("pick") or {}).items():
                if pid in shortlist and hid in {h for h, _ in shortlist[pid]}:
                    pick[pid] = hid
        except Exception as exc:                       # noqa: BLE001 - the best-scoring match still stands
            print(f"  hdri pick: Gemini didn't answer ({type(exc).__name__}); best matches used")
    return pick


def fetch(hid: str) -> Path | None:
    """The HDRI file on the Volume (downloaded once). Only a Radiance .hdr within MAX_BYTES is accepted."""
    hid = re.sub(r"[^A-Za-z0-9_-]", "", hid)
    path = CACHE / f"{hid}_{RES}.hdr"
    if path.is_file() and path.stat().st_size > 1000:
        return path
    files = requests.get(f"https://api.polyhaven.com/files/{hid}", headers=UA, timeout=30).json()
    url = (((files.get("hdri") or {}).get(RES) or {}).get("hdr") or {}).get("url", "")
    if not url.startswith("https://dl.polyhaven.org/"):
        return None
    r = requests.get(url, headers=UA, timeout=120, stream=True)
    r.raise_for_status()
    data = bytearray()
    for chunk in r.iter_content(1 << 16):
        data += chunk
        if len(data) > MAX_BYTES:
            return None
    if not (data.startswith(b"#?RADIANCE") or data.startswith(b"#?RGBE")):
        return None                                    # not image data: never handed to Blender
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(data))
    return path


def attach(plan: dict, raw_places: list[dict], ask=None) -> list[str]:
    """Each open place of the plan gets "hdri": {"id", "path"} (its real surroundings). In place; -> notes."""
    raws = {p.get("id"): p for p in raw_places or [] if isinstance(p, dict)}
    try:
        picks = choose(plan.get("places") or [], raws, ask)
    except Exception as exc:                           # noqa: BLE001 - a film without HDRIs still renders
        return [f"backgrounds: Poly Haven unavailable ({type(exc).__name__}); painted sets used"]
    notes = []
    for p in plan.get("places") or []:
        hid = picks.get(p["id"])
        if not hid:
            continue
        try:
            path = fetch(hid)
        except Exception as exc:                       # noqa: BLE001
            path = None
            print(f"  hdri {hid}: download failed ({type(exc).__name__})")
        if path:
            p["hdri"] = {"id": hid, "path": str(path)}
            notes.append(f"{p['id']}: background {hid}")
    return notes
