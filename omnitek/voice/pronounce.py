"""
Words spelled the same but said differently ("heteronyms"): the narrator guesses from context and sometimes
guesses wrong (owner, 2026-12-05: it said "read" (present) as "red"; "make sure it never happens").

So before a line is voiced:
  1. the code finds every such word in it (HETERONYMS below);
  2. Gemini only says which meaning each one has in that sentence (one short call for the whole video);
  3. the code swaps in a spelling the voice can't misread ("reed" / "red"). Only spellings from this table are
     ever used, so the model can't put anything else into the narration.
The captions keep the real word: the respelling is one word for one word and goes to the voice only.
Without an answer (no Gemini), a few safe grammar rules decide "read" and "lead"; other words are left as written.
"""
import re

# word -> {meaning: spelling the narrator reads unambiguously}. Real words where possible.
HETERONYMS = {
    "read": {"present (I read it every day, to read, will read, reading)": "reed",
             "past (I read it yesterday, have read, was read)": "red"},
    "lead": {"verb or role (to lead, they lead, take the lead)": "lede", "the metal (lead pipes)": "led"},
    "leads": {"verb or noun (she leads, sales leads)": "ledes", "the metal, plural": "leds"},
    "live": {"verb (where you live, to live)": "liv", "adjective (live stream, live wire, it's live)": "lyve"},
    "lives": {"verb (she lives here)": "livs", "plural of life (save lives)": "lyves"},
    "wind": {"moving air (the wind)": "wind", "to turn or coil (wind the cable, wind down)": "wined"},
    "tear": {"from crying (a tear rolled down)": "tier", "to rip (tear it apart, wear and tear)": "tare"},
    "tears": {"from crying": "tiers", "rips (it tears easily)": "tares"},
    "close": {"to shut (close the app)": "cloze", "near (close to, a close call)": "close"},
    "closes": {"shuts (the app closes)": "clozes", "nearness, rarely used": "closes"},
    "wound": {"an injury": "woond", "turned or coiled (wound up, wound the cable)": "wownd"},
    "bass": {"low sound or music (bass guitar, the bass)": "base", "the fish": "bass"},
    "bow": {"to bend forward, or a ship's front": "bough", "a ribbon or the archery weapon": "beau"},
    "does": {"the verb (it does, does it)": "duz", "female deer, plural": "doze"},
    "minute": {"sixty seconds": "minnit", "tiny (minute details)": "mynoot"},
    "dove": {"the bird": "duv", "past of dive (it dove into)": "dohv"},
    "desert": {"sandy dry land (the Sahara desert)": "dezzert", "to abandon (desert them)": "dessert"},
    "axes": {"plural of axis (chart axes, x and y axes)": "ak-seez", "plural of axe (tools)": "axe-iz"},
    "row": {"a line, or to paddle (in a row)": "roe", "a noisy argument": "rhow"},
    "sow": {"to plant seeds": "so", "a female pig": "sau"},
    "resume": {"to continue (resume the download)": "rezoom", "a CV (send your resume)": "rezumay"},
    "polish": {"to shine (polish the code)": "pollish", "from Poland": "pohlish"},
}
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_PAST_BEFORE = {"have", "has", "had", "'ve", "'d", "was", "were", "been", "be", "being", "is", "are", "already", "just",
                "never", "ever", "recently"}
_PRESENT_BEFORE = {"to", "will", "can", "could", "would", "should", "must", "might", "may", "please", "let's", "don't",
                   "doesn't", "can't", "won't", "cannot"}
_SCHEMA = {"type": "OBJECT", "properties": {"choices": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"}, "meaning": {"type": "INTEGER"}}, "required": ["n", "meaning"]}}}, "required": ["choices"]}


def find(text: str) -> list[tuple[int, str]]:
    """(index of the word in text.split(), the heteronym in lower case) for every risky word."""
    out = []
    for i, token in enumerate(str(text).split()):
        m = _WORD.search(token)
        if m and m.group(0).lower() in HETERONYMS:
            out.append((i, m.group(0).lower()))
    return out


def _respell(token: str, word: str, spelling: str) -> str:
    """Swap the word inside a token, keeping its punctuation and a capital first letter."""
    m = _WORD.search(token)
    if spelling.lower() == word:
        return token
    new = spelling.capitalize() if m.group(0)[0].isupper() else spelling
    return token[:m.start()] + new + token[m.end():]


def _rule(tokens: list[str], i: int, word: str) -> int | None:
    """A meaning from plain grammar, for the few cases that are certain enough; None if unsure."""
    prev = re.sub(r"[^a-z']", "", tokens[i - 1].lower()) if i else ""
    if word == "read":
        if prev in _PRESENT_BEFORE:
            return 0
        if prev in _PAST_BEFORE:
            return 1
    if word == "lead" and prev in _PRESENT_BEFORE:
        return 0
    return None


def spoken(text: str, meanings: dict[int, int]) -> str:
    """The line as the narrator should read it: `meanings` maps a word index to the chosen meaning's number."""
    tokens = str(text).split()
    for i, word in find(text):
        k = meanings.get(i)
        if k is None:
            k = _rule(tokens, i, word)
        if k is None:
            continue
        options = list(HETERONYMS[word].values())
        if 0 <= k < len(options):
            tokens[i] = _respell(tokens[i], word, options[k])
    return " ".join(tokens)


def fix_lines(lines: list[dict], chat_json=None) -> list[dict]:
    """Add "speak" (the narrator's text) to every line that has a heteronym; the captions keep "text".
    One Gemini call for the whole video decides the meanings; grammar rules are the fallback."""
    todo = [(li, i, word) for li, line in enumerate(lines) for i, word in find(line["text"])]
    if not todo:
        return lines
    chosen: dict[tuple[int, int], int] = {}
    if chat_json is not None:
        listing = []
        for n, (li, i, word) in enumerate(todo, 1):
            tokens = lines[li]["text"].split()
            marked = " ".join(tokens[:i] + [f"[[{tokens[i]}]]"] + tokens[i + 1:])
            options = "; ".join(f"{k}: {meaning}" for k, meaning in enumerate(HETERONYMS[word]))
            listing.append(f"{n}. {marked}\n   meanings: {options}")
        try:
            reply = chat_json("For each sentence, which meaning does the word in [[double brackets]] have here? Answer "
                              "with the meaning's number.\n\n" + "\n".join(listing) +
                              '\n\nReturn ONLY JSON: {"choices": [{"n": 1, "meaning": 0}]}', temperature=0.0, schema=_SCHEMA)
            for c in (reply or {}).get("choices", []):
                n, k = int(c.get("n", 0)), int(c.get("meaning", -1))
                if 1 <= n <= len(todo):
                    li, i, _ = todo[n - 1]
                    chosen[(li, i)] = k
        except Exception:
            pass                                         # grammar rules only
    for li, line in enumerate(lines):
        meanings = {i: k for (l2, i), k in chosen.items() if l2 == li}
        say = spoken(line["text"], meanings)
        if say != line["text"]:
            line["speak"] = say
    return lines
