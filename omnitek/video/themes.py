"""
The look of an episode: OmniteK's brand colours (cyan #00FFFF on near-black,
from the logo) plus a rotating second colour and background motif, kept
different from the last couple of episodes so consecutive videos don't look
templated (one of the defences against YouTube's "inauthentic content" rule;
see PLAN.md section 8). Fonts are the brand's, fixed in render/src/theme.ts.
"""
import random

BRAND = {"bg": "#050a14", "accent": "#00e8f5", "text": "#f3f8ff", "muted": "#9fb3c8", "panel": "rgba(255,255,255,0.07)",
         # Backdrop colours: a quiet steel blue, so the cyan subjects stand out instead of melting into the set.
         "haze": "#3b5578", "glow": "#7fa8d6",
         # Meaning colours, the same in every episode: right/fast, wrong/slow, caution, highlight.
         "good": "#2ee6a6", "bad": "#ff4d6d", "warn": "#ff9f43", "gold": "#ffd166"}
# Second colours that sit well next to the brand cyan; bg2 tints the backdrop to match.
FLAVOURS = [
    {"name": "amber", "accent2": "#ffbe3d", "bg2": "#0e1a2c"},
    {"name": "coral", "accent2": "#ff7a6b", "bg2": "#121a2e"},
    {"name": "magenta", "accent2": "#ff5fa2", "bg2": "#141632"},
    {"name": "lime", "accent2": "#b8f34a", "bg2": "#0b1b28"},
    {"name": "violet", "accent2": "#a78bfa", "bg2": "#131433"},
]
MOTIFS = ["grid", "dots", "lines"]


def roll(recent: list[dict] | None = None, rng=random) -> dict:
    recent = recent or []
    used = {r.get("name") for r in recent[-2:]}
    flavour = rng.choice([f for f in FLAVOURS if f["name"] not in used] or FLAVOURS)
    last_motif = recent[-1].get("motif") if recent else None
    return {**BRAND, **flavour, "motif": rng.choice([m for m in MOTIFS if m != last_motif])}
