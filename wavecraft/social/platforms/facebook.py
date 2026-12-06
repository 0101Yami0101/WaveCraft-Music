"""
A Facebook Page: the clip as a Reel, then a first comment from the Page
with the clickable YouTube link (links in a Reel's description aren't).
With no clip, a normal Page post with the link.

Set-up (SOCIAL.md has the steps): a Page, a Meta app in Development mode
with you as its admin, and a Page token from `python -m social auth meta`.
A Page token made that way doesn't expire.
"""
from social import captions, http
from social.http import PlatformError
from social.platforms.base import Limits, Platform, Posted
from social.platforms.meta import GRAPH_VERSION, graph, upload


class Facebook(Platform):
    name = "facebook"
    label = "Facebook Page"
    limits = Limits(text=2000, hashtags=3, video_seconds=90, video_mb=200)   # API Reels run 3-90 s
    secrets = ("page_token",)
    settings = ("page_id",)
    caption = ("{name} · {genre}\n{tagline}\n\n{description}\n\n"
               "▶ Full song on YouTube: link in the comments\n{hashtags}\n{disclosure}")
    comment = "▶ Full song on YouTube: {youtube}"

    def token(self, key: str = "page_token") -> str:
        return super().token(key)

    def check(self) -> str:
        page = http.json_of(http.call("GET", f"{graph(self.cfg)}/{self.cfg.get('page_id')}",
                                      params={"fields": "name", "access_token": self.token()}))
        return f'Page "{page.get("name")}"'

    def publish(self, post, release, ctx) -> Posted:
        api, page, tok = graph(self.cfg), self.cfg.get("page_id"), self.token()
        if not post.clip:
            out = http.json_of(http.call("POST", f"{api}/{page}/feed", data={
                "message": post.text, "link": post.link, "access_token": tok}))
            return Posted(url=f"https://www.facebook.com/{out['id']}", id=out["id"])

        start = http.json_of(http.call("POST", f"{api}/{page}/video_reels",
                                       data={"upload_phase": "start", "access_token": tok}))
        vid = str(start["video_id"])
        version = self.cfg.get("graph_version", GRAPH_VERSION)
        sent = upload(start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{version}/{vid}",
                      tok, post.clip)
        if sent.get("success") is False:
            raise PlatformError(f"Facebook didn't accept the upload: {sent}")
        http.call("POST", f"{api}/{page}/video_reels", data={
            "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
            "description": post.text, "access_token": tok})

        def published():
            status = http.json_of(http.call("GET", f"{api}/{vid}", params={
                "fields": "status", "access_token": tok})).get("status") or {}
            phases = [status.get(k) or {} for k in ("uploading_phase", "processing_phase", "publishing_phase")]
            if status.get("video_status") == "error" or any(p.get("status") == "error" for p in phases):
                raise PlatformError(f"Facebook couldn't process the Reel: {status}")
            return (status.get("publishing_phase") or {}).get("status") == "complete"

        http.wait_until(published, timeout=900, every=10, what="Facebook's Reel processing")

        note = ""
        if self.cfg.get("comment_link", True):
            text = captions.fill(self.cfg.get("comment") or self.comment, release, self.profile)
            try:
                http.call("POST", f"{api}/{vid}/comments", data={"message": text, "access_token": tok})
            except PlatformError as exc:
                note = f"the Reel is up, but the link comment failed: {exc}"
        return Posted(url=f"https://www.facebook.com/reel/{vid}", id=vid, note=note)
