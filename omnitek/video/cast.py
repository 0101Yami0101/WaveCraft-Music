"""
Who can be on the stage, and how each one is built (drawn by render/src/reel/Cast.tsx and its parts).

Owner, 2026-12-05: characters should come from the topic and the story, "as random as possible, as much variation
as possible", never the same robots every video. So:
  - the script writer casts each part (a hacker, a bank, the NSA, your cat, the chip itself...) by choosing a role
    and any parts of its look that matter for the story (a hacker's hoodie and mask, a CEO's suit);
  - everything it leaves out is rolled here, from a seed made of the video and the character, so a character keeps
    its look through the whole video while the next video gets different ones.

Roles:
  human     a person, dressed for the part (outfit, hat, face, hair, build, skin, hair colour)
  robot     built from parts (head, body, legs, antenna): for AI, machines, automation
  animal    a cartoon animal standing up like a mascot
  creature  a living object: the thing itself (any icon) with a face, arms and legs
The names below must match the drawing code (render/src/reel/Person.tsx, Robot.tsx, Animal.tsx, Creature.tsx).
"""
import hashlib
import random

ROLES = ("human", "robot", "animal", "creature")

# Parts the writer may choose (and that are rolled when it doesn't). "none" is weighted up for accessories.
LOOKS = {
    "human": {
        "outfit": ["tshirt", "hoodie", "suit", "labcoat", "uniform", "jacket", "sweater", "overalls", "dress", "tank",
                   "hivis", "cape"],
        "hat": ["none", "cap", "beanie", "hardhat", "police", "crown", "tophat", "headset", "chef", "cowboy", "hood"],
        "face": ["none", "glasses", "sunglasses", "mask", "beard", "moustache", "monocle", "eyepatch"],
        "hair": ["short", "puff", "spiky", "long", "bald", "bun", "mohawk", "curly", "ponytail", "side"],
        "build": ["slim", "average", "broad", "round"],
    },
    "robot": {
        "head": ["box", "round", "dome", "tv", "tall"],
        "body": ["box", "round", "barrel", "slim"],
        "legs": ["legs", "treads", "wheel", "hover"],
        "antenna": ["single", "double", "dish", "none", "propeller"],
    },
    "animal": {
        "species": ["cat", "dog", "bird", "mouse", "bear", "fox", "penguin", "rabbit"],
    },
    "creature": {
        "limbs": ["dark", "white", "gold"],
        "eyes": ["googly", "dots"],
    },
}
# Colour choices, as indexes into the drawing code's palettes (always rolled; the writer doesn't pick colours).
COLOURS = {"human": {"skin": 6, "hair_color": 8, "pants": 6, "dark": 4}, "animal": {"coat": 4}}
NONE_WEIGHT = {"hat": 0.75, "face": 0.7}         # chance an accessory slot stays empty when rolled
# What a roll may pick when the script didn't ask: everyday looks only. Costumes that SAY something (a chef's hat,
# a crown, a lab coat, a uniform...) appear only when the story asks for them, so nobody wears one for no reason
# (the first video gave "the browser" a chef's hat).
ROLLABLE = {"outfit": ["tshirt", "hoodie", "jacket", "sweater", "dress", "tank"],
            "hat": ["none", "cap", "beanie"], "face": ["none", "glasses", "beard", "moustache"]}

# Words that mean a THING, not a person: such a character is cast as a living object (the thing with a face).
THING_WORDS = ("browser", "app", "website", "site", "server", "computer", "laptop", "phone", "smartphone", "tablet",
               "password", "encryption", "algorithm", "code", "software", "program", "chip", "cpu", "gpu", "processor",
               "database", "network", "router", "wifi", "email", "file", "data", "cloud", "lock", "key", "bank",
               "wallet", "card", "camera", "battery", "satellite", "car", "bitcoin", "crypto", "blockchain", "model",
               "internet", "firewall", "virus", "malware", "cookie", "tab", "search", "engine", "storage", "disk",
               "memory", "cable", "signal", "message", "chatbot", "browser's", "os", "system", "certificate", "token")


def _rng(seed: str, who: str) -> random.Random:
    return random.Random(int(hashlib.sha256(f"{seed}|{who}".encode()).hexdigest()[:16], 16))


def random_look(role: str, seed: str, who: str) -> dict:
    """A full random look for one character (the same seed and name always give the same look)."""
    rng = _rng(seed, who)
    look = {}
    for part, options in LOOKS.get(role, {}).items():
        if role == "human" and part in ROLLABLE:
            options = ROLLABLE[part]
        if part in NONE_WEIGHT:
            look[part] = "none" if rng.random() < NONE_WEIGHT[part] else rng.choice([o for o in options if o != "none"])
        else:
            look[part] = rng.choice(options)
    for part, n in COLOURS.get(role, {}).items():
        look[part] = rng.randrange(n)
    return look


def clean_look(role: str, asked) -> dict:
    """Only the parts the drawing code knows, from what the script asked for."""
    if not isinstance(asked, dict):
        return {}
    known = LOOKS.get(role, {})
    return {k: str(v).strip().lower() for k, v in asked.items() if k in known and str(v).strip().lower() in known[k]}


def is_thing(*names) -> bool:
    """True when a character's name or label says it's a thing (the browser, your password), not a person."""
    import re

    words = {w for n in names for w in re.findall(r"[a-z0-9']+", str(n or "").lower())}
    return bool(words & set(THING_WORDS))


def look_for(role: str, asked, seed: str, who: str) -> dict:
    """The script's choices, with everything else rolled."""
    return {**random_look(role, seed, who), **clean_look(role, asked)}


def menu() -> str:
    """The casting vocabulary for the script writer."""
    parts = []
    for role, looks in LOOKS.items():
        parts.append(f"  {role}: " + "; ".join(f"{k}: {'|'.join(v)}" for k, v in looks.items()))
    return "\n".join(parts)
