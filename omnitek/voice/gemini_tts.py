"""
Gemini TTS (gemini-3.8-flash-tts): FIXED voices that still act sentence by sentence.

Why (owner, 2026-12-09): the Qwen narrator never sounded like the locked cast-3 voice and switched voices between
sentences; "Only need free stuff if possible. Try gemini if free". Gemini's TTS is free of charge on the free tier
(Google may use free-tier text to improve its products; our scripts are public anyway) and a voice is either a
library voice or a DESIGNED one saved to the project as a permanent voice_... ID, so it is the same person every time.
Acting goes in a short per-sentence `style`; the voice itself never changes (Google's own advice: permanent traits
in the voice, situational emotion in style).

Pure helpers only (tested in tests/test_gemini_tts.py); the calls are made in modal_app.py (_gemini_voice_lab).
"""
import re

MODEL = "gemini-3.8-flash-tts"
# How cast-3 was born (voice/qwen.py VOICE_PERSONAS["british"]) and a calmer variant, as designed Gemini voices.
CAST3 = "A soft-spoken British man in his thirties, dry and understated, quietly amused, measured pace."
DESIGNS = [
    ("cast3", CAST3),
    ("cast3-calm-low", "A calm, soft-spoken British man in his thirties with a smooth, low voice; dry, understated "
                       "wit, quietly amused, relaxed and measured pace."),
]
# Library descriptions that sound like the channel's narrator (calm, dry, nonchalant) or don't.
GOOD_WORDS = ("calm", "dry", "soft", "relax", "smooth", "warm", "understated", "narrat", "measured", "easy", "wry",
              "conversational", "documentary", "gentle", "deep", "laid", "casual", "witty", "thoughtful")
BAD_WORDS = ("energetic", "excit", "upbeat", "announcer", "hype", "child", "elderly", "shout", "aggressive",
             "bright", "high", "cheerful", "bubbly", "villain", "robot")
BASE_STYLE = "dry and understated"
JOKE_STYLE = "deadpan, quietly amused"
WHOLE_STYLE = "dry, understated and quietly amused, deadpan on the jokes"


def _has(text: str, words) -> int:
    return sum(1 for w in words if re.search(r"\b" + re.escape(w), text))


def score(voice: dict) -> int:
    """How much a library voice's own description sounds like a calm, dry narrator."""
    text = " ".join(str(voice.get(k) or "") for k in ("display_name", "description", "persona", "contexts", "pitch")).lower()
    return _has(text, GOOD_WORDS) - 2 * _has(text, BAD_WORDS)


def is_british_male(voice: dict) -> bool:
    gender = str(voice.get("gender") or "").strip().lower()
    where = f"{voice.get('language_code') or ''} {voice.get('accent') or ''}".lower()
    return gender == "male" and ("gb" in where or "british" in where or "english (uk)" in where)


def pick(voices: list[dict], most: int = 4) -> list[dict]:
    """The British male library voices most like a calm, dry narrator (by their descriptions), best first."""
    return sorted((v for v in voices if is_british_male(v)), key=lambda v: -score(v))[:most]


MODES = ("dry", "feel", "none")   # dry: the channel's deadpan narrator; feel: the line's feeling only, so a character
                                 # voice (e.g. AI Studio's "The Mad Scientist") keeps its own personality; none: no
                                 # direction at all, the voice exactly as its own preview sample (owner, 2026-12-09)


def style(note: str, joke: bool, mode: str = "dry") -> str:
    """A short direction for one sentence: its feeling, kept dry with jokes thrown away deadpan ("dry"), or the
    feeling alone ("feel")."""
    feel = str(note or "").strip().lower() or "calm"
    if mode == "feel":
        return feel
    return f"{feel}, {JOKE_STYLE}" if joke else f"{feel}, {BASE_STYLE}"


# Pacing (owner, 2026-12-18: "some sentences sound rushed"): the narrator read faster and faster through a take.
# Every line now carries a pace direction only (the voice's own character is untouched in mode "none"): unhurried
# with a beat after it, the closing question slower so it lands, and a short pause before "Subscribe for more!".
PACE = "unhurried natural pace, a short beat after the sentence"
PACE_QUESTION = "slower, curious, letting the question land, then a pause"
PACE_CTA = "after a short pause, warm and friendly"
MAX_RATE, MAX_SLOW = 3.1, 0.85           # words a second above which a line is rushed; at most 15% slower


def pace_of(lines: list[dict], i: int) -> str:
    text = str(lines[i].get("text", "")).strip()
    if re.fullmatch(r"(?:and\s+)?subscribe\b[^.!?]*[.!?]*", text, re.I):
        return PACE_CTA
    if text.endswith("?") and i >= len(lines) - 2:
        return PACE_QUESTION
    return PACE


def pace_factors(words: list[int], seconds: list[float]) -> list[float]:
    """How much to slow each line of a take (1.0 = as read): a line much faster than the take's typical pace (or
    over MAX_RATE words a second) is brought down to that pace, by at most MAX_SLOW. Short lines are left alone."""
    rates = [w / s if s > 0.3 and w >= 4 else None for w, s in zip(words, seconds)]
    known = sorted(r for r in rates if r)
    if not known:
        return [1.0] * len(words)
    typical = known[len(known) // 2]
    target = min(max(typical, 2.3), MAX_RATE - 0.3)
    out = []
    for r in rates:
        if r and (r > MAX_RATE or r > typical * 1.2):
            out.append(max(MAX_SLOW, target / r))
        else:
            out.append(1.0)
    return out


def items(lines: list[dict], mode: str = "dry") -> list[dict]:
    """The whole script as ONE request (one voice), one text item per sentence with its own delivery (in mode
    "none" only its pace)."""
    out = []
    for i, l in enumerate(lines):
        pace = pace_of(lines, i)
        st = pace if mode == "none" else f"{style(l.get('note'), bool(l.get('joke')), mode)}, {pace}"
        out.append({"type": "text", "text": l["text"], "annotations": [{"type": "speech_metadata", "style": st}]})
    return out


# The channel narrator (owner, 2026-12-09: "Yes mad scientist original one"): AI Studio's "The Mad Scientist" Voice
# Design preset ("Erratic, nasal, gleefully unhinged."), designed in our Gemini project (key 1) and saved, read with
# NO direction (mode "none", exactly like its preview) at its original pitch. Saved voices expire after a year unused.
NARRATOR_VOICE = "voice_anv28t0kafil"
NARRATOR_MODE = "none"


def line_cuts(line_times: list[list[tuple[str, float, float]]]) -> list[float] | None:
    """Where to cut one whole-script take into its lines: halfway through the gap between the last word of each
    line and the first word of the next (seconds). None when the timings don't run forward (a bad alignment)."""
    cuts = []
    for here, after in zip(line_times, line_times[1:]):
        if not here or not after:
            return None
        end, start = here[-1][2], after[0][1]
        cut = (end + start) / 2 if start >= end else start
        if cuts and cut <= cuts[-1] + 0.2:
            return None
        cuts.append(round(cut, 3))
    return cuts


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40] or "voice"
