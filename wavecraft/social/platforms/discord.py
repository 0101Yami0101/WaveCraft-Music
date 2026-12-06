"""
Your Discord server, through a channel webhook. Just the YouTube link:
Discord turns it into a player, so the song plays right there.

Set-up: Server Settings -> Integrations -> Webhooks -> New Webhook, pick the
channel (e.g. #new-releases), Copy Webhook URL.
"""
from social import http
from social.platforms.base import Limits, Platform, Posted


class Discord(Platform):
    name = "discord"
    label = "Discord"
    limits = Limits(text=2000, hashtags=0)
    secrets = ("webhook_url",)
    caption = "🎵 **{name}** · {genre}\n{tagline}\n{youtube}"

    def check(self) -> str:
        info = http.json_of(http.call("GET", self.token("webhook_url")))
        return f'webhook "{info.get("name")}"'

    def publish(self, post, release, ctx) -> Posted:
        hook = self.token("webhook_url")
        body = {"content": post.text, "allowed_mentions": {"parse": []}}
        if self.cfg.get("username"):
            body["username"] = self.cfg.get("username")
        msg = http.json_of(http.call("POST", hook, params={"wait": "true"}, json=body))
        url = ""
        try:
            guild = http.json_of(http.call("GET", hook)).get("guild_id")
            if guild:
                url = f"https://discord.com/channels/{guild}/{msg['channel_id']}/{msg['id']}"
        except (http.PlatformError, KeyError):
            pass                                  # posted fine; only the link to it is missing
        return Posted(url=url, id=str(msg.get("id", "")))
