"""
A YouTube Short as reel beats, from a topic's fact sheet: one beat per sentence,
each with what's said, how it's felt (a delivery note) and what happens on the
stage (video/stage.py actions). This is the format the renderer and narrator
already play (see video/demo_reel.py, the hand-written example).

Passes, like the long-video writer (script/writer.py), whose plumbing this reuses:
  1. write    the whole Short: hook, explanation shown on stage, jokes, payoff
  2. check    every factual sentence against the fact sheet (stage actions untouched)
  3. repair   only if the code found problems: told exactly what to fix, once

Then the code enforces what the model can't be trusted with: every number spoken
is in the fact sheet, every sentence has something happening on stage, stage
actions are valid (the stage compiles them and reports anything it ignored),
directions are feelings only, swearing rules (script/style.py), the hook, the
length. Anything still wrong is listed in "issues" for the owner's approval.
"""
import json
import re

from intake.text import UNTRUSTED_RULE
from script import style
from script.writer import BANNED, _sheet_block, description, unsupported_numbers
from services import llm

WORDS_PER_SECOND = 2.4          # the narrator's natural pace (100%)
# Length (owner, 2026-12-09): YouTube's analysis said 35-45 s, but a strict 40 s squished the narration ("feels sped
# up ... don't make it strict ... normal speed ... just try stay under 1 min"). Aim at ~50 s; only over a minute is
# a problem. Tightness comes from cutting dates and acronyms, never from cramming.
# ...and never short (owner, 2026-12-10: "now script is too short - about 30s. Need 40+ at least"): 42-58 s.
SHORT_SECONDS = 52
SHORT_MIN_SECONDS = 42
SHORT_MAX_SECONDS = 58
MIN_BEATS, MAX_BEATS = 10, 16
MAX_YEARS = 1                   # dates the story doesn't need lose viewers: at most one year in a Short...
MAX_ACRONYMS = 2                # ...and at most two acronyms (AI, OK and the like don't count)
BEAT_WORDS = 18                 # one short sentence per beat (owner, 2026-12-09: simpler explanations overall)
JOKE_SHARE = 0.25               # at least this share of beats are real jokes (judged funny, not forced)
JUDGE_PASS = 7                  # the comedy judge's score (1-10) a joke needs to stay a joke

# The owner's brief for the channel's voice (2026-12-01/05): roast-style, "yo mama" and dad jokes, slight
# cussing, sarcastic aggression. Gemini's first Shorts came out polite ("just pure script"), so Shorts get their
# own, denser rule, the hand-written demo's lines as the bar, a comedy pass, and a joke count checked in code.
BAR_LINES = [
    "It's basically a thirty-thousand-dollar typewriter. Congrats humanity! We did it.",
    "This memory is so slow, it makes yo mama's Wi-Fi look like fibre.",
    "Like waiting for your dad to come back with the milk.",
    "So this ridiculously expensive chip spends most of its day sitting on its ass, waiting.",
    "Why'd the GPU go to therapy? Unresolved memory issues.",
    "Enter speculative decoding, starring one tiny, over-caffeinated intern who will not shut up.",
    "The fifth? Straight in the bin. Get that garbage out of here.",
    "And the intern? Zero credit. Not even a thank-you. Welcome to the job market, kid.",
]
# How the jokes are DELIVERED, per tone (the voice reads the feeling notes; voice/qwen.py calms them anyway for deadpan).
SHORT_DELIVERY = {
    "deadpan": """DELIVERY: the narrator is calm, nonchalant and soft-spoken the whole way through, like a quietly amused
internet-clips narrator. The comedy is saying savage, absurd things calmly, as if they were obvious facts: no shouting,
no hype, no exclamation-mark energy; aggression is said flatly ("Get that garbage out of here." in a bored voice).
Feeling notes ONLY from: quietly amused, quietly smug, mock-serious, mildly unimpressed, mildly surprised,
intrigued, deadpan, dry, matter-of-fact (one or two per beat). The voice acts these out, so VARY them: at least 4
different feelings per Short, and every joke beat gets quietly amused, quietly smug, mildly unimpressed or
mock-serious (save plain "deadpan"/"matter-of-fact" for straight explaining).""",
    "sarcastic": "DELIVERY: a sarcastic, roast-happy narrator with attitude; keep the feeling notes to emotions, not voice descriptions.",
}

SHORT_HUMOUR = """COMEDY: OmniteK is a dry, sharp narrator who finds what's genuinely absurd about THIS topic.
- Attitude in the voice throughout (dry asides, deadpan understatement, mock-serious), but a JOKE only where
  it's genuinely funny. A straight, clear line beats a forced joke every time.
- The best jokes come from the topic itself: a real absurdity, irony, hypocrisy or ridiculous number in the facts,
  an unexpected comparison from everyday life, a savage but true observation. Specific beats generic.
- Stock formats ("yo mama", dad-joke riddles, "congrats humanity", "welcome to the...") are a rare spice: at
  most ONE per Short and only if it's genuinely the funniest option. Never the same format as recent videos.
- Never reuse a joke, punchline or phrasing from the ALREADY USED list.
- Mild swearing (damn, hell, crap, ass, pissed) is welcome after the hook, about once or twice per Short.
- Jokes sit ON TOP of the facts, never replace them, and never punch down: no jokes about race, religion, gender,
  sexuality, disability, looks or real private people.
- Act the jokes out on stage: moods, poses, props, slams, stamps, the bin.
TONE REFERENCE (our first Short; match the dryness, NEVER reuse these lines, punchlines or formats):
""" + "\n".join(f"  - {line}" for line in BAR_LINES)


def _already_used(history: list) -> str:
    from script import freshness
    jokes = freshness.used_jokes(history)
    loops = freshness.used_loops(history)
    out = ("ALREADY USED in earlier videos (never reuse these jokes, punchlines, formats or phrasings):\n"
           + "\n".join(f"  - {j}" for j in jokes)) if jokes else ""
    if loops:
        out += ("\nLOOP LINES OF THE LAST SHORTS (write a NEW one made for THIS hook; never reuse or echo these):\n"
                + "\n".join(f"  - {l}" for l in loops))
    return out


_BEATS_SCHEMA = {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"},
    "beats": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "say": {"type": "STRING"}, "note": {"type": "STRING"}, "do_json": {"type": "STRING"},
        "facts": {"type": "ARRAY", "items": {"type": "STRING"}}, "joke": {"type": "BOOLEAN"}, "key": {"type": "STRING"}},
        "required": ["say", "note", "do_json", "facts", "joke"]}},
    "notes": {"type": "ARRAY", "items": {"type": "STRING"}},
    "hooks": {"type": "ARRAY", "items": {"type": "STRING"}},
    "series": {"type": "STRING"},
}, "required": ["title", "beats"]}


def _example() -> str:
    """A few beats of the hand-written demo, showing the format and the level of staging wanted."""
    from video import demo_reel
    picks = [demo_reel.BEATS[i] for i in (0, 1, 5, 11)]
    return json.dumps([{"say": b["say"], "note": b["note"], "do_json": json.dumps(b["do"])} for b in picks],
                      ensure_ascii=False, indent=1)


def _parse(reply: dict) -> list[dict]:
    out = []
    for b in reply.get("beats", []) or []:
        say = " ".join(str(b.get("say", "")).split())
        if not say:
            continue
        try:
            do = json.loads(b.get("do_json") or "[]")
        except ValueError:
            do = []
        if isinstance(do, dict):
            do = [do]
        out.append({"say": say, "note": str(b.get("note", "")).strip(), "do": [a for a in do if isinstance(a, dict)],
                    "facts": [str(f) for f in b.get("facts", []) or []], "joke": bool(b.get("joke")),
                    "key": " ".join(str(b.get("key") or "").split()[:1])})
    return out


def _as_json(beats: list[dict]) -> str:
    return json.dumps([{"say": b["say"], "note": b["note"], "do_json": json.dumps(b["do"]), "facts": b["facts"],
                        "joke": b.get("joke", False), "key": b.get("key", "")} for b in beats], ensure_ascii=False, indent=1)


def _plain_words(text: str) -> list[str]:
    return re.sub(r"[^a-z' ]", " ", str(text).lower()).split()


def borrowed_phrase(say: str, run: int = 4) -> str:
    """The first run of `run` words copied from an example joke (BAR_LINES), or "" if none."""
    said = _plain_words(say)
    grams = {" ".join(said[i:i + run]) for i in range(len(said) - run + 1)}
    for line in BAR_LINES:
        words = _plain_words(line)
        for i in range(len(words) - run + 1):
            gram = " ".join(words[i:i + run])
            if gram in grams:
                return gram
    return ""


def jokes_needed(beats: list[dict]) -> int:
    return max(2, round(len(beats) * JOKE_SHARE))


def _words(beats: list[dict]) -> int:
    return sum(len(b["say"].split()) for b in beats)


def _shown_text(actions: list[dict]) -> str:
    """Everything a beat puts on screen as text (labels, values, word tiles, big words, captions)."""
    bits = []
    for a in actions:
        for key in ("label", "value", "bigtext", "caption"):
            if a.get(key) is not None:
                bits.append(str(a[key]))
        for key in ("words", "labels", "values"):
            bits += [str(x) for x in a.get(key) or []]
    return " ".join(bits)


# Actions that ACT a sentence out (owner, 2026-12-07: every sentence shown by animated action, not objects
# appearing): the action grammar's verbs (video/motions.py), sends and checks, and the drama effects.
from video.motions import VERBS as _VERBS
ACTED = tuple(_VERBS) + ("send", "check", "slam", "burst", "stamp", "shake", "glitch")
# Different drawn things in one Short (owner, 2026-12-10: "don't keep reusing same things ... make as many new
# things as needed to make the explanation visually clearer"): plenty, still at most 3 on stage at once.
MAX_THINGS = 12
# Decorative moves: only where the sentence's meaning calls for them (owner, 2026-12-07: "a 360 that seemed
# unnecessary for that moment"), and a few actions per sentence, not a busy pile.
FLOURISH = ("spin", "jump", "wobble", "flip", "float", "squash")
MAX_FLOURISH, MAX_ACTIONS = 2, 6        # actions: as many as the picture needs, not a pile
# Retention (owner, 2026-12-08, growth plan step 2): something new on screen at least every couple of seconds, and
# a turn in the middle that gives a reason to stay for the end.
MAX_STILL = 2.5                 # seconds a sentence may show nothing new
CHANGE_HOLD = 1.0               # seconds something appearing or changing holds the eye
HOOK_WORDS = 10                 # a candidate opening line, at most (its first five words land in the first 2 s)
SHORT_HOOK = """HOOK (sentence 1: the first 1-2 seconds decide whether anyone keeps watching):
- Its FIRST FIVE WORDS must grab ANYONE scrolling, tech fan or not. Start WITH the grab, never with setup. At most
  10 words, everyday words only.
- Use one of these (vary them across Shorts):
  a what-if ("What if the Sun switched off right now?"),
  an impossible-sounding fact ("This satellite never runs out of fuel."),
  a you-moment ("Your phone just heard everything you said."),
  a contradiction ("The fastest computer on Earth is super slow."),
  a picture you can't look away from ("A robot just ate a whole pizza box.").
- Never start with "So", "Today", "Now", "Well", "Okay", "Let's", "Have you ever", "In this video", a greeting or the
  channel name; never a question people answer with a bored "yes".
- Open on what's happening NOW: the stakes, the breakthrough, or what it means for the viewer. No history, no
  years, no "back in..." in sentences 1-3 (viewers left a Short that explained 1995 history first); history gets at
  most ONE quick bridge line later.
- Sentences 2-3 make the viewer NEED the answer (why it matters to them, a promise of the payoff) without giving it
  away. The hook is clean: no swearing in it."""
PLAIN_WORDS = """SIMPLE EXPLANATIONS: someone with no tech background follows every sentence without pausing.
- Everyday words, short sentences, ONE idea per sentence. No jargon; when the topic needs a tech word, say what it
  is in plain words the first time ("a chip, the tiny brain inside your phone").
- Explain every tech idea with a simple example from daily life: a kitchen, a traffic jam, a pizza delivery, a
  queue at the bank. Numbers only when they wow, and then make them feel real ("as heavy as two elephants")."""
_TURN = re.compile(r"\b(?:but|except|catch|however|problem|twist|turns out|wait|until|unless|yet|instead|"
                   r"here's the thing|trouble)\b|\?", re.I)
# Parts of a machine that belong ON the machine, not floating beside it (owner, 2026-12-07: the air video drew the
# thruster apart from the satellite and showed the intake flow while the satellite was elsewhere).
_PART = re.compile(r"\b(?:intake|inlet|scoop|thruster|nozzle|exhaust|propeller|rotor|engine|motor|antenna|solar panels?|"
                   r"wings?|turbine|fan blades?|exhaust port)\b")
_REINTRO = re.compile(r"\b(?:enter|meet|introducing|say hello to|here comes|behold)\s+(?:the\s+|a\s+|an\s+)?"
                      r"([a-z][\w'-]*(?:\s+[a-z][\w'-]*)?)", re.I)


def _story_problems(beats: list[dict]) -> list[str]:
    """How the Short reads as a whole (owner, 2026-12-07): the solution is named once, at the reveal; word tiles
    stay the example text being processed; decorative moves are rare; sentences aren't overloaded with actions."""
    from video.motions import is_motion
    found = []
    for k, b in enumerate(beats):
        for m in _REINTRO.finditer(b["say"]):
            term = m.group(1).lower()
            earlier = [j for j in range(k) if term in beats[j]["say"].lower()]
            if earlier:
                found.append(f"sentence {k + 1} introduces \"{term}\" as if new, but sentence {earlier[0] + 1} already "
                             "named it: name it ONCE, at the reveal; the hook raises the problem without the name")
    numbers = [i for i, b in enumerate(beats, 1) for a in b["do"] if isinstance(a, dict) and a.get("kind") == "number" and "add" in a]
    if len(numbers) > 1:
        found.append(f"{len(numbers)} big numbers shown (sentences {', '.join(map(str, numbers))}): keep at most one, for "
                     "the number the Short is about; show other amounts through the picture (a tank draining, a pile growing)")
    things = [(i, str(a.get("thing") or a["add"]).lower()) for i, b in enumerate(beats, 1) for a in b["do"]
              if isinstance(a, dict) and "add" in a and (a.get("thing") or a.get("kind", "icon") == "icon")]
    wholes = [t for _, t in things if not _PART.search(t) or " with " in t]    # "satellite with a front scoop": whole
    for i, t in things:
        if _PART.search(t) and t not in wholes and wholes and not any(w in t for w in wholes):
            found.append(f"sentence {i}: \"{t}\" is shown as a separate thing from \"{wholes[0]}\": a machine and its "
                         "parts are ONE thing; name the part in that thing (\"satellite with a front air scoop\") and "
                         "show the process on it (absorb into its front, emit out of its back with dir, glow)")
            break
    tiles = {}
    for i, b in enumerate(beats, 1):
        for a in b["do"]:
            if not isinstance(a, dict) or not a.get("words") or not ("add" in a or "set" in a):
                continue                                     # (a send's flying words are fine)
            aid = str(a.get("add") or a.get("set") or "")
            new = [str(w).lower().strip(".,!?") for w in a["words"]]
            old = tiles.get(aid)
            if old and not set(new) & set(old):
                found.append(f"sentence {i}: the word tiles \"{aid}\" turn into unrelated words ({', '.join(map(str, a['words'][:3]))}); "
                             "word tiles only show the example text being processed (\"The cat sat on the...\"): "
                             "show results or labels with a stamp, a bubble or an object instead")
            tiles[aid] = new
    flourishes = [f"sentence {i}: {v}" for i, b in enumerate(beats, 1) for a in b["do"] if isinstance(a, dict)
                  for v in FLOURISH if v in a]
    if len(flourishes) > MAX_FLOURISH:
        found.append(f"{len(flourishes)} decorative moves ({'; '.join(flourishes)}): keep at most {MAX_FLOURISH}, only where "
                     "the sentence's meaning calls for them; every other action must show what its sentence says")
    for i, b in enumerate(beats, 1):
        n = sum(1 for a in b["do"] if is_motion(a))
        if n > MAX_ACTIONS:
            found.append(f"sentence {i}: {n} actions at once is busy; keep the ones that show what it says")
    found += _pacing_problems(beats)
    found += hook_problems(beats)
    found += reading_problems(beats)
    found += tight_problems(beats)
    if len(beats) >= 7:
        lo, hi = int(len(beats) * 0.35), int(len(beats) * 0.8)
        if not any(_TURN.search(b["say"]) for b in beats[lo:hi + 1]):
            found.append(f"no turn in the middle: around sentence {round(len(beats) * 0.6)} add a \"but here's the "
                         "catch\" moment that raises a new question the ending answers, so viewers stay for it")
    return found


_WEAK_START = re.compile(r"^\s*(?:so|today|now|well|okay|ok|let's|lets|have you ever|in this video|hey|hi|welcome)\b", re.I)
# An ending that stops mid-sentence sounds like the video was cut off (owner, 2026-12-09: "videos are ending
# midway ... no closure"), so the last line must be a complete sentence: a statement or a question.
_DANGLING = re.compile(r"(?:\.\.\.|…|:|—|-|,)\s*$|\b(?:why|because|that's|thats|how|so|and|or|but|this|the|a|an|at|of|"
                       r"to|in|on|for|with|from|by|every|its|their|your|is|was|when|where|which|who|what|until|unless)\W*$",
                       re.I)
_COMPLETE = re.compile(r"[.!?]['\")]*\s*$")
# The last line is a BRIDGE back into the hook (owner, 2026-12-09: "the last and first sentence aren't looping
# anymore"): a question the hook answers, or a short hand-off ("Here's the catch.") that the hook completes.
# ...or the classic lead-in the hook completes ("...and that's exactly why" -> the hook), owner 2026-12-10: "saying
# something like '..and that is why..' -> loops to start". It comes AFTER the payoff, so the story is already closed;
# the earlier cut-off ending ("every attempt at") replaced the payoff and led nowhere.
_LOOP_LEAD = re.compile(r"\b(?:that's|that is|thats|which is|this is|and that's|and this is|so that's)\s+"
                        r"(?:exactly\s+|precisely\s+|literally\s+)?(?:why|how)\W*$|\w[\w')]*\s*:\s*$", re.I)
_HANDOFF = re.compile(r"\b(?:here's|here is|this is|that's|meet|picture this|think about (?:it|this)|guess what|"
                      r"wait for it|watch this|and then)\b[^.!?]{0,40}[.!]['\")]*\s*$", re.I)
_PLAIN = set("""the a an and or but so to of in on at for with from by is are was were be been it its this that these
those your you we they he she his her their our not no yes just very really what which who how why when where then
than as into over under up down out about after before because can could will would should do does did have has had
there here one all any some more most much many every each never again like get got make made""".split())


def _syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    groups = re.findall(r"[aeiouy]+", w)
    n = len(groups) - (1 if w.endswith("e") and not w.endswith(("le", "ee")) and len(groups) > 1 else 0)
    return max(1, n)


def reading_grade(text: str) -> float:
    """The Flesch-Kincaid grade of some narration (about the school year that can read it easily)."""
    sentences = max(1, len(re.findall(r"[.!?]+", text)) or 1)
    words = re.findall(r"[A-Za-z']+", text)
    if not words:
        return 0.0
    syl = sum(_syllables(w) for w in words)
    return round(0.39 * len(words) / sentences + 11.8 * syl / len(words) - 15.59, 1)


READING_GRADE = 8.0             # plain enough for anyone without a tech background (a general audience, not kids)


def reading_problems(beats: list[dict], title: str = "") -> list[str]:
    """Owner, 2026-12-09: simpler explanations overall, easy for someone with no tech background."""
    text = " ".join(b["say"] for b in beats)
    if len(text.split()) < 40:                         # too little to judge (a grade swings wildly on a few words)
        return []
    grade = reading_grade(text)
    if grade <= READING_GRADE:
        return []
    said = [w.lower() for w in re.findall(r"[A-Za-z']+", text)]
    allowed = {w.lower() for w in re.findall(r"[A-Za-z']+", title)} | {w for w in said if said.count(w) > 1}   # topic words
    hard = sorted({w for w in re.findall(r"[A-Za-z']+", text) if _syllables(w) >= 4 and w.lower() not in allowed},
                  key=lambda w: -_syllables(w))[:6]
    return [f"too hard to follow for a non-tech viewer (reading level {grade}, aim at {READING_GRADE} or less): shorter "
            f"sentences, everyday words and examples" + (f"; swap or explain: {', '.join(hard)}" if hard else "")]


_YEAR = re.compile(r"\b(?:1[5-9]\d\d|20\d\d)s?\b")
_HISTORY = re.compile(r"\b(?:back in|years ago|decades ago|centur(?:y|ies) ago|in the (?:early |late )?(?:18|19)\d0s|"
                      r"was invented|invented in|first (?:built|made|created|used) in|history of|historically|"
                      r"once upon a time|long ago)\b", re.I)
_ACRONYM = re.compile(r"\b[A-Z][A-Z0-9]{1,5}s?\b")
_COMMON_ACRONYMS = {"AI", "OK", "TV", "PC", "US", "UK", "USA", "EU", "ID", "PIN", "GPS", "WIFI", "USB", "CEO", "NASA"}
_WRAP_UP = re.compile(r"^\W*(?:and\s+|so\s+)?(?:that's how|that is how|that's the story|that's it|now you know|"
                      r"next time you|so next time|pretty cool|cool,? right|in short|in the end|bottom line|"
                      r"long story short|and there you have it|the end)\b", re.I)


def tight_problems(beats: list[dict]) -> list[str]:
    """YouTube's analysis (owner, 2026-12-09): open on now, not history; no dates or acronyms the story doesn't need."""
    found = []
    for i, b in enumerate(beats[:3], 1):
        if _YEAR.search(b["say"]) or _HISTORY.search(b["say"]):
            found.append(f"sentence {i} opens with history or a date: open on what's happening now (the stakes, the "
                         "breakthrough); history gets at most one quick bridge line later")
    years = {y for b in beats for y in _YEAR.findall(b["say"])}
    if len(years) > MAX_YEARS:
        found.append(f"{len(years)} different years ({', '.join(sorted(years))}): keep at most {MAX_YEARS}, cut the dates "
                     "the story doesn't need")
    acronyms = {a.rstrip("s") for b in beats for a in _ACRONYM.findall(b["say"])} - _COMMON_ACRONYMS
    if len(acronyms) > MAX_ACRONYMS:
        found.append(f"{len(acronyms)} acronyms ({', '.join(sorted(acronyms))}): keep at most {MAX_ACRONYMS}, say the "
                     "rest in plain words or cut them")
    return found


def hook_problems(beats: list[dict]) -> list[str]:
    """The first 1-2 seconds (owner, 2026-12-09): a short hook that starts with the grab, and an ending molded
    around it so the replay flows back in."""
    if not beats:
        return []
    found = []
    first = beats[0]["say"]
    n = len(first.split())
    if n > HOOK_WORDS + 2:
        found.append(f"sentence 1 (the hook) is {n} words: the first 2 seconds hold about five, so make it at most "
                     f"{HOOK_WORDS} words with the grab first")
    if _WEAK_START.search(first):
        found.append(f"sentence 1 starts with a warm-up word (\"{first.split()[0]}\"): start with the grab itself")
    if len(beats) > 2:
        last = beats[-1]["say"].strip()
        hook_words = {w for w in re.findall(r"[a-z']+", first.lower()) if w not in _PLAIN and len(w) > 2}
        last_words = set(re.findall(r"[a-z']+", last.lower()))
        lead_in = bool(_LOOP_LEAD.search(last))
        if lead_in and len(beats) > 3 and not _COMPLETE.search(beats[-2]["say"].strip()):
            found.append("the \"...and that's why\" loop line must come AFTER a complete payoff sentence that closes "
                         "the explanation")
        if not lead_in and (_DANGLING.search(last) or not _COMPLETE.search(last)):
            found.append("the last line stops mid-sentence, so the video sounds cut off: end on a COMPLETE sentence "
                         "that closes the explanation (the takeaway) and leads back into the hook")
        elif _WRAP_UP.search(last):
            found.append("the last line is a wrap-up that signals the end (viewers swipe away): end ON the sharpest "
                         "takeaway, flowing straight back into the hook")
        hook_asks = first.rstrip().endswith("?")
        colon = last.rstrip().endswith(":")
        if hook_asks and (last.endswith("?") or (lead_in and not colon)):
            # a question can't answer a question, and "...that's why" can't run into "What if...?"
            found.append(f"the hook is a question (\"{' '.join(first.split()[:6])}...\"), so the last line can't be a "
                         "question or a \"that's why\" lead-in: end on a hand-off that makes the hook's question the "
                         "next thing said, e.g. \"But until then, ask yourself:\" or \"Which leaves one question:\"")
        elif not lead_in and not last.endswith("?") and not _HANDOFF.search(last):
            found.append(f"the last line doesn't loop back into the hook (\"{' '.join(first.split()[:6])}...\"): after "
                         "the payoff line, end on a lead-in the hook completes (\"...and that's exactly why\"), a "
                         "question the hook answers, or a short hand-off (\"Here's the catch.\")")
    return found


def still_seconds(say: str, do: list) -> float:
    """The longest stretch of a sentence with nothing new on screen (seconds, at the narrator's pace): what
    appears or changes holds the eye for CHANGE_HOLD; a motion for as long as it plays."""
    from video import motions, stage
    dur = max(1.5, len(say.split()) / WORDS_PER_SECOND)
    busy, moving = [], []
    for a in do:
        if not isinstance(a, dict):
            continue
        verb = motions.is_motion(a)
        if verb:
            moving.append(motions.clean(a, verb))
        elif any(k in a for k in ("add", "set", "send", "remove", "backdrop", "bigtext", "caption", "check", "focus")
                 + stage.FX):
            busy.append((0.0, CHANGE_HOLD * (1.5 if "send" in a else 1.0)))
    for m in motions.schedule(moving):
        busy.append((m["at"] * dur, (m["at"] + m["dur"]) * dur))
    t, gap = 0.0, 0.0
    for a, b in sorted(busy):
        gap = max(gap, a - t)
        t = max(t, b)
    return round(max(gap, dur - t), 1)


def _pacing_problems(beats: list[dict]) -> list[str]:
    """Sentences that sit still too long (owner, 2026-12-08: retention; a Short loses people on a frozen frame)."""
    found = []
    for i, b in enumerate(beats, 1):
        still = still_seconds(b["say"], b["do"])
        if still > MAX_STILL:
            found.append(f"sentence {i}: about {still:.0f} s with nothing new on screen; spread 2-4 actions through it "
                         "with \"at\" (0-1) so something happens every couple of seconds")
    return found


def _staging_problems(i: int, do: list, first: bool = False) -> list[str]:
    """One sentence's staging, judged the way a viewer sees it (owner, 2026-12-05: "items on screen with no context,
    connection or meaning")."""
    from video import cast
    found = []
    adds = [a for a in do if isinstance(a, dict) and "add" in a]
    if not any(isinstance(a, dict) and any(k in a for k in ACTED) for a in do):
        found.append(f"sentence {i}: nothing is ACTED out; show what the sentence says with ACTIONS (hold, pour, "
                     "emit, break, transform, hit, spin, grow, send...), not just things appearing or changing labels")
    if len(adds) > (2 if first else 1):
        found.append(f"sentence {i}: brings on {len(adds)} things at once; bring them on one at a time, when needed")
    for a in adds:
        if a.get("kind") == "character" and a.get("role") in ("human", "animal") and cast.is_thing(a["add"], a.get("label")):
            found.append(f"sentence {i}: \"{a.get('label') or a['add']}\" is a thing, not a person: make it a creature "
                         "(the thing itself with a face) or an object")
    return found


def _problems(beats: list[dict], sheet: dict, target: int) -> list[str]:
    """What the code found wrong (before its own fixes), in words the model can act on."""
    from script import freshness
    from video import stage
    history = freshness.recent()
    found = freshness.stale(beats, history)                       # lines and joke formats from earlier videos
    copied = freshness.loop_repeat(beats[-1]["say"], history) if len(beats) > 2 else ""
    if copied:
        found.append(f"the loop line copies an earlier Short's (\"{copied[:60]}\"): write one made for THIS hook, so "
                     "last + first read as one natural sentence about this topic")
    found += _story_problems(beats)
    if not MIN_BEATS <= len(beats) <= MAX_BEATS:
        found.append(f"{len(beats)} sentences; write {MIN_BEATS}-{MAX_BEATS}")
    for i, b in enumerate(beats, 1):                    # a joke lifted from the examples (any 4 words in a row)
        lifted = borrowed_phrase(b["say"])
        if lifted:
            found.append(f"sentence {i}: reuses \"{lifted}\" from the example jokes; write a new one about this topic")
    jokes = sum(1 for b in beats if b.get("joke"))
    if beats and jokes < jokes_needed(beats):
        found.append(f"only {jokes} joke/roast line(s); a Short needs at least {jokes_needed(beats)} (about every second beat)")
    words = _words(beats)
    least, most = _word_range(target)
    if not least <= words <= most:
        found.append(f"{words} words spoken; aim for about {target} (under {most}, so the Short stays under a minute "
                     "at a natural pace)")
    for i, b in enumerate(beats, 1):
        nums = unsupported_numbers(b["say"], sheet)
        if nums:
            found.append(f"sentence {i}: number(s) not in the fact sheet: {', '.join(sorted(nums))}")
        shown = unsupported_numbers(_shown_text(b["do"]), sheet)
        if shown:
            found.append(f"sentence {i}: number(s) shown on screen but not in the fact sheet: {', '.join(sorted(shown))}")
        if not b["do"]:
            found.append(f"sentence {i}: nothing happens on stage; give it at least one action")
        found += _staging_problems(i, b["do"], first=i == 1)
        if len(b["say"].split()) > BEAT_WORDS + 6:
            found.append(f"sentence {i}: too long to say in one beat; split it")
        hits = [w for w in BANNED if w in b["say"].lower()]
        if hits:
            found.append(f"sentence {i}: cliché: {', '.join(hits)}")
    things = {str(a["add"]) for b in beats for a in b["do"] if isinstance(a, dict) and "add" in a}
    if len(things) > MAX_THINGS:
        found.append(f"{len(things)} different things over the Short; use at most {MAX_THINGS}")
    if beats and not any("add" in a for a in beats[0]["do"]):
        found.append("sentence 1 must put something on stage immediately (the video opens on it)")
    _, notes = stage.compile_beats(beats)
    found += [f"stage: {n}" for n in notes[:8]]
    found += [f"opening: {n}" for n in style.check_hook([{"narration": b["say"]} for b in beats])]
    return found


def _good_shape(beats: list[dict], target: int) -> bool:
    """Enough beats and roughly the right length (the code can't fix the shape; another draft can)."""
    least, most = _word_range(target)
    return MIN_BEATS <= len(beats) <= MAX_BEATS and least <= _words(beats) <= most


_JOKES_SCHEMA = {"type": "OBJECT", "properties": {"jokes": {"type": "ARRAY", "items": {"type": "INTEGER"}}},
                 "required": ["jokes"]}


def mark_jokes(beats: list[dict], chat_json=None) -> list[dict]:
    """Which beats really are jokes, judged on the finished lines, strictly. Only these are ACTED by the narrator
    (voice/qwen.py line_mood): owner, 2026-12-05, "no unnecessary acting, just act where there's an actual funny
    joke". The writer tags too generously (hype and smug facts came back as jokes)."""
    chat_json = chat_json or llm.tiered("light")
    listing = "\n".join(f"{i}. {b['say']}" for i, b in enumerate(beats, 1))
    reply = chat_json(f"""Which of these narration lines contain an actual JOKE a viewer would laugh or smirk at?
A joke = a punchline, a roast or insult aimed at the tech, a pun or dad joke, an absurd comparison, a sarcastic jab.
NOT a joke: hype ("a trick makes it three times faster"), a plain fact said with attitude, a dramatic intro,
a question that only sets up the next line. Be strict: when in doubt, it's not a joke.

{listing}

Return ONLY JSON: {{"jokes": [line numbers]}}""", temperature=0.1, schema=_JOKES_SCHEMA)
    picked = {int(n) for n in (reply or {}).get("jokes", []) if str(n).lstrip("-").isdigit()}
    if reply and "jokes" in reply:                      # a broken reply keeps the writer's own tags
        for i, b in enumerate(beats, 1):
            b["joke"] = i in picked
    return beats


def _fill_empty(beats: list[dict]) -> int:
    """Sentences the model left with no action get a small one, so the picture never freezes. Returns how many."""
    from video import stage
    filled = 0
    cast = []
    for b in beats:
        cast += [a["add"] for a in b["do"] if "add" in a and a.get("kind") == "character"]
        if b["do"]:
            continue
        filled += 1
        if cast:
            b["do"] = [{"set": cast[-1], "pose": stage.POSES[filled % len(stage.POSES)]}]
        else:
            b["do"] = [{"caption": " ".join(re.findall(r"[A-Za-z0-9']+", b["say"])[:4])}]
    return filled


_JUDGE_SCHEMA = {"type": "OBJECT", "properties": {
    "items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "n": {"type": "INTEGER"}, "trying": {"type": "BOOLEAN"}, "score": {"type": "INTEGER"}, "why": {"type": "STRING"},
        "better": {"type": "STRING"}, "better_is_joke": {"type": "BOOLEAN"}},
        "required": ["n", "trying", "score", "why", "better", "better_is_joke"]}},
    "thumb": {"type": "OBJECT", "properties": {"text": {"type": "STRING"}, "highlight": {"type": "STRING"},
                                               "icon": {"type": "STRING"}, "mood": {"type": "STRING"}},
              "required": ["text", "highlight", "icon", "mood"]},
    "hook": {"type": "OBJECT", "properties": {"pick": {"type": "INTEGER"}, "words": {"type": "STRING"},
                                              "why": {"type": "STRING"}}, "required": ["pick", "words", "why"]},
    "loop": {"type": "OBJECT", "properties": {"ok": {"type": "BOOLEAN"}, "last": {"type": "STRING"},
                                              "last_is_joke": {"type": "BOOLEAN"}}, "required": ["ok", "last", "last_is_joke"]},
    "music": {"type": "STRING"}, "question": {"type": "STRING"}, "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
    "title": {"type": "STRING"}},
    "required": ["items", "thumb", "hook", "loop", "music", "question", "hashtags", "title"]}


class Judged(list):
    """The judge's notes (one per change), plus whether it answered (`ok`), its thumbnail pick (`thumb`) and the
    hook's big on-screen words (`hook_words`)."""
    ok = False
    thumb = None
    hook_words = ""
    music = ""
    question = ""
    title = ""
    hashtags: list = []


def judge_jokes(beats: list[dict], chat_json, history: list | None = None, title: str = "",
                hooks: list[str] | None = None) -> Judged:
    """A tough comedy editor scores every line that tries to be funny. Below JUDGE_PASS it is replaced by the
    editor's funnier line (same facts) or, when nothing funny fits, a straight line saying the same thing. A
    replacement that brings in numbers the line didn't have is refused (facts stay the fact sheet's). Changes the
    beats in place; returns one note per change (owner, 2026-12-05: "joke where you genuinely think it's funny or
    else don't").

    The same answer also settles which lines are jokes (the narrator acts only those) and the thumbnail's words,
    so those need no calls of their own (owner, 2026-12-06: fewer, bigger Gemini calls)."""
    from script import freshness, thumbs
    from script.scenes import ICONS
    out = Judged()
    listing = "\n".join(f"{i}. {b['say']}" for i, b in enumerate(beats, 1))
    used = freshness.used_jokes(history or []) + [f"loop line: {l}" for l in freshness.used_loops(history or [])]
    options = [" ".join(str(h).split()) for h in (hooks or []) if str(h).strip()][:3]
    option_list = "\n".join(f"{n}. {h}" for n, h in enumerate(options, 1)) or "(none)"
    try:
        reply = chat_json(f"""You are a tough comedy editor for a dry, sharp tech-explainer Short. Judge each line honestly.
For each line: is it TRYING to be funny ("trying")? If so, score how funny it ACTUALLY is to a sharp, cynical
25-year-old watching on their phone: 10 laugh out loud, 7 a real smirk, 5 meh, 3 groan, 1 cringe ("score").
Score DOWN hard: predictable formats ("yo mama", dad-joke riddles, "congrats humanity", "we did it"), jokes that
need explaining, generic insults, puns that only work in writing, anything close to the ALREADY USED list.
For a joke scoring under {JUDGE_PASS}, write "better": a FUNNIER line that says the same thing with the same facts
(specific to this topic, surprising, at most {BEAT_WORDS} words), or, if nothing funny fits, the same thing said
straight with a dry attitude, in plain words; "better_is_joke" says which you wrote. Never add facts or numbers.
Lines not trying to be funny: score 0, "better" "", "better_is_joke" false. "why": a few words.

Also the THUMBNAIL ("thumb") for this Short{f' ("{title}")' if title else ""}: "text" 2-{thumbs.MAX_WORDS} words, at
most {thumbs.MAX_CHARS} characters, that tell someone scrolling WHAT it's about (name the subject); "highlight" the
one word of it naming the subject; "icon" one of: {", ".join(ICONS)}; "mood" (the mascot's reaction) one of:
{", ".join(thumbs.POSE_FOR)}.

HOOK ("hook"): pick the opening that would make ANYONE scrolling (tech fan or not) stop within the first 1-2
seconds. Compare line 1 with the OPTIONS below: are its FIRST FIVE WORDS already
gripping (a what-if, an impossible-sounding fact, a you-moment, a contradiction, a picture you can't look away
from)? Everyday words, at most {HOOK_WORDS} words, the solution NOT named. "pick": 0 keeps line 1, or the option's
number. "words": the 1-3 most striking words of the chosen opening, for big text on screen. "why": a few words.

LOOP ("loop"): the Short replays straight away. The hook comes first and is never weakened: mold the LAST line
around the opening you just chose in HOOK (the option, or line 1), so the replay flows into it as one continuous
thought. The line BEFORE it is the payoff that closes the explanation. The LAST line hands back to the hook:
written FOR THIS HOOK in the topic's own words (not a stock tail): a lead-in the hook completes ("It sips the
thin air it flies through, and that's how" -> "this satellite never runs out of fuel."), a question the hook answers
("So what keeps a satellite up for years?"), a colon hand-off ("Until someone fixes that, remember this:"), or a
hand-off ("And that's the scary part."). Never reuse a loop line from ALREADY USED; avoid the stock "and that's
exactly why". If the opening is a QUESTION ("What if...?"), the last line can't be another question or a "that's why"
lead-in: use a colon hand-off that asks it again ("But until then, ask yourself:"). SENSE CHECK: join last + first
into ONE sentence (or question + answer): it must be TRUE to the lines
and make sense ("...crawl out word by word, and that's why the fastest chips wait on memory" is false). If it isn't,
"ok" is false and "last" is a better loop line, usually a question the hook answers. Never a random fragment ("...every attempt at")
and never a wrap-up that sounds like the end ("Now you know").
"ok": does the last line already flow into the chosen opening? If not, "last": the last
line rewritten to do it, same meaning and facts, no new numbers, at most {BEAT_WORDS} words, plain words;
"last_is_joke" if it's still a joke. If it does, "last" "".

TITLE ("title"): the title is "{title}". If it reads like a lecture or a definition ("What Is X", "X Explained"),
rewrite it around impact or tension, why it matters to the viewer (e.g. "Why Big Tech Just Replaced Your
Encryption"), keeping the words people would search, under 60 characters, true to the lines, no clickbait. If it
already does that, "".

MUSIC ("music"): the background music's mood for this Short, one of: curious, playful, upbeat, tense, calm.

HASHTAGS ("hashtags"): 3-5 hashtags specific to THIS topic (the technology, the product or company, the field),
e.g. ["#Satellites", "#SpaceTech", "#ESA"]; one word each, no spaces; never generic ones (#tech, #viral, #fyp).

QUESTION ("question"): one question for the comments that viewers can answer in a word or two (a guess, a choice
or an opinion about THIS topic, e.g. "Would you ride in a car with no steering wheel?"), under 80 characters, no
yes-man questions like "Did you like this video?".

ALREADY USED: {"; ".join(used) or "(nothing yet)"}

LINES:
{listing}

OPTIONS for line 1:
{option_list}

Return ONLY JSON: {{"items": [{{"n": 1, "trying": true, "score": 6, "why": "...", "better": "...",
"better_is_joke": false}}], "thumb": {{"text": "...", "highlight": "...", "icon": "...", "mood": "..."}},
"hook": {{"pick": 0, "words": "...", "why": "..."}}, "loop": {{"ok": true, "last": "", "last_is_joke": false}},
"title": "", "music": "curious", "question": "...", "hashtags": ["#...", "#..."]}}""",
                          temperature=0.4, schema=_JUDGE_SCHEMA)
    except Exception:
        return out
    items = (reply or {}).get("items") or []
    if not items:
        return out
    out.ok = True
    out.thumb = (reply or {}).get("thumb")
    out.music = str((reply or {}).get("music") or "").strip().lower()
    out.hashtags = [str(h).strip() for h in ((reply or {}).get("hashtags") or []) if str(h).strip()][:5]
    q = " ".join(str((reply or {}).get("question") or "").split())
    out.question = q[:100] if q.endswith("?") and 8 <= len(q) else ""
    t = " ".join(str((reply or {}).get("title") or "").split()).strip('"')
    out.title = t if t and len(t) <= 70 and not _LECTURE_TITLE.search(t) else ""
    for item in items:
        try:
            i = int(item["n"]) - 1
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= i < len(beats):
            continue
        b = beats[i]
        if not item.get("trying"):
            b["joke"] = False                      # the editor decides what's a joke: only those are acted
            continue
        score = int(item.get("score") or 0)
        if score >= JUDGE_PASS:
            b["joke"] = True
            continue
        better = " ".join(str(item.get("better") or "").split())
        new_numbers = set(re.findall(r"\d[\d.,]*", better)) - set(re.findall(r"\d[\d.,]*", b["say"]))
        if better and not new_numbers and len(better.split()) <= BEAT_WORDS + 6:
            out.append(f"sentence {i + 1}: joke scored {score}/10 ({item.get('why', '')[:60]}), rewritten")
            b["say"] = better
            b["joke"] = bool(item.get("better_is_joke"))
        else:
            out.append(f"sentence {i + 1}: joke scored {score}/10, kept as written (no usable rewrite)")
            b["joke"] = False
    out += _apply_hook_and_loop(beats, (reply or {}).get("hook") or {}, (reply or {}).get("loop") or {}, options)
    out.hook_words = next((a["bigtext"] for a in beats[0].get("do") or [] if isinstance(a, dict) and a.get("bigtext")),
                          "") if beats else ""
    return out


_LECTURE_TITLE = re.compile(r"^\s*(?:what\s+(?:is|are)\b|.*\bexplained\s*$)", re.I)


def _word_range(target: int) -> tuple[int, int]:
    """Spoken words a Short may have: 42-58 s at the narrator's pace for a real Short; around the target for the
    tiny scripts the tests use."""
    if target >= 60:
        return round(SHORT_MIN_SECONDS * WORDS_PER_SECOND), round(SHORT_MAX_SECONDS * WORDS_PER_SECOND)
    return round(0.8 * target), round(1.3 * target)


def _numbers(text: str) -> set:
    return set(re.findall(r"\d[\d.,]*", text))


def _apply_hook_and_loop(beats: list[dict], hook: dict, loop: dict, options: list[str]) -> list[str]:
    """The judge's hook pick (and its big on-screen words) and loop ending, applied to the beats. Returns notes."""
    notes = []
    if not beats:
        return notes
    try:
        pick = int(hook.get("pick") or 0)
    except (TypeError, ValueError):
        pick = 0
    if 1 <= pick <= len(options) and len(options[pick - 1].split()) <= HOOK_WORDS + 4:
        beats[0]["say"], beats[0]["joke"] = options[pick - 1], False
        notes.append(f"hook: option {pick} chosen ({str(hook.get('why', ''))[:60]})")
    words = " ".join(re.findall(r"[A-Za-z0-9$%'.,!?-]+", str(hook.get("words") or "")))[:28].strip()
    if words and not any(isinstance(a, dict) and "bigtext" in a for a in beats[0].get("do") or []):
        beats[0]["do"] = list(beats[0].get("do") or []) + [{"bigtext": " ".join(words.split()[:3])}]
    last = " ".join(str(loop.get("last") or "").split())
    if loop and not loop.get("ok") and last and len(beats) > 2:
        allowed = _numbers(beats[-1]["say"]) | _numbers(beats[0]["say"])
        lead_in = bool(_LOOP_LEAD.search(last))
        if (len(last.split()) <= BEAT_WORDS + 6 and _numbers(last) <= allowed
                and (lead_in or (_COMPLETE.search(last) and not _DANGLING.search(last)   # never a random fragment
                                 and (last.endswith("?") or _HANDOFF.search(last))))):   # it hands back to the hook
            beats[-1]["say"], beats[-1]["joke"] = last, bool(loop.get("last_is_joke"))
            notes.append("ending: rewritten to loop back into the opening")
    return notes


def write_short(topic: dict, sheet: dict, seconds: int = SHORT_SECONDS, tone: str = "deadpan", note: str = "",
                chat_json=None) -> dict:
    """{"title", "beats": [{"say", "note", "do", "facts"}], "issues", "words", "description", "sources"}."""
    from video import stage
    from voice import qwen

    from script import freshness

    own = chat_json                          # a test's fake, or None: each pass picks its models
    chat_json = chat_json or llm.tiered("write")
    history = freshness.recent()             # earlier videos' lines: their jokes and phrasings must not come back
    used = _already_used(history)
    target = round(seconds * WORDS_PER_SECOND)
    facts = _sheet_block(sheet)
    from script import series as series_lib
    from services import store
    recent_series = store.read("series/recent.json", default=[]) or []
    extra = f"\nTHE OWNER ASKED FOR THIS REWRITE: {note}\n" if note else ""

    # 1. write (a second draft if the first misses the shape badly: too few beats or far too short/long)
    write_prompt = f"""You write YouTube Shorts for OmniteK: one tech idea explained in under a minute as an
animated story on a stage of drawn characters and things, narrated by one voice. The picture SHOWS each idea while
the voice explains it: every sentence makes something visibly happen.
{UNTRUSTED_RULE}
{extra}
TOPIC: {topic['title']}

{SHORT_HOOK}

{PLAIN_WORDS}

{SHORT_HUMOUR + chr(10) + SHORT_DELIVERY[tone] if tone in SHORT_DELIVERY else style.humour(tone)}
{used}

{style.SPOKEN_RULES}

{style.NOTE_RULES}

SERIES: every OmniteK Short belongs to one recurring series. Pick the one this topic fits best ("series": its key)
and follow its hook, ending and title pattern (the title must still be what people would search):
{series_lib.menu(recent_series)}

SHORT RULES:
- LENGTH: about {target} words spoken (at least {_word_range(target)[0]}, at most {_word_range(target)[1]}: the
  Short runs {SHORT_MIN_SECONDS}-{SHORT_MAX_SECONDS} seconds at a natural pace; under {SHORT_MIN_SECONDS} s is too
  short to explain anything) in {MIN_BEATS}-{MAX_BEATS} beats. ONE sentence per beat (a second sentence only for a
  2-4 word punchline), at most {BEAT_WORDS} words: the picture changes with every beat, so short beats = a lively Short.
- Plain words and everyday examples (see SIMPLE EXPLANATIONS). Say "word" rather than "token".
- NO CLUTTER (this is not about being short): leave out dates, names, numbers and acronyms the story doesn't need (at most {MAX_YEARS} year and {MAX_ACRONYMS}
  acronyms in the whole Short). No side timelines or extra labels in the middle: every sentence pushes the story on.
  SHORTER NEVER MEANS DENSER: cut dates, labels and side details, never the everyday examples or the plain-word
  explanations (owner, 2026-12-09: the simpler explanations stay); still ONE idea per sentence.
- Structure: hook (2-3 sentences), the problem, the idea or trick, how it works (shown!), the payoff (what it
  means for the viewer: the explanation is FINISHED here), then ONE short loop bridge as the last line.
- LOOP ENDING, MOLDED AROUND THE HOOK: write the HOOK first, as gripping as it can be, and never weaken it to make
  a loop. The second-to-last line is the PAYOFF that closes the explanation. THEN the LAST line hands back to the
  hook, so on replay last + first read as ONE continuous sentence or thought:
  WRITE IT FOR THIS HOOK, in this topic's own words, so last + first read as ONE natural sentence or a question and
  its answer. Different every Short; never the same stock tail as the LOOP LINES OF THE LAST SHORTS. Shapes:
  (a) a lead-in the hook completes: "It sips the thin air it flies through, and that's how" -> "this satellite
      never runs out of fuel.";
  (b) a question the hook answers: "So what keeps a satellite up for years?" -> "This satellite never runs out of fuel.";
  (c) a colon hand-off: "Until someone fixes that, remember this:" -> "Teaching an AI something new can erase
      what it knows.";
  (d) a hand-off sentence: "And that's the scary part." -> "Your phone just heard everything you said."
  MATCH THE HOOK'S SHAPE: a statement hook takes a lead-in or a question it answers; a QUESTION hook ("What
  if...?") takes a colon hand-off that asks it again ("But until then, ask yourself:" -> "What if...?"), never
  another question or a "that's why" lead-in (two questions in a row don't loop).
  SENSE CHECK before you finish: write the last line and the hook out as ONE sentence (or question + answer). It must
  be TRUE to the facts and make sense on its own ("...crawl out word by word, and that's why the fastest chips wait
  on memory" is false: the shortcut doesn't cause the waiting). If a lead-in doesn't make a true sentence, use a
  question the hook answers instead. Avoid the stock tail "and that's exactly why".
  The payoff ALWAYS comes first, and the loop line is never a random fragment ("...every attempt at"): that sounds
  cut off, with no closure. Whatever the hook is (a what-if, a you-moment, a contradiction...), bend the ending to it.
  End ON the sharpest takeaway. NEVER a wrap-up that sounds like the end ("And that's how...", "So next time...",
  "Now you know", "Pretty cool, right?"): that tells viewers to swipe away instead of watching again.
- ONE TURN in the middle, about 60% in: a "but here's the catch" moment that raises a new question only the ending
  answers, so nobody swipes away before it.
- HOOK LAB: "hooks" = 3 different candidate FIRST sentences, each a DIFFERENT kind from the HOOK list (a what-if,
  an impossible-sounding fact, a you-moment, a contradiction, a can't-look-away picture), each at most {HOOK_WORDS}
  words, its first five words already gripping, none naming the solution.
  Beat 1 uses your best one, and its "do_json" includes a "bigtext" of the 1-3 most striking words.
- PACE: something new on screen at least every 2 seconds. A long sentence spreads 2-4 actions through it with "at".
- "key": the ONE word of each sentence that carries its meaning (a number, the surprising word, the subject), as
  it's spelled in "say": the captions show it bigger and in gold.
- "joke": true only on beats a viewer would actually smile at (a punchline, roast or pun), not on plain explaining.
- Facts ONLY from the fact sheet, numbers exactly as written there, in the words AND on screen (labels, values,
  bars, big words); list each beat's fact ids in "facts". No made-up prices or stats for jokes either.
- Never use: {", ".join(BANNED)}.
- title: frame it around impact or tension, why it matters to the viewer ("Why Big Tech Just Replaced Your
  Encryption"), with the words people would search, under 60 characters, true to the facts, no clickbait. Never a
  textbook "What Is X" title (it reads like a lecture).

STAGING:
- Every beat's "do_json" is a JSON list of stage actions (below). Show the verb of the sentence: if memory is
  "dragged", haul something out of it; if a model "checks" words, check them; if something is "thrown away", throw
  it into a bin. Use characters with moods, poses and props to act the jokes out.
- Throwing something away = add a bin ("icon": "trash-2") and throw into it.
- STORY ORDER: hook (a surprising problem or question, WITHOUT naming the solution yet) -> why it happens -> the
  reveal (name the solution ONCE, here) -> how it works, step by step -> payoff. Never introduce something again
  ("Enter X") after it was already named.
- ACTIONS SHOW MEANING: decorative moves (spin, jump, wobble, flip, float, squash) only where the sentence calls for
  them (excitement, chaos, speed), at most {MAX_FLOURISH} per Short; otherwise as many actions as the sentence needs.
- WORD TILES ("words") ONLY for the literal example text being processed (an example sentence's words, tokens, a
  password, a query), never for labels, concepts or results; show those with a stamp, a bubble or an object.
- EVERY SENTENCE IS ACTED OUT with ACTIONS (below) that a viewer would understand with the sound off: characters
  pick things up and use them, things pour, spray, break, transform, grow, get hit or shoved, light up, open. Chain
  2-3 actions when the sentence does several things. Things appearing or labels changing are NOT enough.
- PLACES: give the first sentence a "backdrop" (the place this story happens) and change it when the story moves.
- AS MANY THINGS AS THE EXPLANATION NEEDS: bring on a NEW drawn thing whenever it makes the idea clearer to see
  (up to {MAX_THINGS} in the Short): each step, example and comparison gets its own object, place or character, acted
  on. Keep the main characters through the story, but never make one prop stand in for different things. At most 3
  on stage at once (older ones leave by themselves).
- NAME EXACT OBJECTS with "thing" (e.g. "cracked phone screen", "rocket engine", "yellow rubber duck"): every one is
  drawn fresh for this story, so never settle for a near icon and never reuse one drawing for something else (a
  "box" is not a duck or a mug).
- CAST THE STORY: who are the players in THIS topic (the hacker, the bank, the NSA, the CEO, your phone, the
  password itself...)? Cast each as the role that fits, dressed for the part with "look": people in costumes,
  cartoon animals, living objects (the thing itself with a face), robots ONLY for AI or machines. Mix roles; no
  default robot. The example below only shows the format: never copy its cast.
- REAL PEOPLE AND NATIONALITIES: a real person (Alan Turing, Elon Musk) or anyone the story gives a nationality
  (an English scientist, Japanese engineers) is a human whose look matches them: "origin" (their region or
  nationality) and, for a real person, their actual skin, hair_color, hair, facial hair, glasses and build. Never
  give anyone a culturally or religiously specific look (a topknot with a full beard, a turban) they don't have.
- Keep at most 3 things on stage at once; remove what the story is done with. Reuse the same characters through
  the Short so it feels like one story.
- Big words (bigtext) at most twice; captions rarely.

{stage.prompt_menu()}

EXAMPLE BEATS (from another Short, for format and level of staging):
{_example()}

{facts}

Return ONLY JSON: {{"title": "...", "series": "...", "hooks": ["...", "...", "..."], "beats": [{{"say", "note",
"do_json", "facts", "joke", "key"}}], "notes": []}}"""

    first = chat_json(write_prompt, temperature=0.85, schema=_BEATS_SCHEMA)
    beats = _parse(first)
    if not _good_shape(beats, target):
        second = chat_json(write_prompt, temperature=0.85, schema=_BEATS_SCHEMA)
        if len(_problems(_parse(second), sheet, target)) < len(_problems(beats, sheet, target)) or not beats:
            first, beats = second, _parse(second)
    title = " ".join(str(first.get("title") or topic["title"]).split())[:70]
    hooks = [h for h in (first.get("hooks") or []) if isinstance(h, str)][:3]
    series = series_lib.pick(str(first.get("series") or "").strip().lower(), recent_series)
    store.write("series/recent.json", (recent_series + [series])[-12:])

    # 2. punch-up: a comedy pass on the words only (sarcastic tone); it can't change facts, staging or the beat count
    if beats and tone in SHORT_DELIVERY:
        punched = _parse(chat_json(f"""You are OmniteK's comedy writer. Make this Short genuinely funny: sharper, more surprising,
more specific to its topic. Cut or straighten any joke that isn't actually funny. Keep the explaining simple, in
plain words with everyday examples.
{SHORT_HUMOUR}
{used}
{SHORT_DELIVERY[tone]}
{style.SPOKEN_RULES}
- Rewrite "say" (and its feeling "note", and "joke") only. Keep every factual claim true to its listed facts; keep
  numbers exactly. Keep "do_json" and "facts" exactly as given. Same number of beats, same order, each still ONE
  sentence of at most {BEAT_WORDS} words (a 2-4 word punchline may follow).
- The first 2-3 beats are the hook: punchy and intriguing, no swearing there.
{style.NOTE_RULES}

BEATS:
{_as_json(beats)}

Return ONLY JSON: {{"title": "{title}", "beats": [...], "notes": []}}""", temperature=0.9, schema=_BEATS_SCHEMA))
        if len(punched) == len(beats):
            for b, p in zip(beats, punched):
                b["say"], b["note"], b["joke"] = p["say"], p["note"] or b["note"], p["joke"]

    # 2b. the comedy judge: only jokes that are actually funny stay jokes; the rest get a funnier or a straight line
    judged = judge_jokes(beats, own or llm.tiered("write"), history, title, hooks) if beats else Judged()

    if judged.title:                                  # impact or tension, not a lecture (YouTube's analysis, 2026-12-09)
        title = judged.title

    # 3. fact check (the words only; staging untouched); a pass that loses beats is ignored
    if beats:
        checked = _parse(chat_json(f"""You are OmniteK's fact checker. Check each beat's "say" against the fact sheet.
{UNTRUSTED_RULE}
- A factual statement must be supported by its listed facts (fix the list if needed). Jokes and opinions are fine.
- Fix only FACTUAL claims that are unsupported; numbers, names and dates exactly as in the fact sheet.
- Jokes, roasts, insults aimed at the tech, attitude and mild swearing are the channel's style: leave them alone
  (a joke isn't a factual claim). Keep "joke" as given.
- Change ONLY "say" (and "facts"); return every beat, in order, with "note" and "do_json" exactly as given.

{facts}

BEATS:
{_as_json(beats)}

Return ONLY JSON: {{"title": "{title}", "beats": [...], "notes": ["one line per change"]}}""",
                                   temperature=0.1, schema=_BEATS_SCHEMA))
        if len(checked) == len(beats):
            for b, c in zip(beats, checked):
                b["say"], b["facts"] = c["say"], c["facts"] or b["facts"]

    # 4. one repair pass, only when the code found something
    problems = _problems(beats, sheet, target)
    if beats and problems:
        repaired = _parse(chat_json(f"""Fix these problems in this OmniteK Short, changing as little as possible:
{chr(10).join("- " + p for p in problems)}
{UNTRUSTED_RULE}
Keep the jokes, the hook and the staging that works. Facts only from the fact sheet.
{SHORT_HUMOUR + chr(10) + SHORT_DELIVERY[tone] if tone in SHORT_DELIVERY else ""}

{stage.prompt_menu()}

{facts}

BEATS:
{_as_json(beats)}

Return ONLY JSON: {{"title": "{title}", "beats": [...], "notes": []}}""", temperature=0.4, schema=_BEATS_SCHEMA))
        if (repaired and abs(len(repaired) - len(beats)) <= 2            # a repair never collapses the Short
                and len(_problems(repaired, sheet, target)) < len(problems)):
            beats = repaired

    # 4a. too short (owner, 2026-12-10: "about 30s. Need 40+ at least"): one pass that ADDS explanation
    least, most = _word_range(target)
    if beats and (_words(beats) < least or len(beats) < MIN_BEATS):
        longer = _parse(chat_json(f"""This OmniteK Short is too short: {_words(beats)} words in {len(beats)} sentences. It must
run {SHORT_MIN_SECONDS}-{SHORT_MAX_SECONDS} seconds: {least}-{most} words in {MIN_BEATS}-{MAX_BEATS} sentences.
{UNTRUSTED_RULE}
Add sentences in the MIDDLE that make the explanation fuller and clearer: how it actually works step by step, an
everyday example or comparison, why it matters to the viewer, one more joke. Plain words, ONE idea per sentence, at
most {BEAT_WORDS} words each, facts ONLY from the fact sheet. Keep the hook (first sentence), the payoff and the loop
ending (last two) exactly as they are. Give every new sentence its "do_json" actions, "note", "facts", "joke", "key".
{PLAIN_WORDS}

{stage.prompt_menu()}

{facts}

BEATS:
{_as_json(beats)}

Return ONLY JSON: {{"title": "{title}", "beats": [...], "notes": []}}""", temperature=0.5, schema=_BEATS_SCHEMA))
        if longer and len(longer) > len(beats) and _words(longer) > _words(beats) and _words(longer) <= most + 10:
            beats = longer

    # 4b. the director: each final sentence storyboarded and staged to show exactly what it says
    from script import director
    beats, directed = director.direct(beats, title, own or llm.tiered("write"))
    hook_words = getattr(judged, "hook_words", "")
    if beats and hook_words and not any(isinstance(a, dict) and "bigtext" in a for a in beats[0]["do"]):
        beats[0]["do"] = list(beats[0]["do"]) + [{"bigtext": hook_words}]      # the restaging keeps the hook's words

    # 5. strict joke check: only real jokes get acted
    if beats and tone in SHORT_DELIVERY and not judged.ok:      # the judge already settled the jokes
        mark_jokes(beats, own)

    # code fixes and the owner's checklist
    issues = []
    filled = _fill_empty(beats)
    if filled:
        issues.append(f"{filled} sentence(s) had no stage action; a small one was added")
    for b in beats:
        b["note"] = qwen.clean_note(b["note"]) or "Dry and conversational"
    issues += style.clean(beats, "say", tone)
    issues += _problems(beats, sheet, target)
    known = {f["id"] for f in sheet["facts"]}
    for b in beats:
        b["facts"] = [f for f in b["facts"] if f in known]
    words = _words(beats)
    from script import thumbs
    return {
        "title": title, "beats": beats, "issues": issues, "words": words,
        "thumb": (thumbs.clean(judged.thumb, title) if judged.thumb
                  else thumbs.pick({"title": title, "beats": beats}, own)),
        "comedy": list(judged),
        "directed": directed,
        "music": judged.music,
        "series": series,
        "question": judged.question,
        "hashtags": judged.hashtags,
        "est_seconds": round(words / WORDS_PER_SECOND),
        "description": description(sheet), "sources": sheet["sources"],
    }


def as_reel_script(short: dict) -> dict:
    """The Short in the shape render_episode plays (reel=True), like the demo in modal_app.reel_demo."""
    return {"title": short["title"], "reel": True, "series": short.get("series", ""), "question": short.get("question", ""),
            "scenes": [{"id": f"B{i + 1}", "narration": b["say"], "note": b["note"], "do": b["do"], "beat": "",
                        "joke": bool(b.get("joke")), "key": b.get("key", "")} for i, b in enumerate(short["beats"])]}


def as_readable(short: dict) -> str:
    """The script file sent on Telegram. script/custom.py reads it back when it's edited and sent in."""
    lines = [f"Title: {short['title']}"]
    if short.get("question"):
        lines.append(f"Question: {short['question']}")
    if short.get("hashtags"):
        lines.append(f"Hashtags: {' '.join('#' + str(h).lstrip('#') for h in short['hashtags'])}")
    if short.get("music"):
        lines.append(f"Music: {short['music']}")
    if short.get("thumb"):
        th = short["thumb"]
        lines.append(f"Thumbnail: {th['text']} (icon {th['icon']}, robot {th['mood']})")
    lines += [f"~{short['est_seconds']} s, {short['words']} words, {len(short['beats'])} beats", ""]
    for i, b in enumerate(short["beats"], 1):
        lines.append(f"{i:>2}. {'[joke] ' if b.get('joke') else ''}{b['say']}")
        lines.append(f"    feel: {b['note']}")
        if b.get("picture"):
            lines.append(f"    picture: {b['picture']}")
        lines.append(f"    show: {json.dumps(b['do'], ensure_ascii=False)}")
    if short["issues"]:
        lines += ["", "Issues for review:"] + [f"- {x}" for x in short["issues"]]
    return "\n".join(lines)
