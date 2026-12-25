"""
Shared helpers of the Short's script writer (script/reel_writer.py): clichés never to say, the fact sheet as an
untrusted prompt block, the video description, and numbers spoken that the fact sheet doesn't back.

(This was the long-video writer; the widescreen 2D explainers are gone with the rest of the 2D videos,
2026-12-25. Every video is a 3D Short.)
"""
import re

from intake.text import as_untrusted
from research.factsheet import as_text

BANNED = ["in today's video", "let's dive in", "dive into", "delve", "game-changer", "game changer",
          "revolutionize", "revolutionary", "buckle up", "without further ado", "smash that", "like and subscribe",
          "ever-evolving", "landscape", "unlock the power", "seamless", "cutting-edge", "harness the power",
          "in conclusion", "the world of", "stay tuned"]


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


def description(sheet: dict) -> str:
    lines = [sheet["summary"], "", "Sources:"]
    lines += [f"- {s['title']}: {s['url']}" for s in sheet["sources"]]
    return "\n".join(lines)
