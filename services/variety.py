"""
Forces variety across automated artwork runs.

Left alone, the scene writer converges: ask an LLM for "a dark moody anime
woman with a symbolic object" every day and you get the same silver-haired
woman in the same black dress, with the colour swapped. The look barely
moved between runs even though every song was different.

So the look is rolled here, before the scene is written, from curated lists
— hair, outfit, palette, setting, prop, framing, lighting, expression — and
handed to the scene writer as fixed requirements rather than suggestions.
Each axis remembers what it recently used and avoids repeating it, so
consecutive videos cannot land on the same hair or the same dress.

The lists are deliberately all on-brand for the channel (dark, gothic,
cinematic anime); variety comes from combining them, not from drifting into
a different style.
"""
import json
import random
import time
from pathlib import Path

from config import DATA_DIR

# How many recent picks an axis refuses to repeat.
AVOID_RECENT = 6

AXES: dict[str, list[str]] = {
    "hair_colour": [
        "platinum white", "jet black", "deep crimson", "midnight blue", "ash lavender",
        "silver-grey", "wine burgundy", "dark emerald", "molten copper", "pale rose pink",
        "two-tone black and scarlet", "icy blue-white", "antique gold blonde", "deep violet",
        "smoky charcoal", "muted seafoam",
    ],
    "hair_style": [
        "waist-length and straight", "wild and windblown", "high swinging ponytail",
        "twin braids", "sharp chin-length bob", "messy shoulder-length", "elaborate updo threaded with ornaments",
        "hime cut with blunt bangs", "voluminous curls", "wet and slicked back",
        "side-swept over one eye", "half-up with loose falling strands", "very long twin tails",
        "shaved on one side, long on the other", "crown braid wrapped with chain",
    ],
    "outfit": [
        "gothic lolita dress with layered lace", "battle-worn plate armour", "tattered royal gown",
        "cropped leather biker jacket", "dark kimono with a wide obi", "military greatcoat with epaulettes",
        "sleek cyber bodysuit", "habit-like robes with a high collar", "corseted ballgown",
        "ritual robes hung with talismans", "punk harness over fishnets", "baroque noble coat with gold brocade",
        "torn stage costume with straps and buckles", "priestess vestments with wide sleeves",
        "victorian mourning dress with a veil", "oversized hooded cloak over light armour",
    ],
    "palette": [
        "crimson and antique gold", "violet and electric cyan", "emerald and tarnished bronze",
        "ice blue and silver", "blood red against black", "magenta and deep teal",
        "amber and dark umber", "dusty rose and pearl", "toxic green and charcoal",
        "sapphire and white gold", "ember orange and ash grey", "neon pink and indigo",
        "bone white and oxblood", "jade and copper",
    ],
    "setting": [
        "a ruined cathedral", "a neon-drenched back alley", "a moonlit forest",
        "a cold throne room", "a battlefield at dusk", "a rain-soaked rooftop",
        "a flooded cavern", "a desert of black glass", "a library of forbidden books",
        "a frozen lake at night", "a ballroom fallen to ruin", "a shrine gate in the dark",
        "a burning skyline", "an empty void with floating debris", "a clocktower interior",
        "a field of dead roses",
    ],
    "prop": [
        "a cracked porcelain mask", "chained wings", "an hourglass of falling light",
        "an ornate greatsword", "a dying lantern", "a bouquet of dead roses",
        "scattered tarot cards", "a broken crown", "a glowing heart held in both hands",
        "a rosary wound with thorns", "a shattered mirror shard", "a bloodied violin",
        "spectral chains", "a swarm of ember butterflies", "a caged songbird",
        "a sword driven into the ground",
    ],
    "framing": [
        "an extreme close-up of her face", "a close-up from the shoulders up",
        "a three-quarter medium shot", "a dramatic low angle looking up at her",
        "an over-the-shoulder shot as she looks back", "a stark profile view",
        "a tilted dutch-angle close-up", "a centred waist-up shot",
        "a kneeling upper-body shot",
    ],
    "lighting": [
        "hard rim light from behind", "candlelight from below", "harsh neon from one side",
        "moonlight diffused through mist", "flickering firelight", "cold blue backlight",
        "a golden shaft through a high window", "a single lightning flash",
        "bioluminescent glow", "hazy light through smoke",
    ],
    "expression": [
        "cold defiance", "quiet sorrow", "serene detachment", "a fierce snarl",
        "tearful resolve", "a wicked smirk", "a hollow thousand-yard stare",
        "prayerful calm", "exhausted relief", "unblinking challenge",
    ],
}

HISTORY_PATH = DATA_DIR / "variety_history.json"


def _load_history() -> dict:
    try:
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_history(history: dict) -> None:
    try:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_PATH.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except OSError as exc:                       # never block a run over this
        print(f"  Could not save variety history: {exc}")


def roll(history: dict | None = None) -> dict:
    """One look, avoiding each axis's recent picks. Does not record itself."""
    history = _load_history() if history is None else history
    chosen = {}
    for axis, options in AXES.items():
        recent = history.get(axis, [])[-AVOID_RECENT:]
        pool = [o for o in options if o not in recent] or options
        chosen[axis] = random.choice(pool)
    return chosen


def remember(chosen: dict) -> None:
    """Record a look so the next roll avoids it."""
    history = _load_history()
    for axis, value in chosen.items():
        history.setdefault(axis, []).append(value)
        history[axis] = history[axis][-(AVOID_RECENT * 3):]
    history["last_rolled_at"] = time.time()
    _save_history(history)


def describe(chosen: dict) -> str:
    """The block handed to the scene writer, as requirements rather than hints."""
    return (
        "THIS SONG'S LOOK — every one of these is fixed, weave them into the scene:\n"
        f"- Hair: {chosen['hair_colour']}, {chosen['hair_style']}\n"
        f"- Outfit: {chosen['outfit']}\n"
        f"- Colour palette: {chosen['palette']}\n"
        f"- Setting: {chosen['setting']}\n"
        f"- Symbolic object: {chosen['prop']}\n"
        f"- Framing: {chosen['framing']}\n"
        f"- Lighting: {chosen['lighting']}\n"
        f"- Her expression: {chosen['expression']}\n"
        "Do not substitute any of them for something more usual. If one sits oddly with "
        "the song, bend the song's imagery to fit the look rather than the other way round."
    )
