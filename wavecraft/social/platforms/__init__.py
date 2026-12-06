"""Every platform social can post to, by the name used in profiles."""
from social.platforms.bluesky import Bluesky
from social.platforms.discord import Discord
from social.platforms.facebook import Facebook
from social.platforms.instagram import Instagram
from social.platforms.mastodon import Mastodon
from social.platforms.telegram import Telegram
from social.platforms.threads import Threads
from social.platforms.tumblr import Tumblr
from social.platforms.youtube import YouTube

REGISTRY = {cls.name: cls for cls in (
    Telegram, Discord, Bluesky, Mastodon, Tumblr, Threads, Facebook, Instagram, YouTube,
)}
