"""
Turning a release into each platform's post text, within its limits.

Templates are plain text with {placeholders}:

  {name} {genre} {tagline} {title} {description}    about the song
  {youtube} {short}                                 its links
  {hub} {latest} {subscribe} {channel}              the channel's
  {hashtags} {disclosure} {footer}

Anything a release doesn't have comes out empty, and a line left dangling
(e.g. "Name · " with no genre) is tidied.
"""
import re

_WORDS = re.compile(r"[^\W_]+")


def hashtag(text: str) -> str:
    """'dark fantasy' -> 'DarkFantasy', 'lo-fi' -> 'LoFi'. One word keeps its case. '' if nothing usable."""
    words = _WORDS.findall(str(text).lstrip("#"))
    if not words:
        return ""
    if len(words) == 1:
        return words[0]
    return "".join(w[:1].upper() + w[1:] for w in words)


def label(text: str) -> str:
    """A readable tag for platforms that keep tags apart from the text: 'AnimeMusic' -> 'anime music'."""
    s = str(text).lstrip("#")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    return " ".join(_WORDS.findall(s)).lower()


def _candidates(release, profile) -> list:
    # Most specific first: the genre, then the channel's own, then the song's.
    # A profile can leave the genre out, so the hashtags are exactly the song's tags.
    genre = [release.genre] if getattr(profile, "genre_hashtag", True) else []
    return genre + list(profile.hashtags) + list(release.tags)


def pick_tags(release, profile, n: int) -> list:
    """Up to n hashtags (without the #), no repeats in any letter case."""
    out, seen = [], set()
    for raw in _candidates(release, profile):
        if len(out) >= n:
            break
        tag = hashtag(raw)
        if tag and len(tag) <= 30 and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out


def pick_labels(release, profile, n: int) -> list:
    out, seen = [], set()
    for raw in _candidates(release, profile):
        if len(out) >= n:
            break
        tag = label(raw)
        if tag and len(tag) <= 60 and tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out


class _Blank(dict):
    def __missing__(self, key):
        return ""


def fill(template: str, release, profile, *, tags=(), description=True, tagline=True) -> str:
    hub = profile.hub_url
    values = _Blank(
        name=release.name,
        genre=release.genre,
        tagline=release.tagline if tagline else "",
        title=release.title or release.name,
        description=release.description if description else "",
        youtube=release.youtube_url,
        short=release.short_url,
        channel=profile.channel,
        hub=hub,
        latest=f"{hub}/latest" if hub else release.youtube_url,
        subscribe=profile.subscribe_url,
        disclosure=profile.disclosure,
        footer=release.footer,
        hashtags=" ".join(f"#{t}" for t in tags),
    )
    return _tidy(template.format_map(values))


def _tidy(text: str) -> str:
    lines = []
    for line in text.replace("\r", "").split("\n"):
        line = re.sub(r"^\s*·\s*|\s*·\s*$", "", line.rstrip())
        lines.append(line)
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def render(template: str, release, profile, *, limit: int, hashtags: int = 0,
           inline_tags: bool = True) -> str:
    """
    Fill the template. If the result runs over `limit`, shed hashtags one
    by one, then the description, then the tagline. The link survives.
    """
    tags = pick_tags(release, profile, hashtags) if inline_tags else []
    variants = [(k, True, True) for k in range(len(tags), -1, -1)]
    variants += [(0, False, True), (0, False, False)]
    for k, description, tagline in variants:
        text = fill(template, release, profile, tags=tags[:k],
                    description=description, tagline=tagline)
        if len(text) <= limit:
            return text
    fallback = f"{release.name}\n{release.youtube_url}"
    return fallback if len(fallback) <= limit else release.youtube_url
