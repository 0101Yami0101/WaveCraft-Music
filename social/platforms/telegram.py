"""
A public Telegram channel: the clip, with a "Full song" button under it.

Set-up: make a public channel and add the bot (the pipeline's own works) as
an admin allowed to post. The profile's `chat` is the channel's @username.
"""
import json

from social import http
from social.http import PlatformError
from social.platforms.base import Limits, Platform, Posted, dimensions


class Telegram(Platform):
    name = "telegram"
    label = "Telegram channel"
    limits = Limits(text=1024, hashtags=3, video_seconds=180, video_mb=49)   # bots may send up to 50 MB
    secrets = ("bot_token",)
    settings = ("chat",)
    caption = "🎵 {name} · {genre}\n{tagline}\n\n{description}\n\n{hashtags}\n{disclosure}"

    def _api(self, method: str, **kwargs):
        r = http.call("POST", f"https://api.telegram.org/bot{self.token('bot_token')}/{method}", **kwargs)
        body = http.json_of(r)
        if not body.get("ok"):
            raise PlatformError(body.get("description") or "Telegram refused it")
        return body["result"]

    def check(self) -> str:
        chat = self.cfg.get("chat")
        me = self._api("getMe")
        info = self._api("getChat", data={"chat_id": chat})
        member = self._api("getChatMember", data={"chat_id": chat, "user_id": me["id"]})
        if member.get("status") not in ("administrator", "creator") or member.get("can_post_messages") is False:
            raise PlatformError(f"@{me.get('username')} needs to be an admin allowed to post in {info.get('title')}")
        return f"@{me.get('username')} posts to {info.get('title')}"

    def publish(self, post, release, ctx) -> Posted:
        chat = str(self.cfg.get("chat"))
        button = {"inline_keyboard": [[{"text": "▶ Full song on YouTube", "url": post.link}]]}
        data = {"chat_id": chat, "reply_markup": json.dumps(button)}
        if post.clip:
            width, height = dimensions(post.clip)
            with open(post.clip, "rb") as fh:
                msg = self._api("sendVideo", data={**data, "caption": post.text, "supports_streaming": "true",
                                                    "width": width, "height": height},
                                files={"video": (post.clip.name, fh, "video/mp4")})
        else:
            msg = self._api("sendMessage", data={**data, "text": f"{post.text}\n\n{post.link}"})
        url = f"https://t.me/{chat.lstrip('@')}/{msg['message_id']}" if chat.startswith("@") else ""
        return Posted(url=url, id=str(msg["message_id"]))
