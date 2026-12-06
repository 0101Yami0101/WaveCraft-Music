"""
Threads: the clip as a native video, or, when there's no public copy of the
clip, the YouTube link with its preview card. Threads only takes video by
URL, never as an upload, so native video needs the hub switched on. It
counts one topic tag per post.

Set-up: a Meta app with the "Access the Threads API" use case, your Threads
account added under App roles as a Threads Tester (accept the invite in
Threads: Settings -> Account -> Website permissions), then a token from the
app's Threads settings. `python -m social auth threads` turns a short-lived
token into a 60-day one; after that it's refreshed automatically.
"""
from social import http
from social.http import PlatformError
from social.platforms.base import Limits, Platform, Posted
from social.platforms.meta import permalink, refresh_weekly

API = "https://graph.threads.net/v1.0"
REFRESH_URL = "https://graph.threads.net/refresh_access_token"


class Threads(Platform):
    name = "threads"
    label = "Threads"
    limits = Limits(text=500, hashtags=1)            # no upload: video goes by URL (the hub)
    secrets = ("access_token",)

    def _user(self, tok: str) -> str:
        if self.cfg.get("user_id"):
            return str(self.cfg.get("user_id"))
        return str(http.json_of(http.call("GET", f"{API}/me", params={
            "fields": "id", "access_token": tok}))["id"])

    def check(self) -> str:
        refresh_weekly(self, REFRESH_URL, "th_refresh_token")
        me = http.json_of(http.call("GET", f"{API}/me", params={
            "fields": "id,username", "access_token": self.token()}))
        return f"@{me.get('username')} (user id {me.get('id')})"

    def publish(self, post, release, ctx) -> Posted:
        refresh_weekly(self, REFRESH_URL, "th_refresh_token")
        tok = self.token()
        uid = self._user(tok)
        if ctx.clip_url:
            params = {"media_type": "VIDEO", "video_url": ctx.clip_url, "text": post.text}
        else:
            params = {"media_type": "TEXT", "text": post.text, "link_attachment": post.link}
        box = str(http.json_of(http.call("POST", f"{API}/{uid}/threads",
                                         data={**params, "access_token": tok}))["id"])

        def ready():
            st = http.json_of(http.call("GET", f"{API}/{box}", params={
                "fields": "status,error_message", "access_token": tok}))
            if st.get("status") in ("ERROR", "EXPIRED"):
                raise PlatformError(f"Threads couldn't process it: {st.get('error_message') or st.get('status')}")
            return st.get("status") in ("FINISHED", "PUBLISHED")

        # Meta suggests waiting ~30 s before publishing; polling covers that.
        http.wait_until(ready, timeout=600, every=10, what="Threads' processing")
        pid = str(http.json_of(http.call("POST", f"{API}/{uid}/threads_publish", data={
            "creation_id": box, "access_token": tok}))["id"])
        return Posted(url=permalink(f"{API}/{pid}", tok), id=pid)
