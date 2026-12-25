"""
Facebook Page Reels and Instagram Reels for OmniteK's Shorts (owner, 2026-12-10: "I have changed the YT page and
Instagram pages of WaveCraft to OmniteK. Connect OmniteK to where WaveCraft was uploading for fb and insta ...
Consider the fb and insta pages as fresh").

The same Meta Graph API calls WaveCraft's tested social/platforms/{facebook,instagram}.py make, reduced to what
OmniteK needs: the Short's own video file (from the Volume) posted natively as a Reel on both, the Instagram one
through the Facebook Page it's linked to, so one Page token that never expires does both. The token is WaveCraft's
(the renamed Page): the `ytauto-social` Modal secret's SOCIAL_WAVECRAFT_FACEBOOK_PAGE_TOKEN, which modal_app hands to
this module alone as OMNITEK_META_PAGE_TOKEN. It is never printed or logged.

Captions: the YouTube Short's title and description (the comment question, music credit, hashtags). Facebook
Reels can't hold a clickable link, so the YouTube link goes in the Page's first comment; Instagram captions can't
either, so they say "link in bio".
"""
import os
import time
from pathlib import Path

import requests

PAGE_ID = "1313237361876603"         # the Facebook Page (WaveCraft's, renamed OmniteK); its Instagram is linked
GRAPH = "https://graph.facebook.com/v25.0"
RUPLOAD = "https://rupload.facebook.com"
TOKEN_ENV = "OMNITEK_META_PAGE_TOKEN"
PLATFORMS = ("facebook", "instagram")
IG_HASHTAGS = 5                       # Instagram ignores more than five
UPLOAD_TRIES = 4                      # Instagram upload tries per container (it fails at random)
UPLOAD_WAIT = 5                       # seconds, growing with each try
TIMEOUT = 60


class SocialError(RuntimeError):
    pass


def _token() -> str:
    tok = os.environ.get(TOKEN_ENV, "").strip()
    if not tok:
        raise SocialError("the Facebook Page token isn't available in this container")
    return tok


def _clean(text: str) -> str:
    tok = os.environ.get(TOKEN_ENV, "").strip()
    return text.replace(tok, "***") if tok else text


def _call(method: str, url: str, **kw) -> dict:
    try:
        r = requests.request(method, url, timeout=kw.pop("timeout", TIMEOUT), **kw)
    except requests.RequestException as exc:
        raise SocialError(_clean(f"{type(exc).__name__}: {exc}")[:300]) from None
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text[:300]}
    if r.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        err = data.get("error") if isinstance(data, dict) else None
        msg = (err or {}).get("message") if isinstance(err, dict) else str(data)[:300]
        raise SocialError(_clean(f"Meta said {r.status_code}: {msg}")[:400])
    return data


def _upload(url: str, tok: str, data: bytes) -> dict:
    """Meta's resumable upload, the whole file in one go, sent as a stream: Instagram refuses the same bytes sent
    as one block ("ProcessingFailedError", measured 2026-12-10) and accepts them streamed, as WaveCraft sent them."""
    import io
    return _call("POST", url, data=io.BytesIO(data), timeout=600,
                 headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(len(data))})


def _wait(check, what: str, timeout: float = 900, every: float = 10) -> None:
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return
        time.sleep(every)
    raise SocialError(f"{what} didn't finish in {int(timeout / 60)} minutes")


def check(page_id: str) -> dict:
    """The Page's name and its linked Instagram account: proves the token and the link work."""
    tok = _token()
    page = _call("GET", f"{GRAPH}/{page_id}", params={"fields": "name,instagram_business_account", "access_token": tok})
    ig = (page.get("instagram_business_account") or {}).get("id")
    user = _call("GET", f"{GRAPH}/{ig}", params={"fields": "username", "access_token": tok}).get("username") if ig else ""
    return {"page": page.get("name", ""), "instagram": user, "instagram_id": ig or ""}


def captions(meta: dict, youtube_url: str) -> dict:
    """{"facebook", "facebook_comment", "instagram"} from the YouTube Short's metadata (services/youtube.py)."""
    title = meta.get("title", "").replace("#Shorts", "").strip()
    desc = meta.get("description", "").strip()
    fb = f"{title}\n\n{desc}\n\n▶ Watch it on YouTube: link in the comments"[:2000]
    lines, kept = [], 0
    for line in desc.splitlines():                     # Instagram: at most five hashtags
        words = []
        for w in line.split():
            if w.startswith("#"):
                if kept >= IG_HASHTAGS:
                    continue
                kept += 1
            words.append(w)
        lines.append(" ".join(words))
    ig = f"{title}\n\n" + "\n".join(lines).strip() + "\n\n▶ More on YouTube: link in bio"
    return {"facebook": fb, "facebook_comment": f"▶ Watch it on YouTube: {youtube_url}", "instagram": ig[:2200]}


def cover_url(page_id: str, cover: bytes) -> str:
    """A public link to the cover image (Instagram fetches a Reel's cover from a URL): the image goes up as an
    UNPUBLISHED photo on the Page (never shown on the Page itself) and its CDN link comes back."""
    tok = _token()
    photo = _call("POST", f"{GRAPH}/{page_id}/photos", data={"published": "false", "temporary": "true", "access_token": tok},
                  files={"source": ("cover.jpg", cover, "image/jpeg")})
    pid = str(photo["id"])
    images = _call("GET", f"{GRAPH}/{pid}", params={"fields": "images", "access_token": tok}).get("images") or []
    if not images:
        raise SocialError("Facebook kept the cover image but gave no link to it")
    return max(images, key=lambda i: i.get("width", 0) * i.get("height", 0))["source"]


def post_facebook(page_id: str, video: bytes, text: str, comment: str = "", cover: bytes | None = None) -> dict:
    """A Page Reel, then the YouTube link as the Page's first comment, then our own cover (owner, 2026-12-18: the
    custom thumbnail goes wherever it's allowed). {"url", "id", "note"}."""
    tok = _token()
    start = _call("POST", f"{GRAPH}/{page_id}/video_reels", data={"upload_phase": "start", "access_token": tok})
    vid = str(start["video_id"])
    sent = _upload(start.get("upload_url") or f"{RUPLOAD}/video-upload/v25.0/{vid}", tok, video)
    if sent.get("success") is False:
        raise SocialError(f"Facebook didn't accept the upload: {sent}")
    _call("POST", f"{GRAPH}/{page_id}/video_reels", data={"upload_phase": "finish", "video_id": vid,
                                                          "video_state": "PUBLISHED", "description": text,
                                                          "access_token": tok})

    def published():
        st = _call("GET", f"{GRAPH}/{vid}", params={"fields": "status", "access_token": tok}).get("status") or {}
        phases = [st.get(k) or {} for k in ("uploading_phase", "processing_phase", "publishing_phase")]
        if st.get("video_status") == "error" or any(p.get("status") == "error" for p in phases):
            raise SocialError(f"Facebook couldn't process the Reel: {st}")
        return (st.get("publishing_phase") or {}).get("status") == "complete"
    _wait(published, "Facebook's Reel processing")
    notes = []
    if comment:
        try:
            _call("POST", f"{GRAPH}/{vid}/comments", data={"message": comment, "access_token": tok})
        except SocialError as exc:
            notes.append(f"the Reel is up, but the link comment failed: {exc}")
    if cover:
        try:
            _call("POST", f"{GRAPH}/{vid}/thumbnails", data={"is_preferred": "true", "access_token": tok},
                  files={"source": ("cover.jpg", cover, "image/jpeg")})
        except SocialError as exc:
            notes.append(f"the Reel is up, but its cover wasn't set: {exc}")
    return {"url": f"https://www.facebook.com/reel/{vid}", "id": vid, "note": "; ".join(notes)}


def post_instagram(page_id: str, video: bytes, text: str, cover: bytes | None = None) -> dict:
    """An Instagram Reel through the linked Page (direct upload), with our own cover if there is one.
    {"url", "id", "note"}."""
    tok = _token()
    extra, note = {}, ""
    if cover:
        try:
            extra["cover_url"] = cover_url(page_id, cover)
        except SocialError as exc:
            note = f"posted with Instagram's own cover: {exc}"
    page = _call("GET", f"{GRAPH}/{page_id}", params={"fields": "instagram_business_account", "access_token": tok})
    uid = (page.get("instagram_business_account") or {}).get("id")
    if not uid:
        raise SocialError("the Facebook Page has no Instagram account linked to it")
    # Instagram's upload step fails at random ("ProcessingFailedError", 2026-12-10: the first upload into a fresh
    # container failed, the same upload a moment later worked). So: a few tries per container, a short wait between,
    # then a fresh container.
    cid, last = "", None
    for container in range(2):
        box = _call("POST", f"{GRAPH}/{uid}/media", data={"media_type": "REELS", "caption": text, "share_to_feed": "true",
                                                          "upload_type": "resumable", "access_token": tok, **extra})
        cid = str(box["id"])
        url = box.get("uri") or f"{RUPLOAD}/ig-api-upload/v25.0/{cid}"
        for attempt in range(UPLOAD_TRIES):
            time.sleep(UPLOAD_WAIT * (attempt + 1))      # give the new container a moment before (re)sending
            try:
                sent = _upload(url, tok, video)
            except SocialError as exc:
                last = exc
                continue
            if sent.get("success") is not False:
                last = None
                break
            last = SocialError(f"Instagram didn't accept the upload: {sent}")
        if last is None:
            break
    if last is not None:
        raise last

    def ready():
        st = _call("GET", f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": tok})
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise SocialError(f"Instagram couldn't process the Reel: {st.get('status') or st.get('status_code')}")
        return st.get("status_code") in ("FINISHED", "PUBLISHED")
    _wait(ready, "Instagram's Reel processing")
    mid = str(_call("POST", f"{GRAPH}/{uid}/media_publish", data={"creation_id": cid, "access_token": tok})["id"])
    try:
        link = _call("GET", f"{GRAPH}/{mid}", params={"fields": "permalink", "access_token": tok}).get("permalink", "")
    except SocialError:
        link = ""
    return {"url": link, "id": mid, "note": note}


# ---------------------------------------------------------------- which Shorts still need sharing
MAX_TRIES = 3


def pending(episodes: list[dict]) -> list[dict]:
    """Published Shorts asked to be shared (ep["share"]) that still miss a platform, oldest first."""
    out = []
    for ep in sorted(episodes, key=lambda e: e.get("published_at") or 0):
        if ep.get("status") != "published" or not ep.get("share") or not ep.get("video"):
            continue
        done = ep.get("social") or {}
        if any(not (done.get(p) or {}).get("url") and (done.get(p) or {}).get("tries", 0) < MAX_TRIES for p in PLATFORMS):
            out.append(ep)
    return out


HIDDEN = ("private", "unlisted")


def next_up(waiting: list[dict], states: dict) -> tuple[dict | None, list[dict]]:
    """(the Short to post now, the ones still hidden on YouTube). A private or unlisted one keeps waiting until it's
    made public and never holds up the others (owner, 2026-12-13: "sometimes fb and insta posts don't go out": they
    upload as private and are made public by hand, and a check in between used to drop them for good)."""
    hidden = [e for e in waiting if states.get(e["date"]) in HIDDEN]
    return next((e for e in waiting if e not in hidden), None), hidden


def on_youtube(episodes: list[dict]) -> dict:
    """{episode date: "public" | "private" | "unlisted" | "gone"} from YouTube right now."""
    from services import analytics, youtube
    ids = {e["date"]: e.get("youtube_id") for e in episodes if e.get("youtube_id")}
    found = analytics.privacy([v for v in ids.values() if v], youtube.access_token())
    return {k: found.get(v, "gone") for k, v in ids.items()}


def unshared(episodes: list[dict]) -> list[dict]:
    """Published Shorts never shared to Facebook or Instagram, oldest first."""
    return [ep for ep in sorted(episodes, key=lambda e: e.get("published_at") or 0)
            if ep.get("status") == "published" and ep.get("video")
            and not any((ep.get("social") or {}).get(p, {}).get("url") for p in PLATFORMS)]


def summary(ep: dict) -> str:
    done = ep.get("social") or {}
    parts = []
    for p in PLATFORMS:
        rec = done.get(p) or {}
        parts.append(f"{p.title()}: " + (rec.get("url") or (f"failed ({rec.get('error', '')[:80]})" if rec.get("error") else "waiting")))
    return " · ".join(parts)
