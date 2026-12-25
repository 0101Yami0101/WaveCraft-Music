"""
Long-form 3D videos (owner, 2026-12-25: "the same thing, just a longer script with more in-depth details and a more
story-like flow"): a 5-10 minute widescreen film, written as a story in chapters and filmed chapter by chapter by
the same 3D engine as the Shorts (script/long_film.py).

This writer is separate on purpose: the Shorts writer (script/reel_writer.py) and its rules stay exactly as they
are. It only borrows the shared helpers in script/writer.py (clichés, the fact sheet block, the description, the
unsupported-number check).

Passes:
  1. outline   a title, a logline, the recurring cast, and 4-8 chapters, each with its job in the story
  2. chapters  one chapter at a time, knowing the outline and how the last chapter ended, so the story flows
  3. checks    numbers the fact sheet doesn't back get one repair pass; clichés and over-long lines are flagged
"""
import json

from intake.text import UNTRUSTED_RULE
from script.reel_writer import CTA
from script.writer import BANNED, _sheet_block, description, unsupported_numbers
from services import llm

WORDS_PER_SECOND = 2.0           # the film narrator's pace (script/reel_writer.FILM_WORDS_PER_SECOND)
MIN_CHAPTERS, MAX_CHAPTERS = 4, 8
LINE_WORDS = 24                  # one spoken line: a long video breathes, but a line is still one sentence
DEFAULT_MINUTES = 6

_OUTLINE_SCHEMA = {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"}, "logline": {"type": "STRING"},
    "thumb": {"type": "OBJECT", "properties": {"text": {"type": "STRING"}, "highlight": {"type": "STRING"}}},
    "cast": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "id": {"type": "STRING"}, "role": {"type": "STRING"}, "look": {"type": "STRING"}}, "required": ["id", "role"]}},
    "chapters": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "title": {"type": "STRING"}, "job": {"type": "STRING"}, "ends_on": {"type": "STRING"}},
        "required": ["title", "job"]}}},
    "required": ["title", "chapters"]}

_LINES_SCHEMA = {"type": "OBJECT", "properties": {
    "lines": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "say": {"type": "STRING"}, "note": {"type": "STRING"},
        "facts": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["say"]}}},
    "required": ["lines"]}

VOICE = """VOICE: OmniteK's narrator, a dry, curious friend who knows the subject well: deadpan wit, everyday words,
one idea per sentence. A long video is a STORY, not a list: characters want something, something goes wrong, we
learn why, and it pays off. Every line is something a camera can film (real things and people doing something),
because a 3D film is made from your lines afterwards. Explain every tech idea with an everyday picture the first time
it comes up. Numbers only from the fact sheet."""


def _target_words(minutes: float) -> int:
    return round(minutes * 60 * WORDS_PER_SECOND)


def _outline_prompt(topic: dict, facts: str, minutes: float, note: str) -> str:
    return f"""You plan a {minutes:.0f}-minute widescreen OmniteK video about: {topic['title']}
{('Pitch: ' + topic['pitch']) if topic.get('pitch') else ''}

{VOICE}
{UNTRUSTED_RULE}

Plan it as a STORY in {MIN_CHAPTERS}-{MAX_CHAPTERS} chapters (about one per 60-90 seconds):
- chapter 1 opens on the most surprising picture of the topic, in the first seconds, and asks the question the video
  answers; the last chapter pays it off and ends on one question for the viewer to answer in the comments
- in between: the problem, how it works (in steps a viewer can follow), what went wrong or what's at stake, a twist,
  what it means for the viewer
- a small recurring CAST (2-4 characters: people or robots) who live through the story, so it feels like one film
- each chapter's "job" says what it must show and explain; "ends_on" is the moment that pulls into the next chapter
{('THE OWNER ASKED FOR: ' + note) if note else ''}

{facts}

Return ONLY JSON: {{"title": "under 70 characters, a promise not a topic label", "logline": "one sentence",
"thumb": {{"text": "2-4 BIG words for the thumbnail, not the title repeated", "highlight": "the one word of them in colour"}},
"cast": [{{"id": "short_id", "role": "who they are in the story", "look": "how they look"}}],
"chapters": [{{"title": "...", "job": "...", "ends_on": "..."}}]}}"""


def _chapter_prompt(topic: dict, outline: dict, idx: int, words: int, before: list[str], facts: str) -> str:
    chapters = outline["chapters"]
    plan = "\n".join(f"{i}. {c['title']}: {c.get('job', '')}" + (f" (ends on: {c['ends_on']})" if c.get("ends_on") else "")
                     for i, c in enumerate(chapters, 1))
    cast = "\n".join(f"- {c['id']}: {c.get('role', '')}" for c in outline.get("cast") or []) or "- (none named)"
    so_far = "\n".join(before[-4:]) or "(this is the start)"
    ch = chapters[idx]
    last = idx == len(chapters) - 1
    return f"""You write chapter {idx + 1} of {len(chapters)} of a widescreen OmniteK video: {outline.get('title') or topic['title']}
Logline: {outline.get('logline', '')}

{VOICE}
{UNTRUSTED_RULE}

THE WHOLE STORY:
{plan}

THE CAST (keep their ids; they carry the story):
{cast}

HOW THE STORY GOT HERE (the last lines spoken):
{so_far}

NOW WRITE CHAPTER {idx + 1}: {ch['title']}. Its job: {ch.get('job', '')}.
- about {words} words in all, as lines of at most {LINE_WORDS} words; one sentence per line
- pick up exactly where the last line left off; end on: {ch.get('ends_on') or 'a moment that pulls into the next chapter'}
{'- this is the LAST chapter: pay off the opening question, then end on ONE question for the viewer, answered in a word or two in the comments' if last else ''}
- "note" says how the line is delivered (deadpan, worried, triumphant...); "facts" lists the fact ids a line uses

{facts}

Return ONLY JSON: {{"lines": [{{"say": "...", "note": "...", "facts": ["F1"]}}]}}"""


def _lines(reply) -> list[dict]:
    out = []
    for x in (reply or {}).get("lines") or []:
        if isinstance(x, dict) and str(x.get("say", "")).strip():
            out.append({"say": " ".join(str(x["say"]).split()), "note": str(x.get("note") or "deadpan")[:60],
                        "facts": [str(f) for f in x.get("facts") or []][:6],
                        "do": [], "joke": False})       # the same line shape the voice render and film use
    return out


def problems(lines: list[dict], sheet: dict, per: int = 0) -> list[str]:
    """What the code can check in a chapter: invented numbers, clichés, lines too long to say in one breath, and
    (given its word budget `per`) a chapter far too short (the first real test asked 5 min and got 4)."""
    found = []
    words = sum(len(b["say"].split()) for b in lines)
    if per and lines and words < per * 0.8:
        found.append(f"the chapter is {words} words but needs about {per}: add {max(2, (per - words) // 13)} more "
                     "lines that go deeper (a concrete example, what happens next, a consequence shown), keeping the "
                     "story's order")
    for i, b in enumerate(lines, 1):
        nums = unsupported_numbers(b["say"], sheet)
        if nums:
            found.append(f"line {i}: number(s) not in the fact sheet: {', '.join(sorted(nums))}")
        hits = [w for w in BANNED if w in b["say"].lower()]
        if hits:
            found.append(f"line {i}: cliché: {', '.join(hits)}")
        if len(b["say"].split()) > LINE_WORDS + 4:
            found.append(f"line {i}: too long to say in one breath; split it")
    return found


def write_long(topic: dict, sheet: dict, minutes: float = DEFAULT_MINUTES, note: str = "", chat_json=None) -> dict:
    """{"title", "format": "long", "logline", "cast", "chapters": [{"title", "job", "beats": [{"say", "note",
    "facts"}]}], "words", "est_seconds", "issues", "description", "sources"}. Raises when Gemini gives no usable plan."""
    ask = chat_json or llm.tiered("write")
    facts = _sheet_block(sheet)
    outline = ask(_outline_prompt(topic, facts, minutes, note), temperature=0.8, schema=_OUTLINE_SCHEMA) or {}
    chapters = [c for c in outline.get("chapters") or [] if isinstance(c, dict) and c.get("title")][:MAX_CHAPTERS]
    if len(chapters) < MIN_CHAPTERS:
        raise RuntimeError(f"the outline came back with {len(chapters)} chapters (need {MIN_CHAPTERS}+)")
    outline["chapters"] = chapters
    per = max(60, _target_words(minutes) // len(chapters))
    issues, spoken, out = [], [], []
    for i in range(len(chapters)):
        lines = _lines(ask(_chapter_prompt(topic, outline, i, per, spoken, facts), temperature=0.85,
                           schema=_LINES_SCHEMA))
        found = problems(lines, sheet, per)
        if found and lines:                          # one repair pass on what the code found
            fixed = _lines(ask(f"""This chapter of an OmniteK video breaks these rules:
{chr(10).join('- ' + f for f in found)}

Fix exactly these (use only numbers from the fact sheet, plain words, one sentence per line), changing as little
else as possible. Keep the same story; add lines only where a problem asks for more.

THE CHAPTER:
{json.dumps({"lines": lines}, ensure_ascii=False)}

{facts}

Return ONLY JSON: {{"lines": [{{"say", "note", "facts"}}]}}""", temperature=0.3, schema=_LINES_SCHEMA))
            if fixed and len(problems(fixed, sheet, per)) < len(found):
                lines, found = fixed, problems(fixed, sheet, per)
        if not lines:
            raise RuntimeError(f"chapter {i + 1} came back empty")
        issues += [f"chapter {i + 1} {f}" for f in found]
        spoken += [b["say"] for b in lines]
        out.append({"title": chapters[i]["title"], "job": chapters[i].get("job", ""), "beats": lines})
    # the video ends like a Short: after the last chapter's question, the comment-and-subscribe line (OMNI waves it
    # goodbye; it isn't filmed as story)
    out[-1]["beats"].append({"say": CTA, "note": "warm", "facts": [], "do": [], "joke": False, "cta": True})
    words = sum(len(b["say"].split()) for c in out for b in c["beats"])
    return {"title": " ".join(str(outline.get("title") or topic["title"]).split())[:90], "format": "long",
            "structure": "long", "logline": str(outline.get("logline", ""))[:300],
            "cast": [c for c in outline.get("cast") or [] if isinstance(c, dict) and c.get("id")][:4],
            "thumb": _thumb(outline.get("thumb"), outline.get("title") or topic["title"]),
            "chapters": out, "words": words, "est_seconds": round(words / WORDS_PER_SECOND),
            "issues": issues, "description": description(sheet), "sources": sheet.get("sources", [])}


def _thumb(raw, title: str) -> dict:
    """The thumbnail's 2-4 big words and the one in colour (else the title's first words)."""
    raw = raw if isinstance(raw, dict) else {}
    words = str(raw.get("text") or "").split()[:4] or [w for w in str(title).split() if len(w) > 2][:3]
    text = " ".join(words).upper()[:32]
    hi = str(raw.get("highlight") or "").upper().strip()
    return {"text": text, "highlight": hi if hi and hi in text.split() else (text.split() or [""])[-1]}


def as_readable(script: dict) -> str:
    """The script as the owner reads it on Telegram: chapters and their lines."""
    out = [script["title"], script.get("logline", ""), f"~{script.get('est_seconds', 0) // 60} min, "
           f"{script.get('words', 0)} words, {len(script['chapters'])} chapters", ""]
    for i, c in enumerate(script["chapters"], 1):
        out.append(f"CHAPTER {i}: {c['title']}")
        out += [f"  {b['say']}" for b in c["beats"]]
        out.append("")
    if script.get("issues"):
        out += ["Checks:"] + [f"- {x}" for x in script["issues"]]
    return "\n".join(out).strip() + "\n"
