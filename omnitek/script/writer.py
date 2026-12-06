"""
The episode script, in passes (one job each, like WaveCraft's lyric writer):

  1. outline   hook, sections and payoff, in a structure rotated so
               consecutive episodes don't feel templated
  then, ONE SECTION AT A TIME (asked for everything at once, the model
  merged scenes and left cards on screen for ~30 s):
  2. scenes    short scenes (1-2 sentences) + a visual spec each
  3. check     every factual sentence tied to fact-sheet ids
  4. edit      spoken rhythm, a hook in the first seconds, no clichés
     (+ expand, if the section came out short)
  A check or edit that quietly drops scenes or words is ignored (_kept).

Then the code checks what the model can't be trusted to: fact ids exist,
visuals are valid (scenes.clean_visual), and every number spoken appears in
the fact sheet (one repair pass; anything left is flagged for approval).

The fact sheet was written from web pages, so it goes into prompts wrapped
as untrusted too.
"""
import random
import re

from intake.text import UNTRUSTED_RULE, as_untrusted
from research.factsheet import as_text
from script import scenes as scene_types
from script import style
from services import llm

WORDS_PER_MINUTE = 150
STRUCTURES = {
    "under_the_hood": "What it is in one line, the problem it solves, how it works step by step, its limits, why it matters.",
    "problem_first": "Start from a concrete problem people have, show what failed before, then how this solves it and the trade-offs.",
    "then_vs_now": "How this was done before, what changed, how the new way works, what it unlocks next.",
    "myths_vs_facts": "Three or four common misunderstandings, each corrected with how it really works.",
    "build_it_up": "Start from the simplest version anyone could understand, add one layer at a time until the real thing.",
    "x_vs_y": "Compare it with the thing people confuse it with: how each works, where each wins, how to tell them apart.",
}
# From the first real run: accurate but textbook-dry, and one section was a
# list of paper authors. These rules are what a person explaining it would do.
VOICE = """VOICE: talk to one curious viewer ("you"), like a friend who knows the subject well.
- Plain words, short sentences, contractions. Explain, don't recite.
- Each section gets ONE everyday analogy or concrete example (a queue, a kitchen, a library...), and
  later scenes build on it rather than switching to a new one. Never two analogies in one scene.
- At most one person or organisation name per scene, never "et al."; say "researchers at Google"
  rather than listing authors. History is a sentence or two, never a list of papers.
- Use a number only when it helps the story, and no more than two numbers in one scene.
- Be honest about limits and trade-offs. No hype, no filler."""
EXPAND_BELOW = 0.85                  # under this share of the target length, an expand pass runs

BANNED = ["in today's video", "let's dive in", "dive into", "delve", "game-changer", "game changer",
          "revolutionize", "revolutionary", "buckle up", "without further ado", "smash that", "like and subscribe",
          "ever-evolving", "landscape", "unlock the power", "seamless", "cutting-edge", "harness the power",
          "in conclusion", "the world of", "stay tuned"]

_OUTLINE_SCHEMA = {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"},
    "hook": {"type": "STRING"},
    "beats": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "title": {"type": "STRING"}, "goal": {"type": "STRING"},
        "facts": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["title", "goal", "facts"]}},
    "payoff": {"type": "STRING"},
}, "required": ["title", "hook", "beats", "payoff"]}

_SCENE = {"type": "OBJECT", "properties": {
    "beat": {"type": "STRING"},
    "narration": {"type": "STRING"},
    "facts": {"type": "ARRAY", "items": {"type": "STRING"}},
    "short": {"type": "BOOLEAN"},
    "visual_json": {"type": "STRING"},
}, "required": ["beat", "narration", "facts", "short", "visual_json"]}
_SCENES_SCHEMA = {"type": "OBJECT", "properties": {
    "scenes": {"type": "ARRAY", "items": _SCENE},
    "notes": {"type": "ARRAY", "items": {"type": "STRING"}},
}, "required": ["scenes", "notes"]}


def pick_structure(recent: list[str], rng=random) -> str:
    fresh = [s for s in STRUCTURES if s not in recent[-2:]]
    return rng.choice(fresh or list(STRUCTURES))


def _numbers(text: str) -> set[str]:
    """Numbers as spoken: '7', '1.5', '40%', '2026', '1,000' -> normalised strings."""
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?%?", text)}


def unsupported_numbers(narration: str, sheet: dict) -> set[str]:
    known = _numbers(" ".join(f["text"] for f in sheet["facts"]) + " " + sheet.get("summary", ""))
    known |= {k.rstrip("%") for k in known}
    found = {n for n in _numbers(narration) if n not in known and n.rstrip("%") not in known}
    return {n for n in found if not (n.isdigit() and int(n) <= 10)}     # "two", "three steps" said as digits are fine


def _sheet_block(sheet: dict) -> str:
    return as_untrusted(as_text(sheet), "fact sheet built from web sources")


def _scenes_to_text(scenes: list[dict]) -> str:
    import json
    return json.dumps([{"beat": s["beat"], "narration": s["narration"], "facts": s["facts"],
                        "short": s.get("short", False), "visual_json": json.dumps(s["visual"])} for s in scenes],
                      ensure_ascii=False, indent=1)


def _parse_scenes(reply: dict) -> list[dict]:
    import json
    out = []
    for s in reply.get("scenes", []):
        try:
            visual = json.loads(s.get("visual_json") or "{}")
        except ValueError:
            visual = {}
        narration = " ".join(str(s.get("narration", "")).split())
        if narration:
            out.append({"beat": str(s.get("beat", "")), "narration": narration,
                        "facts": [str(f) for f in s.get("facts", [])], "short": bool(s.get("short")),
                        "visual": visual})
    return out


def _words(scenes: list[dict]) -> int:
    return sum(len(s["narration"].split()) for s in scenes)


def _kept(before: list[dict], after: list[dict]) -> list[dict]:
    """A pass's output, unless it quietly merged/dropped scenes or cut the words (then the input)."""
    if after and len(after) >= 0.8 * len(before) and _words(after) >= 0.85 * _words(before):
        return after
    return before


def write(topic: dict, sheet: dict, minutes: int = 7, recent_structures: list[str] | None = None,
          note: str = "", chat_json=None, rng=random, tone: str = "deadpan") -> dict:
    chat_json = chat_json or llm.tiered("write")
    structure = pick_structure(recent_structures or [], rng)
    target = minutes * WORDS_PER_MINUTE
    facts = _sheet_block(sheet)
    personality = style.humour(tone)
    extra = f"\nTHE OWNER ASKED FOR THIS REWRITE: {note}\n" if note else ""

    # 1. outline
    outline = chat_json(f"""You write OmniteK, a YouTube channel that explains one tech topic per episode to
curious non-experts: clear and accurate, never hype.
{personality}
{UNTRUSTED_RULE}
{extra}
TOPIC: {topic['title']}
STRUCTURE for this episode: {structure}: {STRUCTURES[structure]}

Plan the episode from the fact sheet only.
- title: what a viewer would search, under 70 characters, no clickbait words.
- hook: the opening 2-3 sentences, written out in full.
{style.HOOK_RULES}
- beats: 5-8 sections following the structure, each with a goal and the fact ids it uses.
- payoff: the one idea a viewer should leave with.

{facts}

Return ONLY JSON.""", temperature=0.8, schema=_OUTLINE_SCHEMA)

    beat_list = outline.get("beats") or [{"title": topic["title"], "goal": "explain it", "facts": []}]
    share = target / len(beat_list)
    plan = "\n".join(f"{i}. {b['title']}: {b['goal']}" for i, b in enumerate(beat_list, 1))

    # 2-4, one section at a time: asked for the whole script in one go, the
    # model merged scenes (7 scenes for 3 minutes, each card on screen for
    # ~30 s). Per section, each call is small and its output checkable.
    edited = []
    for idx, beat in enumerate(beat_list):
        lo, hi = max(3, round(share / 30)), max(5, round(share / 18))
        before = " ".join(s["narration"] for s in edited[-2:]) or "(this is the start of the episode)"
        role = ("It OPENS the episode: its first 2-3 scenes are the hook from the plan, clean and punchy. " if idx == 0 else "") + \
               ("It ENDS the episode: its last scene lands the payoff, naturally (no 'like and subscribe')."
                if idx == len(beat_list) - 1 else "")

        # 2. scenes for this section
        scenes = _parse_scenes(chat_json(f"""You write OmniteK episodes. Voice: a curious friend who knows the subject well.
{UNTRUSTED_RULE}
{extra}
Episode: {outline.get('title', topic['title'])}
Hook: {outline.get('hook', '')}
Whole plan:
{plan}
Payoff: {outline.get('payoff', '')}

Write the SCENES for section {idx + 1} only: "{beat['title']}" ({beat.get('goal', '')}; facts {', '.join(beat.get('facts', []))}).
{role}
The narration just before this section: "{before}"

{VOICE}
{personality}

- About {round(share)} words for this section, in {lo}-{hi} scenes of 1-2 sentences (at most 35 words
  each), so the picture changes every 5-12 seconds. Don't repeat earlier sections.
- Every factual statement comes from the fact sheet; list each scene's fact ids in "facts".
  Numbers, names and dates exactly as the fact sheet has them. If a fact is under UNCERTAIN, say so.
- visual_json: what's on screen for the scene, one of:
{scene_types.prompt_menu()}
  OmniteK looks like an animated infographic, not a slideshow: the picture SHOWS the idea while the
  narration explains it. Use the motion templates (explain, flow, count, versus, meter, orbit,
  character) for most scenes, with diagrams, compare, timeline and chart for structure. Text cards
  (title, bullets, stat, quote, code) at most 1 scene in 6; ai_image at most 1 in 8, only for a
  moment templates can't show; ai_clip at most once per section. On-screen labels are 1-4 words:
  the narration does the talking. Never the same type twice in a row.
- short: true on 3-6 consecutive scenes that work alone as a 45-second Short (only in the best section).
- Never use: {", ".join(BANNED)}.

{facts}

Return ONLY JSON: {{"scenes": [...], "notes": []}}""", temperature=0.7, schema=_SCENES_SCHEMA))

        # 3. fact check (a pass that loses scenes or words is ignored)
        checked = _kept(scenes, _parse_scenes(chat_json(f"""You are OmniteK's fact checker. Check each scene's narration against the fact sheet.
{UNTRUSTED_RULE}
- A factual statement must be supported by the facts listed for its scene (fix the list if needed).
- Remove or soften anything unsupported. Make numbers, names and dates match the fact sheet exactly.
- Don't change style or visuals, don't merge or drop scenes; return every scene, in order.

{facts}

SCENES:
{_scenes_to_text(scenes)}

Return ONLY JSON: {{"scenes": [...], "notes": ["one line per change"]}}""", temperature=0.1, schema=_SCENES_SCHEMA)))

        # 4. spoken edit
        polished = _kept(checked, _parse_scenes(chat_json(f"""You are OmniteK's script editor. Polish for the ear, keeping every fact as it is.
{style.HOOK_RULES if idx == 0 else ""}
- Follow this voice:
{VOICE}
{personality}
- Sharpen the jokes (keep them on top of the facts); don't remove them.
- Vary rhythm; cut filler. Keep the same number of scenes and about the same length.
- Remove any of these: {", ".join(BANNED)}.
- Don't add facts, numbers or claims. Keep each scene's facts, short flag and visual_json unchanged.

SCENES:
{_scenes_to_text(checked)}

Return ONLY JSON: {{"scenes": [...], "notes": []}}""", temperature=0.5, schema=_SCENES_SCHEMA)))

        # Too short for its share: expand with explanation and analogies, never new facts.
        words_now = _words(polished)
        if words_now < EXPAND_BELOW * share:
            expanded = _parse_scenes(chat_json(f"""This OmniteK section is {words_now} words; it needs about {round(share)}.
Expand it: deepen the explanation, add a concrete example, and add scenes where a step is rushed.
Use ONLY facts from the fact sheet; add no new numbers or names. Keep every existing scene's facts,
short flag and visual_json; new scenes need their own visual_json.
{VOICE}
{UNTRUSTED_RULE}
{facts}
SCENES:
{_scenes_to_text(polished)}
Return ONLY JSON: {{"scenes": [...], "notes": []}}""", temperature=0.6, schema=_SCENES_SCHEMA))
            if _words(expanded) > words_now:
                polished = expanded

        for s in polished:
            s["beat"] = beat["title"]
        edited += polished

    # Code checks: numbers (one repair pass, only on the scenes concerned), facts, visuals, clichés.
    bad = [i for i, s in enumerate(edited) if unsupported_numbers(s["narration"], sheet)]
    if bad:
        subset = [edited[i] for i in bad]
        listing = "\n".join(f"scene {n + 1}: {', '.join(sorted(unsupported_numbers(s['narration'], sheet)))}"
                            for n, s in enumerate(subset))
        repaired = _parse_scenes(chat_json(f"""These numbers in the narration are not in the fact sheet:
{listing}
Correct each to the fact sheet's value, or rewrite the sentence without it. Change nothing else.
{UNTRUSTED_RULE}
{facts}
SCENES:
{_scenes_to_text(subset)}
Return ONLY JSON: {{"scenes": [...], "notes": []}}""", temperature=0.1, schema=_SCENES_SCHEMA))
        if len(repaired) == len(subset):
            for i, fixed in zip(bad, repaired):
                fixed["beat"] = edited[i]["beat"]
                edited[i] = fixed

    known_facts = {f["id"] for f in sheet["facts"]}
    source_urls = {s["url"] for s in sheet["sources"]}
    clip_budget = [scene_types.MAX_AI_CLIPS]
    issues, final = [], []
    for i, s in enumerate(edited, 1):
        s["facts"] = [f for f in s["facts"] if f in known_facts]
        s["visual"] = scene_types.clean_visual(s["visual"], s["narration"], source_urls, clip_budget)
        s["id"] = f"N{i}"
        nums = unsupported_numbers(s["narration"], sheet)
        if nums:
            issues.append(f"Scene {i}: number(s) not in the fact sheet: {', '.join(sorted(nums))}")
        hits = [b for b in BANNED if b in s["narration"].lower()]
        if hits:
            issues.append(f"Scene {i}: cliché: {', '.join(hits)}")
        final.append(s)
    issues += style.clean(final, "narration", tone)
    issues += style.check_hook(final)
    if pick_short(final) == 0:
        issues.append("No scenes marked for the Short")
    converted = scene_types.enforce_text_cap(final)
    if converted:
        issues.append(f"{converted} text card(s) turned into animations (over the 1-in-6 limit)")

    words = sum(len(s["narration"].split()) for s in final)
    if not 0.7 * target <= words <= 1.35 * target:
        issues.append(f"Length {words} words (~{words / WORDS_PER_MINUTE:.1f} min), target ~{target}")
    chapters = []
    for s in final:
        if s["beat"] and (not chapters or chapters[-1] != s["beat"]):
            chapters.append(s["beat"])

    return {
        "title": outline.get("title") or topic["title"],
        "structure": structure,
        "hook": outline.get("hook", ""),
        "payoff": outline.get("payoff", ""),
        "scenes": final,
        "chapters": chapters,
        "words": words,
        "est_minutes": round(words / WORDS_PER_MINUTE, 1),
        "issues": issues,
        "description": description(sheet),
        "sources": sheet["sources"],
    }


def pick_short(scenes: list[dict], most: int = 6) -> int:
    """Keep one run of consecutive Short scenes (the longest, cut to `most`); returns its length.

    Each section is written on its own, so each tends to mark itself as "the best section".
    """
    runs, start = [], None
    for i, s in enumerate(scenes + [{"short": False}]):
        if s.get("short") and start is None:
            start = i
        elif not s.get("short") and start is not None:
            runs.append((start, i))
            start = None
    best = max(runs, key=lambda r: (r[1] - r[0], -r[0]), default=None)
    keep = set(range(best[0], min(best[1], best[0] + most))) if best else set()
    for i, s in enumerate(scenes):
        s["short"] = i in keep
    return len(keep)


def description(sheet: dict) -> str:
    lines = [sheet["summary"], "", "Sources:"]
    lines += [f"- {s['title']}: {s['url']}" for s in sheet["sources"]]
    return "\n".join(lines)


def as_readable(script: dict) -> str:
    """The script as plain text, for the approval file on Telegram."""
    out = [script["title"], "=" * len(script["title"]),
           f"Structure: {script['structure']} | {script['words']} words, ~{script['est_minutes']} min", ""]
    if script["issues"]:
        out += ["CHECK THESE:"] + [f"  ! {i}" for i in script["issues"]] + [""]
    beat = None
    for s in script["scenes"]:
        if s["beat"] != beat:
            beat = s["beat"]
            out += ["", f"## {beat}"]
        v = s["visual"]
        changed = v.get("repaired_from") or v.get("converted_from")
        repaired = f" (from {changed})" if changed else ""
        out.append(f"[{s['id']}{' SHORT' if s.get('short') else ''} | {v['type']}{repaired}"
                   f" | facts {', '.join(s['facts']) or '-'}]")
        out.append(s["narration"])
    out += ["", "--- Description ---", script["description"]]
    return "\n".join(out)
