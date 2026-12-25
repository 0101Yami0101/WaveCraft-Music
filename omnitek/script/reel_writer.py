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
# Gemini's narrator (every 3D film) measured on the finished films of 2026-12-18: 134 words in 66.9 s, 143 in 71.0 s,
# 162 in 79.1 s, pauses included: 2.0 words a second, so a 3D script sized at 2.4 ran a minute and more
FILM_WORDS_PER_SECOND = 2.0
REPAIR_ROUNDS = 3               # the writer fixes what the code found until it's clean or stops helping


def _pace(film: bool = False) -> float:
    return FILM_WORDS_PER_SECOND if film else WORDS_PER_SECOND
# Length (owner, 2026-12-09): YouTube's analysis said 35-45 s, but a strict 40 s squished the narration ("feels sped
# up ... don't make it strict ... normal speed ... just try stay under 1 min"). Aim at ~50 s; only over a minute is
# a problem. Tightness comes from cutting dates and acronyms, never from cramming.
# ...and never short (owner, 2026-12-10: "now script is too short - about 30s. Need 40+ at least"): 42-58 s.
# ...and tighter again (owner, 2026-12-22, channel analysis): the 68 s Short was the channel's longest and stalled;
# the winners ran 42-56 s. 40-52 s, about 11 lines.
SHORT_SECONDS = 46
SHORT_MIN_SECONDS = 40
SHORT_MAX_SECONDS = 52
MIN_BEATS, MAX_BEATS = 9, 13
MAX_YEARS = 1                   # dates the story doesn't need lose viewers: at most one year in a Short...
MAX_ACRONYMS = 2                # ...and at most two acronyms (AI, OK and the like don't count)
BEAT_WORDS = 14                 # one short sentence per beat (owner, 2026-12-09: simpler explanations overall;
                                # 2026-12-18: long lines made the narrator rush)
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
    return ("ALREADY USED in earlier videos (never reuse these jokes, punchlines, formats or phrasings):\n"
            + "\n".join(f"  - {j}" for j in jokes)) if jokes else ""


_BEATS_SCHEMA = {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"},
    "beats": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "say": {"type": "STRING"}, "note": {"type": "STRING"}, "do_json": {"type": "STRING"},
        "shot": {"type": "STRING"}, "on": {"type": "STRING"}, "cut": {"type": "STRING"},
        "split": {"type": "ARRAY", "items": {"type": "STRING"}}, "scene": {"type": "STRING"},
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
        item = {"say": say, "note": str(b.get("note", "")).strip(), "do": [a for a in do if isinstance(a, dict)],
                "facts": [str(f) for f in b.get("facts", []) or []], "joke": bool(b.get("joke")),
                "key": " ".join(str(b.get("key") or "").split()[:1])}
        if b.get("shot") in ("wide", "two-shot", "close", "insert"):
            item["shot"] = b["shot"]
        for key in ("on", "cut", "split", "scene"):
            if b.get(key) is not None:
                item[key] = b[key]
        out.append(item)
    return out


def _as_json(beats: list[dict]) -> str:
    out = []
    for b in beats:
        item = {"say": b["say"], "note": b["note"], "do_json": json.dumps(b["do"]), "facts": b["facts"],
                "joke": b.get("joke", False), "key": b.get("key", "")}
        for key in ("shot", "on", "cut", "split", "scene"):
            if b.get(key) is not None:
                item[key] = b[key]
        out.append(item)
    return json.dumps(out, ensure_ascii=False, indent=1)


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


def _story_problems(beats: list[dict], film: bool = False) -> list[str]:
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
    if not film:                                     # a 3D film's lines carry no 2D stage to pace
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


# Comments (owner, 2026-12-22): 18 Shorts, 0 comments. Thoughtful questions ("Would you trust a satellite that runs on
# the very thing trying to kill it?") get scrolled past; an easy pick between two answers in a word gets typed.
QUESTION_RULE = """It must be answerable in ONE word, ideally a pick between two: "Fusion or solar: which wins?",
  "Robot butler: yes or no?", "Would you ride in it: yes or no?", "Which dies first: your phone or your laptop?". At
  most 10 words, about the viewer, everyday words; never a long or thoughtful question, never a yes-man question
  ("Did you like this?")."""
QUESTION_MAX_WORDS = 12
_WEAK_START = re.compile(r"^\s*(?:so|today|now|well|okay|ok|let's|lets|have you ever|in this video|hey|hi|welcome)\b", re.I)
# An ending that stops mid-sentence sounds like the video was cut off (owner, 2026-12-09: "videos are ending
# midway ... no closure"), so the last line must be a complete sentence: a statement or a question.
_DANGLING = re.compile(r"(?:\.\.\.|…|:|—|-|,)\s*$|\b(?:why|because|that's|thats|how|so|and|or|but|this|the|a|an|at|of|"
                       r"to|in|on|for|with|from|by|every|its|their|your|is|was|when|where|which|who|what|until|unless)\W*$",
                       re.I)
_COMPLETE = re.compile(r"[.!?]['\")]*\s*$")
# The Short no longer loops back into its hook (owner, 2026-12-17: "Remove the looping end ... at the end we will
# simply ask a question and ask to subscribe for more"): the payoff closes the explanation, then the last line asks
# the viewer one question about the topic (answered in the comments) and the narrator says CTA.
# owner, 2026-12-19: after the question, "Tell us in the comments, and subscribe for more!" (not just "Subscribe")
CTA = "Tell us in the comments, and subscribe for more!"
_CTA = re.compile(r"\s*(?:(?:tell us|let us know|comment)\b[^.!?]*?(?:comments?\b)?[,\s]*)?(?:and\s+)?subscribe\b[^.!?]*"
                  r"[.!?]*\s*$", re.I)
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
_NEGATION_HOOK = re.compile(r"\b(?:isn't|aren't|is\s+not|are\s+not|wasn't)\b[^.?!]*,\s*(?:it's|they're|it\s+is)\b"
                            r"|\brarely\b|\bnot\s+(?:about|because)\b", re.I)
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
    if _NEGATION_HOOK.search(first):
        # owner, 2026-12-22: "AI's biggest problem isn't chips, it's electricity" opened the 86-view Short; the 1,061
        # one opened on a picture: "What if satellites just ate air instead?"
        found.append("sentence 1 is a correction (\"X isn't Y\"): open on a picture of the strangest concrete fact, a "
                     "what-if or a you-moment instead")
    if len(beats) > 2 and _is_cta(beats[-1]):
        beats = beats[:-1]                                  # the checks below are about the question and the payoff
    if len(beats) > 2:
        ask = ending_question(beats[-1]["say"])
        if not ask:
            found.append("the last line must ASK THE VIEWER one question about this topic, answered in a word or two "
                         "in the comments (a guess, a choice or an opinion: \"Would you trust a satellite that eats "
                         "air?\"), never a statement or a loop back into the hook")
        elif _WRAP_UP.search(ask):
            found.append(f"the closing question \"{ask}\" is a lazy wrap-up: ask something about THIS topic")
        elif len(ask.split()) > QUESTION_MAX_WORDS:
            found.append(f"the closing question is {len(ask.split())} words: make it an easy one-word pick between two "
                         f"(at most {QUESTION_MAX_WORDS - 2} words), e.g. \"Fusion or solar: which wins?\"")
        payoff = beats[-2]["say"].strip()
        if len(beats) > 3 and (_DANGLING.search(payoff) or not _COMPLETE.search(payoff)):
            found.append("the line before the closing question is the PAYOFF: a complete sentence that closes the "
                         "explanation (what it means for the viewer)")
    return found


def ending_question(say: str) -> str:
    """The question to the viewer a Short ends on (its spoken "Subscribe for more!" left off), else ""."""
    s = _CTA.sub("", str(say or "")).strip()
    if not s.endswith("?"):
        return ""
    return re.split(r"(?<=[.!])\s+", s)[-1].strip()


def _is_cta(b: dict) -> bool:
    return bool(b.get("cta")) or _CTA.sub("", str(b.get("say", ""))).strip() == ""


def question_line(beats: list[dict]) -> dict | None:
    """The line holding the closing question (the one before the "Subscribe for more!" line, if it has its own)."""
    if not beats:
        return None
    return beats[-2] if len(beats) > 1 and _is_cta(beats[-1]) else beats[-1]


def close_with_question(beats: list[dict], question: str = "") -> list[str]:
    """Every Short ends on a question to the viewer, then the narrator's "Subscribe for more!" (owner, 2026-12-17),
    as its OWN short line after a pause (2026-12-18: said in the same breath as the question, the last line was 18
    words in 4 s and sounded rushed). The writer writes the question as its last line; when it didn't, the judge's
    comment question is added as a new last line. Returns notes."""
    if not beats:
        return []
    notes = []
    if _is_cta(beats[-1]) and len(beats) > 1:            # already closed: never twice
        return notes
    last = beats[-1]
    ask = ending_question(last["say"])
    if not ask and question.strip().endswith("?"):
        beats.append({"say": question.strip(), "note": last.get("note") or "", "do": [], "facts": [], "joke": False,
                      "key": ""})
        last, ask = beats[-1], question.strip()
        notes.append("ending: the comment question was added as the last line")
    if ask:
        last["say"] = _CTA.sub("", last["say"]).strip()
        beats.append({"say": CTA, "note": "warm, friendly", "do": [], "facts": [], "joke": False, "key": "", "cta": True})
    return notes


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


def _problems(beats: list[dict], sheet: dict, target: int, film: bool = False) -> list[str]:
    """What the code found wrong (before its own fixes), in words the model can act on. film=True: lines for the 3D
    film, so nothing about the 2D stage (script/film_writer.py films them and checks the film)."""
    from script import freshness
    from video import stage
    history = freshness.recent()
    found = freshness.stale(beats, history)                       # lines and joke formats from earlier videos
    found += _story_problems(beats, film)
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
    least, most = _word_range(target, _pace(film))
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
        if not film and not b["do"] and not b.get("cta"):
            found.append(f"sentence {i}: nothing happens on stage; give it at least one action")
        if not film:
            found += _staging_problems(i, b["do"], first=i == 1)
        if b.get("cta"):
            continue
        if len(b["say"].split()) > BEAT_WORDS + 2:
            found.append(f"sentence {i}: too long to say in one beat; split it")
        hits = [w for w in BANNED if w in b["say"].lower()]
        if hits:
            found.append(f"sentence {i}: cliché: {', '.join(hits)}")
    things = {str(a["add"]) for b in beats for a in b["do"] if isinstance(a, dict) and "add" in a}
    if len(things) > MAX_THINGS:
        found.append(f"{len(things)} different things over the Short; use at most {MAX_THINGS}")
    if not film and beats and not any("add" in a for a in beats[0]["do"]):
        found.append("sentence 1 must put something on stage immediately (the video opens on it)")
    if not film:
        _, notes = stage.compile_beats(beats)
        found += [f"stage: {n}" for n in notes[:8]]
    found += [f"opening: {n}" for n in style.check_hook([{"narration": b["say"]} for b in beats])]
    return found


def _good_shape(beats: list[dict], target: int, film: bool = False) -> bool:
    """Enough beats and roughly the right length (the code can't fix the shape; another draft can)."""
    least, most = _word_range(target, _pace(film))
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
    "music": {"type": "STRING"}, "question": {"type": "STRING"}, "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
    "titles": {"type": "ARRAY", "items": {"type": "STRING"}}},
    "required": ["items", "thumb", "hook", "music", "question", "hashtags", "titles"]}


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
    used = freshness.used_jokes(history or [])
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

TITLES ("titles"): the title is "{title}". Write 5 candidate titles for this Short, best first, each following:
{TITLE_RULE}
Keep "{title}" among them only if it already follows the rule.

MUSIC ("music"): the background music's mood for this Short, one of: curious, playful, upbeat, tense, calm.

HASHTAGS ("hashtags"): 3-5 hashtags specific to THIS topic (the technology, the product or company, the field),
e.g. ["#Satellites", "#SpaceTech", "#ESA"]; one word each, no spaces; never generic ones (#tech, #viral, #fyp).

QUESTION ("question"): the Short ENDS by asking the viewer one question for the comments. {QUESTION_RULE} If the last
line already asks such a question about THIS topic, copy it here word for word; otherwise write one.

ALREADY USED: {"; ".join(used) or "(nothing yet)"}

LINES:
{listing}

OPTIONS for line 1:
{option_list}

Return ONLY JSON: {{"items": [{{"n": 1, "trying": true, "score": 6, "why": "...", "better": "...",
"better_is_joke": false}}], "thumb": {{"text": "...", "highlight": "...", "icon": "...", "mood": "..."}},
"hook": {{"pick": 0, "words": "...", "why": "..."}},
"titles": ["...", "...", "...", "...", "..."], "music": "curious", "question": "...", "hashtags": ["#...", "#..."]}}""",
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
    cands = (reply or {}).get("titles") or [(reply or {}).get("title")]
    t = best_title([c for c in cands if c], title)
    out.title = t if t and t != title else ""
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
        if better and not new_numbers and len(better.split()) <= BEAT_WORDS + 2:
            out.append(f"sentence {i + 1}: joke scored {score}/10 ({item.get('why', '')[:60]}), rewritten")
            b["say"] = better
            b["joke"] = bool(item.get("better_is_joke"))
        else:
            out.append(f"sentence {i + 1}: joke scored {score}/10, kept as written (no usable rewrite)")
            b["joke"] = False
    out += _apply_hook(beats, (reply or {}).get("hook") or {}, options)
    out.hook_words = next((a["bigtext"] for a in beats[0].get("do") or [] if isinstance(a, dict) and a.get("bigtext")),
                          "") if beats else ""
    return out


_LECTURE_TITLE = re.compile(r"^\s*(?:what\s+(?:is|are)\b|.*\bexplained\s*$)", re.I)

# Titles (owner, 2026-12-22, channel analysis): the same topic got 13 views as "Air-Breathing Satellites Explained"
# and 1,061 as "The Satellite That Eats The Atmosphere". The winners (satellite 1,061; atom 839; watermark 464; DNA 346)
# are a concrete THING doing something that sounds impossible; the losers are lectures, jargon and abstract industry
# talk ("AI's Real Bottleneck Isn't Chips" 86, "What Is On-Device AI" 28, "Speculative Decoding" 21).
TITLE_RULE = """TITLE: a PICTURE plus a TWIST. Name one concrete thing people can see (a satellite, an atom, a robot, a
  fridge, your phone) doing something that sounds impossible or wrong, so the title alone raises a question:
  "The Satellite That Eats The Atmosphere", "How Watching an Atom Can Stop It From Decaying", "The Robot That Can't
  Fold a Towel", "Why Big Tech Is Storing Your Data in DNA". About 7 words (9 at most), 50 characters, everyday words, true
  to the lines, no clickbait. NEVER: a lecture ("What Is X", "X Explained", "How X Works"), a trend line ("Why X Is
  Trending"), a negation ("X Isn't Y", "Not What You Think"), abstract industry words (bottleneck, landscape,
  ecosystem, market, enterprise, strategy, race, future of), jargon or acronyms a non-tech viewer wouldn't know."""
TITLE_MAX_WORDS, TITLE_MAX_CHARS = 9, 55
_TREND_TITLE = re.compile(r"\b(?:is|are)\s+trending\b|\bhow\s+\w+(?:\s+\w+)?\s+works?\s*$", re.I)
_NEGATION_TITLE = re.compile(r"\b(?:isn't|aren't|is\s+not|are\s+not|not\s+what\s+you)\b", re.I)
_ABSTRACT = re.compile(r"\b(?:bottlenecks?|landscape|ecosystem|markets?|enterprises?|strateg(?:y|ies)|industry|"
                       r"paradigm|future\s+of|race\s+for|era\s+of|trending)\b", re.I)
_ACRONYM = re.compile(r"\b[A-Z]{2,}[a-z]?\b|\b[A-Za-z]*[a-z][A-Z]{2,}\w*")
_OK_ACRONYMS = {"AI", "TV", "US", "UK", "EU", "DNA", "GPS", "USB", "CPU", "GPU", "NASA", "OK", "ID", "PC", "VR", "3D"}


def title_problems(title: str) -> list[str]:
    """What breaks the title rule, checked in code (empty when it's fine)."""
    t = " ".join(str(title or "").replace("#Shorts", "").split())
    if not t:
        return ["no title"]
    found = []
    if _LECTURE_TITLE.search(t) or _TREND_TITLE.search(t):
        found.append("reads like a lecture")
    if _NEGATION_TITLE.search(t):
        found.append("a negation (\"X isn't Y\")")
    if _ABSTRACT.search(t):
        found.append(f"abstract word \"{_ABSTRACT.search(t).group(0)}\"")
    bad = [a for a in _ACRONYM.findall(t) if a.rstrip("s") not in _OK_ACRONYMS]
    if bad:
        found.append("jargon " + ", ".join(bad))
    if len(t.split()) > TITLE_MAX_WORDS or len(t) > TITLE_MAX_CHARS:
        found.append(f"too long ({len(t.split())} words, {len(t)} characters)")
    return found


def best_title(candidates: list, fallback: str) -> str:
    """The first candidate that keeps the title rule; else the fallback if it does; else the candidate breaking it
    the least."""
    pool = [" ".join(str(c or "").split()).strip('"') for c in candidates]
    pool = [c for c in pool if c and len(c) <= 70]
    for c in pool + [fallback]:
        if c and not title_problems(c):
            return c
    return min(pool + [fallback], key=lambda c: (len(title_problems(c)), len(c))) if (pool or fallback) else fallback


def _word_range(target: int, pace: float = WORDS_PER_SECOND) -> tuple[int, int]:
    """Spoken words a Short may have: 42-58 s at the narrator's pace for a real Short; around the target for the
    tiny scripts the tests use."""
    if target >= 60:
        return round(SHORT_MIN_SECONDS * pace), round(SHORT_MAX_SECONDS * pace)
    return round(0.8 * target), round(1.3 * target)


def _numbers(text: str) -> set:
    return set(re.findall(r"\d[\d.,]*", text))


def _apply_hook(beats: list[dict], hook: dict, options: list[str]) -> list[str]:
    """The judge's hook pick (and its big on-screen words), applied to the beats. Returns notes."""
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
    return notes


INTRO_2D = """animated story on a stage of drawn characters and things, narrated by one voice. The picture SHOWS each idea while
the voice explains it: every sentence makes something visibly happen."""
INTRO_FILM = """3D animated film of real things in real places, narrated by one voice. The film SHOWS each idea while the voice
explains it: every sentence is a shot of something real visibly happening."""
# The 3D films (owner, 2026-12-18: "make Gemini write exactly like ours"): the Claude-written film that worked was
# written film-first, every line something a camera can film. Gemini's lines about "software programs", "discrete bins"
# and "flow decoders" could only be filmed as glowing blobs in abstract spaces. These rules replace the 2D staging.
FILM_PICTURE = """THE PICTURE: a 3D animated film is made from your lines afterwards (real objects, real places, real
physics). So every sentence must be something a camera can FILM in the real world:
- Name the real thing and what it does: "a server rack heats up", "a robot shoves the fridge aside to grab the
  socket", "the transformer overheats", "three new data centres wait in line at the substation".
- An abstract idea is said through ONE real thing a viewer has seen, kept through the Short (memory = a crowded
  desk; a model learning = a robot arm practising on a towel; network lag = a delivery truck stuck in traffic).
- Never lines only a diagram could show: software modules, layers, vectors, tokens, "bins", pipelines, architectures.
  Say what they DO to a real thing instead ("the old robot saw late, so it grabbed where the cup had been").
- Few places, each real (a lab, a kitchen, a street, a power plant, orbit), and the story returns to them.
- "do_json" is always "[]": the film is staged separately, from your words."""


def _for_film(prompt: str, facts: str) -> str:
    """A writer prompt with its 2D stage parts swapped for the film rules."""
    from video import stage
    prompt = prompt.replace(INTRO_2D, INTRO_FILM)
    if "STAGING:\n" in prompt and facts in prompt:
        start = prompt.index("STAGING:\n")
        prompt = prompt[:start] + FILM_PICTURE + "\n\n" + prompt[prompt.index(facts, start):]
    return prompt.replace(stage.prompt_menu(), FILM_PICTURE)


def write_short(topic: dict, sheet: dict, seconds: int = SHORT_SECONDS, tone: str = "deadpan", note: str = "",
                chat_json=None, film: bool = False) -> dict:
    """{"title", "beats": [{"say", "note", "do", "facts"}], "issues", "words", "description", "sources"}.
    film=True: lines written for the 3D film (FILM_PICTURE), no 2D staging; script/film_writer.py films them."""
    from video import stage
    from voice import qwen

    from script import freshness

    own = chat_json                          # a test's fake, or None: each pass picks its models
    chat_json = chat_json or llm.tiered("write")
    if film:                                  # every prompt shows the film rules instead of the 2D stage
        ask, facts_text = chat_json, _sheet_block(sheet)
        chat_json = lambda prompt, **kw: ask(_for_film(prompt, facts_text), **kw)   # noqa: E731
    history = freshness.recent()             # earlier videos' lines: their jokes and phrasings must not come back
    used = _already_used(history)
    target = round(seconds * _pace(film))
    facts = _sheet_block(sheet)
    from script import series as series_lib
    from services import store
    recent_series = store.read("series/recent.json", default=[]) or []
    extra = f"\nTHE OWNER ASKED FOR THIS REWRITE: {note}\n" if note else ""

    # 1. write (a second draft if the first misses the shape badly: too few beats or far too short/long)
    write_prompt = f"""You write YouTube Shorts for OmniteK: one tech idea explained in under a minute as an
{INTRO_2D}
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
- LENGTH: about {target} words spoken (at least {_word_range(target, _pace(film))[0]}, at most {_word_range(target, _pace(film))[1]}: the
  Short runs {SHORT_MIN_SECONDS}-{SHORT_MAX_SECONDS} seconds at a natural pace; under {SHORT_MIN_SECONDS} s is too
  short to explain anything) in {MIN_BEATS}-{MAX_BEATS} beats. ONE sentence per beat (a second sentence only for a
  2-4 word punchline), at most {BEAT_WORDS} words: the picture changes with every beat, so short beats = a lively Short.
- Plain words and everyday examples (see SIMPLE EXPLANATIONS). Say "word" rather than "token".
- NO CLUTTER (this is not about being short): leave out dates, names, numbers and acronyms the story doesn't need (at most {MAX_YEARS} year and {MAX_ACRONYMS}
  acronyms in the whole Short). No side timelines or extra labels in the middle: every sentence pushes the story on.
  SHORTER NEVER MEANS DENSER: cut dates, labels and side details, never the everyday examples or the plain-word
  explanations (owner, 2026-12-09: the simpler explanations stay); still ONE idea per sentence.
- Structure: hook (2-3 sentences), the problem, the idea or trick, how it works (shown!), the payoff (what it
  means for the viewer: the explanation is FINISHED here), then the closing question as the last line.
- ENDING: the second-to-last line is the PAYOFF, a complete sentence that closes the explanation on its sharpest
  takeaway. The LAST line asks the VIEWER one question about THIS topic. {QUESTION_RULE} Never a yes-man question ("Did you like this?"), never a loop back into
  the hook, never a wrap-up ("Now you know", "Pretty cool, right?"). Don't write "subscribe" or "tell us in the
  comments": the narrator adds "Tell us in the comments, and subscribe for more!" after your question.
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
- {TITLE_RULE}

STAGING:
- CINEMATOGRAPHY IS PART OF THE BEAT: each sentence may add `shot` (`wide`, `two-shot`, `close`, `insert`), `on`,
  `cut` (`hard`, `whip-pan`, `smash-zoom`, `glitch-cut`), `split` (an array of two or three ids), and `scene`.
  Wide establishes the set; two-shot makes both actors fill the width; close makes one face/upper body dominate;
  insert makes one object or word tile dominate. Use `{{"shot":"close","on":"bot_a","cut":"smash-zoom"}}`.
  Use a split for a true comparison, e.g. `{{"split":["language","shortcut","mistake"]}}`. Vary the shot every
  sentence, include at least one close reaction about every 3 sentences, and change scene about every 4-5 sentences
  in a longer script. The renderer chooses safe defaults when these fields are omitted.
- Treat each beat as a miniature action scene with a clear subject, intention, contact and reaction. The default
  pattern is not "add A, add B": choreograph approach (walk/run), anticipation (reach/point/think), contact (give,
  throw, collide, push, merge, split) and follow-through (recoil, celebrate, slump, explode). Time them with `at` so
  one sentence contains a beginning, middle and payoff.
- Make the idea itself visible. Use `talk`/`send` for speech bubbles or glyph packets, `scramble` for letters that
  morph into strange symbols, `scan` for an x-ray/peek, `split`/`merge`/`transform` for a state change, and `explode`
  for consequences. Use thick links with moving packets for persistent relationships. A label may name a thing, but
  it may not substitute for the action that explains it.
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
- RELATIONSHIPS ARE ACTION: when the sentence says things talk, translate, connect, compare, collide, teach or affect
  each other, stage the exchange itself. Use a persistent `link` plus a travelling `emit`/`send`; use `collide` for
  a meeting or clash and `ripple` for a consequence spreading. Never leave two characters posed side by side while
  a bigtext card explains their relationship.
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
- MAKE THE REVEAL A BEAT: the new idea should arrive, react, and change something already on stage (transform, send,
  collide, ripple, or a character's visible response). An isolated glowing icon is not an explanation.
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
    if not _good_shape(beats, target, film):
        second = chat_json(write_prompt, temperature=0.85, schema=_BEATS_SCHEMA)
        if len(_problems(_parse(second), sheet, target, film)) < len(_problems(beats, sheet, target, film)) or not beats:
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

    # 4. repair rounds, only when the code found something (up to REPAIR_ROUNDS, each kept only when it leaves fewer
    # problems: one round left a 3D script at 159 words with 25-word lines and four years, 2026-12-18)
    problems = _problems(beats, sheet, target, film)
    for _round in range(REPAIR_ROUNDS):
        if not (beats and problems):
            break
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
        left = _problems(repaired, sheet, target, film) if repaired else problems
        if not (repaired and abs(len(repaired) - len(beats)) <= 2 and len(left) < len(problems)):
            break                                  # this round didn't help (or collapsed the Short): keep what we have
        beats, problems = repaired, left

    # 4a. too short (owner, 2026-12-10: "about 30s. Need 40+ at least"): one pass that ADDS explanation
    least, most = _word_range(target, _pace(film))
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
    # (a 3D film is staged by script/film_writer.py instead: the 2D stage isn't shown)
    directed = ""
    if not film:
        from script import director
        beats, directed = director.direct(beats, title, own or llm.tiered("write"))
    hook_words = getattr(judged, "hook_words", "")
    if not film and beats and hook_words and not any(isinstance(a, dict) and "bigtext" in a for a in beats[0]["do"]):
        beats[0]["do"] = list(beats[0]["do"]) + [{"bigtext": hook_words}]      # the restaging keeps the hook's words

    # 5. strict joke check: only real jokes get acted
    if beats and tone in SHORT_DELIVERY and not judged.ok:      # the judge already settled the jokes
        mark_jokes(beats, own)

    # code fixes and the owner's checklist
    issues = close_with_question(beats, judged.question)
    filled = _fill_empty(beats)                       # (a film's lines get captions for the light voice render)
    if filled and not film:
        issues.append(f"{filled} sentence(s) had no stage action; a small one was added")
    for b in beats:
        b["note"] = qwen.clean_note(b["note"]) or "Dry and conversational"
    issues += style.clean(beats, "say", tone)
    issues += _problems(beats, sheet, target, film)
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
        "question": (ending_question(question_line(beats)["say"]) if beats else "") or judged.question,
        "hashtags": judged.hashtags,
        "est_seconds": round(words / _pace(film)),
        "description": description(sheet), "sources": sheet["sources"],
    }


def as_reel_script(short: dict) -> dict:
    """The Short in the shape render_episode plays (reel=True), like the demo in modal_app.reel_demo."""
    from video import stage
    return {"title": short["title"], "reel": True, "series": short.get("series", ""), "question": short.get("question", ""),
            "scenes": [{"id": f"B{i + 1}", "narration": b["say"], "note": b["note"], "do": b["do"], **stage.camera_of(b), "beat": "",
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
    if short.get("series") and short.get("film_world"):
        lines.append(f"Series: {short['series']}")
    lines += [f"~{short['est_seconds']} s, {short['words']} words, {len(short['beats'])} beats", ""]
    for i, b in enumerate(short["beats"], 1):
        lines.append(f"{i:>2}. {'[joke] ' if b.get('joke') else ''}{b['say']}")
        lines.append(f"    feel: {b['note']}")
        if b.get("picture"):
            lines.append(f"    picture: {b['picture']}")
        if b.get("film"):                              # a 3D script's acting for this sentence (script/custom.py)
            lines.append(f"    film: {json.dumps(b['film'], ensure_ascii=False)}")
        elif not short.get("film_world"):
            lines.append(f"    show: {json.dumps(b['do'], ensure_ascii=False)}")
    if short.get("film_world"):                        # the film's world, read back when the file is sent in again
        lines += ["", "Film:", json.dumps(short["film_world"], ensure_ascii=False, indent=1)]
    if short["issues"]:
        lines += ["", "Issues for review:"] + [f"- {x}" for x in short["issues"]]
    return "\n".join(lines)
