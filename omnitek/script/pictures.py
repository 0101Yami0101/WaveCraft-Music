"""A small, rolling memory of the pictures recent films used for their ideas, so a new film invents its own instead
of reaching for the same one again (owner, 2026-12-24: metaphors "should be inventive and unique and shouldn't get
copied and look similar across videos"; and "Don't use memory overhead too much... Some little similarities are okey
between long gaps").

Kept tiny on purpose: the last KEEP films, one short phrase per line (<= WORDS words). Older films drop off, so a
picture may come back after a long gap. In the cloud it lives on the data Volume (config.DATA_DIR).
"""
import json
import os
import re
import time
from pathlib import Path

import config

KEEP = 10          # films remembered
WORDS = 9          # words kept per picture
FILE = "film_pictures.json"
STOP = set("a an the of to in on at and or its it is are with for from by as into onto over under then that this "
           "one each his her their our your so up out off".split())


def _path() -> Path:
    return Path(config.DATA_DIR) / FILE


def _short(text: str) -> str:
    return " ".join(str(text or "").split()[:WORDS])


def load() -> list[dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def recent() -> list[str]:
    """Every picture the last KEEP films used, newest first."""
    return [p for film in reversed(load()) for p in film.get("pictures", [])]


def of_film(shots: list) -> list[str]:
    """One phrase per line: its own "picture" if the writer named it, else its first shot's idea."""
    out = []
    for line in shots:
        if not isinstance(line, dict):
            continue
        pic = line.get("picture")
        if not pic:
            subs = line.get("shots") if isinstance(line.get("shots"), list) else [line]
            pic = next((s.get("idea") for s in subs if isinstance(s, dict) and s.get("idea")), "")
        if pic:
            out.append(_short(pic))
    return out


def remember(title: str, shots: list) -> None:
    """Adds a film's pictures and keeps only the last KEEP films. Never breaks a run."""
    if os.environ.get("OMNITEK_NO_PICTURES"):          # the test suite never writes into the real memory
        return
    try:
        films = [f for f in load() if f.get("title") != title]
        films.append({"title": str(title)[:80], "at": int(time.time()), "pictures": of_film(shots)})
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(films[-KEEP:], ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        print("pictures not remembered:", exc)


def _content(text: str) -> set:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if w not in STOP and len(w) > 2}


def repeats(shots: list, used: list[str] | None = None, limit: float = 0.6) -> list[tuple[int, str]]:
    """Lines whose picture is close to one a recent film used (most of its words the same). -> [(line no, old)]"""
    used = recent() if used is None else used
    old = [(u, _content(u)) for u in used]
    out = []
    for i, pic in enumerate(of_film(shots), 1):
        new = _content(pic)
        if len(new) < 3:
            continue
        for text, words in old:
            if len(words) >= 3 and len(new & words) / len(new | words) >= limit:
                out.append((i, text))
                break
    return out
