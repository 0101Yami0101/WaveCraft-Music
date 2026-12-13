"""
Keeping the jokes and lines fresh from video to video (owner, 2026-12-05: "make sure jokes and puns don't repeat
again and again like typical yo mama jokes or typical dad jokes. Joke where you genuinely think it's funny or else
don't").

  record()   every published Short's lines are kept (the last KEEP videos);
  stale()    a new script is checked against them in code: a phrase lifted from an earlier video, a stock formula
             ("yo mama", a dad-joke riddle, "congrats humanity"...) that was used in the last REST videos, or more
             than one formula joke in one Short is sent back to be rewritten;
  used_jokes() the jokes already told, shown to the writer and the comedy judge so they don't come back.
The judge itself (script/reel_writer.py judge_jokes) keeps only jokes that are actually funny.
"""
import re

HISTORY = "lines/history.json"
KEEP = 60                       # videos remembered
REST = 7                        # a formula joke rests this many videos after it's used
RUN = 4                         # this many words in a row from an earlier video = a repeated line

# Stock joke formats: fine once in a while, tiring when they come back every video.
FORMULAS = {
    "a 'yo mama' joke": r"\byo(?:ur)?\s*mam+a",
    "a dad-joke riddle (\"Why did...? Because...\")": r"(?:^|[.!]\s+)(?:why|what|how)\b[^?]{3,90}\?\s+\S",
    "'congrats, humanity'": r"\bcongrat\w*,?\s+humanity",
    "'we did it'": r"\bwe did it\b",
    "'get that garbage out of here'": r"\bget (?:that|this|it) (?:garbage|trash|crap|junk)",
    "'welcome to the ...'": r"\bwelcome to the\b",
    "'twiddling its thumbs'": r"\btwiddl\w* (?:its|their|his|her) thumbs",
    "'sitting on its ass'": r"\bsitting (?:on|around on) (?:its|their) ass",
    "'over-caffeinated intern'": r"\bover-?caffeinated\b",
}
# Words too common to make a repeated phrase on their own.
COMMON = set("""a an the and or but so to of in on at for with by from is are was were be been it its it's this that
these those you your we our they their i me my he she his her them as if then than just like not no do does did
can will would should could has have had there here what why how when who which one all more most very really
up out about into over only also even still""".split())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", str(text).lower())


def _grams(text: str) -> list[str]:
    """Every RUN-word phrase in the line, in order (phrases of only common words don't count)."""
    w = _words(text)
    return [" ".join(w[i:i + RUN]) for i in range(len(w) - RUN + 1)
            if not all(x in COMMON for x in w[i:i + RUN])]


def formulas(text: str) -> set[str]:
    return {name for name, pattern in FORMULAS.items() if re.search(pattern, str(text), re.I)}


def recent(limit: int = KEEP) -> list[dict]:
    from services import store
    return (store.read(HISTORY, default=[]) or [])[-limit:]


def record(script: dict, date: str) -> None:
    """Remember a published Short's lines (and which were jokes)."""
    from services import store
    lines = [{"say": b["say"], "joke": bool(b.get("joke"))} for b in script.get("beats", [])]
    if not lines:
        return
    history = [h for h in (store.read(HISTORY, default=[]) or []) if h.get("date") != date]
    history.append({"date": date, "title": script.get("title", ""), "lines": lines})
    store.write(HISTORY, history[-KEEP:])


def used_loops(history: list[dict], limit: int = 12) -> list[str]:
    """The loop lines (each Short's last line) of the latest videos, newest last: a new Short writes its own."""
    return [h["lines"][-1]["say"] for h in history[-limit:] if h.get("lines")]


def loop_repeat(last: str, history: list[dict], limit: int = 12) -> str:
    """An earlier video's loop line this one copies (the same words, or the same closing 3-word tail), else ""."""
    mine = _words(last)
    if not mine:
        return ""
    for old in used_loops(history, limit):
        theirs = _words(old)
        same_tail = len(mine) >= 3 and len(theirs) >= 3 and mine[-3:] == theirs[-3:]
        same_lead = len(mine) >= 2 and mine[-2:] == theirs[-2:] and mine[-1] in ("why", "how")   # "...exactly why"
        if mine == theirs or same_tail or same_lead:
            return old
    return ""


def used_jokes(history: list[dict], limit: int = 30) -> list[str]:
    """The jokes already told, newest first."""
    out = []
    for h in reversed(history):
        out += [l["say"] for l in h.get("lines", []) if l.get("joke")]
    return out[:limit]


def stale(beats: list[dict], history: list[dict]) -> list[str]:
    """Problems for the writer's repair pass, in words it can act on."""
    found = []
    past = {}
    for h in history:
        for line in h.get("lines", []):
            for g in _grams(line["say"]):
                past.setdefault(g, h.get("title") or h.get("date", "an earlier video"))
    resting = set()
    for h in history[-REST:]:
        for line in h.get("lines", []):
            resting |= formulas(line["say"])
    used_here = []
    for i, b in enumerate(beats, 1):
        say = b["say"]
        repeat = next((g for g in _grams(say) if g in past), None)
        if repeat:
            found.append(f"sentence {i}: \"{repeat}\" was already said in an earlier video ({past[repeat][:50]}); "
                         "say it a new way")
        for f in sorted(formulas(say)):
            if f in resting:
                found.append(f"sentence {i}: {f} again: that format was used in one of the last {REST} videos; "
                             "find a joke that comes from this topic instead, or say it straight")
            used_here.append((i, f))
    if len(used_here) > 1:
        found.append("more than one stock joke format in this Short (" + ", ".join(f"sentence {i}: {f}" for i, f in used_here)
                     + "); keep at most one and make the others original")
    return found
