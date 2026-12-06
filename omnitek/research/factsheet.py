"""
The fact sheet: what the episode is allowed to say.

Gemini reads the gathered sources (wrapped as untrusted) and writes numbered
claims, each naming the source(s) it came from. The code then keeps only
claims that cite a real source, so everything the script says can be traced
to a page in the video description.
"""
from intake.text import UNTRUSTED_RULE, as_untrusted
from services import llm

MIN_FACTS = 6

_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "facts": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "text": {"type": "STRING"},
            "sources": {"type": "ARRAY", "items": {"type": "STRING"}},
            "kind": {"type": "STRING"},
        }, "required": ["text", "sources", "kind"]}},
        "misconceptions": {"type": "ARRAY", "items": {"type": "STRING"}},
        "glossary": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "term": {"type": "STRING"}, "meaning": {"type": "STRING"}}, "required": ["term", "meaning"]}},
        "uncertain": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["summary", "facts", "misconceptions", "glossary", "uncertain"],
}


class ThinResearch(Exception):
    """Not enough sourced facts to make an honest episode."""


def build(topic: dict, sources: list[dict], chat_json=None) -> dict:
    chat_json = chat_json or llm.tiered("write")
    if not sources:
        raise ThinResearch("no readable sources")
    blocks = "\n\n".join(f"SOURCE {s['id']} ({s['origin']}): {s['title']}\n"
                         + as_untrusted(s["text"], s["url"]) for s in sources)
    prompt = f"""You are the researcher for OmniteK, a channel that explains one tech topic per episode.
Topic: {topic['title']}
Pitch: {topic.get('pitch', '')}

{UNTRUSTED_RULE}

Read the sources and write a FACT SHEET for a 7-minute explainer for curious non-experts.
- facts: 12-30 atomic claims (one fact each), each with the source ids it comes from (e.g. ["S1","S3"]).
  kind is one of: definition, how_it_works, number, history, comparison, limitation, impact, who.
  Copy numbers, dates and names EXACTLY as the source gives them. Only claims a source states;
  never add your own knowledge, guesses or rounding.
- summary: 2-3 plain sentences on what it is and why it matters.
- misconceptions: things people commonly get wrong about it (only if the sources support it).
- glossary: terms a newcomer needs, with plain meanings.
- uncertain: claims where the sources disagree, or that are only one company's say-so.

SOURCES:
{blocks}

Return ONLY JSON."""
    reply = chat_json(prompt, temperature=0.2, schema=_SCHEMA)

    known = {s["id"] for s in sources}
    facts = []
    for f in reply.get("facts", []):
        cited = [i for i in f.get("sources", []) if i in known]
        text = " ".join(str(f.get("text", "")).split())
        if cited and text:
            facts.append({"id": f"F{len(facts) + 1}", "text": text, "sources": cited,
                          "kind": str(f.get("kind", "fact"))})
    if len(facts) < MIN_FACTS:
        raise ThinResearch(f"only {len(facts)} sourced facts (need {MIN_FACTS})")

    return {
        "topic": topic["title"],
        "summary": " ".join(str(reply.get("summary", "")).split()),
        "facts": facts,
        "misconceptions": [str(m) for m in reply.get("misconceptions", [])][:8],
        "glossary": [g for g in reply.get("glossary", []) if g.get("term")][:12],
        "uncertain": [str(u) for u in reply.get("uncertain", [])][:8],
        "sources": [{k: s[k] for k in ("id", "url", "title", "origin")} for s in sources],
    }


def as_text(sheet: dict) -> str:
    """The fact sheet as plain lines, for the script prompts."""
    lines = [f"SUMMARY: {sheet['summary']}", "FACTS:"]
    lines += [f"[{f['id']}] ({f['kind']}; {', '.join(f['sources'])}) {f['text']}" for f in sheet["facts"]]
    if sheet["misconceptions"]:
        lines += ["MISCONCEPTIONS:"] + [f"- {m}" for m in sheet["misconceptions"]]
    if sheet["glossary"]:
        lines += ["GLOSSARY:"] + [f"- {g['term']}: {g.get('meaning', '')}" for g in sheet["glossary"]]
    if sheet["uncertain"]:
        lines += ["UNCERTAIN (say so if used):"] + [f"- {u}" for u in sheet["uncertain"]]
    return "\n".join(lines)
