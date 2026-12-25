"""
Uploading to the OmniteK YouTube channel (YouTube Data API v3, plain HTTPS: no Google client library needed).

The login is the token made once by tools/youtube_login.py (WaveCraft's Google login app, the OmniteK channel
chosen), stored in the Modal secret "omnitek-youtube" and seen here as YOUTUBE_TOKEN_JSON. Each upload swaps
its long-lived refresh token for a short-lived access token, then sends the video in one resumable upload.

Quota: the Google project's 10,000 units a day are shared with WaveCraft; an upload costs 1,600.
"""
import json
import os
import re

import requests

TOKEN_ENV = "YOUTUBE_TOKEN_JSON"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
THUMB_MAX = 2 * 1024 * 1024     # YouTube's limit for a custom thumbnail
CATEGORY_TECH = "28"            # Science & Technology
TITLE_MAX, DESCRIPTION_MAX, TAGS_MAX = 100, 4900, 450


class NotConnected(RuntimeError):
    """No YouTube login yet (run tools/youtube_login.py)."""


class Refused(RuntimeError):
    """YouTube said no outright (403): e.g. a channel that isn't verified can't use custom thumbnails."""


def connected() -> bool:
    return bool(os.environ.get(TOKEN_ENV, "").strip())


def access_token(post=requests.post) -> str:
    raw = os.environ.get(TOKEN_ENV, "").strip()
    if not raw:
        raise NotConnected("YouTube isn't connected yet: run tools/youtube_login.py once")
    info = json.loads(raw)
    resp = post(info.get("token_uri") or "https://oauth2.googleapis.com/token", timeout=30, data={
        "client_id": info["client_id"], "client_secret": info["client_secret"],
        "refresh_token": info["refresh_token"], "grant_type": "refresh_token"})
    body = resp.json()
    if "access_token" not in body:
        raise RuntimeError(f"YouTube login refused: {body.get('error_description') or body.get('error') or body}")
    return body["access_token"]


def _clean(text: str, limit: int) -> str:
    text = re.sub(r"[<>]", "", " ".join(str(text or "").split()))          # YouTube rejects < and > in titles
    return text[:limit].rstrip()


_TITLE_STOP = {"what", "why", "how", "the", "and", "for", "with", "this", "that", "your", "does", "work", "works", "actually",
               "is", "are", "than", "you", "think", "myth", "fact", "happens", "means", "older", "into", "from", "just"}
MAX_HASHTAGS = 10                # YouTube ignores every hashtag on a video that has more than 15


def hashtags(script: dict) -> list[str]:
    """The description's hashtags: #Shorts, the series', this topic's own (the comedy judge picks them, else the
    title's key words), then two general ones. Clean, unique, at most MAX_HASHTAGS."""
    from script import series as series_lib
    topic = [str(h) for h in (script.get("hashtags") or [])]
    if not topic:
        topic = [w.capitalize() for w in re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", script.get("title", ""))
                 if w.lower() not in _TITLE_STOP][:4]
    out = []
    for h in ["#Shorts", series_lib.SERIES.get(script.get("series") or "", {}).get("tag", ""), *topic, "#tech", "#explained"]:
        clean = "#" + re.sub(r"[^A-Za-z0-9]", "", str(h))[:30]
        if len(clean) > 2 and clean.lower() not in {x.lower() for x in out}:
            out.append(clean)
    return out[:MAX_HASHTAGS]


def short_metadata(script: dict, music: dict | None = None) -> dict:
    """Title, description and tags for a Short from its script: the comment question first, the hook, the music
    credited as its licence requires (voice/music.py), and topic hashtags (owner, 2026-12-09: no sources list,
    topic-specific tags instead); #Shorts so it's filed as one."""
    title = _clean(script.get("title") or "OmniteK", TITLE_MAX - 8)
    if "#shorts" not in title.lower():
        title = f"{title} #Shorts"
    beats = script.get("beats") or []
    hook = " ".join(b["say"] for b in beats[:2]) if beats else ""
    lines = ([f"{script['question']} Tell me in the comments 👇", ""] if script.get("question") else [])   # comments first
    lines += [hook]
    if music and music.get("credit"):
        lines += ["", "Music:", music["credit"]]
    if script.get("credits"):                         # downloaded 3D models: CC-BY needs the author named
        lines += ["", "3D models:", *[str(c) for c in script["credits"]]]
        if any("CC-BY" in str(c) for c in script["credits"]):
            lines.append("Licence: https://creativecommons.org/licenses/by/4.0/")
    lines += ["", " ".join(hashtags(script))]
    description = "\n".join(lines)
    description = re.sub(r"[<>]", "", description)[:DESCRIPTION_MAX]
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9+.-]{2,}", script.get("title", "")) if w.lower() not in _TITLE_STOP]
    topic_words = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", h.lstrip("#")).lower() for h in hashtags(script)
                   if h.lower() not in ("#shorts", "#tech", "#explained")]
    tags, total = [], 0
    for tag in [*dict.fromkeys([*topic_words, *(w.lower() for w in words)]), "tech explained", "ai", "omnitek", "shorts"]:
        if total + len(tag) + 1 > TAGS_MAX:
            break
        tags.append(tag)
        total += len(tag) + 1
    return {"title": title, "description": description, "tags": tags}


def _clock(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def long_metadata(script: dict, chapter_seconds: list[float]) -> dict:
    """Title, description and tags for a LONG video (script/long_writer.py): a regular video, so no #Shorts. The
    logline, the closing question for the comments, YouTube chapters (each chapter's start: YouTube needs the first
    at 0:00, at least 3, each 10 s or longer, else it shows none), model credits, topic hashtags."""
    title = _clean(script.get("title") or "OmniteK", TITLE_MAX)
    lines = [str(script.get("logline") or "").strip()]
    last = [b for b in (script.get("chapters") or [{}])[-1].get("beats") or [] if not b.get("cta")]
    question = next((b["say"] for b in reversed(last) if b.get("say", "").rstrip().endswith("?")), "")
    if question:
        lines += ["", f"{question} Tell me in the comments 👇"]
    names = [str(c.get("title") or f"Chapter {i}") for i, c in enumerate(script.get("chapters") or [], 1)]
    if len(names) >= 3 and len(chapter_seconds) == len(names) and all(x >= 10 for x in chapter_seconds):
        t, marks = 0.0, []
        for name, secs in zip(names, chapter_seconds):
            marks.append(f"{_clock(t)} {_clean(name, 80)}")
            t += secs
        lines += ["", "Chapters:", *marks]
    if script.get("credits"):
        lines += ["", "3D models:", *[str(c) for c in script["credits"]]]
        if any("CC-BY" in str(c) for c in script["credits"]):
            lines.append("Licence: https://creativecommons.org/licenses/by/4.0/")
    tags_ = [h for h in hashtags(script) if h.lower() != "#shorts"]
    lines += ["", " ".join(tags_)]
    description = re.sub(r"[<>]", "", "\n".join(x for x in lines if x is not None).strip())[:DESCRIPTION_MAX]
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9+.-]{2,}", script.get("title", "")) if w.lower() not in _TITLE_STOP]
    tags, total = [], 0
    for tag in [*dict.fromkeys(w.lower() for w in words), "tech explained", "ai", "omnitek", "explainer", "animated"]:
        if total + len(tag) + 1 > TAGS_MAX:
            break
        tags.append(tag)
        total += len(tag) + 1
    return {"title": title, "description": description, "tags": tags}


def watch_url(video_id: str) -> str:
    """A regular video's link (upload() returns the Shorts form, which YouTube redirects for long videos)."""
    return f"https://youtube.com/watch?v={video_id}"


def upload(video: bytes, title: str, description: str, tags: list[str], privacy: str = "public",
           publish_at: str | None = None, post=requests.post, put=requests.put) -> dict:
    """Upload one video. publish_at (RFC 3339, UTC) schedules it (it stays private until then).
    Returns {"id", "url"}."""
    token = access_token(post)
    status = {"privacyStatus": "private" if publish_at else privacy, "selfDeclaredMadeForKids": False,
              "embeddable": True, "license": "youtube"}
    if publish_at:
        status["publishAt"] = publish_at
    meta = {"snippet": {"title": _clean(title, TITLE_MAX), "description": description, "tags": tags,
                        "categoryId": CATEGORY_TECH, "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": status}
    start = post(f"{UPLOAD_URL}?uploadType=resumable&part=snippet,status", json=meta, timeout=60,
                 headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Type": "video/mp4",
                          "X-Upload-Content-Length": str(len(video))})
    if start.status_code >= 300 or not start.headers.get("Location"):
        raise RuntimeError(f"YouTube refused the upload ({start.status_code}): {start.text[:300]}")
    done = put(start.headers["Location"], data=video, timeout=900,
               headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"})
    if done.status_code >= 300:
        raise RuntimeError(f"YouTube upload failed ({done.status_code}): {done.text[:300]}")
    video_id = done.json()["id"]
    return {"id": video_id, "url": f"https://youtube.com/shorts/{video_id}"}


def set_thumbnail(video_id: str, image: bytes, post=requests.post) -> None:
    """A video's custom thumbnail (a JPEG up to 2 MB; 50 quota units). For a Short, set it once YouTube has
    processed the video (episodes/runner.py set_thumbnails waits): set earlier it may silently not stick."""
    if len(image) > THUMB_MAX:
        raise ValueError(f"thumbnail is {len(image):,} bytes, over YouTube's 2 MB")
    token = access_token(post)
    resp = post(f"{THUMB_URL}?videoId={video_id}&uploadType=media", data=image, timeout=120,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"})
    if resp.status_code == 403:
        raise Refused(f"YouTube refused the thumbnail (403): {resp.text[:300]}")
    if resp.status_code >= 300:
        raise RuntimeError(f"YouTube thumbnail failed ({resp.status_code}): {resp.text[:300]}")
