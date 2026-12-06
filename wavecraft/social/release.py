"""What went out on YouTube, in a form every platform can use."""
import re
from dataclasses import asdict, dataclass, field, fields


@dataclass
class Release:
    youtube_id: str                   # the full video; also this release's key
    name: str                         # the song's name
    genre: str = ""
    tagline: str = ""                 # the catchy third part of the title
    title: str = ""                   # the YouTube title as published
    description: str = ""             # a line or two about the song
    short_id: str = ""                # the Short cut from it, if any
    clip: str = ""                    # vertical teaser (the Short's file); "" = link-only posts
    tags: list = field(default_factory=list)
    footer: str = ""                  # closing text for captions, e.g. the channel's sign-off
    id: str = ""                      # what the ledger files this under; default: youtube_id

    @property
    def key(self) -> str:
        return self.id or self.youtube_id

    @property
    def youtube_url(self) -> str:
        return f"https://youtu.be/{self.youtube_id}"

    @property
    def short_url(self) -> str:
        return f"https://youtube.com/shorts/{self.short_id}" if self.short_id else ""

    @property
    def thumbnail_url(self) -> str:
        return f"https://i.ytimg.com/vi/{self.youtube_id}/maxresdefault.jpg"

    @property
    def slug(self) -> str:
        """URL-safe song name for the hub's /s/<song> links."""
        s = re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")
        return s or self.youtube_id

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Release":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def video_id(text: str) -> str:
    """A YouTube video id from a link (watch, youtu.be, shorts, embed, live) or a bare id; '' if none."""
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})", text or "")
    if m:
        return m.group(1)
    text = (text or "").strip()
    return text if re.fullmatch(r"[A-Za-z0-9_-]{11}", text) else ""


def parse_title(title: str) -> tuple:
    """
    "Name - Genre - Catchy Line" -> (name, genre, tagline).

    Also reads the older "Name | Genre | WaveCraft Music" shape, dropping the
    channel part. Whatever doesn't fit comes back empty.
    """
    title = re.sub(r"\s*#shorts\b", "", title or "", flags=re.I).strip()
    if " - " in title:
        parts = [p.strip() for p in title.split(" - ")]
    else:
        parts = [p.strip() for p in title.split("|")]
        parts = [p for p in parts if "wavecraft" not in p.lower()]
    parts = [p for p in parts if p]
    name = parts[0] if parts else title
    genre = parts[1] if len(parts) > 1 else ""
    tagline = " - ".join(parts[2:])
    return name, genre, tagline
