"""
Your own script, sent to the bot as a .txt or .md file (owner, 2026-12-12 and -13): it starts its own episode, or
replaces the script of the episode you reply to. Either way it goes through the normal pipeline (runner.produce ->
build()): Gemini makes only what the file doesn't say (title, comment question, hashtags, music, series, thumbnail
words) and stages it; then it comes back for your OK, and every part can be overwritten again.

Two ways to write it:

1. Plain text: the narration, one sentence per line or as normal paragraphs. "[joke]" at the start of a sentence
   marks it as a joke (acted). Optional lines above (or below) it: "# Title" or "Title: ...", "Question: ...",
   "Hashtags: #a #b", "Music: curious", "Thumbnail: FEW WORDS".
2. The script file the bot sends you (omnitek-<date>-script.txt), edited: its "feel:" and "show:" lines are kept,
   so edit only what you want. A detail line you delete from it is made again by Gemini.

Every sentence is spoken exactly as you wrote it. Sentences without "show:" (or rewritten into something else) are
staged by the director, the same step the writer uses.

3. A full 3D script that needs no Gemini for anything but the narrator's voice (owner, 2026-12-18): every detail
   line (Title, Question, Hashtags, Music, Thumbnail, Series), a "film:" line under each numbered sentence (that
   sentence's place, camera, positions and acting beats, as JSON) and, at the end, a line "Film:" followed by the
   film's world as JSON (places, objects with their parts, cast, extras). The 3D film is then built from it
   directly, the same plan format Gemini's director and modeller write. "Tell us in the comments, and subscribe for more!" is added after the
   closing question, as in every Short. Since 2026-12-22 a sentence's film is usually a storyboard:
   {"shots": [shot, shot, ...]}, each shot one step of the line with its own place, camera, positions, beats and
   "len" (its share of the sentence); a single shot still works.
"""
import difflib
import json
import re

MAX_BYTES = 100_000
MAX_SENTENCES = 40
DETAILS = ("title", "question", "hashtags", "music", "thumb")      # what you can set yourself
NUMBERED = re.compile(r"^\s*(\d{1,2})[.)]\s+(.*)$")
META = re.compile(r"^\s*(feel|show|picture|film)\s*:\s*(.*)$", re.I)
FILM_BLOCK = re.compile(r"^\s*film\s*:\s*$", re.I)                # the film's world (JSON) follows to the end
LENGTH_LINE = re.compile(r"^\s*~?\d+\s*s,\s*\d+\s*words", re.I)
ISSUES = re.compile(r"^\s*issues for review", re.I)
HEADING = re.compile(r"^\s*#+\s+(.+?)\s*$")
DETAIL = re.compile(r"^\s*(?:#+\s+)?(title|question|hashtags?|music|thumbnail|series)\s*:\s*(.*)$", re.I)
ONLY_TAGS = re.compile(r"^\s*(?:#[^\s#]+[\s,]*)+$")
THUMB = re.compile(r"^(.*?)\s*(?:\(icon\s+([\w-]+),\s*robot\s+([\w-]+)\))?\s*$")
BULLET = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+")
JOKE = re.compile(r"^\s*\[joke\]\s*", re.I)
SENTENCE = re.compile(r"(?<=[.!?…])[\"')\]]*\s+(?=[A-Z0-9\"'(\[])")
DEFAULT_NOTE = "Dry and conversational"


def decode(raw: bytes) -> str:
    """The file's text (Notepad may save UTF-16)."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def _clean(line: str) -> str:
    line = re.sub(r"[*_`]+", "", line)                 # markdown emphasis
    return " ".join(line.split())


def _detail(line: str, found: dict) -> bool:
    """A "Title: ..." kind of line goes into `found`; False when the line is something else."""
    plain = re.sub(r"[*`]+", "", line)
    m = DETAIL.match(plain)
    if m:
        name = {"hashtag": "hashtags", "thumbnail": "thumb"}.get(m.group(1).lower(), m.group(1).lower())
        if m.group(2).strip():
            found.setdefault(name, " ".join(m.group(2).split()))
        return True
    if ONLY_TAGS.match(plain):
        found.setdefault("hashtags", " ".join(plain.split()))
        return True
    return bool(LENGTH_LINE.match(plain))


def parse(text: str) -> dict:
    """{"title", "details": {name: raw text}, "bots_file", "beats": [{"say", "note", "do", "joke"}]} from the file's
    text. Raises ValueError (worded for the owner) when there's nothing usable."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿").split("\n")
    world = None
    cut = next((i for i, l in enumerate(lines) if FILM_BLOCK.match(l)), None)
    if cut is not None:                                # "Film:" then the film's world as JSON
        end = next((i for i in range(cut + 1, len(lines)) if ISSUES.match(lines[i])), len(lines))
        try:
            world = json.loads("\n".join(lines[cut + 1:end]))
        except ValueError as exc:
            raise ValueError(f"The JSON after \"Film:\" doesn't read ({exc}). Check its brackets and commas.") from None
        if not isinstance(world, dict) or not world.get("objects"):
            raise ValueError("The \"Film:\" block needs a JSON object with at least \"places\" and \"objects\".")
        lines = lines[:cut] + lines[end:]
    details: dict = {}
    beats: list[dict] = []
    bots_file = any(NUMBERED.match(l) for l in lines) and any(META.match(l) for l in lines)
    if bots_file:
        start = next(i for i, l in enumerate(lines) if NUMBERED.match(l))
        for line in lines[:start]:
            if line.strip() and not _detail(line, details):
                heading = HEADING.match(line)
                details.setdefault("title", _clean(heading.group(1) if heading else line))   # older files: a bare title
        for line in lines[start:]:
            if ISSUES.match(line):
                break
            n, meta = NUMBERED.match(line), META.match(line)
            if n:
                say = n.group(2)
                beats.append({"say": _clean(JOKE.sub("", say)), "note": DEFAULT_NOTE, "do": [],
                              "joke": bool(JOKE.match(say))})
            elif meta and beats:
                key, value = meta.group(1).lower(), meta.group(2).strip()
                if key == "feel" and value:
                    beats[-1]["note"] = value[:120]
                elif key == "picture" and value:
                    beats[-1]["picture"] = value[:400]
                elif key == "show":
                    try:
                        do = json.loads(value)
                        if isinstance(do, list):
                            beats[-1]["do"] = [a for a in do if isinstance(a, dict)]
                    except ValueError:
                        pass                           # broken staging: the director stages it again
                elif key == "film":
                    try:
                        shot = json.loads(value)
                    except ValueError as exc:
                        raise ValueError(f"Sentence {len(beats)}'s film line doesn't read ({exc}).") from None
                    if isinstance(shot, dict):
                        beats[-1]["film"] = shot
    else:
        lines = [l for l in lines if l.strip()]
        if lines and not _detail(lines[0], {}) and HEADING.match(lines[0]):
            details["title"] = _clean(HEADING.match(lines.pop(0)).group(1))
        while lines and _detail(lines[0], details):    # the details sit above the narration...
            lines.pop(0)
        while lines and _detail(lines[-1], details):   # ...or below it; inside it, every line is spoken
            lines.pop()
        for line in lines:
            for sentence in SENTENCE.split(_clean(BULLET.sub("", re.sub(r"^\s*#+\s+", "", line)))):
                sentence = sentence.strip()
                if re.search(r"\w", sentence):
                    beats.append({"say": JOKE.sub("", sentence).strip(), "note": DEFAULT_NOTE, "do": [],
                                  "joke": bool(JOKE.match(sentence))})
    beats = [b for b in beats if b["say"]]
    if len(beats) < 3:
        raise ValueError("I found fewer than 3 sentences in that file. Send the narration as plain text, one sentence "
                         "per line (or paragraphs), optionally starting with '# Title'.")
    if len(beats) > MAX_SENTENCES:
        raise ValueError(f"That's {len(beats)} sentences; a Short can have at most {MAX_SENTENCES} "
                         "(10-16 is about right). Shorten it and send it again.")
    if world is not None and not any(b.get("film") for b in beats):
        raise ValueError("There's a \"Film:\" block but no sentence has a \"film:\" line (its place, camera and beats).")
    return {"title": details.get("title", ""), "details": details, "bots_file": bots_file, "beats": beats,
            "film": world}


def words(beats: list[dict]) -> int:
    return sum(len(b["say"].split()) for b in beats)


def tidy(name: str, value: str, title: str = ""):
    """One detail as the script stores it, from what you typed. Raises ValueError (worded for the owner)."""
    from script import thumbs
    from voice.music import MOODS
    value = " ".join(str(value).split())
    if name == "title":
        value = re.sub(r"[<>]", "", value).strip().strip('"')
        if not 3 <= len(value) <= 90:
            raise ValueError("a title needs 3 to 90 characters")
        return value
    if name == "question":
        if not 5 <= len(value) <= 100:
            raise ValueError("the comment question needs 5 to 100 characters")
        return value
    if name == "hashtags":
        tags = ["#" + re.sub(r"\W", "", t) for t in re.split(r"[\s,]+", value) if re.sub(r"\W", "", t)]
        if not tags:
            raise ValueError("no hashtags found; write them like #Satellites #SpaceTech")
        return list(dict.fromkeys(tags))[:6]
    if name == "music":
        if value.lower() not in MOODS:
            raise ValueError(f"the music can be {', '.join(MOODS)}")
        return value.lower()
    if name == "series":
        from script import series
        key = value.lower().strip().replace(" ", "-")
        if key not in series.SERIES:
            raise ValueError(f"the series can be {', '.join(series.SERIES)}")
        return key
    if name == "thumb":
        text, icon, mood = THUMB.match(value).groups()
        made = thumbs.clean({"text": text, "icon": icon, "mood": mood}, title or text)
        if re.sub(r"\W", "", made["text"]).lower() != re.sub(r"\W", "", text).lower():
            raise ValueError(f"the thumbnail takes 1-{thumbs.MAX_WORDS} words, at most {thumbs.MAX_CHARS} characters")
        return made
    raise ValueError(f"unknown detail {name}")


_SCHEMA = {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"}, "question": {"type": "STRING"}, "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
    "music": {"type": "STRING"}, "series": {"type": "STRING"},
    "thumb": {"type": "OBJECT", "properties": {"text": {"type": "STRING"}, "highlight": {"type": "STRING"},
                                               "icon": {"type": "STRING"}, "mood": {"type": "STRING"}},
              "required": ["text", "highlight", "icon", "mood"]}},
    "required": ["title", "question", "hashtags", "music", "series", "thumb"]}


def make_details(beats: list[dict], title: str, recent_series: list[str], chat_json) -> dict:
    """Everything around the narration, made from it in one Gemini call. {} when Gemini can't answer."""
    from script import reel_writer, series, thumbs
    from script.scenes import ICONS
    from voice.music import MOODS
    listing = "\n".join(f"{i}. {b['say']}" for i, b in enumerate(beats, 1))
    try:
        reply = chat_json(f"""A tech-explainer YouTube Short's narration is finished and stays exactly as it is. Write what goes around it,
true to the lines: no facts or promises they don't contain.

- "title": {f'already decided: "{title}"; return it unchanged.' if title else reel_writer.TITLE_RULE}
- "question": one question for the comments about THIS topic, ending in "?". {reel_writer.QUESTION_RULE}
- "hashtags": 3-5 specific to this topic, one word each, like "#Satellites"; never generic (#tech, #viral, #fyp).
- "music": the background mood, one of: {", ".join(MOODS)}.
- "thumb": "text" 2-{thumbs.MAX_WORDS} words, at most {thumbs.MAX_CHARS} characters, naming the subject; "highlight" the one word of it naming
  the subject; "icon" one of: {", ".join(ICONS)}; "mood" one of: {", ".join(thumbs.POSE_FOR)}.
- "series": the key of the series it fits best:
{series.menu(recent_series)}

NARRATION:
{listing}

Return ONLY JSON with the keys title, question, hashtags, music, thumb, series.""", temperature=0.6, schema=_SCHEMA)
    except Exception as exc:                           # noqa: BLE001 - the script still goes out, with a note
        print(f"custom script details failed: {type(exc).__name__}: {exc}"[:300])
        return {}
    return reply if isinstance(reply, dict) else {}


def _restage_changed(beats: list[dict], old: dict) -> None:
    """In an edited bot file, a sentence that now says something else loses its old staging (it showed the old words)."""
    before = {json.dumps(b.get("do"), sort_keys=True): b.get("say", "") for b in old.get("beats") or [] if b.get("do")}
    for b in beats:
        said = before.get(json.dumps(b["do"], sort_keys=True)) if b["do"] else None
        if said and difflib.SequenceMatcher(None, said.lower().split(), b["say"].lower().split()).ratio() < 0.4:
            b["do"] = []
            b.pop("picture", None)


def build(text: str, fallback_title: str, old: dict | None = None, recent_series: list[str] | None = None,
          chat_json=None, direct=None) -> dict:
    """The finished script record (like reel_writer.write_short's) from your file. `old` is the script it replaces."""
    from script import director, reel_writer, series, thumbs
    from services import llm
    old, recent_series = old or {}, recent_series or []
    parsed = parse(text)
    beats = [dict(b, facts=[], key="") for b in parsed["beats"]]
    issues, values, yours = [], {}, []

    # 1. what you set: in the file, or earlier with /title etc. (a line deleted from the bot's file is made again)
    for name, raw in parsed["details"].items():
        try:
            value = tidy(name, raw, parsed["title"])
        except ValueError as exc:
            issues.append(f"Your {'thumbnail' if name == 'thumb' else name} wasn't used: {exc}")
            continue
        same = (value["text"] == (old.get("thumb") or {}).get("text") if name == "thumb" else value == old.get(name))
        values[name] = old[name] if same else value
        if not same or name in old.get("yours", []):
            yours.append(name)
    if not parsed["bots_file"]:
        for name in old.get("yours", []):
            if name not in values and old.get(name):
                values[name] = old[name]
                yours.append(name)

    # 2. the rest, from the narration
    made = {}
    keep_series = values.pop("series", "") or (old.get("series") if parsed["bots_file"] else "")
    if any(not values.get(n) for n in DETAILS) or not keep_series:
        made = make_details(beats, values.get("title", ""), recent_series, chat_json or llm.tiered("light"))
        for name in DETAILS:
            if values.get(name) or not made.get(name):
                continue
            raw = made[name]
            try:
                if name == "thumb":
                    values[name] = thumbs.clean(raw, values.get("title") or fallback_title)
                else:
                    values[name] = tidy(name, " ".join(map(str, raw)) if isinstance(raw, list) else raw)
            except (ValueError, TypeError, AttributeError):
                pass
        left = [{"thumb": "thumbnail"}.get(n, n) for n in DETAILS if not values.get(n)]
        if left:
            issues.append(f"Gemini didn't make the {', '.join(left)} (busy?): a plain default is used. Set your own, "
                          "or send the file again")
    title = values.get("title") or fallback_title
    values.setdefault("thumb", thumbs.fallback(title))

    # 3. staging: only the sentences without any
    if len(beats) > 1 and reel_writer._is_cta(beats[-1]):   # the bot's file sent back: re-added below, unstaged
        beats.pop()
    _restage_changed(beats, old)
    note = ""
    world = parsed.get("film")                         # a 3D script carries its own film: no 2D staging is made
    if any(not b["do"] for b in beats) and not world:
        staged, note = (direct or director.direct)(beats, title, chat_json or llm.tiered("write"))
        for b, s in zip(beats, staged):
            if not b["do"]:
                b["do"] = s.get("do") or []
                if s.get("picture"):
                    b["picture"] = s["picture"]
    filled = reel_writer._fill_empty(beats)
    if filled and not world:                           # a 3D script's film is its staging: nothing was missing
        issues.append(f"{filled} sentence(s) had no staging (Gemini busy?), a simple action was added")
    # a Short that ends on its question gets the closing "Tell us in the comments, and subscribe for more!" as its own line after it (owner, 2026-12-17/18);
    # your words are never added to: a script that ends otherwise is spoken exactly as written
    if reel_writer.ending_question(beats[-1]["say"]):
        issues += reel_writer.close_with_question(beats)
    if world:
        missing = [i + 1 for i, b in enumerate(beats) if not b.get("film") and not b.get("cta")]
        if missing:
            issues.append(f"sentence(s) {', '.join(map(str, missing))} have no film line: they hold the previous shot")
    issues += reel_writer.hook_problems(beats) + reel_writer.tight_problems(beats) + reel_writer.reading_problems(beats, title)
    count = words(beats)
    seconds = round(count / reel_writer._pace(bool(world)))      # a 3D script is spoken by Gemini's slower narrator
    if not reel_writer.SHORT_MIN_SECONDS <= seconds <= reel_writer.SHORT_MAX_SECONDS:
        issues.append(f"About {seconds} s spoken; {reel_writer.SHORT_MIN_SECONDS}-{reel_writer.SHORT_MAX_SECONDS} s works best")
    return {
        "title": title, "beats": beats, "issues": issues, "words": count, "est_seconds": seconds,
        "question": values.get("question", ""), "hashtags": values.get("hashtags", []), "music": values.get("music", ""),
        "thumb": values["thumb"], "series": keep_series or series.pick(str(made.get("series") or "").strip().lower(), recent_series),
        "yours": yours, "custom": True, "comedy": [], "directed": note, "description": "",
        **({"film_world": world} if world else {}),
        "sources": old.get("sources", []) if parsed["bots_file"] else [],
    }
