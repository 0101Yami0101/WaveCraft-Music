"""
A fresh song brief for every run that nobody asked for anything in.

Every song belongs to one of the channel's five playlist families (Rap,
Hip-Hop, Metal, Rock, Country) and is rolled inside it: one or two of that
family's subgenres (nu metal, thrash metal, outlaw country, drill rap...),
sometimes with a crossover colour from another family, a BPM drawn from the
primary subgenre's own range, a groove, a key, a time signature that suits
the subgenre, two moods, a theme, and the family's own vocals, lead
instruments and production. The LLM turns the roll into a natural-language
brief in the shape services/music.py and bg_process/bg.py already consume.

Variety is enforced in two places, because each alone is not enough:

  - the roll: the last two families sit out, and every list remembers its
    recent picks and refuses them, so consecutive songs cannot share a
    subgenre, a theme or a lead instrument;
  - the brief: the LLM is shown the recent briefs and told not to echo them,
    and a written brief that still overlaps a recent one too much is thrown
    away and the song re-rolled.

Nothing here may stop the daily run: if the LLM fails, or keeps writing
near-copies, the roll is written out by a plain template instead.

    brief, roll = make_brief()     # before generating the song
    remember(roll, brief)          # once the song actually exists
"""
import json
import random
import re
import time

from config import DATA_DIR
from services import llm

HISTORY_PATH = DATA_DIR / "song_brief_history.json"

AVOID_RECENT_GENRES = 24      # individual subgenres; several songs before one can return
AVOID_RECENT_FAMILIES = 2     # the last two families sit out, so all five rotate
AVOID_RECENT = 8              # every other list
RECENT_BRIEFS = 15            # briefs shown to the LLM and checked for overlap
SIMILARITY_LIMIT = 0.3        # word overlap (Jaccard) above which a brief counts as a rerun
MAX_REROLLS = 3

SECOND_SUBGENRE_CHANCE = 0.5  # blend two subgenres of the same family
CROSSOVER_CHANCE = 0.35       # colour the song with a subgenre from another family
AGAINST_GRAIN_CHANCE = 0.6    # the emotion is one the family's songs rarely have
STRAIGHT_CHANCE = 0.25        # no style twist: the genre played straight

# What each family's songs drift back to when nobody stops them. An
# against-the-grain song is told to stay away from all of it, so metal isn't
# always "rise up and fight" and country isn't always trucks and beer.
USUAL: dict[str, dict] = {
    "rap": {"moods": {"swaggering", "defiant", "menacing", "furious", "triumphant"},
            "lyrics": "flexing money and success, being the best, haters, coming up from nothing"},
    "hip-hop": {"moods": {"swaggering", "carefree", "hypnotic", "triumphant", "playful"},
                "lyrics": "vibing, flexing, the grind paying off, partying"},
    "metal": {"moods": {"defiant", "furious", "triumphant", "epic", "menacing", "rebellious"},
              "lyrics": "rising up, fighting back, fire and war, breaking chains, being unstoppable"},
    "rock": {"moods": {"rebellious", "defiant", "euphoric", "carefree", "furious", "triumphant",
                       "epic", "uplifting"},
             "lyrics": "rebellion, breaking free, living fast, wild nights"},
    "country": {"moods": {"nostalgic", "bittersweet", "carefree", "romantic", "wistful"},
                "lyrics": "trucks, beer, small towns, the hometown sweetheart, Friday nights"},
}

# The channel's five playlists. Each subgenre carries its own BPM range, so a
# thrash song is never rolled at 70 BPM and a doom song never at 190.
FAMILIES: dict[str, dict] = {
    "rap": {
        "label": "Rap",
        "subgenres": {
            "boom bap rap": (84, 96), "trap rap": (130, 160), "drill rap": (138, 146),
            "UK drill rap": (138, 145), "grime rap": (138, 142), "horrorcore rap": (80, 100),
            "emo rap": (130, 160), "cloud rap": (60, 80), "conscious rap": (85, 100),
            "gangsta rap": (88, 100), "West Coast rap": (90, 100), "Memphis rap": (65, 80),
            "phonk rap": (130, 150), "battle rap": (88, 100), "jazz rap": (84, 96),
            "Southern rap": (70, 80), "crunk rap": (70, 80), "rage rap": (140, 170),
            "East Coast rap": (88, 98), "rap rock": (95, 120),
        },
        "time_signatures": [("4/4", 96), ("6/8", 4)],
        "instrument": [
            "808 bass", "rolling trap hi-hats", "dusty boom bap drum break", "vinyl soul sample",
            "dark piano loop", "orchestral string stabs", "choir sample", "eerie bells",
            "distorted 808", "analog synth lead", "music box loop", "church organ",
            "flute loop", "turntable scratches", "brass stabs", "detuned synth pluck",
            "sliding 808 glides", "cowbell", "gritty guitar loop", "harpsichord",
        ],
        "vocals": [
            "a hard-hitting male rapper with punchy, clipped bars",
            "a fast, technical female rapper", "a gravelly, menacing male flow",
            "a laid-back, behind-the-beat male flow", "two rappers trading verses",
            "a melodic, auto-tuned rap flow", "an aggressive shouted delivery with ad-libs",
            "a calm, storytelling flow that speeds up at the climax",
            "a confident female rapper with a sung hook", "a whispered, eerie flow",
        ],
        "production": [
            "a crisp modern mix with heavy sub-bass", "dusty, sample-heavy 90s grit",
            "a dark, cavernous low end", "a distorted, blown-out loudness",
            "a cold, minimal mix with lots of space", "warm vinyl crackle",
            "a cinematic, wide soundstage", "lo-fi cassette saturation",
        ],
    },
    "hip-hop": {
        "label": "Hip-Hop",
        "subgenres": {
            "modern hip-hop": (85, 100), "boom bap hip-hop": (86, 96), "lo-fi hip-hop": (70, 90),
            "jazz hip-hop": (84, 96), "alternative hip-hop": (85, 110), "melodic hip-hop": (130, 150),
            "old-school hip-hop": (95, 110), "G-funk hip-hop": (88, 98), "hip-hop soul": (80, 95),
            "orchestral hip-hop": (80, 95), "trap hip-hop": (130, 150), "funk hip-hop": (95, 108),
            "cinematic hip-hop": (75, 92), "afro hip-hop": (100, 115), "abstract hip-hop": (80, 100),
            "chill hip-hop": (75, 90),
        },
        "time_signatures": [("4/4", 95), ("6/8", 5)],
        "instrument": [
            "Rhodes electric piano", "upright jazz bass", "muted trumpet", "tenor saxophone",
            "soul vocal chops", "funky slap bass", "talkbox", "G-funk whistle synth",
            "dusty drum break", "808 bass", "string section", "wah-wah guitar",
            "vinyl sample loop", "vibraphone", "Hammond organ", "sitar sample",
            "brass section", "kalimba", "piano loop", "warm analog synth pads",
        ],
        "vocals": [
            "a smooth, confident male rapper with a sung chorus", "a female rapper with a soulful hook",
            "a laid-back male flow and a gospel-tinged chorus", "rapped verses with a crooned R&B hook",
            "a rapper and a singer trading sections", "a melodic sing-rap vocal",
            "a playful, bouncy flow", "a reflective, conversational flow",
        ],
        "production": [
            "warm vinyl and tape", "a polished modern mix", "a live-band feel",
            "a dusty, sample-chopped sound", "a glossy, wide mix", "a late-night lo-fi haze",
            "a punchy, head-nodding drum mix", "a lush, layered soundstage",
        ],
    },
    "metal": {
        "label": "Metal",
        "subgenres": {
            "nu metal": (90, 110), "death metal": (160, 220), "melodic death metal": (150, 190),
            "thrash metal": (170, 210), "black metal": (160, 220), "symphonic metal": (110, 160),
            "power metal": (150, 190), "metalcore": (120, 170), "deathcore": (110, 160),
            "djent metal": (100, 140), "progressive metal": (110, 160), "doom metal": (55, 75),
            "sludge metal": (60, 85), "groove metal": (100, 130), "industrial metal": (110, 135),
            "folk metal": (130, 175), "heavy metal": (120, 160), "speed metal": (180, 220),
            "alternative metal": (95, 130), "rap metal": (90, 110), "gothic metal": (80, 120),
            "post-metal": (70, 110), "melodic metalcore": (130, 170), "viking metal": (110, 150),
        },
        "time_signatures": [("4/4", 75), ("6/8", 12), ("3/4", 5), ("7/8", 4), ("5/4", 4)],
        "instrument": [
            "drop-tuned seven-string guitar", "twin harmonised lead guitars",
            "palm-muted chugging rhythm guitar", "tremolo-picked guitar", "shredding guitar solo",
            "double-kick drums", "blast beats", "growling distorted bass", "full symphony orchestra",
            "choir", "church pipe organ", "dark synth pads", "industrial samples", "solo violin",
            "cello", "hurdy-gurdy", "bagpipes", "taiko drums", "turntable scratches", "slap bass",
            "clean arpeggiated guitar", "piano", "war horns",
        ],
        "vocals": [
            "deep guttural growls", "high black-metal shrieks",
            "growled verses with a soaring clean chorus", "a powerful operatic soprano",
            "a high, wailing power-metal tenor", "shouted thrash vocals with gang shouts",
            "rapped verses into a screamed chorus", "a dark clean baritone with harsh backing screams",
            "a male-female beauty-and-beast duet", "hardcore screams and a melodic clean hook",
            "a raspy, half-sung nu-metal vocal",
        ],
        "production": [
            "a crushing modern mix with tight drums", "a raw, cold, lo-fi sound",
            "a huge cinematic soundstage", "a 1980s analog metal sound", "a thick, fuzzed-out wall",
            "a surgical, hyper-tight modern mix", "a live-in-the-room thrash energy",
            "a dark, cavernous reverb",
        ],
    },
    "rock": {
        "label": "Rock",
        "subgenres": {
            "hard rock": (110, 140), "alternative rock": (100, 140), "punk rock": (160, 200),
            "pop-punk rock": (150, 190), "grunge rock": (90, 130), "post-grunge rock": (90, 120),
            "garage rock": (130, 170), "classic rock": (100, 140), "blues rock": (80, 120),
            "southern rock": (95, 130), "stoner rock": (70, 100), "psychedelic rock": (90, 125),
            "indie rock": (110, 150), "post-punk rock": (130, 160), "emo rock": (140, 180),
            "post-hardcore rock": (130, 180), "progressive rock": (90, 140), "arena rock": (110, 135),
            "glam rock": (110, 140), "math rock": (120, 170), "shoegaze rock": (90, 125),
            "surf rock": (150, 180), "gothic rock": (110, 140),
        },
        "time_signatures": [("4/4", 84), ("6/8", 9), ("3/4", 3), ("7/8", 2), ("5/4", 2)],
        "instrument": [
            "overdriven electric guitar", "clean jangly guitar", "fuzz guitar", "slide guitar",
            "twelve-string acoustic guitar", "Hammond organ", "piano", "driving picked bass",
            "harmonica", "wah-wah guitar solo", "talkbox", "mellotron", "string section",
            "saxophone", "spring-reverb surf guitar",
            "chorused guitar arpeggios", "baritone guitar", "analog synth",
        ],
        "vocals": [
            "a raspy male rock vocal", "a powerful belted female vocal", "a gritty, snarling punk vocal",
            "a soaring arena-rock tenor", "a moody baritone", "gang vocals on the chorus",
            "a cracked, emotional emo vocal", "a cool, detached post-punk delivery",
            "a bluesy, soulful wail", "a male-female duet",
        ],
        "production": [
            "warm analog tape", "a huge stadium mix", "raw one-take garage energy",
            "a 1970s live-band room", "a crisp modern rock mix", "a fuzzy, saturated wall of sound",
            "a dry, punchy 90s mix", "a spacious, reverb-soaked sound",
        ],
    },
    "country": {
        "label": "Country",
        "subgenres": {
            "outlaw country": (90, 120), "honky-tonk country": (100, 130),
            "bluegrass country": (120, 160), "country rock": (100, 135), "americana country": (80, 115),
            "red dirt country": (95, 125), "country pop": (95, 125), "alt-country": (85, 120),
            "western swing country": (120, 150), "bro-country": (90, 110),
            "southern gothic country": (65, 95), "Texas country": (100, 130), "country folk": (75, 105),
            "cowboy western country": (80, 110), "country blues": (70, 100),
            "chill acoustic country": (70, 95),
        },
        "time_signatures": [("4/4", 72), ("3/4", 18), ("6/8", 10)],
        "instrument": [
            "pedal steel guitar", "fiddle", "banjo", "mandolin", "dobro", "twangy Telecaster",
            "acoustic guitar", "upright bass", "harmonica", "honky-tonk piano", "accordion",
            "lap steel guitar", "twelve-string guitar",
            "Hammond organ", "string section", "baritone guitar", "washboard",
        ],
        "vocals": [
            "a weathered male baritone", "a warm, twangy female lead", "a male-female country duet",
            "a smooth Nashville crooner", "a gritty outlaw drawl", "close three-part harmonies",
            "a breathy, intimate female vocal", "a storytelling, half-spoken male vocal",
        ],
        "production": [
            "a warm, live-in-one-room sound", "a polished Nashville mix", "dusty analog tape",
            "a sparse front-porch recording", "a big, modern country-rock mix",
            "a late-night barroom sound", "a wide, sunset-cinematic soundstage",
        ],
    },
}

# Odd meters only where the subgenre really goes there; a 7/8 punk song is a mistake.
ODD_METER_GENRES = {
    "progressive metal", "djent metal", "post-metal", "black metal", "deathcore", "metalcore",
    "math rock", "progressive rock", "post-hardcore rock", "alternative metal",
}
ODD_METERS = {"5/4", "7/8"}

# Every subgenre, for history checks and tests.
GENRES = [g for fam in FAMILIES.values() for g in fam["subgenres"]]

# Lists shared by every family.
AXES: dict[str, list[str]] = {
    "mood": [
        "euphoric", "bittersweet", "defiant", "melancholic", "playful", "menacing", "triumphant",
        "dreamy", "nostalgic", "feverish", "serene", "mischievous", "haunting", "romantic",
        "rebellious", "hopeful", "anxious", "swaggering", "tender", "epic", "wistful", "furious",
        "hypnotic", "sultry", "carefree", "solemn", "eerie", "uplifting", "brooding", "jubilant",
        "depressed", "numb", "lovesick", "grieving", "goofy", "awkward", "heartbroken", "peaceful",
        "lonely", "guilty", "homesick", "giddy", "jealous", "exhausted", "content", "ashamed",
        "absurd", "grateful", "paranoid", "self-mocking", "vulnerable", "bored", "smitten",
    ],
    "theme": [
        "a lighthouse keeper's last night", "racing the sunrise on a motorbike",
        "a letter never sent", "dancing alone in an empty mall", "a city that sleeps by day",
        "first snow in a small town", "a ghost who doesn't know they're gone",
        "leaving home at nineteen", "a heist that goes wonderfully right",
        "a festival in the desert", "the last arcade in town", "two rivals who became friends",
        "a train that never stops", "the summer that changed everything",
        "an astronaut missing Earth", "a witches' market at midnight", "rain on a tin roof",
        "a mother's lullaby", "losing and finding faith", "a pirate radio station",
        "street food at 2am", "an old photograph", "fighting a storm at sea",
        "a robot learning to feel", "a wedding in a thunderstorm", "a kingdom under the sea",
        "burning bridges without regret", "a road trip with no destination",
        "the quiet after a war", "a lucky coin", "insomnia under streetlights",
        "climbing a mountain at dawn", "a carnival that appears once a century",
        "a forbidden library", "learning to let go", "the last dance of the night",
        "a garden growing through concrete", "a duel at high noon",
        "a secret only the moon knows", "a heartbeat in slow motion", "found family",
        "cooking for someone you lost", "the ocean calling someone home",
        "going back in time to fix one mistake", "a dive bar in the rain",
        "a revolution that starts with one song", "a fox spirit in a bamboo forest",
        "a stargazer's map", "running from your past self", "a homecoming parade",
        "a small-town legend", "a debt that has to be paid", "a fighter's last round",
        "a truck stop at 3am", "the crew that came up together",
        "a houseplant that won't die", "the morning after a breakup", "a group chat gone quiet",
        "being the last one awake at a party", "a grandmother's recipe", "a dead-end job",
        "therapy on a Tuesday", "a dog who waits by the door", "a hospital waiting room",
        "moving back in with your parents", "an argument about nothing", "a first apartment",
        "a friend who moved overseas", "a video game you can't beat", "a broken washing machine",
        "an unanswered voicemail", "getting sober", "a crush on the barista",
        "a funeral where everyone laughed", "a sibling rivalry", "burnout",
        "the night shift", "a long-distance call at 4am", "an old band that never made it",
    ],
    "angle": [
        "a confession", "a story told in third person", "a letter to someone", "an apology",
        "an argument with yourself", "a list of small things", "a conversation between two people",
        "a joke that turns sad halfway", "a prayer to something that doesn't answer",
        "advice to a younger self", "a voicemail", "a toast", "a goodbye", "a dare",
        "a news report from inside the story", "a lullaby to someone grown",
        "the same night told from the end backwards", "a rant that slowly softens",
    ],
    "twist": [
        "an old-school sound with a modern production twist",
        "a modern sound played on vintage instruments with an old recording feel",
        "a stripped-back, almost acoustic take on the genre",
        "a cinematic orchestral take on the genre",
        "an unusually fast, breathless vocal delivery",
        "an unusually slow, heavy, dragging take",
        "a danceable, groovy take on the genre",
        "a lo-fi, intimate bedroom take",
        "an epic, maximal take with choir and layers",
        "an electronic edge: synths and programmed beats under the band",
        "a playful, tongue-in-cheek take",
        "soft, pretty verses against the genre's full weight in the chorus",
        "a sparse, minimal take with lots of silence",
        "a gospel or soul colour in the vocals",
    ],
    "structure": [
        "an a cappella opening line", "a key change for the final chorus",
        "a half-time breakdown before the last chorus", "a long instrumental solo in the middle",
        "a call-and-response chorus", "a false ending, then a surprise outro",
        "a slow intro that explodes into full tempo", "a bridge at double tempo",
        "hushed verses against an explosive chorus", "an instrumental hook between every section",
        "a spoken interlude over the bridge", "an outro that fades on a repeating chant",
        "a drum break", "an unaccompanied vocal bridge", "stop-time riffs in the verses",
        "a beat switch halfway through", "a final chorus with everything dropped but the vocal",
        "a cold open straight into the hook",
    ],
    "groove": [
        "straight and steady", "a half-time feel", "double-time sections against a straight verse",
        "a swung, shuffling groove", "a syncopated push-and-pull groove",
        "a stomping, heavy downbeat", "a bouncing, head-nodding pocket",
        "a laid-back groove behind the beat", "a relentless, driving pulse",
    ],
}
# Instrument, vocals and production come from the rolled family, so a
# country song never gets blast beats.
FAMILY_AXES = ("instrument", "vocals", "production")

# How many distinct picks each list contributes to one song.
PICKS = {"mood": 2, "theme": 1, "vocals": 1, "instrument": 2, "production": 1, "structure": 1,
         "groove": 1, "angle": 1, "twist": 1}

# Names for a BPM, so the brief can say "driving" as well as "128 BPM".
TEMPO_NAMES = [(80, "slow"), (96, "laid-back"), (112, "mid-tempo"), (130, "driving"),
               (155, "fast"), (185, "frantic"), (10_000, "breakneck")]
NOTES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def tempo_name(bpm: int) -> str:
    return next(name for top, name in TEMPO_NAMES if bpm < top)


def family_of(genre: str) -> str | None:
    return next((key for key, fam in FAMILIES.items() if genre in fam["subgenres"]), None)


# Mostly English. A bilingual song weaves short lines of a second language
# through the English.
BILINGUAL_CHANCE = 0.25
# A subgenre with a home language reaches for it when the song is bilingual.
GENRE_LANGUAGE: dict[str, str] = {}
SECOND_LANGUAGES = [
    "Japanese", "Spanish", "Korean", "Hindi", "Portuguese", "French", "Punjabi", "Arabic",
    "Tagalog", "Italian", "Mandarin", "Turkish", "Russian", "Swahili", "German", "Yoruba",
]


def roll_language(genres=(), recent=(), rng=random) -> str:
    """'English', or 'English with <language>' about a quarter of the time."""
    if rng.random() >= BILINGUAL_CHANCE:
        return "English"
    native = [GENRE_LANGUAGE[g] for g in genres if g in GENRE_LANGUAGE]
    if native:
        return f"English with {rng.choice(native)}"
    pool = [l for l in SECOND_LANGUAGES if f"English with {l}" not in recent] or SECOND_LANGUAGES
    return f"English with {rng.choice(pool)}"


_BRIEF_SCHEMA = {
    "type": "OBJECT",
    "properties": {"brief": {"type": "STRING"}},
    "required": ["brief"],
}


# ============================================================
# HISTORY
# ============================================================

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
        print(f"  Could not save song brief history: {exc}")


def remember(chosen: dict, brief: str) -> None:
    """Record a song's roll and brief so the next ones avoid them."""
    history = _load_history()
    for key in ("family", "genres", *PICKS, "tempo", "key", "language"):
        if key not in chosen:                    # a roll saved before the key existed
            continue
        values = chosen[key] if isinstance(chosen[key], list) else [chosen[key]]
        values = [v for v in values if v]        # "" = no twist this time
        history.setdefault(key, []).extend(values)
        history[key] = history[key][-(AVOID_RECENT_GENRES * 2):]
    history.setdefault("briefs", []).append(brief)
    history["briefs"] = history["briefs"][-RECENT_BRIEFS:]
    history["last_rolled_at"] = time.time()
    _save_history(history)


# ============================================================
# ROLL
# ============================================================

def _pick(options: list, recent: list, n: int, rng) -> list:
    """n distinct options, avoiding `recent`; falls back to the full list when too few are left."""
    pool = [o for o in options if o not in recent]
    if len(pool) < n:
        pool = list(options)
    return rng.sample(pool, n)


def _time_signature(family: dict, primary: str, rng) -> str:
    weighted = [(sig, w) for sig, w in family["time_signatures"]
                if primary in ODD_METER_GENRES or sig not in ODD_METERS]
    signatures, weights = zip(*weighted)
    return rng.choices(signatures, weights=weights)[0]


def roll(history: dict | None = None, rng=random) -> dict:
    """One song, inside one family, avoiding each list's recent picks. Does not record itself."""
    history = _load_history() if history is None else history
    recent_families = history.get("family", [])[-AVOID_RECENT_FAMILIES:]
    family_key = rng.choice([f for f in FAMILIES if f not in recent_families] or list(FAMILIES))
    family = FAMILIES[family_key]

    recent_genres = history.get("genres", [])[-AVOID_RECENT_GENRES:]
    own = list(family["subgenres"])
    primary = _pick(own, recent_genres, 1, rng)[0]
    genres = [primary]
    if rng.random() < SECOND_SUBGENRE_CHANCE:
        genres += _pick([g for g in own if g != primary], recent_genres, 1, rng)
    if rng.random() < CROSSOVER_CHANCE:
        other = FAMILIES[rng.choice([f for f in FAMILIES if f != family_key])]
        genres += _pick(list(other["subgenres"]), recent_genres, 1, rng)

    chosen = {"family": family_key, "genres": genres}
    for axis, n in PICKS.items():
        options = family[axis] if axis in FAMILY_AXES else AXES[axis]
        chosen[axis] = _pick(options, history.get(axis, [])[-AVOID_RECENT * n:], n, rng)
        if n == 1:
            chosen[axis] = chosen[axis][0]

    # Against the grain: the leading emotion is one this family's songs rarely
    # have (a depressed metal song, a tender drill track, a goofy country song).
    chosen["against_grain"] = rng.random() < AGAINST_GRAIN_CHANCE
    if chosen["against_grain"]:
        pool = [m for m in AXES["mood"]
                if m not in USUAL[family_key]["moods"] and m != chosen["mood"][1]]
        chosen["mood"][0] = _pick(pool, history.get("mood", [])[-AVOID_RECENT * 2:], 1, rng)[0]
    if rng.random() < STRAIGHT_CHANCE:
        chosen["twist"] = ""

    lo, hi = family["subgenres"][primary]
    chosen["bpm"] = rng.randint(lo, hi)
    chosen["tempo"] = tempo_name(chosen["bpm"])
    keys = [f"{n} {m}" for n in NOTES for m in ("major", "minor")]
    chosen["key"] = _pick(keys, history.get("key", [])[-6:], 1, rng)[0]
    chosen["time_signature"] = _time_signature(family, primary, rng)
    chosen["language"] = roll_language(genres, history.get("language", [])[-4:], rng)
    return chosen


def family_label(chosen: dict) -> str:
    return FAMILIES.get(chosen.get("family"), {}).get("label") or "Music"


def blend(chosen: dict) -> str:
    """'nu metal + thrash metal', with a crossover marked as a colour."""
    own = [g for g in chosen["genres"] if family_of(g) == chosen.get("family")]
    colour = [g for g in chosen["genres"] if g not in own]
    text = " + ".join(own or chosen["genres"])
    return f"{text}, coloured by {' and '.join(colour)}" if colour and own else text


def emotion_note(chosen: dict) -> str:
    """The song's emotional core, and what the family's songs usually say instead."""
    usual = USUAL.get(chosen.get("family"), {})
    note = (f"The lyrics' emotional core is {chosen['mood'][0]}, with an undercurrent of "
            f"{chosen['mood'][1]}, told as {chosen.get('angle', 'a story')}.")
    if chosen.get("against_grain") and usual:
        note += (f" This goes AGAINST the grain: {family_label(chosen)} lyrics usually go to "
                 f"{usual['lyrics']}. Not this song. The sound stays fully {family_label(chosen)}; "
                 f"the words feel {chosen['mood'][0]}, and that clash is the point.")
    elif usual:
        note += f" Still avoid the stock {family_label(chosen)} lyric: {usual['lyrics']}."
    return note


def describe(chosen: dict) -> str:
    """The roll as fixed requirements for the brief writer."""
    return (
        f"- Family: {family_label(chosen)} (this song goes in the channel's "
        f"{family_label(chosen).upper()} playlist and must clearly be a {family_label(chosen)} song)\n"
        f"- Subgenres: {blend(chosen)}\n"
        f"- Tempo: {chosen['tempo']}, {chosen['bpm']} BPM; groove: {chosen.get('groove', 'straight')}\n"
        f"- Key: {chosen['key']}; time signature {chosen['time_signature']}\n"
        f"- Mood: {chosen['mood'][0]}, with an undercurrent of {chosen['mood'][1]}\n"
        f"- Theme: {chosen['theme']}\n"
        f"- Vocals: {chosen['vocals']}\n"
        f"- Lead instruments: {chosen['instrument'][0]} and {chosen['instrument'][1]}\n"
        f"- Production: {chosen['production']}\n"
        f"- Structural twist: {chosen['structure']}\n"
        f"- Style twist: {chosen.get('twist') or 'none: play the genre straight'}\n"
        f"- Lyric angle: {chosen.get('angle', 'a story')}\n"
        f"- Lyrics language: {chosen.get('language', 'English')}\n"
        f"- {emotion_note(chosen)}"
    )


def template_brief(chosen: dict) -> str:
    """The roll written out plainly: the fallback when the LLM can't help."""
    return (
        f"A {family_label(chosen)} song: {blend(chosen)}, about {chosen['theme']}. "
        f"{chosen['tempo'].capitalize()} at {chosen['bpm']} BPM in {chosen['key']}, "
        f"{chosen['time_signature']} time, {chosen.get('groove', 'straight and steady')}. "
        f"Lead instruments: {chosen['instrument'][0]} and {chosen['instrument'][1]}, "
        f"with {chosen['vocals']}. "
        f"Production: {chosen['production']}. Structure: {chosen['structure']}. "
        + (f"Twist: {chosen['twist']}. " if chosen.get("twist") else "")
        + f"{chosen['mood'][0].capitalize()} with an undercurrent of {chosen['mood'][1]}."
        + (f" Lyrics in {chosen['language']}." if chosen.get("language", "English") != "English" else "")
    )


# ============================================================
# BRIEF
# ============================================================

# Words every brief shares, which would make any two look alike.
_COMMON = {
    "with", "that", "this", "from", "into", "over", "about", "their", "they", "them", "then",
    "song", "songs", "music", "track", "sound", "sounds", "vocal", "vocals", "voice", "chorus",
    "verse", "verses", "bridge", "intro", "outro", "drums", "beat", "beats", "tempo", "feel",
    "lead", "major", "minor", "time", "signature", "blend", "while", "where", "each", "like",
    "through", "under", "every", "more", "than", "when", "only", "just", "until",
    # the family words: two metal songs share "metal" by design
    "metal", "rock", "country", "hip-hop", "rap", "groove", "guitar", "guitars",
}


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3 and w not in _COMMON}


def similarity(a: str, b: str) -> float:
    """Word overlap between two briefs, 0 (nothing shared) to 1 (same words)."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def _closest(brief: str, recent: list) -> float:
    return max((similarity(brief, r) for r in recent), default=0.0)


def write_brief(chosen: dict, recent: list) -> str | None:
    """The LLM's brief for a roll, or None if it failed."""
    shown = "\n".join(f"- {b}" for b in recent[-RECENT_BRIEFS:]) or "- (none yet)"
    prompt = f"""You are a music producer writing the brief for today's song. A music
model will be given this brief, so it must say concretely what the song sounds like.

THIS SONG — every item is fixed; use all of them:
{describe(chosen)}

Write the brief as 3-5 sentences, under 110 words, in plain prose. Say:
- the subgenres by name, exactly as given, so the song is unmistakably {family_label(chosen)};
  the first subgenre sets the rhythm and groove, any others colour it (instruments, riffs,
  vocal style), so it sounds deliberate, not random;
- the tempo, groove, key and time signature exactly as given;
- where the lead instruments and the structural twist appear (intro, verses, break, outro);
- the style twist, if there is one, as a real part of the sound, not a footnote;
- the vocals, the production sound, the emotion and what the song is about. If the song goes
  against the grain, say so plainly (e.g. "a heartbroken, almost tender doom metal song"), so
  the music model doesn't default to the genre's usual energy.
Vary how the brief opens: start from the theme, a sound, a scene or the vocal, not always
the genre.

RECENT BRIEFS — this song must not resemble any of them. Do not reuse their imagery,
wording, themes or sentence shapes:
{shown}

Return ONLY valid JSON: {{"brief": "..."}}"""
    try:
        # Short budget: a template brief is a fine fallback, so it isn't worth
        # waiting out a long Gemini outage for.
        reply = llm.chat_json(prompt, temperature=1.0, schema=_BRIEF_SCHEMA, budget=180)
        brief = " ".join(str(reply.get("brief", "")).split())
    except Exception as exc:                     # never block a run over this
        print(f"  Brief writer failed ({exc}); using the plain template.")
        return None
    return brief if len(brief) >= 60 else None


def make_brief() -> tuple[str, dict]:
    """
    A new brief and the roll it came from. Never raises: if the LLM fails, or
    every brief it writes is too close to a recent one, the last roll is
    written out by template — a fresh roll is different by construction.
    """
    history = _load_history()
    recent = history.get("briefs", [])
    chosen = None
    for attempt in range(1, MAX_REROLLS + 1):
        chosen = roll(history)
        brief = write_brief(chosen, recent)
        if brief is None:
            break
        closest = _closest(brief, recent)
        if closest < SIMILARITY_LIMIT:
            print(f"Song brief ({family_label(chosen)}: {blend(chosen)}): {brief}")
            return brief, chosen
        print(f"  Brief {attempt}/{MAX_REROLLS} overlaps a recent one ({closest:.2f}); re-rolling.")

    brief = template_brief(chosen)
    print(f"Song brief (template, {family_label(chosen)}: {blend(chosen)}): {brief}")
    return brief, chosen
