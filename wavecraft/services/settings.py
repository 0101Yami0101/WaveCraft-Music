"""
Every tunable knob in one place, each with a default, so the pipeline runs
untouched and anything can still be changed from a phone.

Each setting resolves: the value set from Telegram (a small JSON file on the
Volume) > its environment variable (the Modal secret) > its default. The
files are the same ones the older per-knob commands (/limit, /cap, /bgloop,
/sharing, /shortlimit, /shortdelay) already write, so those commands and
/set agree with each other.

    get("order")                 -> "newest"
    set_value("order", "oldest") -> "oldest"   (raises ValueError if invalid)
    reset("order")
    describe()                   -> one line per setting, for /settings

The caller commits the Volume after a change.
"""
import json
import os
from dataclasses import dataclass
from pathlib import Path

from config import DATA_DIR

_DIR = Path(DATA_DIR) / "telegram"


@dataclass(frozen=True)
class Setting:
    name: str
    filename: str
    env: str
    default: object
    kind: str                       # "int", "choice" or "onoff"
    help: str
    choices: tuple = ()
    low: int = 0
    high: int = 1000

    @property
    def path(self) -> Path:
        return _DIR / self.filename


SETTINGS = {s.name: s for s in [
    Setting("order", "order_override.json", "YTAUTO_ORDER", "newest", "choice",
            "Which waiting song goes first, for artwork and for publishing, when none is pinned with /next.",
            choices=("newest", "oldest")),
    Setting("daily_limit", "daily_limit_override.json", "YTAUTO_DAILY_UPLOAD_LIMIT", 1, "int",
            "Full videos released per publish run.", low=0, high=20),
    Setting("backlog_cap", "backlog_cap_override.json", "YTAUTO_MAX_AWAITING_ART", 30, "int",
            "New songs pause once this many are waiting for artwork.", low=1, high=200),
    Setting("short_limit", "short_limit_override.json", "YTAUTO_DAILY_SHORT_LIMIT", 1, "int",
            "Shorts released per publish run.", low=0, high=20),
    Setting("short_delay", "short_delay_override.json", "YTAUTO_SHORT_DELAY_HOURS", 6, "int",
            "Hours after its video that a Short goes public (0 = together).", low=0, high=72),
    Setting("bg_loop", "bg_loop_override.json", "YTAUTO_BG_LOOP", "lightning", "choice",
            "Video background: animated (lightning ~$0.30, full ~$1) or the still artwork (off).",
            choices=("lightning", "full", "off")),
    Setting("sharing", "sharing_override.json", "YTAUTO_SHARING", "on", "onoff",
            "Post each Short to the other platforms once it's public."),
]}

_OFF = ("0", "false", "no", "off")


def _coerce(s: Setting, raw) -> object:
    """A value in this setting's type, or ValueError saying what's allowed."""
    text = str(raw).strip().lower()
    if s.kind == "int":
        try:
            value = int(text)
        except ValueError:
            raise ValueError(f"{s.name} needs a whole number from {s.low} to {s.high}") from None
        if not s.low <= value <= s.high:
            raise ValueError(f"{s.name} must be from {s.low} to {s.high}")
        return value
    if s.kind == "onoff":
        if text in ("on", "1", "true", "yes"):
            return "on"
        if text in _OFF:
            return "off"
        raise ValueError(f"{s.name} is on or off")
    if text not in s.choices:
        raise ValueError(f"{s.name} is one of: {', '.join(s.choices)}")
    return text


def _stored(s: Setting):
    try:
        return json.loads(s.path.read_text(encoding="utf-8"))["value"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def source(name: str) -> str:
    """Where the current value comes from: 'set', 'env' or 'default'."""
    s = SETTINGS[name]
    if _stored(s) is not None:
        return "set"
    return "env" if os.environ.get(s.env, "").strip() else "default"


def get(name: str):
    s = SETTINGS[name]
    for candidate in (_stored(s), os.environ.get(s.env, "").strip() or None):
        if candidate is None:
            continue
        try:
            return _coerce(s, candidate)
        except ValueError:
            continue                     # a bad stored/env value falls through to the default
    return s.default


def set_value(name: str, raw) -> object:
    if name not in SETTINGS:
        raise ValueError(f"No setting called '{name}'. Try: {', '.join(SETTINGS)}")
    s = SETTINGS[name]
    value = _coerce(s, raw)
    s.path.parent.mkdir(parents=True, exist_ok=True)
    s.path.write_text(json.dumps({"value": value}), encoding="utf-8")
    return value


def reset(name: str) -> object:
    if name not in SETTINGS:
        raise ValueError(f"No setting called '{name}'. Try: {', '.join(SETTINGS)}")
    SETTINGS[name].path.unlink(missing_ok=True)
    return get(name)


def describe() -> list[str]:
    """One line per setting: name, value, where it came from, what it does."""
    lines = []
    for name, s in SETTINGS.items():
        origin = {"set": "changed", "env": "from secret", "default": "default"}[source(name)]
        lines.append(f"{name} = {get(name)}  ({origin})\n    {s.help}")
    return lines
