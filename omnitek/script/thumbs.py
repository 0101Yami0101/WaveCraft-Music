"""
A Short's custom thumbnail: the same branded layout every time (render/src/ShortThumb.tsx: brand colours,
logo, frame, the robot), and only what says the topic changes per Short, chosen here:

    text       2-4 big words that tell the topic at a glance ("no long texts")
    highlight  the one word of them drawn in the brand cyan
    icon       one Lucide icon for the topic (script/scenes.py ICONS), drawn big next to the robot
    mood/pose  the robot's reaction

Owner, 2026-12-05: thumbnails "consistent so that the channel branding and styling is consistent", and "it
tells what the topic of the short is. No long texts though".
"""
import re

from intake.text import UNTRUSTED_RULE
from script.scenes import ICONS, guess_icon
from services import llm

MAX_WORDS, MAX_CHARS = 4, 24
# The robot's reaction, and the pose that goes with it (both drawn by render/src/reel/Robot.tsx).
POSE_FOR = {"shocked": "point", "worried": "think", "confused": "shrug", "smug": "point", "angry": "facepalm",
            "excited": "celebrate"}
DEFAULT_MOOD = "shocked"

_SCHEMA = {"type": "OBJECT", "properties": {
    "text": {"type": "STRING"}, "highlight": {"type": "STRING"}, "icon": {"type": "STRING"},
    "mood": {"type": "STRING"}}, "required": ["text", "highlight", "icon", "mood"]}


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9'+.#-]*[?!]?|[?!]", str(text or ""))


def fallback(title: str) -> dict:
    """No usable reply: the topic's own name (video/thumbnail.subject), its icon, a shocked robot."""
    from video import thumbnail

    text = thumbnail.subject(title, MAX_WORDS) or "OMNITEK"
    while len(text) > MAX_CHARS and " " in text:
        text = text.rsplit(" ", 1)[0]
    return {"text": text[:MAX_CHARS], "highlight": text.split()[-1], "icon": guess_icon(title),
            "mood": DEFAULT_MOOD, "pose": POSE_FOR[DEFAULT_MOOD]}


def clean(reply: dict | None, title: str) -> dict:
    """The model's pick made safe: 2-4 words within MAX_CHARS, a known icon and mood, else the fallback."""
    reply = reply or {}
    words = _words(reply.get("text"))
    text = " ".join(words).upper().replace(" ?", "?").replace(" !", "!")
    if not 1 <= len([w for w in words if w not in "?!"]) <= MAX_WORDS or len(text) > MAX_CHARS:
        return fallback(title)
    highlight = str(reply.get("highlight") or "").upper().strip(" ?!")
    if highlight not in text.replace("?", "").replace("!", "").split():
        highlight = max(text.replace("?", "").replace("!", "").split(), key=len)
    icon = str(reply.get("icon") or "").strip().lower()
    icon = icon if icon in ICONS else guess_icon(f"{text} {title}")
    mood = str(reply.get("mood") or "").strip().lower()
    mood = mood if mood in POSE_FOR else DEFAULT_MOOD
    return {"text": text, "highlight": highlight, "icon": icon, "mood": mood, "pose": POSE_FOR[mood]}


def pick(short: dict, chat_json=None) -> dict:
    """The thumbnail's words, icon and mood for a written Short ({"title", "beats"})."""
    chat_json = chat_json or llm.tiered("light")
    lines = "\n".join(f"- {b['say']}" for b in short.get("beats", [])[:6])
    try:
        reply = chat_json(f"""Write the THUMBNAIL for this YouTube Short about tech.
{UNTRUSTED_RULE}
TITLE: {short['title']}
OPENING LINES:
{lines}

The thumbnail always has the same branded look; you only choose:
- text: 2-{MAX_WORDS} words, at most {MAX_CHARS} characters, that tell someone scrolling WHAT this Short is about.
  Name the actual subject (the technology, product or thing), optionally with the stakes or a hook word.
  Not a sentence, no emoji, no hashtags, nothing the Short doesn't deliver.
- highlight: the one word of the text that names the subject (it's drawn in colour).
- icon: the single icon that best shows the subject, one of: {', '.join(ICONS)}.
- mood: the robot mascot's reaction, one of: {', '.join(POSE_FOR)}.

Return ONLY JSON: {{"text": "...", "highlight": "...", "icon": "...", "mood": "..."}}""",
                          temperature=0.6, schema=_SCHEMA)
    except Exception:
        reply = None
    return clean(reply, short["title"])
