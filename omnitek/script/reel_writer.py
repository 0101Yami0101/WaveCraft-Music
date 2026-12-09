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
SHORT_SECONDS = 50              # Shorts: 45-60 s; the logo flash and breathing room take the rest
MIN_BEATS, MAX_BEATS = 10, 18
BEAT_WORDS = 22                 # one sentence per beat, so the picture changes every few seconds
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
        "facts": {"type": "ARRAY", "items": {"type": "STRING"}}, "joke": {"type": "BOOLEAN"}, "key": {"type": "STRING"}},
        "required": ["say", "note", "do_json", "facts", "joke"]}},
    "notes": {"type": "ARRAY", "items": {"type": "STRING"}},
    "hooks": {"type": "ARRAY", "items": {"type": "STRING"}},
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
MAX_THINGS = 6                  # different things in one Short: a few that matter, reused, not a pile of stickers
# Decorative moves: only where the sentence's meaning calls for them (owner, 2026-12-07: "a 360 that seemed
# unnecessary for that moment"), and a few actions per sentence, not a busy pile.
FLOURISH = ("spin", "jump", "wobble", "flip", "float", "squash")
MAX_FLOURISH, MAX_ACTIONS = 2, 6        # actions: as many as the picture needs, not a pile
# Retention (owner, 2026-12-08, growth plan step 2): something new on screen at least every couple of seconds, and
# a turn in the middle that gives a reason to stay for the end.
MAX_STILL = 2.5                 # seconds a sentence may show nothing new
CHANGE_HOLD = 1.0               # seconds something appearing or changing holds the eye
HOOK_WORDS = 14                 # a candidate opening line, at most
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
    if len(beats) >= 7:
        lo, hi = int(len(beats) * 0.35), int(len(beats) * 0.8)
        if not any(_TURN.search(b["say"]) for b in beats[lo:hi + 1]):
            found.append(f"no turn in the middle: around sentence {round(len(beats) * 0.6)} add a \"but here's the "
                         "catch\" moment that raises a new question the ending answers, so viewers stay for it")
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
    found = freshness.stale(beats, freshness.recent())          # lines and joke formats from earlier videos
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
    if not 0.8 * target <= words <= 1.2 * target:
        found.append(f"{words} words spoken; aim for about {target}")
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
        found.append(f"{len(things)} different things over the Short; use at most {MAX_THINGS} and keep reusing them")
    if beats and not any("add" in a for a in beats[0]["do"]):
        found.append("sentence 1 must put something on stage immediately (the video opens on it)")
    _, notes = stage.compile_beats(beats)
    found += [f"stage: {n}" for n in notes[:8]]
    found += [f"opening: {n}" for n in style.check_hook([{"narration": b["say"]} for b in beats])]
    return found


def _good_shape(beats: list[dict], target: int) -> bool:
    """Enough beats and roughly the right length (the code can't fix the shape; another draft can)."""
    return MIN_BEATS <= len(beats) <= MAX_BEATS and 0.75 * target <= _words(beats) <= 1.3 * target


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
    "music": {"type": "STRING"}},
    "required": ["items", "thumb", "hook", "loop", "music"]}


class Judged(list):
    """The judge's notes (one per change), plus whether it answered (`ok`), its thumbnail pick (`thumb`) and the
    hook's big on-screen words (`hook_words`)."""
    ok = False
    thumb = None
    hook_words = ""
    music = ""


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
straight with a dry attitude and no joke; "better_is_joke" says which you wrote. Never add facts or numbers.
Lines not trying to be funny: score 0, "better" "", "better_is_joke" false. "why": a few words.

Also the THUMBNAIL ("thumb") for this Short{f' ("{title}")' if title else ""}: "text" 2-{thumbs.MAX_WORDS} words, at
most {thumbs.MAX_CHARS} characters, that tell someone scrolling WHAT it's about (name the subject); "highlight" the
one word of it naming the subject; "icon" one of: {", ".join(ICONS)}; "mood" (the mascot's reaction) one of:
{", ".join(thumbs.POSE_FOR)}.

HOOK ("hook"): which opening keeps someone who is scrolling? Compare line 1 with the OPTIONS below on: concrete
and surprising, a curiosity gap (raises a question it doesn't answer), something at stake for the viewer, easy to
picture, under {HOOK_WORDS} words, the solution NOT named. "pick": 0 keeps line 1, or the option's number. "words":
the 1-3 most striking words of the chosen opening, for big text on screen. "why": a few words.

LOOP ("loop"): the Short replays straight away, so the LAST line should flow back into line 1 and sound like one
continuous thought (e.g. last "...and that's exactly why" -> first "this satellite never needs fuel"). "ok": does
it already? If not, "last": the last line rewritten to lead straight back into line 1, same meaning and facts, no
new numbers, at most {BEAT_WORDS} words; "last_is_joke" if it's still a joke. If it does, "last" "".

MUSIC ("music"): the background music's mood for this Short, one of: curious, playful, upbeat, tense, calm.

ALREADY USED: {"; ".join(used) or "(nothing yet)"}

LINES:
{listing}

OPTIONS for line 1:
{option_list}

Return ONLY JSON: {{"items": [{{"n": 1, "trying": true, "score": 6, "why": "...", "better": "...",
"better_is_joke": false}}], "thumb": {{"text": "...", "highlight": "...", "icon": "...", "mood": "..."}},
"hook": {{"pick": 0, "words": "...", "why": "..."}}, "loop": {{"ok": true, "last": "", "last_is_joke": false}},
"music": "curious"}}""",
                          temperature=0.4, schema=_JUDGE_SCHEMA)
    except Exception:
        return out
    items = (reply or {}).get("items") or []
    if not items:
        return out
    out.ok = True
    out.thumb = (reply or {}).get("thumb")
    out.music = str((reply or {}).get("music") or "").strip().lower()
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
        if len(last.split()) <= BEAT_WORDS + 6 and _numbers(last) <= allowed:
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
    extra = f"\nTHE OWNER ASKED FOR THIS REWRITE: {note}\n" if note else ""

    # 1. write (a second draft if the first misses the shape badly: too few beats or far too short/long)
    write_prompt = f"""You write YouTube Shorts for OmniteK: one tech idea explained in under a minute as an
animated story on a stage of drawn characters and things, narrated by one voice. The picture SHOWS each idea while
the voice explains it: every sentence makes something visibly happen.
{UNTRUSTED_RULE}
{extra}
TOPIC: {topic['title']}

{style.HOOK_RULES}

{SHORT_HUMOUR + chr(10) + SHORT_DELIVERY[tone] if tone in SHORT_DELIVERY else style.humour(tone)}
{used}

{style.SPOKEN_RULES}

{style.NOTE_RULES}

SHORT RULES:
- About {target} words spoken in {MIN_BEATS}-{MAX_BEATS} beats. ONE sentence per beat (a second sentence only for a
  2-4 word punchline), at most {BEAT_WORDS} words: the picture changes with every beat, so short beats = a lively Short.
- Plain words for a curious 14-year-old. No jargon ("forward pass", "autoregressive", "resampled", "inference")
  unless the same sentence says what it means in everyday words. Say "word" rather than "token" where you can.
- Structure: hook (2-3 sentences), the problem, the idea or trick, how it works (shown!), the payoff, and a LOOP
  ENDING: the last line flows straight back into the first, so when the Short replays it sounds like one continuous
  thought (last "...and that's exactly why" -> first "this satellite never needs fuel").
- ONE TURN in the middle, about 60% in: a "but here's the catch" moment that raises a new question only the ending
  answers, so nobody swipes away before it.
- HOOK LAB: "hooks" = 3 different candidate FIRST sentences (a shocking concrete claim; a question with something at
  stake for the viewer; a surprising contrast or image), each under {HOOK_WORDS} words, none naming the solution.
  Beat 1 uses your best one, and its "do_json" includes a "bigtext" of the 1-3 most striking words.
- PACE: something new on screen at least every 2 seconds. A long sentence spreads 2-4 actions through it with "at".
- "key": the ONE word of each sentence that carries its meaning (a number, the surprising word, the subject), as
  it's spelled in "say": the captions show it bigger and in gold.
- "joke": true only on beats a viewer would actually smile at (a punchline, roast or pun), not on plain explaining.
- Facts ONLY from the fact sheet, numbers exactly as written there, in the words AND on screen (labels, values,
  bars, big words); list each beat's fact ids in "facts". No made-up prices or stats for jokes either.
- Never use: {", ".join(BANNED)}.
- title: what a viewer would search, under 60 characters, no clickbait.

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
- A FEW THINGS THAT MATTER: at most {MAX_THINGS} different things in the whole Short, brought on one at a time when the
  story needs them, then reused. At most 3 are on stage at once (older ones leave by themselves).
- NAME EXACT OBJECTS with "thing" (e.g. "cracked phone screen", "rocket engine", "pizza delivery box"): they're drawn for this
  story, so never settle for a near icon.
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

Return ONLY JSON: {{"title": "...", "hooks": ["...", "...", "..."], "beats": [{{"say", "note", "do_json", "facts",
"joke", "key"}}], "notes": []}}"""

    first = chat_json(write_prompt, temperature=0.85, schema=_BEATS_SCHEMA)
    beats = _parse(first)
    if not _good_shape(beats, target):
        second = chat_json(write_prompt, temperature=0.85, schema=_BEATS_SCHEMA)
        if len(_problems(_parse(second), sheet, target)) < len(_problems(beats, sheet, target)) or not beats:
            first, beats = second, _parse(second)
    title = " ".join(str(first.get("title") or topic["title"]).split())[:70]
    hooks = [h for h in (first.get("hooks") or []) if isinstance(h, str)][:3]

    # 2. punch-up: a comedy pass on the words only (sarcastic tone); it can't change facts, staging or the beat count
    if beats and tone in SHORT_DELIVERY:
        punched = _parse(chat_json(f"""You are OmniteK's comedy writer. Make this Short genuinely funny: sharper, more surprising,
more specific to its topic. Cut or straighten any joke that isn't actually funny.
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
        "est_seconds": round(words / WORDS_PER_SECOND),
        "description": description(sheet), "sources": sheet["sources"],
    }


def as_reel_script(short: dict) -> dict:
    """The Short in the shape render_episode plays (reel=True), like the demo in modal_app.reel_demo."""
    return {"title": short["title"], "reel": True,
            "scenes": [{"id": f"B{i + 1}", "narration": b["say"], "note": b["note"], "do": b["do"], "beat": "",
                        "joke": bool(b.get("joke")), "key": b.get("key", "")} for i, b in enumerate(short["beats"])]}


def as_readable(short: dict) -> str:
    lines = [short["title"], f"~{short['est_seconds']} s, {short['words']} words, {len(short['beats'])} beats"]
    if short.get("thumb"):
        th = short["thumb"]
        lines.append(f"Thumbnail: {th['text']} (icon {th['icon']}, robot {th['mood']})")
    lines.append("")
    for i, b in enumerate(short["beats"], 1):
        lines.append(f"{i:>2}. {'[joke] ' if b.get('joke') else ''}{b['say']}")
        lines.append(f"    feel: {b['note']}")
        if b.get("picture"):
            lines.append(f"    picture: {b['picture']}")
        lines.append(f"    show: {json.dumps(b['do'], ensure_ascii=False)}")
    if short["issues"]:
        lines += ["", "Issues for review:"] + [f"- {x}" for x in short["issues"]]
    return "\n".join(lines)
