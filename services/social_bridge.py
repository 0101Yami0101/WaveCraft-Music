"""
YTAuto's side of sharing: a published song's metadata -> social.Release.

Not called by the pipeline yet. The hook into modal_app.py (keep the
Short's clip after its upload, share once the Short is up) is phase 3 in
SOCIAL.md and waits for the go-ahead to deploy to Modal.
"""
import re

from config import DATA_DIR
from social import Release, load_profile, share

PROFILE = "wavecraft"


def _first_sentence(text: str, limit: int = 180) -> str:
    text = " ".join((text or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    first = m.group(1) if m else text
    return first if len(first) <= limit else first[: limit - 1].rsplit(" ", 1)[0] + "…"


def release_from_song(meta: dict, clip=None) -> Release:
    parts = [meta.get("song_name", ""), meta.get("genre", ""), meta.get("tagline", "")]
    return Release(
        youtube_id=meta["video_id"],
        name=meta["song_name"],
        genre=meta.get("genre", ""),
        tagline=meta.get("tagline", ""),
        title=" - ".join(p for p in parts if p),
        description=_first_sentence(meta.get("description", "")),
        short_id=(meta.get("short") or {}).get("video_id") or "",
        clip=str(clip or ""),
        tags=list(meta.get("tags") or []),
    )


def share_song(meta: dict, clip=None, **kwargs):
    """Share a published song with the WaveCraft profile; state lives under DATA_DIR/social."""
    profile = load_profile(PROFILE, data_dir=DATA_DIR / "social")
    return share(release_from_song(meta, clip), profile, **kwargs)
