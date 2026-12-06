"""
Mastodon: the clip, a clickable link, and hashtags, which are how people
find posts there (there's no algorithm).

Set-up: an account on an instance whose rules allow automated and AI-made
posts; tick "This is an automated account" in its profile. Then Preferences
-> Development -> New application with write:statuses, write:media and
read:accounts, and copy "Your access token". The profile's `instance` is the
server, e.g. "https://mastodon.social".
"""
from social import http
from social.platforms.base import Limits, Platform, Posted


class Mastodon(Platform):
    name = "mastodon"
    label = "Mastodon"
    limits = Limits(text=500, hashtags=4, video_seconds=180, video_mb=40)   # 40 MB fits most instances
    secrets = ("access_token",)
    settings = ("instance",)
    caption = "{name} · {genre}\n{tagline}\n\n▶ Full song: {youtube}\n\n{hashtags}\n{disclosure}"

    def _base(self) -> str:
        base = str(self.cfg.get("instance")).rstrip("/")
        return base if base.startswith("http") else f"https://{base}"

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}

    def check(self) -> str:
        me = http.json_of(http.call("GET", f"{self._base()}/api/v1/accounts/verify_credentials",
                                    headers=self._auth()))
        tip = "" if me.get("bot") else " (tip: mark it as an automated account in its profile)"
        return f"@{me.get('acct')}{tip}"

    def publish(self, post, release, ctx) -> Posted:
        base, auth = self._base(), self._auth()
        body = {"status": post.text, "visibility": self.cfg.get("visibility", "public"),
                "language": self.profile.language}
        if post.clip:
            with open(post.clip, "rb") as fh:
                media = http.json_of(http.call(
                    "POST", f"{base}/api/v2/media", headers=auth,
                    files={"file": (post.clip.name, fh, "video/mp4")},
                    data={"description": f"Music video teaser: {release.name}"}))
            if not media.get("url"):                     # 202: still being processed
                def ready():
                    r = http.call("GET", f"{base}/api/v1/media/{media['id']}", headers=auth, accept=(206,))
                    return r.status_code == 200 and http.json_of(r).get("url")
                http.wait_until(ready, timeout=600, every=5, what="Mastodon's video processing")
            body["media_ids"] = [media["id"]]

        # Sent again within the hour, the same key returns the first post
        # instead of making a duplicate.
        headers = {**auth, "Idempotency-Key": f"{release.key}-mastodon"}
        status = http.json_of(http.call("POST", f"{base}/api/v1/statuses", headers=headers, json=body))
        return Posted(url=status.get("url") or "", id=str(status.get("id", "")))
