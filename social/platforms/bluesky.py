"""
Bluesky: the clip as a native video, with a clickable link and hashtags.
With no clip, the YouTube link goes out as a preview card instead.

Set-up: Settings -> Privacy and security -> App passwords -> Add. The
profile's `handle` is the account, e.g. "wavecraft.bsky.social".
"""
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from social import http
from social.http import PlatformError
from social.platforms.base import Limits, Platform, Posted, dimensions

VIDEO_SERVICE = "https://video.bsky.app"
_URL = re.compile(r"https?://\S+")
_TAG = re.compile(r"(?:^|\s)(#[^\s#]+)")
_TRAILING = ".,;:!?)\"'"


def facets(text: str) -> list:
    """Links and hashtags marked up the way Bluesky wants them: by UTF-8 byte offsets."""
    def span(start: int, end: int) -> dict:
        return {"byteStart": len(text[:start].encode("utf-8")),
                "byteEnd": len(text[:end].encode("utf-8"))}

    out = []
    for m in _URL.finditer(text):
        url = m.group(0).rstrip(_TRAILING)
        out.append({"index": span(m.start(), m.start() + len(url)),
                    "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]})
    for m in _TAG.finditer(text):
        tag = m.group(1).rstrip(_TRAILING)
        if len(tag) < 2 or tag[1:].isdigit():
            continue
        out.append({"index": span(m.start(1), m.start(1) + len(tag)),
                    "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": tag[1:]}]})
    return out


def _pds(session: dict) -> str:
    """The server that actually holds the account (bsky.social only fronts for it)."""
    doc = session.get("didDoc") or {}
    if not doc.get("service"):
        try:
            doc = http.json_of(http.call("GET", f"https://plc.directory/{session['did']}", timeout=30))
        except (PlatformError, KeyError):
            return ""
    for svc in doc.get("service", []):
        if str(svc.get("id", "")).endswith("#atproto_pds"):
            return str(svc.get("serviceEndpoint", "")).rstrip("/")
    return ""


class Bluesky(Platform):
    name = "bluesky"
    label = "Bluesky"
    limits = Limits(text=300, hashtags=3, video_seconds=180, video_mb=100)
    secrets = ("app_password",)
    settings = ("handle",)

    def _login(self) -> tuple:
        service = str(self.cfg.get("service", "https://bsky.social")).rstrip("/")
        session = http.json_of(http.call(
            "POST", f"{service}/xrpc/com.atproto.server.createSession",
            json={"identifier": self.cfg.get("handle"), "password": self.token("app_password")}))
        return session, _pds(session) or service

    def check(self) -> str:
        session, _ = self._login()
        return f"@{session.get('handle')}"

    def publish(self, post, release, ctx) -> Posted:
        session, pds = self._login()
        auth = {"Authorization": f"Bearer {session['accessJwt']}"}
        if post.clip:
            width, height = dimensions(post.clip)
            embed = {"$type": "app.bsky.embed.video",
                     "video": self._upload_video(post.clip, session, pds, auth),
                     "alt": f"Music video teaser: {release.name}"[:1000],
                     "aspectRatio": {"width": width, "height": height}}
        else:
            embed = self._link_card(release, pds, auth)

        record = {
            "$type": "app.bsky.feed.post",
            "text": post.text,
            "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "langs": [self.profile.language],
            "embed": embed,
        }
        marks = facets(post.text)
        if marks:
            record["facets"] = marks
        out = http.json_of(http.call(
            "POST", f"{pds}/xrpc/com.atproto.repo.createRecord", headers=auth,
            json={"repo": session["did"], "collection": "app.bsky.feed.post", "record": record}))
        rkey = out["uri"].rsplit("/", 1)[-1]
        return Posted(url=f"https://bsky.app/profile/{session.get('handle')}/post/{rkey}", id=out["uri"])

    # --- video ---

    def _service_token(self, pds: str, auth: dict, aud: str, lxm: str) -> str:
        return http.json_of(http.call(
            "GET", f"{pds}/xrpc/com.atproto.server.getServiceAuth", headers=auth,
            params={"aud": aud, "lxm": lxm, "exp": int(time.time()) + 1800}))["token"]

    def _upload_video(self, clip: Path, session: dict, pds: str, auth: dict) -> dict:
        # The token is minted for the account's own server, not the video service.
        token = self._service_token(pds, auth, f"did:web:{urlparse(pds).hostname}",
                                    "com.atproto.repo.uploadBlob")
        r = http.call(
            "POST", f"{VIDEO_SERVICE}/xrpc/app.bsky.video.uploadVideo",
            params={"did": session["did"], "name": Path(clip).name},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"},
            data=Path(clip).read_bytes(),
            accept=(409,),                 # 409: this exact video was uploaded before
        )
        job = http.json_of(r)
        job = job.get("jobStatus", job)
        if job.get("blob"):
            return job["blob"]
        job_id = job.get("jobId")
        if not job_id:
            raise PlatformError(f"Bluesky didn't take the video: {http.describe(r)}")

        def done():
            status = self._job_status(job_id, pds, auth)
            if status.get("state") == "JOB_STATE_FAILED":
                raise PlatformError(f"Bluesky couldn't process the video: "
                                    f"{status.get('error') or status.get('message')}")
            return status.get("blob")

        return http.wait_until(done, timeout=600, every=4, what="Bluesky's video processing")

    def _job_status(self, job_id: str, pds: str, auth: dict) -> dict:
        url = f"{VIDEO_SERVICE}/xrpc/app.bsky.video.getJobStatus"
        r = http.call("GET", url, params={"jobId": job_id}, accept=(401,))
        if r.status_code == 401:
            token = self._service_token(pds, auth, "did:web:video.bsky.app", "app.bsky.video.getJobStatus")
            r = http.call("GET", url, params={"jobId": job_id}, headers={"Authorization": f"Bearer {token}"})
        return http.json_of(r).get("jobStatus", {})

    # --- link card ---

    def _link_card(self, release, pds: str, auth: dict) -> dict:
        card = {"uri": release.youtube_url, "title": release.title or release.name,
                "description": release.tagline or release.description or ""}
        for url in (release.thumbnail_url, release.thumbnail_url.replace("maxresdefault", "hqdefault")):
            try:
                img = http.call("GET", url, timeout=30).content
                if len(img) > 950_000:                   # Bluesky's image cap is ~1 MB
                    continue
                card["thumb"] = http.json_of(http.call(
                    "POST", f"{pds}/xrpc/com.atproto.repo.uploadBlob",
                    headers={**auth, "Content-Type": "image/jpeg"}, data=img))["blob"]
                break
            except PlatformError:
                continue
        return {"$type": "app.bsky.embed.external", "external": card}
