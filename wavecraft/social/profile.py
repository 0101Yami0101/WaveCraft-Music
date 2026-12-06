"""
A channel's sharing settings: which platforms, how the captions read, and
where the logins come from. One TOML file per channel, under profiles/.

Logins never live in the file. Each platform reads them from environment
variables named SOCIAL_<PROFILE>_<PLATFORM>_<KEY>, unless its section says
`<key>_env = "OTHER_NAME"`, which is how one login is shared by two
platforms (e.g. the Facebook Page token also posting to its Instagram).
"""
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PlatformConfig:
    profile: str                      # the profile's name, used in env var names
    name: str
    settings: dict = field(default_factory=dict)

    @property
    def mode(self) -> str:
        return str(self.settings.get("mode", "off")).lower()

    @property
    def enabled(self) -> bool:
        return self.mode == "auto"

    def get(self, key: str, default=None):
        value = self.settings.get(key, default)
        return default if value == "" else value

    def env_name(self, key: str) -> str:
        explicit = self.settings.get(f"{key}_env")
        if explicit:
            return explicit
        return re.sub(r"[^A-Z0-9]+", "_", f"SOCIAL_{self.profile}_{self.name}_{key}".upper())

    def secret(self, key: str) -> str:
        return (os.environ.get(self.env_name(key)) or "").strip()


@dataclass
class Profile:
    name: str
    channel: str                      # display name, e.g. "WaveCraft Music"
    youtube_channel: str              # the channel's URL
    disclosure: str                   # one line added to captions ("" = none)
    hashtags: list                    # added to every release's own tags
    teaser_seconds: int               # longest teaser any platform gets
    language: str
    data_dir: Path                    # ledger, refreshed tokens, hub state
    hub: PlatformConfig
    platforms: dict                   # name -> PlatformConfig, in file order
    genre_hashtag: bool = True        # lead the hashtags with the genre (off: the song's own tags only)

    def enabled(self, only=None) -> list:
        wanted = {o.strip().lower() for o in only} if only else None
        return [cfg for name, cfg in self.platforms.items()
                if cfg.enabled and (wanted is None or name in wanted)]

    @property
    def hub_url(self) -> str:
        return str(self.hub.get("url", "")).rstrip("/")

    @property
    def subscribe_url(self) -> str:
        if not self.youtube_channel:
            return ""
        joiner = "&" if "?" in self.youtube_channel else "?"
        return f"{self.youtube_channel.rstrip('/')}{joiner}sub_confirmation=1"


def profiles_dir() -> Path:
    env = os.environ.get("SOCIAL_PROFILES_DIR")
    if env:
        return Path(env)
    here = Path.cwd() / "profiles"
    if here.is_dir():
        return here
    return Path(__file__).resolve().parent.parent / "profiles"


def load_profile(name: str, data_dir=None) -> Profile:
    """
    Read profiles/<name>.toml (or a path to a .toml). `data_dir` overrides
    where state is kept; otherwise SOCIAL_DATA_DIR, then ./data/social.
    """
    _load_dotenv()
    path = Path(name) if name.endswith(".toml") else profiles_dir() / f"{name}.toml"
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    pname = raw.get("name") or path.stem
    ch = raw.get("channel", {})

    base = Path(data_dir or os.environ.get("SOCIAL_DATA_DIR") or raw.get("data_dir") or "data/social")
    return Profile(
        name=pname,
        channel=ch.get("name", pname),
        youtube_channel=str(ch.get("youtube", "")).strip(),
        disclosure=str(ch.get("disclosure", "")).strip(),
        hashtags=list(ch.get("hashtags", [])),
        teaser_seconds=int(ch.get("teaser_seconds", 45)),
        language=str(ch.get("language", "en")),
        data_dir=base / pname,
        hub=PlatformConfig(pname, "hub", dict(raw.get("hub", {}))),
        platforms={k.lower(): PlatformConfig(pname, k.lower(), dict(v))
                   for k, v in raw.get("platforms", {}).items()},
        genre_hashtag=bool(ch.get("genre_hashtag", True)),
    )


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path.cwd() / ".env")
