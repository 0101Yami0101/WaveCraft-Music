"""
Turn the day's candidates into ranked topic suggestions.

Gemini groups candidates into topics and scores them; the code then applies
the rules itself rather than trusting the model to: off-limits topics are
dropped, references to candidates that don't exist are dropped, near-repeats
of covered topics are dropped, and the ranking is a fixed formula.

Candidate text came from the web, so it reaches the model only inside
<untrusted_source> tags with UNTRUSTED_RULE in the prompt.
"""
import re

from intake.text import UNTRUSTED_RULE, as_untrusted
from services import llm

OFF_LIMITS = ("politics or elections; medical or health advice; financial or investment advice; "
              "legal advice; crime, war or tragedies; weapons; adult content; rumours or leaks "
              "with no primary source; anything about a private individual")

# owner, 2026-12-22 (channel analysis): what decides a Short is whether a scroller stops. The winners were strange
# science with a picture (a satellite eating air 1,061 views, watching an atom stops its decay 839, data in DNA 346);
# abstract AI-industry topics stalled under 100 (bottlenecks, on-device AI, speculative decoding, encryption policy).
# "wow" scores that picture; AI-industry talk without one loses points in code.
WEIGHTS = {"wow": 0.30, "trend": 0.25, "explainable": 0.20, "novelty": 0.15, "evergreen": 0.10}
INDUSTRY_PENALTY = 1.5
_AI = re.compile(r"\b(?:ai|llms?|chatbots?|gpt|models?|agents?|ml)\b", re.I)
_INDUSTRY = re.compile(r"\b(?:bottlenecks?|industry|market|enterprises?|business|strateg\w*|policy|regulat\w*|"
                       r"investments?|funding|trending|landscape|ecosystem|adoption|standard|framework|benchmark|"
                       r"infrastructure|decoding|inference|deployment)\b", re.I)


def industry_talk(title: str, pitch: str = "") -> bool:
    """An AI topic told as industry or jargon (no picture a non-tech viewer would stop for)."""
    text = f"{title} {pitch}"
    return bool(_AI.search(text) and _INDUSTRY.search(text))
REPEAT_SIMILARITY = 0.5
PER_SOURCE = {"Hacker News": 25, "Hugging Face papers": 15, "GitHub": 15}
PER_FEED = 6

_SCHEMA = {
    "type": "OBJECT",
    "properties": {"topics": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "title": {"type": "STRING"},
            "pitch": {"type": "STRING"},
            "why_now": {"type": "STRING"},
            "candidate_ids": {"type": "ARRAY", "items": {"type": "STRING"}},
            "trend": {"type": "INTEGER"},
            "explainable": {"type": "INTEGER"},
            "novelty": {"type": "INTEGER"},
            "evergreen": {"type": "INTEGER"},
            "wow": {"type": "INTEGER"},
            "off_limits": {"type": "BOOLEAN"},
        },
        "required": ["title", "pitch", "why_now", "candidate_ids", "wow", "trend", "explainable",
                     "novelty", "evergreen", "off_limits"],
    }}},
    "required": ["topics"],
}


def _signal(c: dict) -> float:
    s = c.get("signals", {})
    return float(s.get("points", 0) + 3 * s.get("upvotes", 0) + s.get("stars", 0) / 10 + c.get("published", 0) / 1e9)


def shortlist(candidates: list[dict]) -> list[dict]:
    """The strongest few from each source, so the prompt stays small and no source drowns the rest."""
    by_source: dict[str, list] = {}
    for c in candidates:
        by_source.setdefault(c["source"], []).append(c)
    picked = []
    for source, items in by_source.items():
        items.sort(key=_signal, reverse=True)
        picked += items[:PER_SOURCE.get(source, PER_FEED)]
    return picked


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def similarity(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def repeats(title: str, history: list[str]) -> str | None:
    """The covered topic this one repeats, if any."""
    return next((h for h in history if similarity(title, h) >= REPEAT_SIMILARITY), None)


def _line(c: dict) -> str:
    sig = ", ".join(f"{k}={v}" for k, v in c.get("signals", {}).items() if k in ("points", "comments", "upvotes", "stars"))
    return f"[{c['id']}] ({c['source']}{'; ' + sig if sig else ''}) {c['title']} - {c.get('summary', '')[:220]}"


def score(candidates: list[dict], history: list[str], wanted: int = 3, chat_json=None) -> list[dict]:
    """Ranked suggestions: [{title, pitch, why_now, score, scores, sources:[{title,url,source}]}, ...]."""
    chat_json = chat_json or llm.tiered("light")
    pool = shortlist(candidates)
    if not pool:
        return []
    by_id = {c["id"]: c for c in pool}
    listing = "\n".join(_line(c) for c in pool)
    covered = "\n".join(f"- {h}" for h in history[-60:]) or "- (nothing yet)"
    prompt = f"""You are the editor of OmniteK, a YouTube channel where each episode explains one
current tech topic: what it is, how it works, and why it matters, for curious non-experts.

{UNTRUSTED_RULE}

From today's candidates below, choose up to 6 TOPICS for an episode. A topic is a thing that can
be explained (a technology, model, product, technique or standard), not a news event or an opinion.
Several candidates about the same thing make ONE topic; list all of their ids.

Score each 0-10:
- wow: would ANYONE scrolling (not a tech fan) stop for it? High for a concrete thing doing something that sounds
  impossible or absurd, something you can picture (a satellite that eats air, an atom that won't decay while you
  watch, data stored in DNA, a robot that can't fold a towel); space, physics, biology and strange machines score
  high. Low for abstract AI-industry talk (bottlenecks, markets, benchmarks, standards, on-device AI, decoding tricks)
  and for anything you can't picture;
- trend: how much attention it's getting right now (points, upvotes, stars, several sources);
- explainable: is there a real "what is it and how does it work" story with substance;
- novelty: how different it is from the covered topics listed below;
- evergreen: will the explanation still be useful in 3 months.
Set off_limits true for anything in: {OFF_LIMITS}.
Never pick a little-known GitHub repo or download as a topic just because of its stars or a link:
generic tool names with sudden star counts are a known malware-lure pattern. A project is a topic
only if a reputable source is actually discussing what it does.

Write the title as a picture plus a twist, the way it would make a scroller stop (e.g. "The Satellite That
Eats The Atmosphere", never "What is a vector database?" or "X Explained"), the pitch as one plain sentence,
and why_now as one sentence on why it's relevant this week.

COVERED ALREADY (don't repeat these):
{covered}

CANDIDATES:
{as_untrusted(listing, "topic feeds")}

Return ONLY JSON: {{"topics": [...]}}"""
    reply = chat_json(prompt, temperature=0.4, schema=_SCHEMA)

    ranked = []
    for t in reply.get("topics", []):
        ids = [i for i in t.get("candidate_ids", []) if i in by_id]
        title = " ".join(str(t.get("title", "")).split())[:120]
        if t.get("off_limits") or not ids or not title or repeats(title, history):
            continue
        scores = {k: max(0, min(10, int(t.get(k, 0)))) for k in WEIGHTS}
        ranked.append({
            "title": title,
            "pitch": " ".join(str(t.get("pitch", "")).split())[:300],
            "why_now": " ".join(str(t.get("why_now", "")).split())[:300],
            "scores": scores,
            "score": round(sum(scores[k] * w for k, w in WEIGHTS.items())
                           - (INDUSTRY_PENALTY if industry_talk(title, str(t.get("pitch", ""))) else 0), 2),
            "sources": [{"title": by_id[i]["title"], "url": by_id[i]["url"], "source": by_id[i]["source"]}
                        for i in ids],
        })
    ranked.sort(key=lambda t: t["score"], reverse=True)

    final = []
    for t in ranked:                       # no two near-identical suggestions on the same day
        if not repeats(t["title"], [f["title"] for f in final]):
            final.append(t)
    return final[:wanted]
