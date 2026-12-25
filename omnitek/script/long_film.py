"""
Filming a long-form video chapter by chapter (script/long_writer.py writes it). One Gemini film per chapter, made by
the SAME film writer as the Shorts (script/film_writer.py: brief, review, repair), with two additions sent in the
prompt only:

  - WIDESCREEN CHAPTER notes: it is one chapter of a longer 16:9 story, so it may breathe (establishing shots,
    calmer pacing) where a Short must hook in a second
  - the CONTINUITY BIBLE: the characters and places of the chapters before, so the same people, robots and rooms
    come back looking the same

Nothing in the film writer or the Shorts flow changes; a chapter's film comes back in the Shorts' own format
({"shots": [...]} per line + a world), so the same planner and engine build it.
"""
import json

from script import film_writer

LONG_NOTES = """
THIS FILM IS ONE CHAPTER OF A LONGER WIDESCREEN VIDEO (16:9, wider than tall; the whole video runs several minutes):
- the frame is wide: stage things side by side, and use wide establishing shots when the story arrives somewhere new
- it may breathe: a chapter opens on where we are, then the action; no rush to hook in the first second (that rule is
  for Shorts), but every shot still shows what its line says
- OMNI the host stays out of the story, as always
"""
NOT_LAST = """- this chapter does NOT end the video: its last shot leads on to what comes next (no goodbye, no closing
  question, no "subscribe")
"""


def bible(worlds: list[dict]) -> str:
    """The continuity bible from the chapters filmed so far: their cast (ids and looks) and places."""
    cast, places = {}, {}
    for w in worlds:
        for c in w.get("cast") or []:
            if isinstance(c, dict) and c.get("id") and c["id"] != "omni":
                cast.setdefault(c["id"], {k: c[k] for k in ("id", "kind", "role", "look", "personality") if k in c})
        for p in w.get("places") or []:
            if isinstance(p, dict) and p.get("id"):
                places.setdefault(p["id"], {k: p[k] for k in ("id", "kind", "style", "size", "time", "ground") if k in p})
    if not cast and not places:
        return ""
    return ("\nCONTINUITY (earlier chapters of this video): reuse these characters EXACTLY - same id, kind and look - "
            "whenever they appear, and these places when the story returns to them:\n"
            f"CAST: {json.dumps(list(cast.values()), ensure_ascii=False)}\n"
            f"PLACES: {json.dumps(list(places.values()), ensure_ascii=False)}\n")


def film_chapter(title: str, lines: list[str], before: list[dict], ask=None, last: bool = False
                 ) -> tuple[list, dict, list[str]]:
    """(shots per line, world, notes) for one chapter, continuing the worlds `before` it. Checked for a WIDE frame,
    and only the `last` chapter is held to the Shorts' closing rule (its question ends on a wide shot)."""
    ask = ask or film_writer._ask
    prompt = film_writer.brief(title, lines) + LONG_NOTES + ("" if last else NOT_LAST) + bible(before)
    shots, world = film_writer._take(ask(prompt, temperature=0.7, budget=900))
    if not shots or not world.get("objects"):
        raise RuntimeError(f"Gemini's film for {title!r} came back empty")
    notes = film_writer.review(shots, world, lines, ask)
    shots, world, more = film_writer.repair(shots, world, lines, ask, checks={"frame": "wide", "closing": last})
    return shots, world, notes + more


def add_films(script: dict, ask=None) -> list[str]:
    """Every chapter of a long script gets its film: "film" on each line and "film_world" on the chapter.
    -> notes for the owner's checklist."""
    worlds, notes = [], []
    for i, ch in enumerate(script["chapters"], 1):
        story = [b for b in ch["beats"] if not b.get("cta")]       # the closing subscribe line is OMNI's, not filmed
        lines = [b["say"] for b in story]
        shots, world, more = film_chapter(f"{script['title']} - chapter {i}: {ch['title']}", lines, worlds, ask,
                                          last=i == len(script["chapters"]))
        for b, shot in zip(story, shots):
            b["film"] = shot
        ch["film_world"] = world
        worlds.append(world)
        notes += [f"chapter {i}: {n}" for n in more[:6]]
    return notes[:30]


def chapter_script(script: dict, i: int) -> dict:
    """Chapter i (0-based) of a filmed long script in the shape the Shorts' film pipeline builds from: its lines as
    "beats" (each with its "film") and its "film_world". No thumbnail words, so no Shorts hook card is drawn."""
    ch = script["chapters"][i]
    return {"title": f"{script['title']} - {ch['title']}", "format": "long_chapter", "chapter": i + 1,
            "chapters": len(script["chapters"]),
            "beats": [dict(b) for b in ch["beats"]], "film_world": ch["film_world"],
            "description": script.get("description", ""), "sources": script.get("sources", [])}
