"""
Song titles, chosen rather than taken.

Asked for "a 1-3 word catchy title" in the same breath as the genre, tags and
description, the LLM hands back the first thing that comes to it: Echoes of
Something, Shadow Something, the same few words every week. So the title is
its own step, in two calls, because one call can't both brainstorm and judge:

    1. brainstorm  ~10 candidates, each from a different angle (the hook, a
                   concrete object, an odd pairing, slang, a name or number...)
    2. filter      in code: too long for the thumbnail, a worn-out title word,
                   or a title this channel already used
    3. judge       a cold second pass scores what's left on how it sounds,
                   how much it belongs to THIS song, and how unexpected it is,
                   and picks one

Nothing here may stop a run: if either call fails the details step writes
its own title as before.

    title = pick_title(lyrics, request)   # None if it couldn't
    remember(title)                       # once the song's details are saved
"""
import json
import re
import time

from config import DATA_DIR
from services import llm

HISTORY_PATH = DATA_DIR / "title_history.json"
RECENT_TITLES = 200
CANDIDATES = 10
MAX_WORDS = 4
MAX_CHARS = 22          # the title is drawn in big capitals on the thumbnail

# Words that turn up in a thousand AI song titles. A candidate using one is
# dropped, unless every candidate does.
WORN_WORDS = {
    "echo", "echoes", "shadow", "shadows", "whisper", "whispers", "rise", "rising", "ignite",
    "eternal", "eternity", "destiny", "soul", "souls", "symphony", "reverie", "abyss", "ember",
    "embers", "requiem", "oblivion", "serenade", "phoenix", "inferno", "unbroken", "unleashed",
    "awakening", "journey", "dreams", "dream", "neon", "forever", "legacy", "horizon", "nexus",
    "void", "chaos", "fallen", "unchained", "redemption", "resurrection", "elegy", "lullaby",
    "odyssey", "veil", "crimson", "midnight", "tapestry", "electric", "heartbeat", "wildfire",
}

_CANDIDATE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "candidates": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"title": {"type": "STRING"}, "approach": {"type": "STRING"}},
                "required": ["title", "approach"],
            },
        },
    },
    "required": ["candidates"],
}
_JUDGE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scores": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"title": {"type": "STRING"}, "score": {"type": "NUMBER"},
                               "reason": {"type": "STRING"}},
                "required": ["title", "score", "reason"],
            },
        },
        "best": {"type": "STRING"},
    },
    "required": ["scores", "best"],
}


# ============================================================
# HISTORY
# ============================================================

def _load_history() -> list[str]:
    try:
        return list(json.loads(HISTORY_PATH.read_text(encoding="utf-8")).get("titles", []))
    except (OSError, ValueError, AttributeError):
        return []


def used_titles() -> list[str]:
    """Every title this channel has used: the history, plus songs made before it existed."""
    used = _load_history()
    try:
        from services import songstore
        used = [m.get("song_name", "") for m in songstore.list_songs(data_dir=str(DATA_DIR))] + used
    except Exception:                            # a missing store just means fewer to avoid
        pass
    return [u for u in dict.fromkeys(used) if u]


def remember(title: str | None) -> None:
    """Record a title so later songs don't reuse it."""
    if not title:
        return
    titles = (_load_history() + [title])[-RECENT_TITLES:]
    try:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_PATH.write_text(json.dumps({"titles": titles, "updated_at": time.time()}, indent=2),
                                encoding="utf-8")
    except OSError as exc:                       # never block a run over this
        print(f"  Could not save title history: {exc}")


# ============================================================
# FILTER
# ============================================================

def tidy(title: str) -> str:
    """Strip quotes, stray punctuation and extra spaces."""
    title = re.sub(r"^[\s\"'“”‘’`*]+|[\s\"'“”‘’`*.,;:!]+$", "", str(title))
    return " ".join(title.split())


def _key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


def title_problems(title: str, used: list[str]) -> list[str]:
    """Why a candidate is out, or [] if it's in."""
    found = []
    words = title.split()
    if not words:
        return ["empty"]
    if len(words) > MAX_WORDS:
        found.append(f"{len(words)} words")
    if len(title) > MAX_CHARS:
        found.append(f"{len(title)} characters")
    worn = [w for w in re.findall(r"[a-z]+", title.lower()) if w in WORN_WORDS]
    if worn:
        found.append(f"worn-out word: {', '.join(worn)}")
    if _key(title) in {_key(u) for u in used}:
        found.append("already used")
    return found


# ============================================================
# THE TWO CALLS
# ============================================================

def brainstorm(lyrics: str, request: str, used: list[str]) -> list[dict]:
    recent = ", ".join(used[-40:]) or "(none yet)"
    prompt = f"""You are naming a song. Brainstorm {CANDIDATES} title candidates. Don't settle on the
first idea: each candidate comes from a DIFFERENT angle, for example:
- the chorus hook, cut down to its sharpest 1-3 words
- a concrete object, place or person from the lyrics
- a striking verb or command
- an odd pairing or a contradiction
- slang, or something a person would actually say out loud
- a name, a number, a time or a date
- one unusual, specific word
- a phrase from a verse that makes the whole song click
- a title that's a little funny, dark or strange in a way that fits

Rules for every candidate:
- 1-{MAX_WORDS} words, at most {MAX_CHARS} characters (it goes in huge capitals on a thumbnail).
- It has to sound cool said out loud, and belong to THIS song: someone who heard it should
  recognise the title in it.
- Never: {", ".join(sorted(WORN_WORDS))}. No "X of Y" titles built from abstract nouns.
- Not one of the channel's earlier titles: {recent}

THE SONG (its sound and idea):
{request}

THE LYRICS:
{lyrics}

Return ONLY JSON: {{"candidates": [{{"title": "...", "approach": "which angle, in a few words"}}]}}"""
    reply = llm.chat_json(prompt, temperature=1.05, schema=_CANDIDATE_SCHEMA, budget=180)
    return [{"title": tidy(c.get("title", "")), "approach": str(c.get("approach", ""))}
            for c in reply.get("candidates") or [] if tidy(c.get("title", ""))]


def judge(candidates: list[dict], lyrics: str, request: str) -> tuple[str, list[dict]]:
    listed = "\n".join(f"- {c['title']}  ({c['approach']})" for c in candidates)
    prompt = f"""You are a hard-to-please A&R manager choosing the title for a song going on YouTube.
Score each candidate from 1 to 10, then pick the single best. Judge on:
- SOUND: does it sound cool and confident said out loud, and in giant capitals on a thumbnail?
- BELONGING: is it clearly THIS song's title (its hook, its story, its emotion), not a
  title that could go on any song?
- SURPRISE: would you stop scrolling for it? Generic, safe or "AI-sounding" titles score low.
- FIT: does it suit the genre and the mood of the song?
- PUNCH: short and memorable beats long and clever.
Be strict: most candidates should score under 7.

THE SONG:
{request}

THE LYRICS:
{lyrics}

CANDIDATES:
{listed}

Return ONLY JSON: {{"scores": [{{"title": "...", "score": 0, "reason": "one short line"}}],
"best": "the winning title, exactly as written above"}}"""
    reply = llm.chat_json(prompt, temperature=0.2, schema=_JUDGE_SCHEMA, budget=180)
    scores = [{"title": tidy(s.get("title", "")), "score": float(s.get("score") or 0),
               "reason": str(s.get("reason", ""))} for s in reply.get("scores") or []]
    return tidy(reply.get("best", "")), scores


def choose(best: str, scores: list[dict], candidates: list[dict]) -> str:
    """The judge's pick if it's a real candidate, else the top score, else the first candidate."""
    names = {_key(c["title"]): c["title"] for c in candidates}
    if _key(best) in names:
        return names[_key(best)]
    ranked = sorted((s for s in scores if _key(s["title"]) in names), key=lambda s: -s["score"])
    return names[_key(ranked[0]["title"])] if ranked else candidates[0]["title"]


# ============================================================
# PUBLIC
# ============================================================

def pick_title(lyrics: str, request: str) -> str | None:
    """The best of several considered titles, or None if the LLM couldn't help."""
    used = used_titles()
    try:
        raw = brainstorm(lyrics, request, used)
    except Exception as exc:                     # never block a run over this
        print(f"  Title brainstorm failed ({exc}); the details step names the song.")
        return None
    candidates = [c for c in raw if not title_problems(c["title"], used)]
    dropped = [f"{c['title']} ({'; '.join(title_problems(c['title'], used))})"
               for c in raw if c not in candidates]
    if dropped:
        print(f"  Title candidates dropped: {', '.join(dropped)}")
    if not candidates:
        # Everything broke a rule; the least-bad is still better than nothing,
        # as long as it isn't a repeat or unreadably long.
        candidates = [c for c in raw if _key(c["title"]) not in {_key(u) for u in used}
                      and len(c["title"]) <= MAX_CHARS + 8]
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]["title"]
    try:
        best, scores = judge(candidates, lyrics, request)
    except Exception as exc:
        print(f"  Title judge failed ({exc}); taking the first clean candidate.")
        return candidates[0]["title"]
    title = choose(best, scores, candidates)
    top = sorted(scores, key=lambda s: -s["score"])[:3]
    print(f"  Title: {title}  (top scores: "
          + ", ".join(f"{s['title']} {s['score']:g}" for s in top) + ")")
    return title
