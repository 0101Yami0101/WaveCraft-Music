"""
The weekly compilation (owner, 2026-12-09, growth plan step 7): on Sunday evening, the week's published Shorts are
stitched into one widescreen video (each Short framed on a blurred copy of itself), with chapters, links back to
the Shorts and every music credit their licence needs. It comes to Telegram for the owner's OK; nothing is
uploaded until they send /weekly approve.

State per week in compilations/<week>.json: status built -> uploading -> published (or skipped). No Gemini.
modal_app.py: weekly_compile (builds and asks), weekly_upload (after the OK), tick (Sunday).
"""
import time
from datetime import datetime, timedelta, timezone

from services import store

IST = timezone(timedelta(hours=5, minutes=30))
DAY, HOUR = 6, 18               # Sunday, from 18:00 IST
MIN_SHORTS = 3


def week_of(now: float) -> str:
    y, w, _ = datetime.fromtimestamp(now, IST).isocalendar()
    return f"{y}-W{w:02d}"


def record(week: str) -> dict:
    return store.read(f"compilations/{week}.json") or {}


def save(week: str, rec: dict) -> None:
    store.write(f"compilations/{week}.json", rec)


def due(now: float) -> bool:
    """Sunday evening, not built yet this week, and the weekly compilation is on."""
    from services import settings
    local = datetime.fromtimestamp(now, IST)
    return (settings.get("weekly") == "on" and local.weekday() == DAY and local.hour >= HOUR
            and not record(week_of(now)))


def video_of(ep: dict) -> str:
    """The best version of a Short's video on the Volume (its latest fix, else the render)."""
    return ep["fixes"][-1]["path"] if ep.get("fixes") else ep["video"]


def shorts(now: float) -> list[dict]:
    """The week's published Shorts (Monday to now, IST), oldest first."""
    from episodes import runner
    local = datetime.fromtimestamp(now, IST)
    monday = (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    eps = [e for e in runner.all_episodes() if e.get("status") == "published" and e.get("video")
           and monday <= e.get("published_at", 0) <= now]
    return sorted(eps, key=lambda e: e["published_at"])


def _clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def metadata(eps: list[dict], seconds: list[float]) -> dict:
    """Title, description (chapters, links to each Short, music credits) and tags for the compilation."""
    titles = [e.get("title") or e.get("topic", {}).get("title", "") for e in eps]
    first = titles[0] if titles else "Tech, explained"
    title = f"OmniteK Weekly: {first}" + (f" + {len(titles) - 1} more" if len(titles) > 1 else "")
    if len(title) > 95:
        title = title[:92].rstrip() + "..."
    chapters, t = [], 0.0
    for name, secs in zip(titles, seconds):
        chapters.append(f"{_clock(t)} {name}")
        t += secs
    lines = ["This week's OmniteK Shorts in one go: tech explained in under a minute each.", "", "Chapters:", *chapters, ""]
    links = [f"- {name}: {e['youtube_url']}" for name, e in zip(titles, eps) if e.get("youtube_url")]
    if links:
        lines += ["Watch them as Shorts:", *links, ""]
    credits = list(dict.fromkeys((e.get("music") or {}).get("credit", "") for e in eps if (e.get("music") or {}).get("credit")))
    if credits:
        lines += ["Music:", *[c + "\n" for c in credits]]
    lines += ["#tech #explained #OmniteK"]
    return {"title": title, "description": "\n".join(lines)[:4900], "tags": ["tech explained", "omnitek", "weekly", "tech news"]}


def status_text(now: float) -> str:
    week = week_of(now)
    rec = record(week)
    if not rec:
        n = len(shorts(now))
        return (f"📼 This week's compilation ({week}) isn't built yet: {n} Short(s) published so far "
                f"(it needs {MIN_SHORTS}). It's built on Sunday evening; /weekly now builds it straight away.")
    return f"📼 Compilation {week}: {rec.get('status', '?').replace('_', ' ')}" + (
        f" ({rec['url']})" if rec.get("url") else "") + (
        "\nSend /weekly approve to upload it, or /weekly skip." if rec.get("status") == "built" else "")


def mark(week: str, **fields) -> dict:
    rec = {**record(week), **fields, "updated": time.time()}
    save(week, rec)
    return rec
