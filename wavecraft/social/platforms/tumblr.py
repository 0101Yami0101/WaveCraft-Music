"""
Tumblr: a video post with the song's link card, and tags kept apart from
the text, the way Tumblr does it.

Set-up: register an app at https://www.tumblr.com/oauth/apps (any website
and callback, e.g. https://localhost/). Then open https://api.tumblr.com/console,
paste the app's consumer key and secret, allow it, and copy the token and
token secret it shows. The profile's `blog` is the blog's name.
"""
import json

from social import captions, http
from social.http import PlatformError
from social.platforms.base import Limits, Platform, Posted

API = "https://api.tumblr.com/v2"


class Tumblr(Platform):
    name = "tumblr"
    label = "Tumblr"
    limits = Limits(text=4000, hashtags=8, video_seconds=180, video_mb=100)
    secrets = ("consumer_key", "consumer_secret", "token", "token_secret")
    settings = ("blog",)
    caption = "{name} · {genre}\n{tagline}\n\n{description}\n\n{disclosure}"
    inline_tags = False

    def _auth(self):
        from requests_oauthlib import OAuth1

        return OAuth1(self.token("consumer_key"), self.token("consumer_secret"),
                      self.token("token"), self.token("token_secret"))

    def _blog(self) -> str:
        return str(self.cfg.get("blog")).strip().removesuffix(".tumblr.com")

    def check(self) -> str:
        user = http.json_of(http.call("GET", f"{API}/user/info", auth=self._auth()))["response"]["user"]
        blogs = [b.get("name") for b in user.get("blogs", [])]
        if self._blog() not in blogs:
            raise PlatformError(f"signed in as {user.get('name')}, whose blogs are "
                                f"{', '.join(blogs)}; not {self._blog()}")
        return f"{user.get('name')}, posting to {self._blog()}"

    def publish(self, post, release, ctx) -> Posted:
        content = []
        if post.clip:
            content.append({"type": "video", "media": {"type": "video/mp4", "identifier": "clip"}})
        content += [{"type": "text", "text": line.strip()} for line in post.text.split("\n") if line.strip()]
        content.append({"type": "link", "url": post.link, "title": release.title or release.name,
                        "description": release.tagline or ""})
        tags = captions.pick_labels(release, self.profile, int(self.cfg.get("hashtags", self.limits.hashtags)))
        payload = {"content": content, "tags": ",".join(tags), "state": "published"}

        url = f"{API}/blog/{self._blog()}/posts"
        if post.clip:
            with open(post.clip, "rb") as fh:
                r = http.call("POST", url, auth=self._auth(), files={
                    "json": (None, json.dumps(payload), "application/json"),
                    "clip": (post.clip.name, fh, "video/mp4"),
                })
        else:
            r = http.call("POST", url, auth=self._auth(), json=payload)
        resp = http.json_of(r).get("response") or {}
        pid = str(resp.get("id_string") or resp.get("id") or "")
        return Posted(url=f"https://www.tumblr.com/{self._blog()}/{pid}" if pid else "", id=pid)
