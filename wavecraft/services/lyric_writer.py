"""
Full lyric sheets from a short idea, in the format AceStep follows best.

The old path asked one LLM call for "2-3 verses with a repeated chorus" in
the same breath as the genre tags, and got the average of every song it had
read. The sheets that worked were written by hand (via ChatGPT) in a
specific shape: a [STYLE] paragraph describing the sound, UPPERCASE section
headers that say how each part is performed, bracketed directions for the
band, and lyrics with a real persona in them. This writes that, in three
passes, because one pass can't both invent and edit:

    1. concept  who is singing, to whom, one concrete situation, details,
                a hook, a register, and the song's own delivery (syllables
                per bar for this subgenre and BPM) and section order
                (high temperature: this is the invention)
    2. draft    the sheet in the house format, shown one example sheet
                from lyric_examples/ for format only, never for density
    3. edit     a hard editor's pass: clichés out, stated emotions out,
                forced rhymes out, chorus made identical everywhere

YTAUTO_LYRICS_MODEL can name a stronger model for these calls only (one
song a day makes Pro pennies once the key has billing); a refusal or a
timeout from it falls back to the usual chain inside services/llm.py.

    request, lyrics = prepare(request, lyrics, roll)   # before the music is made

Your own words always win: lyrics given with LYRICS:, or a request that is
already a full sheet, pass through untouched.
"""
import random
import re
import time
from pathlib import Path

from config import env_int, env_str
from services import llm

# Empty = the pipeline's usual Gemini model. Set it to e.g. gemini-pro-latest
# once the key has billing: on the free tier Pro answers 429 every time
# (checked 2026-11-28), and gemini-3.8-flash timed out.
LYRICS_MODEL = env_str("YTAUTO_LYRICS_MODEL", "") or None
# auto: swearing only where the genre and persona would; clean: none; free: whatever fits.
EXPLICIT = env_str("YTAUTO_LYRICS_EXPLICIT", "auto").strip().lower()

# On a bad Gemini day each call waits out the busy spells (services/llm.py);
# the three passes share this budget, and past it the music step writes its
# own lyrics as before, because the song matters more than the lyrics.
BUDGET_SECONDS = env_int("YTAUTO_LYRICS_BUDGET_SEC", 900)

EXAMPLES_DIR = Path(__file__).resolve().parent / "lyric_examples"
# One sheet, for the format only. With two, the drafts copied the examples'
# line lengths and words per bar instead of writing for their own tempo.
EXAMPLES_SHOWN = 1

# Phrases that mark a lyric as machine-written, most of them straight out of
# the 30-song backlog of "dream" songs this replaced.
CLICHES = [
    "neon", "dreams come true", "chasing dreams", "chasing the dream", "chasing the spark",
    "chasing the light", "rise up", "rise from the ashes", "fire inside", "fire in my soul",
    "set the world on fire", "spread my wings", "break free", "break the chains",
    "light up the night", "touch the sky", "reach for the stars", "against all odds",
    "through the storm", "heart of gold", "wild heart", "lost in the moment",
    "never give up", "unstoppable", "shining bright", "brighter than the sun",
    "whispers in the dark", "echoes of", "tapestry", "symphony of", "embrace the",
    "ignite", "unleash", "soar", "destiny", "journey", "endless night", "shattered dreams",
    "heart and soul", "we are the ones", "this is our time", "electric",
]

_CONCEPT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "persona": {"type": "STRING"},
        "listener": {"type": "STRING"},
        "situation": {"type": "STRING"},
        "details": {"type": "ARRAY", "items": {"type": "STRING"}},
        "central_image": {"type": "STRING"},
        "hook": {"type": "STRING"},
        "register": {"type": "STRING"},
        "arc": {"type": "STRING"},
        "delivery": {"type": "STRING"},
        "shape": {"type": "STRING"},
    },
    "required": ["persona", "listener", "situation", "details", "central_image", "hook", "register",
                 "arc", "delivery", "shape"],
}
_SHEET_SCHEMA = {
    "type": "OBJECT",
    "properties": {"style": {"type": "STRING"}, "lyrics": {"type": "STRING"}},
    "required": ["style", "lyrics"],
}
_EDIT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "style": {"type": "STRING"},
        "lyrics": {"type": "STRING"},
        "changes": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["style", "lyrics", "changes"],
}

FORMAT_RULES = """THE FORMAT (follow it exactly; the example sheets show it):
- "style": one paragraph, 70-120 words, about the SOUND only: the genres and how they blend,
  the BPM, vocal type and delivery, each key instrument and what it does, the drums, the
  production character, where the solos, breaks or drops go, at least one "No ..." exclusion,
  and a closing "Keep ..." sentence. Plain sentences. No lyrics, no story.
- "lyrics": the sheet WITHOUT the [STYLE] block.
  - Every section starts with a header line in square brackets, in UPPERCASE: the section name,
    then " - " and how it's performed, e.g. [VERSE 1 - LOW, CONVERSATIONAL],
    [CHORUS - DOUBLE-TRACKED, OPEN], [BRIDGE - SPARSE, VOCAL AND PADS].
  - Instrumental sections (intro, breaks, solos, builds) are a header followed by ONE direction
    line in square brackets, written as an ordinary sentence about what the band does, e.g.
    [Fingerpicked banjo alone, then the kick drum enters.]
  - Sung lines come in blocks with a blank line between blocks. How many lines a block has,
    and how long each line is, follow THE DELIVERY. No numbering, no bullets, no parentheses
    for directions.
  - The chorus is word-for-word identical every time it appears, the final one included.
    Write it out in full each time.
  - Shape: follow THE SHAPE from the concept. It needs at least two verses and a chorus (or
    hook) that comes round at least three times counting the final one, and an ending (an
    [OUTRO - ...] and a last direction or hit); everything else (intro length, pre-chorus,
    bridge, breakdown, solos, beat switch) is the song's own choice.
  - Length: about 2.5 to 4 minutes at the tempo."""

WRITING_RULES = """HOW IT SHOULD READ (this is the difference between a songwriter and generic AI lyrics):
- Concrete over abstract: objects, places, small actions, numbers, ordinary things with names.
  If a line could sit in any song, replace it.
- Show the feeling through what happens. Never name the emotion ("I feel so lost" is out).
- Talk the way the persona talks: contractions, fragments, slang that fits, the odd aside.
  Uneven line lengths are good.
- Rhyme loosely: slant and internal rhymes over perfect end-rhymes; not every line needs one.
  Never bend word order to force a rhyme ("the night so cold").
- Each verse has one line that surprises: a turn, a joke, a detail nobody else would notice.
- The chorus hook is short and sayable, something a person might really say, and it's the
  title of the song.
- Verse 2 moves the story or the argument on. It never restates verse 1.
- Words per line follow THE DELIVERY, written for this subgenre at this BPM, not the example
  sheet. A sung line has to fit its bars with room to breathe; dense, syllable-packed lines
  belong only in rap sections, and only where the delivery says so. Choruses are usually
  sparser than verses.
- Never use any of these, or close variants: {cliches}."""


# ============================================================
# EXAMPLES AND SETTINGS
# ============================================================

def _examples() -> list[tuple[str, str]]:
    return [(p.stem, p.read_text(encoding="utf-8").strip())
            for p in sorted(EXAMPLES_DIR.glob("*.txt"))]


def _is_bilingual_example(name: str) -> bool:
    return bool(re.search(r"_[a-z]{2}_en$", name))


def pick_examples(language: str, rng=random, n: int = EXAMPLES_SHOWN) -> list[tuple[str, str]]:
    """n example sheets; a bilingual song always sees at least one bilingual sheet."""
    pool = _examples()
    if len(pool) <= n:
        return pool
    if language != "English":
        mixed = [e for e in pool if _is_bilingual_example(e[0])]
        if mixed:
            first = rng.choice(mixed)
            return [first] + rng.sample([e for e in pool if e != first], n - 1)
    return rng.sample(pool, n)


def language_rule(language: str) -> str:
    if language == "English":
        return ("LANGUAGE: English. (If the song idea itself asks for another language, follow "
                "the idea instead.)")
    second = language.replace("English with ", "")
    return (
        f"LANGUAGE: mostly English, with short lines or phrases in {second} woven through "
        f"(roughly a fifth of the sung lines; more in one section if it suits). Write {second} in "
        f"its native script, the way a native speaker would really say it now: idiomatic, not "
        f"textbook. Don't translate a line straight after itself; let the two languages carry "
        f"different parts of the thought, as the bilingual example does. (If the song idea itself "
        f"asks for a language, follow the idea instead.)"
    )


def explicit_rule() -> str:
    if EXPLICIT == "clean":
        return "LANGUAGE LEVEL: no swearing at all."
    if EXPLICIT == "free":
        return "LANGUAGE LEVEL: swear as much as this persona really would. No slurs."
    return ("LANGUAGE LEVEL: swearing only if the genre and persona would genuinely talk that way "
            "(rap, metal, punk, drill and the like); otherwise keep it clean. No slurs.")


# ============================================================
# CHECKS
# ============================================================

_BRACKET = re.compile(r"^\s*\[([^\]]+)\]\s*$")


def _is_header(inner: str) -> bool:
    letters = [c for c in inner if c.isalpha() and c.isascii()]
    return bool(letters) and all(c.isupper() for c in letters)


def _blocks(lyrics: str) -> list[tuple[str, list[str]]]:
    """[(header, sung lines)] in order; direction lines are dropped."""
    out, header, lines = [], None, []
    for raw in lyrics.splitlines():
        line = raw.strip()
        m = _BRACKET.match(line)
        if m and _is_header(m.group(1)):
            if header is not None:
                out.append((header, lines))
            header, lines = m.group(1), []
        elif line and not m and header is not None:
            lines.append(line)
    if header is not None:
        out.append((header, lines))
    return out


def problems(lyrics: str) -> list[str]:
    """What's wrong with a sheet, or [] if it's usable."""
    found = []
    if "[STYLE]" in lyrics.upper():
        found.append("the [STYLE] block is inside the lyrics")
    blocks = _blocks(lyrics)
    if len(blocks) < 5:
        found.append(f"only {len(blocks)} section headers")
    sung = sum(len(lines) for _, lines in blocks)
    if sung < 16:
        found.append(f"only {sung} sung lines")
    choruses = [lines for h, lines in blocks if "CHORUS" in h and "PRE" not in h and lines]
    if not choruses:
        found.append("no chorus")
    elif len(choruses) < 2:
        found.append("the chorus never comes back")
    elif any(c != choruses[0] for c in choruses[1:]):
        found.append("the chorus changes between repeats")
    lowered = lyrics.lower()
    hits = [c for c in CLICHES if re.search(rf"\b{re.escape(c)}\b", lowered)]
    if hits:
        found.append(f"clichés: {', '.join(hits)}")
    return found


def _clean(sheet: dict) -> dict:
    """Tidy model output: literal \\n, a stray [STYLE] block, surrounding space."""
    style = str(sheet.get("style", "")).replace("\\n", "\n").strip()
    lyrics = str(sheet.get("lyrics", "")).replace("\\n", "\n").strip()
    m = re.match(r"(?is)^\s*\[STYLE\]\s*(.*?)\n\s*\n(.*)$", lyrics)
    if m:
        style = style or m.group(1).strip()
        lyrics = m.group(2).strip()
    style = re.sub(r"(?i)^\[STYLE\]\s*", "", style).strip()
    return {"style": " ".join(style.split()), "lyrics": lyrics}


# ============================================================
# THE THREE PASSES
# ============================================================

def _sound(idea: str, roll: dict | None) -> str:
    if roll:
        from services.song_brief import describe
        return (f"SONG BRIEF: {idea}\n\nFIXED SOUND (use all of it; it is not negotiable):\n"
                f"{describe(roll)}\n\n{_must_state(roll)}")
    return (f"SONG IDEA (from the artist, short on purpose; you decide everything it doesn't "
            f"say, including genre, tempo and instrumentation if it doesn't name them): {idea}")


def _bar_seconds(roll: dict) -> float:
    """How long one bar lasts at the rolled tempo and meter."""
    beats, unit = (int(x) for x in roll["time_signature"].split("/"))
    quarter_notes = beats * 4 / unit
    return quarter_notes * 60 / roll["bpm"]


def _must_state(roll: dict) -> str:
    from services.song_brief import emotion_note, family_label
    twist = (f"The style twist ({roll['twist']}) is part of the sound; the [STYLE] says how it "
             f"shows.\n" if roll.get("twist") else "")
    return (
        f"EMOTION (fixed, as binding as the sound): {emotion_note(roll)} The persona, the "
        f"situation, the hook and every verse serve this emotion; don't let the genre's usual "
        f"energy pull the words back to it.\n{twist}"
        f"This is a {family_label(roll)} song. The [STYLE] paragraph MUST say: "
        f"{' + '.join(roll['genres'])}; {roll['bpm']} BPM; {roll['key']}; {roll['time_signature']}; "
        f"{roll['instrument'][0]} and {roll['instrument'][1]} as lead instruments; "
        f"{roll['vocals']}. Do not swap any of them for something that suits the story better: "
        f"the story bends to the sound, never the reverse. The instrumental directions in the "
        f"lyrics use these instruments too.\n"
        f"At {roll['bpm']} BPM in {roll['time_signature']}, one bar lasts about "
        f"{_bar_seconds(roll):.1f} seconds. Work out from that, and from how this subgenre is "
        f"really performed, how many syllables a line can carry."
    )


def _family_words(roll: dict) -> list[str]:
    from services.song_brief import family_label
    label = family_label(roll).lower()
    return [label, label.replace("-", " ")]


def style_problems(style: str, roll: dict | None) -> list[str]:
    """Which parts of the rolled sound a style paragraph left out (none for a Telegram idea)."""
    if not roll:
        return []
    low = style.lower()
    found = [f"genre '{g}'" for g in roll["genres"] if g.lower() not in low]
    if roll.get("family") and not any(w in low for w in _family_words(roll)):
        found.append(f"the family '{_family_words(roll)[0]}'")
    if str(roll["bpm"]) not in style:
        found.append(f"{roll['bpm']} BPM")
    if roll["time_signature"] not in style:
        found.append(f"time signature {roll['time_signature']}")
    for inst in roll["instrument"]:
        words = [w for w in re.findall(r"[a-z0-9]+", inst.lower()) if len(w) > 3]
        if words and not any(w in low for w in words):
            found.append(f"instrument '{inst}'")
    return found


def rolled_style(roll: dict) -> str:
    """The rolled sound as a plain style paragraph: the last resort when the LLM keeps drifting."""
    from services.song_brief import family_label
    groove = f", {roll['groove']}" if roll.get("groove") else ""
    return (
        f"{family_label(roll)}: a blend of {' and '.join(roll['genres'])}, {roll['bpm']} BPM in "
        f"{roll['key']}, {roll['time_signature']} time{groove}. "
        f"{roll['vocals'][0].upper() + roll['vocals'][1:]}. "
        f"Lead instruments: {roll['instrument'][0]} and {roll['instrument'][1]}. "
        f"Production: {roll['production']}. Arrangement: {roll['structure']}. "
        + (f"Twist: {roll['twist']}. " if roll.get("twist") else "")
        + f"Mood: {roll['mood'][0]}, with an undercurrent of {roll['mood'][1]}. "
        f"Keep the groove {roll['tempo']} and the arrangement faithful to this blend."
    )


def concept(idea: str, roll: dict | None, language: str, budget: float | None = None) -> dict:
    prompt = f"""You are a songwriter starting a new song. Don't write lyrics yet: decide what makes
THIS song specific, so it couldn't be mistaken for any other.

{_sound(idea, roll)}

{language_rule(language)}

The concept is the lyric's story and voice only. It never changes the sound. The persona serves
the EMOTION, not the genre's stereotype: a metal song can be sung by a grieving nurse, a drill
track by a homesick kid, a country song by someone in a city office. Surprise is welcome, as
long as the person feels real.

Decide:
- persona: who is singing (rough age, what they do, temperament). A real-feeling person, not "a dreamer".
- listener: who they're talking to.
- situation: one concrete moment, with a place and a time. Not a theme.
- details: 5 specific, physical, unglamorous details only this song would contain.
- central_image: the one concrete image the chorus turns on.
- hook: the chorus title line. Short, sayable, something a person would actually say.
- register: how they talk (slang, formality, swearing, any second language).
- arc: what has changed by the last chorus.
- delivery: how the vocal sits on the beat in THIS song, decided by you from the subgenre, the
  BPM and the vocalist: roughly how many syllables per bar in the verses and in the chorus,
  where it's sung, rapped, shouted or growled, where it's dense and where it breathes, and
  whether any section changes pace. Real songs in this subgenre are your reference; any example
  sheet you may be shown later is not.
- shape: the section order you want for this song, from intro to outro, e.g. "short riff
  intro, verse, chorus, verse, chorus, guitar solo, half-time bridge, double chorus, outro".
  Make it fit the subgenre and the structural twist; don't default to the same layout every time.

Avoid all of these: {", ".join(CLICHES)}.
Return ONLY JSON."""
    return llm.chat_json(prompt, temperature=1.1, schema=_CONCEPT_SCHEMA, model=LYRICS_MODEL,
                         budget=budget)


def draft(idea: str, roll: dict | None, language: str, idea_concept: dict, examples,
          budget: float | None = None) -> dict:
    shown = "\n\n".join(f"--- EXAMPLE SHEET: {name} ---\n{text}" for name, text in examples)
    prompt = f"""You are the songwriter. Write the full lyric sheet for this song.

{_sound(idea, roll)}

THE CONCEPT (build the song on it):
{_render_concept(idea_concept)}

{language_rule(language)}
{explicit_rule()}

{FORMAT_RULES}

{WRITING_RULES.format(cliches=", ".join(CLICHES))}

The example sheet below shows the FORMAT only: the [STYLE] paragraph, the UPPERCASE headers,
the bracketed directions and the blank lines between blocks. Do not copy its words, lines,
images, topic, section order, hook, line lengths, words per line or flow. Its density was
written for its own genre and tempo; yours comes from THE DELIVERY, and your section order
comes from THE SHAPE. Your song is about something else entirely.

{shown}

Return ONLY JSON: {{"style": "...", "lyrics": "..."}}"""
    return _clean(llm.chat_json(prompt, temperature=0.95, schema=_SHEET_SCHEMA, model=LYRICS_MODEL,
                         budget=budget))


def edit(sheet: dict, idea_concept: dict, language: str, roll: dict | None = None,
         budget: float | None = None) -> dict:
    missing = style_problems(sheet["style"], roll)
    sound = ""
    if roll:
        sound = f"\n{_must_state(roll)}\n"
        if missing:
            sound += (f"The draft's [STYLE] left out or changed: {', '.join(missing)}. Rewrite the "
                      f"style so it states them, and fix any instrumental direction that contradicts them.\n")
    prompt = f"""You are a hard, experienced lyric editor. Below is a draft lyric sheet. Make it read
like a real songwriter wrote it. Keep everything that already works; change only what doesn't.
{sound}
THE CONCEPT IT SHOULD SERVE:
{_render_concept(idea_concept)}

{language_rule(language)}
{explicit_rule()}

Fix, line by line:
- any cliché or close variant: {", ".join(CLICHES)};
- lines that name an emotion instead of showing it;
- generic images that could be in any song (make them specific to the concept's details);
- forced rhymes and twisted word order;
- lines whose length doesn't match the concept's delivery: too many words to sing in their bars
  at this tempo (only rap sections may be dense, and only where the delivery says so), or so
  short that a rap verse loses its flow;
- a chorus that isn't word-for-word identical every time it appears;
- any second-language line that sounds like a translation rather than a native speaker.
Keep the format exactly as described:

{FORMAT_RULES}

THE DRAFT:
[STYLE]
{sheet["style"]}

{sheet["lyrics"]}

Return ONLY JSON: {{"style": "...", "lyrics": "...", "changes": ["one short note per change"]}}"""
    reply = llm.chat_json(prompt, temperature=0.4, schema=_EDIT_SCHEMA, model=LYRICS_MODEL,
                         budget=budget)
    cleaned = _clean(reply)
    cleaned["changes"] = list(reply.get("changes") or [])
    return cleaned


def _render_concept(c: dict) -> str:
    details = "; ".join(c.get("details") or [])
    return (f"- Persona: {c.get('persona')}\n- Singing to: {c.get('listener')}\n"
            f"- Situation: {c.get('situation')}\n- Details: {details}\n"
            f"- Central image: {c.get('central_image')}\n- Hook: {c.get('hook')}\n"
            f"- Register: {c.get('register')}\n- Arc: {c.get('arc')}\n"
            f"- THE DELIVERY: {c.get('delivery') or 'decide it from the subgenre and the BPM'}\n"
            f"- THE SHAPE: {c.get('shape') or 'decide it to suit the subgenre'}")


# ============================================================
# PUBLIC
# ============================================================

def write_song(idea: str, roll: dict | None = None, rng=random) -> dict:
    """
    {"style", "lyrics", "concept", "language", "changes"} for a short idea or
    a rolled brief. Raises if no usable sheet came out of either pass.
    """
    from services.song_brief import roll_language

    started = time.monotonic()

    def left() -> float:
        return BUDGET_SECONDS - (time.monotonic() - started)

    language = (roll or {}).get("language") or roll_language(rng=rng)
    examples = pick_examples(language, rng)
    print(f"Writing lyrics ({language}; examples: {', '.join(n for n, _ in examples)})...")

    idea_concept = concept(idea, roll, language, budget=left())
    if left() <= 0:
        raise TimeoutError(f"over the {BUDGET_SECONDS}s lyric budget after the concept")
    print(f"  Concept: {idea_concept.get('persona')} / hook: {idea_concept.get('hook')}")

    first = draft(idea, roll, language, idea_concept, examples, budget=left())
    first_problems = problems(first["lyrics"])
    if first_problems:
        print(f"  Draft issues for the editor: {'; '.join(first_problems)}")

    try:
        if left() < 60:
            raise TimeoutError(f"not enough of the {BUDGET_SECONDS}s lyric budget left for the edit")
        final = edit(first, idea_concept, language, roll, budget=left())
        final_problems = problems(final["lyrics"])
    except Exception as exc:
        print(f"  Edit pass failed ({exc}); judging the draft on its own.")
        final, final_problems = None, ["edit failed"]

    # Clichés alone don't disqualify a sheet (a word like "electric" can be
    # literal); structural problems do.
    def usable(found):
        return all(p.startswith("clichés") for p in found)

    if final and final["style"] and usable(final_problems):
        chosen = final
    elif first["style"] and usable(first_problems):
        print(f"  Using the draft; the edit had: {'; '.join(final_problems)}")
        chosen = {**first, "changes": []}
    else:
        raise ValueError(f"no usable lyric sheet: {'; '.join(final_problems or first_problems)}")

    drift = style_problems(chosen["style"], roll)
    if drift:
        # The roll is what makes each day different; a style that drifted
        # back to something comfortable would undo that, so the rolled sound
        # is stated plainly instead.
        print(f"  Style drifted from the roll ({', '.join(drift)}); using the rolled sound as the style.")
        chosen = {**chosen, "style": rolled_style(roll)}

    return {**chosen, "concept": idea_concept, "language": language}


_SHEET_MARKER = re.compile(r"(?im)^\s*\[(?:verse|chorus|pre-chorus|hook|bridge)\b")


def looks_like_sheet(text: str | None) -> bool:
    """True for a request that is already a written lyric sheet (yours, pasted in)."""
    return len(_SHEET_MARKER.findall(text or "")) >= 2


def music_request(idea: str, song: dict) -> str:
    """What the music step is asked for: the sound, then the idea it came from."""
    return f"{song['style']}\n\nSong idea: {idea}"


def prepare(request: str, lyrics: str | None = None, roll: dict | None = None) -> tuple[str, str | None]:
    """
    (request, lyrics) for the music step. Your own lyrics, or a full sheet
    pasted as the request, pass straight through; anything else is written
    up here. If writing fails, the old path (the music step writing its own
    lyrics) still runs, so a song is never lost over it.
    """
    if lyrics:
        return request, lyrics
    if looks_like_sheet(request):
        print("Request is already a lyric sheet; using it as written.")
        return request, None
    try:
        song = write_song(request, roll)
    except Exception as exc:
        print(f"Lyric writer failed ({exc}); the music step will write its own lyrics.")
        return request, None
    print(f"Lyrics written ({len(song['lyrics'].splitlines())} lines). Style: {song['style'][:120]}...")
    return music_request(request, song), song["lyrics"]
