"""
Stock b-roll search (Pexels, Pixabay): free for commercial use, no
attribution required (we credit anyway, in the description).

Only the SEARCH happens here, from the app container that holds the API
keys: it's a trusted API returning JSON. The video files themselves are
downloaded by the safe intake (no secrets there), only from the allowlisted
CDNs, and are checked, scanned and re-encoded like everything else.

Without keys (PEXELS_API_KEY / PIXABAY_API_KEY) this returns nothing and
b-roll scenes fall back to an AI illustration.
"""
import os

import requests

from intake.policy import MEDIA_HOSTS

MIN_SECONDS, MAX_SECONDS = 6, 40
MAX_JSON = 2 * 1024 * 1024


def _json(url: str, **kw) -> dict:
    resp = requests.get(url, timeout=20, **kw)
    resp.raise_for_status()
    if len(resp.content) > MAX_JSON:
        raise ValueError("search response too large")
    return resp.json()


def _allowed(url: str) -> bool:
    from urllib.parse import urlsplit
    parts = urlsplit(url or "")
    return parts.scheme == "https" and (parts.hostname or "") in MEDIA_HOSTS


def parse_pexels(data: dict) -> list[dict]:
    out = []
    for v in data.get("videos", []):
        files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and (f.get("width") or 0) >= 1280]
        if not files:
            continue
        best = min(files, key=lambda f: abs((f.get("width") or 0) - 1920))
        out.append({"url": best.get("link", ""), "width": best.get("width") or 0, "height": best.get("height") or 0,
                    "duration": float(v.get("duration") or 0), "page": v.get("url", ""),
                    "author": (v.get("user") or {}).get("name", ""), "source": "Pexels"})
    return out


def parse_pixabay(data: dict) -> list[dict]:
    out = []
    for h in data.get("hits", []):
        vids = h.get("videos", {})
        pick = vids.get("large") if (vids.get("large") or {}).get("url") else vids.get("medium")
        if not pick or not pick.get("url") or (pick.get("width") or 0) < 1280:
            continue
        out.append({"url": pick["url"], "width": pick.get("width") or 0, "height": pick.get("height") or 0,
                    "duration": float(h.get("duration") or 0), "page": h.get("pageURL", ""),
                    "author": h.get("user", ""), "source": "Pixabay"})
    return out


def rank(candidates: list[dict]) -> list[dict]:
    """Landscape, long enough, from an allowlisted CDN; closest to 1080p first."""
    fit = [c for c in candidates if _allowed(c["url"]) and c["width"] >= c["height"]
           and MIN_SECONDS <= c["duration"] <= MAX_SECONDS]
    return sorted(fit, key=lambda c: (abs(c["height"] - 1080), -c["duration"]))


def search(query: str, per_page: int = 6) -> list[dict]:
    """Ranked candidates from whichever services have keys; [] if none do or both fail."""
    found = []
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if key:
        try:
            found += parse_pexels(_json("https://api.pexels.com/videos/search", headers={"Authorization": key},
                                        params={"query": query, "orientation": "landscape", "per_page": per_page}))
        except Exception as exc:
            print(f"  Pexels search failed: {exc}")
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if key:
        try:
            found += parse_pixabay(_json("https://pixabay.com/api/videos/",
                                         params={"key": key, "q": query, "per_page": max(3, per_page), "safesearch": "true"}))
        except Exception as exc:
            print(f"  Pixabay search failed: {type(exc).__name__}")        # its URL holds the key: don't print it
    return rank(found)
