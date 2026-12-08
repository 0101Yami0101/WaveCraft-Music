"""
The director: once a Short's words are final, every sentence is storyboarded and staged to show exactly what it
says (owner, 2026-12-07: "the video should show what exactly is meant by the dialog, not just show an item and hover
it around"; "as much animation as needed to accurately depict the exact scene"; "the objects should be as accurate
as possible").

One Gemini call for the whole Short. For each sentence it writes
  picture   what a viewer literally sees (the real subject doing the real thing, in order), then
  do_json   the stage actions that make exactly that picture happen, as many as it needs, timed inside the sentence.
The writer's staging is its draft. The code compiles and checks the result, and a sentence whose new staging doesn't
parse keeps its draft; the whole pass is kept only if it's no worse than the draft by the code's own checks.
"""
import json

from intake.text import UNTRUSTED_RULE

_SCHEMA = {"type": "OBJECT", "properties": {"beats": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"}, "picture": {"type": "STRING"}, "do_json": {"type": "STRING"}},
    "required": ["n", "picture", "do_json"]}}}, "required": ["beats"]}


def _problems(beats: list[dict]) -> int:
    """How many staging problems the code finds (the same checks the writer's repair pass uses)."""
    from script import reel_writer
    found = [p for i, b in enumerate(beats, 1) for p in reel_writer._staging_problems(i, b["do"], first=i == 1)]
    found += [p for p in reel_writer._story_problems(beats) if "introduces" not in p]     # wording isn't staging
    return len(found)


def prompt(beats: list[dict], title: str) -> str:
    from video import stage
    listing = "\n".join(f"{i}. say: {b['say']}\n   do: {json.dumps(b['do'], ensure_ascii=False)}"
                        for i, b in enumerate(beats, 1))
    return f"""You are the DIRECTOR of a cartoon explainer Short ("{title}"). Every sentence the narrator says must be
SHOWN on screen so clearly that someone watching with the sound off understands it.
{UNTRUSTED_RULE}

For EACH sentence:
1. "picture": in 1-2 sentences, what the viewer literally sees during it: the REAL subject (the actual satellite,
   chip, bank, person, animal) doing the ACTUAL thing the sentence says, step by step. Literal and concrete; for an
   abstract idea, one obvious visual metaphor.
2. "do_json": the stage actions that make exactly that picture happen, in order, timed with "at"/"dur" when steps
   follow each other. Use as many as the picture needs (often 2-5): several events in a sentence = several actions.

RULES:
- ACCURATE THINGS: name objects exactly with "thing" ("air intake scoop", "xenon fuel tank"), and particles as the
  real stuff ("air", "fuel droplets", "water", "dollar bills"). Never a stand-in: no number tiles for air, no word
  tiles for things, no unrelated object pushing or holding something.
- Surroundings (air, the atmosphere, space, water, the weather) are the backdrop plus particles ("absorb", "emit",
  "rain" with the real stuff), never an object standing in for them.
- A MACHINE AND ITS PARTS ARE ONE THING: name the parts in its "thing" ("satellite with a front air scoop and a
  rear ion thruster") and show the process ON it: air "absorb"ed into its front, thrust "emit"ted out of its back
  with "dir", its engine "glow"ing. Never split a machine into separate floating parts.
- PACE: something new happens on screen at least every 2 seconds; spread a long sentence's actions with "at".
- NUMBERS: a "number" thing only for THE number the Short is about, at most once in the whole Short. Show amounts
  through the picture instead (a tank draining, a pile growing, something tiny vs huge).
- PEOPLE look like who they are: a real person or anyone with a nationality gets "look" with their "origin" (and a
  real person's actual skin, hair_color, hair, facial hair, glasses); never a cultural or religious look they
  don't have.
- Numbers ("number") only when the sentence says that number; word tiles ("words") only for literal example text
  being processed.
- Everything on stage is part of this sentence's picture: "remove" what it no longer needs. At most 3 things at once.
- It's a TALL PHONE SCREEN: things side by side get small. Prefer 1-2 things on stage; make the sentence's subject
  "size": "big"; a third thing only when the picture really needs it.
- Continuity: the same ids for the same things from sentence to sentence; a character stays the same character.
- No decoration: spin, jump, wobble, flip, float and squash only when the sentence's meaning IS that movement or
  emotion (celebrating, panicking, spinning out of control); never just to keep something moving.
- The first sentence gets a "backdrop" (the place); change it when the story moves somewhere else.
- The CURRENT staging below is a draft: keep what already shows its sentence well, fix the rest.

{stage.prompt_menu()}

SENTENCES WITH THE CURRENT STAGING:
{listing}

Return ONLY JSON: {{"beats": [{{"n": 1, "picture": "...", "do_json": "[...]"}}]}}"""


def direct(beats: list[dict], title: str, chat_json) -> tuple[list[dict], str]:
    """(the beats with their new staging and picture, a note). On any failure the beats come back unchanged."""
    if not beats:
        return beats, ""
    try:
        reply = chat_json(prompt(beats, title), temperature=0.5, schema=_SCHEMA)
    except Exception as exc:
        return beats, f"director skipped ({type(exc).__name__})"
    staged = [dict(b) for b in beats]
    changed = 0
    for item in (reply or {}).get("beats", []) or []:
        try:
            i = int(item["n"]) - 1
            do = json.loads(item.get("do_json") or "[]")
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= i < len(staged):
            continue
        do = [do] if isinstance(do, dict) else do
        do = [a for a in do if isinstance(a, dict)] if isinstance(do, list) else []
        if do:
            staged[i]["do"] = do
            staged[i]["picture"] = " ".join(str(item.get("picture", "")).split())[:400]
            changed += 1
    if not changed:
        return beats, "director: no usable staging came back"
    before, after = _problems(beats), _problems(staged)
    if after > before:
        return beats, f"director's staging had more problems ({after} vs {before}); kept the writer's"
    return staged, f"director staged {changed} sentence(s)"
