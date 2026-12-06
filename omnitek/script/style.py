"""
OmniteK's on-air style: how episodes open (the hook) and how the narrator jokes
(the "tone" setting), shared by the script writer's prompts and checked in code.

The owner's brief (2026-12-01): open straight on a strong hook (the logo comes
at the end), and a sarcastic, roast-happy narrator with "yo mama" and dad jokes,
slight cussing and sarcastic aggression.

Code enforces what YouTube's ad rules care about, whatever the model writes:
  - no strong swearing anywhere (it's swapped for a milder word);
  - nothing at all in the opening seconds (ads are limited when swearing comes
    early), where even mild words are softened;
  - a cap on how often mild swearing appears (flagged for the owner to review).
"""
import re

OPENING_WORDS = 40          # about the first 15 seconds at our narration pace: kept clean
MILD_PER_MINUTE = 1.0       # more mild swearing than this is flagged
WORDS_PER_MINUTE = 150

HOOK_RULES = """HOOK (the first 2-3 sentences; the video opens straight on them, no logo or intro first):
- Sentence 1 is a concrete, surprising claim, image or question the viewer can picture: a thing, a
  number, something at stake. ("Right now, a chip that costs more than your car is sitting in a data
  centre, doing absolutely nothing.")
- Then why it matters to the viewer, then a promise of the payoff ("There's a sneaky trick that makes
  it two to three times faster.") without giving the answer away yet.
- About 40 words in total (under 15 seconds). No greeting, no channel name, no "in this video", no
  "have you ever wondered", no question the viewer just answers "yes" to.
- The hook is clean: no swearing in it."""

# Narration is punctuated for the VOICE, not for grammar: the narrator pauses at every comma.
SPOKEN_RULES = """PUNCTUATE FOR THE VOICE: the narrator pauses at every comma and full stop. Only put a comma where a
speaker would really pause: "Congrats humanity!" not "Congrats, humanity." Keep phrases that belong together
unbroken. Use one-word sentences ("The. Cat. Sat.") only when the words should really be tapped out one by one.
AVOID WORDS SPELLED THE SAME BUT SAID TWO WAYS where another word works: read (reed/red), lead, live, close, tear,
wind, wound, minute, bass, does. Say "went through it" or "checked it", not a past-tense "read"; "streaming now",
not "it's live". (The narrator's spelling is fixed in code too, but a clearer word is safer.)"""

# Delivery notes (one per sentence) say the FEELING only. Words about the voice itself (whisper, low, high,
# slow, loud, laugh, chuckle, sigh...) make the narrator sound like a different person and invent long laughs;
# voice/qwen.py clean_note removes them anyway.
NOTE_RULES = """DELIVERY NOTE (one per sentence): the feeling only, 1-5 words: "dry", "amused", "annoyed", "smug",
"excited", "deadpan", "mock-dramatic, then flat". Never describe the voice or sounds: no whisper, low, deep,
high, slow, fast, loud, quiet, laugh, chuckle, sigh, pause, breath."""

HUMOUR = {
    "sarcastic": """PERSONALITY: a sarcastic, roast-happy friend who knows this stuff cold and has zero patience for hype.
- Roast the technology, the companies, the hype and (lightly) the viewer: dry asides, mock outrage, fake
  congratulations ("Congrats, humanity. We did it."), a little aggressive attitude ("Get that garbage out of here.").
- Rotate joke formats: "yo mama" roasts aimed at tech ("this memory is so slow, it makes yo mama's Wi-Fi
  look like fibre"), groan-worthy dad jokes and puns ("Why'd the GPU go to therapy? Unresolved memory
  issues."), absurd comparisons, the dad-who-went-for-milk kind of jab, one-word sarcastic replies.
- About one joke every 20-30 seconds (one in every 3-4 scenes), always added on top of the explanation,
  never instead of it, and never changing a fact.
- Mild swearing is allowed after the hook, about once a minute at most: damn, hell, crap, ass, pissed,
  freaking. Nothing stronger (no f-word, no s-word, no slurs), and none in the first 15 seconds.
- Off-limits, always: race, ethnicity, nationality, religion, gender, sexuality, disability, looks, real
  private people, tragedies, and serious topics (health, safety, deaths, layoffs). Roast things and ideas,
  punch up at big companies, never down at groups of people.""",
    "deadpan": """PERSONALITY: a calm, nonchalant narrator who knows this stuff cold and is quietly unimpressed by all of it
(think a soft-spoken internet-clips narrator). The comedy is saying outrageous, savage things in a calm, matter-of-fact way.
- Roast the technology, the companies and the hype with dry, understated asides; unexpected jokes thrown away as if obvious.
- Joke formats: "yo mama" roasts aimed at tech, groan-worthy puns and dad jokes, absurd comparisons, deadpan one-liners.
- About one joke every 20-30 seconds, on top of the explanation, never instead of it, never changing a fact.
- Mild swearing is fine after the opening, about once a minute (damn, hell, crap, ass), said flatly. Nothing stronger.
- Never shouty, never hype, no exclamation-mark energy. Off-limits: race, ethnicity, nationality, religion, gender,
  sexuality, disability, looks, real private people, tragedies and serious topics. Punch up, never down.""",
    "normal": """PERSONALITY: warm and lightly witty. At most one gentle joke a minute, never at anyone's expense. No swearing.""",
}

# Strong words -> what goes on air instead (anywhere in the video).
STRONG = {
    "motherfucker": "menace", "motherfuckers": "menaces", "fucking": "freaking", "fucked": "wrecked",
    "fuck": "frick", "fucks": "fricks", "bullshit": "nonsense", "shitty": "crappy", "shit": "crap",
    "asshole": "clown", "assholes": "clowns", "bitch": "pain", "bastard": "jerk", "bastards": "jerks",
    "dick": "jerk", "goddamn": "damn", "goddamned": "damned",
}
# Mild words: fine after the opening, softened inside it.
MILD = {"damn": "dang", "damned": "darned", "hell": "heck", "crap": "junk", "crappy": "junky", "ass": "butt",
        "pissed": "ticked off", "freaking": "seriously", "bloody": "very"}
BAD_OPENERS = ["have you ever wondered", "in this video", "welcome to", "welcome back", "hey guys", "hi everyone",
               "today we", "today, we", "omnitek"]


SWEARY = ("sarcastic", "deadpan")      # tones allowed mild swearing after the opening


def humour(tone: str) -> str:
    return HUMOUR.get(tone, HUMOUR["normal"])


def _swap(text: str, table: dict) -> tuple[str, list[str]]:
    hits = []

    def repl(m):
        word = m.group(0)
        hits.append(word.lower())
        new = table[word.lower()]
        return new[0].upper() + new[1:] if word[0].isupper() else new

    pattern = r"\b(" + "|".join(sorted(map(re.escape, table), key=len, reverse=True)) + r")\b"
    return re.sub(pattern, repl, text, flags=re.IGNORECASE), hits


def clean(lines: list[dict], key: str = "narration", tone: str = "sarcastic") -> list[str]:
    """Applies the swearing rules to lines in place ({key: text}); returns notes for the owner."""
    notes = []
    seen = 0
    mild_total = 0
    for i, line in enumerate(lines, 1):
        text = str(line.get(key, ""))
        text, strong = _swap(text, STRONG)
        if strong:
            notes.append(f"Line {i}: too strong for YouTube ads, swapped: {', '.join(strong)}")
        if tone not in SWEARY or seen < OPENING_WORDS:
            text, soft = _swap(text, MILD)
            if soft:
                where = "in the opening" if seen < OPENING_WORDS else "with the normal tone"
                notes.append(f"Line {i}: no swearing {where}, softened: {', '.join(soft)}")
        mild_total += len(_swap(text, MILD)[1])
        line[key] = text
        seen += len(text.split())
    minutes = max(1.0, seen / WORDS_PER_MINUTE)
    if mild_total > MILD_PER_MINUTE * minutes + 1:
        notes.append(f"{mild_total} mild swear words in ~{minutes:.0f} min (aim for about {MILD_PER_MINUTE:g} a minute)")
    return notes


def check_hook(lines: list[dict], key: str = "narration") -> list[str]:
    """Issues with the opening (the first OPENING_WORDS words)."""
    opening = []
    for line in lines:
        opening += str(line.get(key, "")).split()
        if len(opening) >= OPENING_WORDS:
            break
    text = " ".join(opening[:OPENING_WORDS]).lower()
    return [f"Weak opening: starts with '{b}'" for b in BAD_OPENERS if b in text]
