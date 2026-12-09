"""
The visual check (owner, 2026-12-09, growth plan step 5): before a Short goes out, Gemini looks at it the way a
viewer would and says what's visibly wrong, so broken frames get fixed before anyone sees them.

1. cells(): one frame from the middle of each sentence (at most MAX_CELLS, spread over the Short), put on one
   contact sheet by modal_app._qa_sheet: ONE vision call for the whole Short.
2. check(): per sentence, what a viewer would notice: things cut off, parts floating off, labels or text over each
   other or over the captions, an empty or confusing frame, a picture that doesn't show the sentence. Severity 1-3.
3. When something noticeable (FIX_AT or worse) is flagged, script/director.py restage() stages just those
   sentences again (one more call, only then), using only things already drawn for this video; fix_ranges() says
   which sentences to re-render so the stitched video stays continuous; modal_app._fix_render renders and stitches
   them in exactly (video/redo.py).
Anything failing (no quota, a bad reply) skips the check: the video goes ahead as it was.
"""
MAX_CELLS = 12
COLS = 4
FIX_AT = 2                      # severity that gets fixed automatically (1 minor, 2 noticeable, 3 bad)

_SCHEMA = {"type": "OBJECT", "properties": {"items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "cell": {"type": "INTEGER"}, "problem": {"type": "STRING"}, "severity": {"type": "INTEGER"}},
    "required": ["cell", "problem", "severity"]}}}, "required": ["items"]}


def cells(scenes: list[dict], fps: int, max_cells: int = MAX_CELLS) -> list[tuple[int, float]]:
    """(sentence number, second) for each frame on the sheet: the middle of each sentence, at most max_cells of
    them spread over the Short (the first sentence always: it's the hook)."""
    picks = list(range(len(scenes)))
    if len(picks) > max_cells:
        step = (len(picks) - 1) / (max_cells - 1)
        picks = sorted({round(i * step) for i in range(max_cells)})
    return [(i + 1, round((scenes[i]["start_frame"] + scenes[i]["frames"] * 0.55) / fps, 2)) for i in picks]


def prompt(sentences: list[tuple[int, str]]) -> str:
    listing = "\n".join(f"cell {k}: sentence {n}: \"{text}\"" for k, (n, text) in enumerate(sentences, 1))
    return f"""This sheet shows frames from a vertical cartoon explainer Short (one frame from the middle of each sentence
listed below), in reading order: cell 1 top-left, then left to right, row by row ({COLS} per row).

Look at each cell closely, the way a viewer on a phone would. Check EVERY object: are all its parts attached where
they belong (wheels under the vehicle, lids on boxes, arms on bodies)? Then report only real, visible problems:
severity 3 (bad):
- a part detached or floating away from its object (e.g. wheels hanging below a train, a lid off to the side);
- something important cut off by the frame edge; text you can't read;
severity 2 (noticeable):
- an effect, stream, arrow or flame running across a label or across the caption words at the bottom;
- labels or words on top of each other; blank placeholder shapes (plain circles or boxes standing for nothing);
- an empty or confusing frame (nothing clearly happening, or a jumble); a picture that clearly doesn't show what
  its sentence says;
severity 1 (minor): small cosmetic things.
"problem": what's wrong, in a few plain words (what and where). Cells with no real problem: leave them out.

{listing}

Return ONLY JSON: {{"items": [{{"cell": 3, "problem": "...", "severity": 2}}]}}"""


def check(sheet: bytes, sentences: list[tuple[int, str]], see_json) -> list[dict]:
    """[{"n": sentence number, "problem", "severity"}] for the problems Gemini sees on the sheet."""
    reply = see_json(prompt(sentences), [("image/jpeg", sheet)], schema=_SCHEMA)
    out = []
    for item in (reply or {}).get("items", []) or []:
        try:
            k, sev = int(item["cell"]), int(item.get("severity", 1))
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= k <= len(sentences) and str(item.get("problem") or "").strip():
            out.append({"n": sentences[k - 1][0], "problem": " ".join(str(item["problem"]).split())[:160],
                        "severity": max(1, min(3, sev))})
    return out


def _state_key(state: dict) -> str:
    """What carries over from one sentence to the next: who is on stage and what lasting state they're in."""
    import json
    keep = ("icon", "label", "kind", "role", "held_by", "fill", "open", "sunk", "size", "costume")
    actors = {aid: {k: a.get(k) for k in keep} for aid, a in (state.get("actors") or {}).items()}
    return json.dumps({"actors": actors, "set": state.get("set")}, sort_keys=True)


def fix_ranges(old: list[dict], new: list[dict], changed: list[int], aspect: str = "portrait", seed: str = "") -> list[tuple[int, int]]:
    """Which sentences to re-render, as (first, last) runs: each changed sentence, plus the ones after it until the
    stage is back to what the original video showed (so nothing pops in or out where the new part meets the old)."""
    from video import stage
    before, _ = stage.compile_beats(old, aspect, seed=seed)
    after, _ = stage.compile_beats(new, aspect, seed=seed)
    redo = set()
    for n in sorted(changed):
        i = n - 1
        redo.add(n)
        while i < len(new) - 1 and _state_key(before[i]) != _state_key(after[i]):
            i += 1
            redo.add(i + 1)
    runs, run = [], []
    for n in sorted(redo):
        if run and n != run[-1] + 1:
            runs.append((run[0], run[-1]))
            run = []
        run.append(n)
    if run:
        runs.append((run[0], run[-1]))
    return runs
