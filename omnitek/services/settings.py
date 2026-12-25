"""
Every OmniteK knob in one place, each with a default, so the channel runs
untouched and anything can still be changed from Telegram (/set).

A value resolves: set from Telegram (settings.json) > environment variable
(the Modal secret) > default.

    get("topic_pick_hours")              -> 3
    set_value("publish_days", "mon,thu") -> "mon,thu"
    reset("publish_days")
"""
import os
from dataclasses import dataclass

from services import store

FILE = "settings.json"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class Setting:
    name: str
    env: str
    default: object
    kind: str                 # "int", "onoff", "days" or "choice"
    help: str
    low: int = 0
    high: int = 1000
    options: tuple = ()


SETTINGS = {s.name: s for s in [
    Setting("publish_days", "OMNITEK_PUBLISH_DAYS", "mon,tue,wed,thu,fri,sat,sun", "days",
            "Days a video is made (topics are suggested on these days). Daily Shorts by default (owner, 2026-12-04)."),
    Setting("format", "OMNITEK_FORMAT", "short", "choice",
            "What a publishing day makes: short (a vertical Short, ~50 s) or long (a widescreen explainer).",
            options=("short", "long")),
    Setting("topic_pick_hours", "OMNITEK_TOPIC_PICK_HOURS", 3, "int",
            "Hours to pick a topic before the top suggestion is taken automatically.", low=0, high=48),
    Setting("suggestions", "OMNITEK_SUGGESTIONS", 3, "int",
            "Topics suggested each publishing day.", low=1, high=5),
    Setting("shorts_per_day", "OMNITEK_SHORTS_PER_DAY", 1, "int",
            "Shorts the daily flow makes on its own: your pick (or #1) plus the next best suggestions.", low=1, high=4),
    Setting("max_shorts_per_day", "OMNITEK_MAX_SHORTS_PER_DAY", 4, "int",
            "Safety cap: the most Shorts one day may make, extra /run ones included (Modal credit, Gemini quota).",
            low=1, high=9),
    Setting("paused", "OMNITEK_PAUSED", "off", "onoff",
            "Pause the whole channel: no suggestions, no videos."),
    Setting("upload_privacy", "OMNITEK_UPLOAD_PRIVACY", "public", "choice",
            "How approved videos go up: public, unlisted (only people with the link) or private.",
            options=("public", "unlisted", "private")),
    Setting("video_approve_hours", "OMNITEK_VIDEO_APPROVE_HOURS", 4, "int",
            "Hours to approve a finished video before it's approved automatically (0 = no approval step).",
            low=0, high=72),
    Setting("script_approve_hours", "OMNITEK_SCRIPT_APPROVE_HOURS", 6, "int",
            "Hours to approve a script before it's approved automatically (0 = no approval step).",
            low=0, high=72),
    Setting("video_minutes", "OMNITEK_VIDEO_MINUTES", 7, "int",
            "Target length of a long video, in minutes.", low=3, high=15),
    Setting("search_grounding", "OMNITEK_SEARCH_GROUNDING", "off", "onoff",
            "Let research use Google Search (through Gemini) to find more sources. Off: the free Gemini tier always "
            "refuses it (a wasted call per video); turn on with a billed key."),
    Setting("video_style", "OMNITEK_VIDEO_STYLE", "3d", "choice",
            "How Shorts are made: 3d (the Blender film with OMNI, owner 2026-12-18) or 2d (the old drawn reels).",
            options=("3d", "2d")),
    Setting("voice", "OMNITEK_VOICE", "gemini", "choice",
            "Narrator voice: gemini (the Mad Scientist, a saved Gemini voice: free, the same every video), british "
            "(the old calm narrator, locked), ryan (energetic), aiden (warm), designed (described voice), indian "
            "(Indian English accent), kokoro (old, free, flat).",
            options=("gemini", "british", "ryan", "aiden", "designed", "indian", "kokoro")),
    Setting("tone", "OMNITEK_TONE", "deadpan", "choice",
            "Narration personality: deadpan (calm, nonchalant, throws savage jokes away), sarcastic (louder roast), "
            "or normal.", options=("deadpan", "sarcastic", "normal")),
    Setting("voice_lock", "OMNITEK_VOICE_LOCK", "acted", "choice",
            "Keeping the narrator one person: acted (plain lines copy the locked voice; joke/mood lines are performed "
            "like the mood clips, best of 4 by voice match), moods (lines imitate mood clips), clone (steadiest, no "
            "acting), anchor (acted preset voice matched to the lock), off (acted, may drift).",
            options=("acted", "moods", "clone", "anchor", "off")),
    Setting("voice_speed", "OMNITEK_VOICE_SPEED", 100, "int",
            "Narration speed in percent (100 = as generated; pitch stays the same).", low=80, high=140),
    Setting("social", "OMNITEK_SOCIAL", "on", "onoff",
            "Share every published Short to the Facebook Page and Instagram as a Reel (one per half hour, so a backlog "
            "doesn't flood the pages). /share for older ones."),
    Setting("weekly", "OMNITEK_WEEKLY", "on", "onoff",
            "Every Sunday evening, stitch the week's Shorts into one widescreen video and send it for your OK."),
    Setting("visual_check", "OMNITEK_VISUAL_CHECK", "on", "onoff",
            "Before a Short goes for your OK, Gemini looks at a frame of every sentence for visible problems (1 call)."),
    Setting("visual_fix", "OMNITEK_VISUAL_FIX", "on", "onoff",
            "When the visual check finds something noticeable, restage and re-render just those sentences (1 more call)."),
    Setting("music", "OMNITEK_MUSIC", "on", "onoff",
            "Background music under Shorts (Kevin MacLeod, incompetech.com; credited in each description)."),
    Setting("music_volume", "OMNITEK_MUSIC_VOLUME", 20, "int",
            "How loud the music sits under the voice, in percent (it also dips while words are spoken).", low=0, high=40),
]}


def _coerce(s: Setting, raw):
    text = str(raw).strip().lower()
    if s.kind == "int":
        try:
            value = int(text)
        except ValueError:
            raise ValueError(f"{s.name} needs a whole number from {s.low} to {s.high}") from None
        if not s.low <= value <= s.high:
            raise ValueError(f"{s.name} must be from {s.low} to {s.high}")
        return value
    if s.kind == "choice":
        if text not in s.options:
            raise ValueError(f"{s.name} is one of: {', '.join(s.options)}")
        return text
    if s.kind == "onoff":
        if text in ("on", "1", "true", "yes"):
            return "on"
        if text in ("off", "0", "false", "no"):
            return "off"
        raise ValueError(f"{s.name} is on or off")
    days = [d.strip()[:3] for d in text.replace(" ", ",").split(",") if d.strip()]
    if not days or any(d not in DAYS for d in days):
        raise ValueError(f"{s.name} is a list of days like mon,wed,fri")
    return ",".join(d for d in DAYS if d in days)            # tidy, in week order


def _stored() -> dict:
    return store.read(FILE, default={}) or {}


def source(name: str) -> str:
    if name in _stored():
        return "set"
    return "env" if os.environ.get(SETTINGS[name].env, "").strip() else "default"


def get(name: str):
    s = SETTINGS[name]
    for candidate in (_stored().get(name), os.environ.get(s.env, "").strip() or None):
        if candidate is None:
            continue
        try:
            return _coerce(s, candidate)
        except ValueError:
            continue
    return s.default


def set_value(name: str, raw):
    if name not in SETTINGS:
        raise ValueError(f"No setting called '{name}'. Try: {', '.join(SETTINGS)}")
    value = _coerce(SETTINGS[name], raw)
    data = _stored()
    data[name] = value
    store.write(FILE, data)
    return value


def reset(name: str):
    if name not in SETTINGS:
        raise ValueError(f"No setting called '{name}'. Try: {', '.join(SETTINGS)}")
    data = _stored()
    data.pop(name, None)
    store.write(FILE, data)
    return get(name)


def describe() -> list[str]:
    lines = []
    for name, s in SETTINGS.items():
        origin = {"set": "changed", "env": "from secret", "default": "default"}[source(name)]
        lines.append(f"{name} = {get(name)}  ({origin})\n    {s.help}")
    return lines


def is_publish_day(weekday: int) -> bool:
    """weekday: 0 = Monday, as datetime.weekday() returns."""
    return DAYS[weekday] in get("publish_days").split(",")
