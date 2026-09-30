"""
Instagram Reels. Captions can't hold clickable links, so they point people
to the link in bio (the hub's /latest, or your channel).

Two ways in, chosen by the profile's `login`:

  "facebook"   (default) through the Facebook Page the account is linked to.
               The clip uploads straight from here, and the Page token,
               shared with the facebook platform, never expires.
  "instagram"  Instagram Login. Its token lasts 60 days and is refreshed
               automatically, but Instagram will only fetch the video from
               a public URL, so the hub has to be on.

Either way the account has to be a professional (Business) account.
"""
from social import http
from social.http import PlatformError, Skip
from social.platforms.base import Limits, Platform, Posted
from social.platforms.meta import GRAPH_VERSION, graph, permalink, refresh_weekly, upload


class Instagram(Platform):
    name = "instagram"
    label = "Instagram Reels"
    limits = Limits(text=2200, hashtags=5, video_seconds=90, video_mb=300)   # more than 5 hashtags are ignored
    secrets = ("access_token",)
    caption = "{tagline}\n{name} · {genre}\n\n▶ Full song on YouTube: link in bio\n\n{hashtags}\n{disclosure}"

    @property
    def via_facebook(self) -> bool:
        return str(self.cfg.get("login", "facebook")).lower() == "facebook"

    def _api(self) -> str:
        return graph(self.cfg, "graph.facebook.com" if self.via_facebook else "graph.instagram.com")

    def missing(self) -> list:
        gaps = super().missing()
        if self.via_facebook and not (self.cfg.get("page_id") or self.cfg.get("user_id")):
            gaps.append(f"page_id (profiles/{self.profile.name}.toml)")
        return gaps

    def _refresh(self) -> None:
        if not self.via_facebook:                       # Page tokens don't expire
            refresh_weekly(self, "https://graph.instagram.com/refresh_access_token", "ig_refresh_token")

    def _user(self, tok: str) -> str:
        if self.cfg.get("user_id"):
            return str(self.cfg.get("user_id"))
        if self.via_facebook:
            page = http.json_of(http.call("GET", f"{self._api()}/{self.cfg.get('page_id')}", params={
                "fields": "instagram_business_account", "access_token": tok}))
            acct = (page.get("instagram_business_account") or {}).get("id")
            if not acct:
                raise PlatformError("that Page has no Instagram account linked to it "
                                    "(link them in Meta Business Suite or Instagram's settings)")
            return str(acct)
        me = http.json_of(http.call("GET", f"{self._api()}/me", params={
            "fields": "user_id,username", "access_token": tok}))
        return str(me.get("user_id") or me.get("id"))

    def check(self) -> str:
        self._refresh()
        tok = self.token()
        uid = self._user(tok)
        me = http.json_of(http.call("GET", f"{self._api()}/{uid}", params={
            "fields": "username", "access_token": tok}))
        return f"@{me.get('username')} (Instagram id {uid})"

    def compose(self, release, ctx):
        post = super().compose(release, ctx)
        if not post.clip:
            raise Skip("Instagram only takes video, and this release has no clip")
        return post

    def publish(self, post, release, ctx) -> Posted:
        self._refresh()
        tok, api = self.token(), self._api()
        uid = self._user(tok)
        params = {"media_type": "REELS", "caption": post.text, "share_to_feed": "true", "access_token": tok}
        if self.via_facebook:
            params["upload_type"] = "resumable"
        elif ctx.clip_url:
            params["video_url"] = ctx.clip_url
        else:
            raise PlatformError('with login = "instagram", Instagram fetches the clip from a public URL: '
                                'turn the hub on, or use login = "facebook"')

        box = http.json_of(http.call("POST", f"{api}/{uid}/media", data=params))
        cid = str(box["id"])
        if self.via_facebook:
            version = self.cfg.get("graph_version", GRAPH_VERSION)
            sent = upload(box.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{version}/{cid}",
                          tok, post.clip)
            if sent.get("success") is False:
                raise PlatformError(f"Instagram didn't accept the upload: {sent}")

        def ready():
            st = http.json_of(http.call("GET", f"{api}/{cid}", params={
                "fields": "status_code,status", "access_token": tok}))
            code = st.get("status_code")
            if code in ("ERROR", "EXPIRED"):
                raise PlatformError(f"Instagram couldn't process the Reel: {st.get('status') or code}")
            return code in ("FINISHED", "PUBLISHED")

        http.wait_until(ready, timeout=900, every=10, what="Instagram's Reel processing")
        mid = str(http.json_of(http.call("POST", f"{api}/{uid}/media_publish", data={
            "creation_id": cid, "access_token": tok}))["id"])
        return Posted(url=permalink(f"{api}/{mid}", tok), id=mid)
