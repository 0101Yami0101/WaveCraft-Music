"""
How the Shorts do (owner, 2026-12-08, plan step 1: "measure first"): views, how much of each Short people watch,
where they leave, likes, comments, shares and subscribers, from YouTube, turned into plain findings tied to the
sentence that was playing ("62% still watching at 3 s"; "biggest drop at 0:14, during 'When the xenon runs
out...'"). No Gemini.

Sources (plain HTTPS with the channel's login, services/youtube.py access_token):
- YouTube Data API videos.list: live counts and the length (1 quota unit per 50 videos);
- YouTube Analytics API v2 reports: watch time, average % watched, subscribers gained (per video), and each
  video's retention curve (share of viewers still watching at each point). These fill in about 2-3 days after
  publishing.
Stored on the Volume as analytics/videos/<video id>.json; analytics/state.json remembers the daily refresh and
the weekly report. modal_app.py: tick (daily refresh, weekly report), /stats.
"""
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from services import store

DATA = "https://www.googleapis.com/youtube/v3/videos"
REPORTS = "https://youtubeanalytics.googleapis.com/v2/reports"
METRICS = ["views", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage", "likes", "comments",
           "shares", "subscribersGained"]
KEEP_DAYS = 90                  # Shorts followed this long after publishing
HOOK_SECONDS = 3.0              # "still watching at 3 s": how well the hook holds
REPORT_WEEKDAY = 0              # Monday
REPORT_HOUR_UTC = 4.5           # 10:00 IST
IST = timezone(timedelta(hours=5, minutes=30))


class NotAllowed(RuntimeError):
    """YouTube refused the analytics call (the API not switched on, or the login lacks the permission)."""


def _get(url: str, token: str, params: dict, get=requests.get) -> dict:
    resp = get(url, params=params, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    body = resp.json() if resp.content else {}
    if resp.status_code in (401, 403):
        err = body.get("error", {})
        raise NotAllowed(f"{resp.status_code}: {err.get('message', body)}"[:400])
    if resp.status_code >= 400:
        raise RuntimeError(f"YouTube {resp.status_code}: {body.get('error', {}).get('message', body)}"[:400])
    return body


def seconds_of(duration: str) -> int:
    """ISO 8601 duration ("PT59S", "PT1M2S") -> seconds."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def privacy(ids: list[str], token: str, get=requests.get) -> dict:
    """{video id: "public" | "unlisted" | "private"} for the videos that still exist on YouTube (a deleted one is
    simply missing). Used before sharing a Short anywhere else."""
    out = {}
    for i in range(0, len(ids), 50):
        body = _get(DATA, token, {"part": "status", "id": ",".join(ids[i:i + 50])}, get)
        for item in body.get("items", []):
            out[item["id"]] = item.get("status", {}).get("privacyStatus", "")
    return out


def live_counts(ids: list[str], token: str, get=requests.get) -> dict:
    """{video id: {"views", "likes", "comments", "seconds"}} from the Data API (counts as of now)."""
    out = {}
    for i in range(0, len(ids), 50):
        body = _get(DATA, token, {"part": "statistics,contentDetails", "id": ",".join(ids[i:i + 50])}, get)
        for item in body.get("items", []):
            st = item.get("statistics", {})
            out[item["id"]] = {"views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                               "comments": int(st.get("commentCount", 0)),
                               "seconds": seconds_of(item.get("contentDetails", {}).get("duration", ""))}
    return out


def video_metrics(ids: list[str], start: str, end: str, token: str, get=requests.get) -> dict:
    """{video id: {metric: value}} from the Analytics API over start..end (YYYY-MM-DD)."""
    out = {}
    for i in range(0, len(ids), 200):
        body = _get(REPORTS, token, {"ids": "channel==MINE", "startDate": start, "endDate": end,
                                     "metrics": ",".join(METRICS), "dimensions": "video",
                                     "filters": "video==" + ",".join(ids[i:i + 200]), "maxResults": 200}, get)
        names = [h["name"] for h in body.get("columnHeaders", [])]
        for row in body.get("rows", []) or []:
            rec = dict(zip(names, row))
            out[rec.pop("video")] = rec
    return out


def retention(video_id: str, start: str, end: str, token: str, get=requests.get) -> list[list[float]]:
    """[[share of the video (0-1), share of viewers still watching], ...] (about 100 points)."""
    body = _get(REPORTS, token, {"ids": "channel==MINE", "startDate": start, "endDate": end,
                                 "metrics": "audienceWatchRatio", "dimensions": "elapsedVideoTimeRatio",
                                 "filters": f"video=={video_id}"}, get)
    return [[float(r[0]), float(r[1])] for r in body.get("rows", []) or []]


# ---------------------------------------------------------------- findings
def sentence_times(ep: dict, seconds: float) -> list[tuple[float, str]]:
    """(start second, sentence) for each sentence of a Short: from its saved render inputs (exact), else spread
    by word count over the narration (older videos)."""
    import json

    script = store.read(f"episodes/{ep['date']}/script.json") or {}
    beats = [b["say"] for b in script.get("beats", [])]
    base = ep.get("render_base") or ep.get("video") or ""
    inputs = store.path(base).with_suffix(".inputs.json") if base else None
    if inputs and inputs.is_file():
        tl = json.loads(inputs.read_text(encoding="utf-8"))["timeline"]
        return [(s["audio_start"], b) for s, b in zip(tl["scenes"], beats)]
    if not beats or not seconds:
        return []
    words = [max(1, len(b.split())) for b in beats]
    usable, t, out = max(1.0, seconds - 1.6), 0.3, []
    for w, b in zip(words, beats):
        out.append((round(t, 2), b))
        t += usable * w / sum(words)
    return out


def at(curve: list[list[float]], ratio: float) -> float | None:
    """Share still watching at a point (0-1 of the video), read off the curve."""
    if not curve:
        return None
    return min(curve, key=lambda p: abs(p[0] - ratio))[1]


def drops(curve: list[list[float]], seconds: float, n: int = 2) -> list[tuple[float, float]]:
    """The n steepest falls in the curve after the hook: [(second, share lost over ~1.5 s)]."""
    if len(curve) < 5 or not seconds:
        return []
    step = max(1, round(1.5 / seconds * len(curve)))
    falls = []
    for i in range(len(curve) - step):
        t = curve[i][0] * seconds
        if t < HOOK_SECONDS or curve[i + step][0] > 0.97:       # the hook and the end card are judged apart
            continue
        falls.append((round(t, 1), round(curve[i][1] - curve[i + step][1], 3)))
    falls.sort(key=lambda f: -f[1])
    picked = []
    for f in falls:
        if f[1] > 0.02 and all(abs(f[0] - p[0]) > 3 for p in picked):
            picked.append(f)
        if len(picked) == n:
            break
    return sorted(picked)


def sentence_at(times: list[tuple[float, str]], second: float) -> str:
    said = [s for t, s in times if t <= second + 0.2]
    return said[-1] if said else (times[0][1] if times else "")


def findings(rec: dict) -> dict:
    """Plain findings for one Short's record."""
    secs = rec.get("seconds") or 0
    curve = rec.get("retention") or []
    m = rec.get("metrics") or {}
    out = {"views": max(rec.get("live", {}).get("views", 0), int(m.get("views", 0) or 0)),
           "watched_pct": m.get("averageViewPercentage"), "subs": m.get("subscribersGained"),
           "likes": rec.get("live", {}).get("likes", 0), "comments": rec.get("live", {}).get("comments", 0),
           "shares": m.get("shares")}
    if curve and secs:
        out["hook"] = at(curve, HOOK_SECONDS / secs)
        out["end"] = at(curve, 0.95)
        out["drops"] = [(t, lost, sentence_at(rec.get("sentences", []), t)) for t, lost in drops(curve, secs)]
    return out


# ---------------------------------------------------------------- refresh
def published(now: float) -> list[dict]:
    """Published Shorts from the last KEEP_DAYS days, newest first."""
    from episodes import runner
    eps = [e for e in runner.all_episodes() if e.get("youtube_id") and e.get("status") == "published"
           and now - e.get("published_at", now) < KEEP_DAYS * 86400]
    return sorted(eps, key=lambda e: e.get("published_at", 0), reverse=True)


def refresh(now: float | None = None, token: str | None = None, get=requests.get) -> list[dict]:
    """Fetch the latest numbers for every followed Short and store them. Returns the records, newest first."""
    from services import youtube
    now = now or time.time()
    eps = published(now)
    if not eps:
        return []
    token = token or youtube.access_token()
    ids = [e["youtube_id"] for e in eps]
    live = live_counts(ids, token, get)
    end = datetime.fromtimestamp(now, IST).date()
    start = min(datetime.fromtimestamp(e["published_at"], IST).date() for e in eps)
    try:                                   # live counts still work when the Analytics API isn't switched on yet
        metrics, blocked = video_metrics(ids, start.isoformat(), end.isoformat(), token, get), ""
    except NotAllowed as exc:
        metrics, blocked = {}, str(exc)
    state = store.read("analytics/state.json") or {}
    store.write("analytics/state.json", {**state, "blocked": blocked})
    out = []
    for ep in eps:
        vid = ep["youtube_id"]
        old = store.read(f"analytics/videos/{vid}.json") or {}
        rec = {**old, "video_id": vid, "episode": ep["date"], "title": ep.get("title") or ep.get("topic", {}).get("title", ""),
               "url": ep.get("youtube_url", ""), "published_at": ep["published_at"], "updated": now,
               "live": live.get(vid, old.get("live", {})), "metrics": metrics.get(vid, old.get("metrics", {}))}
        rec["seconds"] = rec["live"].get("seconds") or old.get("seconds", 0)
        if now - ep["published_at"] > 2 * 86400 and not blocked:   # the curve only exists a couple of days in
            curve = retention(vid, datetime.fromtimestamp(ep["published_at"], IST).date().isoformat(), end.isoformat(),
                              token, get)
            rec["retention"] = curve or old.get("retention", [])
        rec["sentences"] = sentence_times(ep, rec["seconds"])
        history = old.get("history", [])
        day = end.isoformat()
        if not history or history[-1]["day"] != day:
            history.append({"day": day, "views": rec["live"].get("views", 0)})
        rec["history"] = history[-60:]
        store.write(f"analytics/videos/{vid}.json", rec)
        out.append(rec)
    return out


def stored(now: float | None = None) -> list[dict]:
    now = now or time.time()
    recs = [store.read(f"analytics/videos/{e['youtube_id']}.json") for e in published(now)]
    return [r for r in recs if r]


# ---------------------------------------------------------------- the report
def _share(v) -> str:
    """A share of viewers (0-1, above 1 when people rewatch) as a percentage."""
    return "–" if v is None else f"{float(v) * 100:.0f}%"


def _percent(v) -> str:
    """A value YouTube already gives in percent (averageViewPercentage)."""
    return "–" if v is None else f"{float(v):.0f}%"


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def short_line(rec: dict) -> str:
    f = findings(rec)
    bits = [f"{f['views']:,} views", f"{_percent(f['watched_pct'])} watched" if f.get("watched_pct") is not None else None,
            f"👍{f['likes']}", f"💬{f['comments']}", f"↗{f['shares']}" if f.get("shares") else None,
            f"+{f['subs']} subs" if f.get("subs") else None]
    return f"• {rec['title'][:60]}\n  " + " · ".join(b for b in bits if b)


def detail(rec: dict) -> list[str]:
    """Where people stay and leave in one Short."""
    f = findings(rec)
    if "hook" not in f:
        return ["  (where people leave shows up 2-3 days after publishing)"]
    lines = [f"  Hook: {_share(f['hook'])} still watching at {HOOK_SECONDS:.0f} s; {_share(f['end'])} reach the end"]
    for t, lost, said in f.get("drops", []):
        lines.append(f"  Drop at {_clock(t)} (−{lost * 100:.0f}%): “{said[:70]}”")
    return lines


def report(recs: list[dict], title: str, now: float | None = None, days: int | None = None) -> str:
    """The Telegram report: totals, each Short, and where people leave the newest ones."""
    now = now or time.time()
    if days:
        recs = [r for r in recs if now - r.get("published_at", 0) <= days * 86400] or recs[:3]
    if not recs:
        return f"📊 {title}\nNo published Shorts to measure yet."
    fs = [findings(r) for r in recs]
    views = sum(f["views"] for f in fs)
    subs = sum(int(f.get("subs") or 0) for f in fs)
    watched = [float(f["watched_pct"]) for f in fs if f.get("watched_pct") is not None]
    hooks = [f["hook"] for f in fs if f.get("hook") is not None]
    lines = [f"📊 {title}", f"{len(recs)} Shorts · {views:,} views · +{subs} subscribers"
             + (f" · {sum(watched) / len(watched):.0f}% watched on average" if watched else "")
             + (f" · hook holds {sum(hooks) / len(hooks) * 100:.0f}% at 3 s" if hooks else ""), ""]
    best = max(recs, key=lambda r: (findings(r).get("watched_pct") or 0, findings(r)["views"]))
    for r in recs[:8]:
        lines.append(short_line(r) + ("  ⭐" if r is best and len(recs) > 1 else ""))
        lines += detail(r)
    blocked = (store.read("analytics/state.json") or {}).get("blocked", "")
    if blocked:
        link = re.search(r"https://\S+?(?=\s|$)", blocked)
        lines += ["", "⚠️ How much people watch and where they leave need the YouTube Analytics API switched on in the "
                      "Google Cloud project (one click, then wait a few minutes):"
                  + (f"\n{link.group(0).rstrip('.')}" if link else f" {blocked[:200]}")]
    lines += ["", "Numbers from YouTube fill in over 2-3 days; views count from the moment of publishing."]
    return "\n".join(lines)[:4000]


# ---------------------------------------------------------------- when
def due(now: float) -> tuple[bool, bool]:
    """(refresh today?, send the weekly report?) from analytics/state.json."""
    state = store.read("analytics/state.json") or {}
    local = datetime.fromtimestamp(now, IST)
    today = local.date().isoformat()
    week = f"{local.isocalendar()[0]}-{local.isocalendar()[1]}"
    utc = datetime.fromtimestamp(now, timezone.utc)
    report_now = (utc.weekday() == REPORT_WEEKDAY and utc.hour + utc.minute / 60 >= REPORT_HOUR_UTC
                  and state.get("reported_week") != week)
    return state.get("refreshed_day") != today, report_now


def mark(now: float, refreshed: bool = False, reported: bool = False) -> None:
    state = store.read("analytics/state.json") or {}
    local = datetime.fromtimestamp(now, IST)
    if refreshed:
        state["refreshed_day"] = local.date().isoformat()
    if reported:
        state["reported_week"] = f"{local.isocalendar()[0]}-{local.isocalendar()[1]}"
    store.write("analytics/state.json", state)
