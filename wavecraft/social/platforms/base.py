"""
What every platform file provides.

To add a platform: subclass Platform in a new file under platforms/, fill in
the class attributes, write check() and publish(), register it in
platforms/__init__.py, and give it a section in the profile.
"""
from dataclasses import dataclass, field
from pathlib import Path

from social import captions, media
from social.http import PlatformError


@dataclass(frozen=True)
class Limits:
    text: int                    # longest post text the platform takes
    hashtags: int                # how many hashtags suit it
    video_seconds: int = 0       # 0 = this platform never gets the clip
    video_mb: float = 0


@dataclass
class Context:
    """What a post may need beyond the release itself."""
    profile: object
    work_dir: Path
    teaser: Path | None = None   # the release's teaser, if it has a clip
    clip_url: str = ""           # a public URL of the teaser (the hub), if deployed


@dataclass
class Post:
    text: str
    link: str                    # where "the full song" is
    clip: Path | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class Posted:
    url: str = ""
    id: str = ""
    note: str = ""               # anything worth knowing that didn't fail the post


class Platform:
    name = ""
    label = ""
    limits = Limits(text=500, hashtags=3)
    secrets: tuple = ()          # logins, from the environment
    settings: tuple = ()         # plain settings the profile has to give
    caption = "{name} · {genre}\n{tagline}\n\n▶ Full song: {youtube}\n{hashtags}\n{disclosure}"
    inline_tags = True           # False: tags travel separately from the text (Tumblr)

    def __init__(self, cfg, profile, tokens, log=print):
        self.cfg = cfg
        self.profile = profile
        self.tokens = tokens
        self.log = log

    # --- set-up ---

    def missing(self) -> list:
        """What still has to be set before this platform can post."""
        gaps = [self.cfg.env_name(k) for k in self.secrets if not self.cfg.secret(k)]
        gaps += [f'{k} (profiles/{self.profile.name}.toml)' for k in self.settings if not self.cfg.get(k)]
        return gaps

    def token(self, key: str = "access_token") -> str:
        """A login: the refreshed copy if there is one, else the environment's."""
        return self.tokens.get(self.name, key, self.cfg.secret(key))

    # --- the three steps ---

    def check(self) -> str:
        """Prove the login works. Returns who it posts as; raises PlatformError if not."""
        raise NotImplementedError

    def compose(self, release, ctx: Context) -> Post:
        text = captions.render(
            self.cfg.get("caption") or self.caption, release, self.profile,
            limit=self.limits.text,
            hashtags=int(self.cfg.get("hashtags", self.limits.hashtags)),
            inline_tags=self.inline_tags,
        )
        clip = None
        if ctx.teaser and self.limits.video_seconds:
            clip = media.fit(ctx.teaser,
                             int(self.cfg.get("video_seconds", self.limits.video_seconds)),
                             float(self.cfg.get("video_mb", self.limits.video_mb)),
                             ctx.work_dir)
        return Post(text=text, link=release.youtube_url, clip=clip)

    def publish(self, post: Post, release, ctx: Context) -> Posted:
        raise NotImplementedError


def dimensions(path) -> tuple:
    """(width, height) of a clip, or a vertical 1080x1920 guess if it can't be read."""
    try:
        c = media.probe(path)
        if c.width and c.height:
            return c.width, c.height
    except PlatformError:
        pass
    return 1080, 1920
