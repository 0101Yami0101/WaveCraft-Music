"""
Forces variety across automated artwork runs.

Left alone, the scene writer converges: ask an LLM for "a dark moody anime
woman with a symbolic object" every day and you get the same woman in the
same pose with the same face, with the hair and the dress swapped. Changing
only hair, outfit and setting wasn't enough: two thumbnails in a row still
came out with the same pose, the same face and the same camera.

So EVERY aspect of the look is rolled here, independently, before the scene
is written: her face (shape, eyes, skin, build, a distinctive mark), her
hair, her outfit, the pose, the camera angle and the shot size, the setting,
the prop, the palette, the lighting, the expression and the art style's
flavour. Each list remembers its recent picks and refuses them, so
consecutive videos can't land on the same pose, face or dress.

The world stays dark gothic fantasy, but the outfit doesn't have to: about
half the time she wears something modern (denim shorts and a band tee with a
guitar, a hoodie, a tracksuit) with a gothic touch added on top, standing in
the gothic world. That contrast is the point.
"""
import json
import random
import time

from config import DATA_DIR

# How many recent picks a list refuses to repeat.
AVOID_RECENT = 6

# What she wears, by kind. The kind is rolled first, with these weights.
OUTFIT_KINDS: dict[str, tuple[int, list[str]]] = {
    "modern": (50, [
        "frayed denim shorts and an oversized band tee knotted at the waist",
        "a cropped zip hoodie, pleated mini skirt and chunky platform sneakers",
        "ripped black skinny jeans and a fitted corset top",
        "an oversized bomber jacket over a sports bra and cargo pants",
        "a loose flannel shirt over a ribbed tank top and torn jeans",
        "a two-piece tracksuit, jacket half unzipped",
        "a leather mini skirt, fishnet tights and a cropped knit sweater",
        "high-waisted shorts, thigh-high socks and an open varsity jacket",
        "a slip dress with combat boots and a denim jacket",
        "baggy cargo shorts, a mesh long-sleeve top and a chain belt",
        "a school-style blazer and pleated skirt with loosened tie",
        "a stage outfit of vinyl trousers and a cropped halter top",
        "a basketball jersey worn as a dress with high-top sneakers",
        "an off-shoulder sweater, bike shorts and knee-high boots",
        "a denim overall dress over a striped long-sleeve shirt",
        "a sleek black catsuit under an oversized trench coat",
        "a sundress with a leather biker jacket over it",
        "a cropped motorcycle jacket and high-waisted leather leggings",
    ]),
    "gothic": (30, [
        "a gothic lolita dress with layered lace", "battle-worn plate armour",
        "a tattered royal gown", "a dark kimono with a wide obi",
        "a military greatcoat with epaulettes", "habit-like robes with a high collar",
        "a corseted ballgown", "ritual robes hung with talismans",
        "a baroque noble coat with gold brocade", "priestess vestments with wide sleeves",
        "a victorian mourning dress with a veil", "an oversized hooded cloak over light armour",
        "a vampire-countess gown with a high stiff collar", "a witch's layered skirts and pointed hat",
    ]),
    "wildcard": (20, [
        "a sleek cyber bodysuit with glowing seams", "a punk harness over fishnets",
        "a torn stage costume with straps and buckles", "a bartender's waistcoat and rolled sleeves",
        "a racing suit unzipped to the waist", "a traditional hanfu with flowing sleeves",
        "a maid uniform with a frayed apron", "a nurse's uniform stained and torn",
        "a samurai-style hakama with a modern crop top", "a pilot's flight suit with patches",
        "a ballet tutu with a leather jacket", "a desert wanderer's wraps and goggles",
    ]),
}

# Laid over any modern or wildcard outfit, so it still belongs in the gothic world.
GOTHIC_TOUCHES = [
    "a silver crucifix choker", "black lace fingerless gloves", "a thorned rose pinned to her chest",
    "a spiked leather collar", "a torn black veil pinned in her hair", "chains looped from her belt",
    "dark lipstick and smudged black eyeliner", "a bat-wing hair clip", "a cameo brooch at her throat",
    "a rosary wrapped around one wrist", "a tattered lace shawl over her shoulders",
    "silver rings on every finger", "a small pair of curled horns", "a gothic cross tattoo",
    "a feathered black choker", "a coffin-shaped pendant", "dark veins tracing up her arms",
    "a raven perched on her shoulder", "a black lace garter", "embroidered occult symbols on the fabric",
]

AXES: dict[str, list[str]] = {
    # ---- her face and body ----
    "face": [
        "a soft round face", "a sharp heart-shaped face", "a long oval face with high cheekbones",
        "a strong square jaw", "a narrow fox-like face", "a delicate small face with a pointed chin",
        "a wide face with full cheeks", "an angular face with hollow cheeks",
    ],
    "eyes": [
        "large round violet eyes", "narrow sleepy amber eyes", "sharp upturned emerald eyes",
        "heterochromatic eyes, one gold and one blue", "heavy-lidded grey eyes",
        "wide doe-like brown eyes", "glowing crimson eyes", "pale ice-blue eyes with small pupils",
        "almond-shaped jade eyes", "dark eyes with long lower lashes",
    ],
    "skin": [
        "porcelain pale skin", "warm golden-brown skin", "deep dark-brown skin", "olive skin",
        "light tan skin with freckles", "ashen grey-pale skin", "rich bronze skin", "pale pink-toned skin",
    ],
    "build": [
        "slight and petite", "tall and athletic", "curvy", "lean and wiry", "broad-shouldered and strong",
        "willowy and long-limbed", "short and sturdy",
    ],
    "mark": [
        "a beauty mark under one eye", "a thin scar across her eyebrow", "a nose ring",
        "a row of ear piercings", "freckles across her nose", "small vampire fangs",
        "round wire glasses", "a tattoo creeping up her neck", "a bandage across her cheek",
        "an eyepatch", "painted black nails", "a split lip",
    ],
    "age_look": [
        "in her early twenties", "in her mid twenties", "in her late twenties", "around thirty",
    ],
    # ---- hair ----
    "hair_colour": [
        "platinum white", "jet black", "deep crimson", "midnight blue", "ash lavender",
        "silver-grey", "wine burgundy", "dark emerald", "molten copper", "pale rose pink",
        "two-tone black and scarlet", "icy blue-white", "antique gold blonde", "deep violet",
        "smoky charcoal", "muted seafoam", "chestnut brown", "black with neon-green tips",
    ],
    "hair_style": [
        "waist-length and straight", "wild and windblown", "high swinging ponytail",
        "twin braids", "sharp chin-length bob", "messy shoulder-length", "elaborate updo threaded with ornaments",
        "hime cut with blunt bangs", "voluminous curls", "wet and slicked back",
        "side-swept over one eye", "half-up with loose falling strands", "very long twin tails",
        "shaved on one side, long on the other", "crown braid wrapped with chain", "a pixie cut",
        "a messy bun with loose strands", "a wolf cut", "space buns",
    ],
    # ---- what she does, and where the camera is ----
    "pose": [
        "sitting on an amp with a guitar across her knees", "crouched on a ledge, one hand on the stone",
        "mid-jump, hair and clothes flying", "leaning back against a wall, arms crossed",
        "walking straight toward the camera", "lying on her back, hair fanned out around her",
        "kneeling with her head bowed", "turning to look back over her shoulder",
        "arms flung wide, head tilted back", "mid-strum on a guitar, leaning into it",
        "sitting cross-legged on the floor", "reaching one hand toward the camera",
        "perched sideways on a throne, legs over the armrest", "spinning, skirt or coat flaring",
        "hugging her knees, chin resting on them", "standing with one boot up on a step",
        "hanging upside down from a beam", "running, glancing back", "lounging on a staircase",
        "gripping a microphone stand with both hands", "sitting on a rooftop edge, legs dangling",
        "stretching lazily, one arm over her head",
    ],
    "camera_angle": [
        "a low angle looking up at her", "a high angle looking down on her", "eye level",
        "a tilted dutch angle", "a worm's-eye view from the ground", "a bird's-eye view from directly above",
        "behind her, as she turns her head", "a stark side profile", "a three-quarter angle from her left",
        "over her shoulder", "a three-quarter angle from her right",
    ],
    "shot": [
        "an extreme close-up of her face", "a close-up from the shoulders up", "a medium shot from the waist up",
        "a cowboy shot from mid-thigh up", "a full-body shot", "a wide shot, her small against the setting",
        "a medium close-up with something blurred in the foreground",
    ],
    # ---- the world ----
    "setting": [
        "a ruined cathedral", "a neon-drenched back alley", "a moonlit forest",
        "a cold throne room", "a battlefield at dusk", "a rain-soaked rooftop with gargoyles",
        "a flooded cavern", "a desert of black glass", "a library of forbidden books",
        "a frozen lake at night", "a ballroom fallen to ruin", "a shrine gate in the dark",
        "a burning skyline", "an empty void with floating debris", "a clocktower interior",
        "a field of dead roses", "an abandoned subway station with gothic arches",
        "a crypt turned into a concert stage", "a graveyard at the edge of a city",
        "a gothic laundromat at 3am", "a train carriage crossing a bridge of bones",
        "a candlelit recording studio in a chapel", "a crumbling castle balcony over a modern city",
    ],
    "prop": [
        "a cracked porcelain mask", "chained wings", "an hourglass of falling light",
        "an ornate greatsword", "a dying lantern", "a bouquet of dead roses",
        "scattered tarot cards", "a broken crown", "a glowing heart held in both hands",
        "a shattered mirror shard", "a bloodied violin", "spectral chains",
        "a swarm of ember butterflies", "a caged songbird", "an electric guitar",
        "a bass guitar slung low", "a vintage microphone", "oversized headphones",
        "a skateboard", "a motorcycle helmet", "a vinyl record", "a katana",
        "a cassette tape on a string", "a can of spray paint",
    ],
    "palette": [
        "crimson and antique gold", "violet and electric cyan", "emerald and tarnished bronze",
        "ice blue and silver", "blood red against black", "magenta and deep teal",
        "amber and dark umber", "dusty rose and pearl", "toxic green and charcoal",
        "sapphire and white gold", "ember orange and ash grey", "neon pink and indigo",
        "bone white and oxblood", "jade and copper", "sunset coral and deep purple",
    ],
    "lighting": [
        "hard rim light from behind", "candlelight from below", "harsh neon from one side",
        "moonlight diffused through mist", "flickering firelight", "cold blue backlight",
        "a golden shaft through a high window", "a single lightning flash",
        "bioluminescent glow", "hazy light through smoke", "stage spotlights cutting through haze",
        "a red emergency light", "streetlight through rain",
    ],
    "expression": [
        "cold defiance", "quiet sorrow", "serene detachment", "a fierce snarl",
        "tearful resolve", "a wicked smirk", "a hollow thousand-yard stare",
        "prayerful calm", "exhausted relief", "unblinking challenge", "a wild open-mouthed laugh",
        "a playful wink", "lost in the music, eyes closed", "bored and unimpressed",
        "a shy half-smile", "a battle cry mid-shout",
    ],
    # ---- the art itself, within the channel's dark anime look ----
    "art_flavour": [
        "crisp modern key-visual cel shading", "1990s hand-painted cel look with film grain",
        "heavy manga ink shadows", "soft painterly rendering with visible brushwork",
        "high-contrast chiaroscuro", "glossy game-splash-art finish",
        "sketchy expressive linework with watercolour washes", "bold flat colours with thick outlines",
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


def _choose(options: list, recent: list, rng) -> str:
    pool = [o for o in options if o not in recent] or options
    return rng.choice(pool)


def _outfit_kind(history: dict, rng) -> str:
    """Weighted, but never the same kind three songs running."""
    last = history.get("outfit_kind", [])[-2:]
    kinds = {k: w for k, (w, _) in OUTFIT_KINDS.items()
             if not (len(last) == 2 and last[0] == last[1] == k)}
    return rng.choices(list(kinds), weights=list(kinds.values()))[0]


def roll(history: dict | None = None, rng=random) -> dict:
    """One look, avoiding each list's recent picks. Does not record itself."""
    history = _load_history() if history is None else history
    chosen = {axis: _choose(options, history.get(axis, [])[-AVOID_RECENT:], rng)
              for axis, options in AXES.items()}
    kind = _outfit_kind(history, rng)
    chosen["outfit_kind"] = kind
    chosen["outfit"] = _choose(OUTFIT_KINDS[kind][1], history.get("outfit", [])[-AVOID_RECENT:], rng)
    chosen["gothic_touch"] = (
        "" if kind == "gothic"
        else _choose(GOTHIC_TOUCHES, history.get("gothic_touch", [])[-AVOID_RECENT:], rng)
    )
    return chosen


def remember(chosen: dict) -> None:
    """Record a look so the next roll avoids it."""
    history = _load_history()
    for axis, value in chosen.items():
        if not value:
            continue
        history.setdefault(axis, []).append(value)
        history[axis] = history[axis][-(AVOID_RECENT * 3):]
    history["last_rolled_at"] = time.time()
    _save_history(history)


def describe(chosen: dict) -> str:
    """The block handed to the scene writer, as requirements rather than hints."""
    outfit = chosen["outfit"]
    if chosen.get("gothic_touch"):
        outfit += (f", with {chosen['gothic_touch']} as the gothic touch (the outfit itself isn't "
                   f"gothic; the touch and the dark gothic world around her make it belong)")
    return (
        "THIS SONG'S LOOK — every one of these is fixed, weave them into the scene:\n"
        f"- Her face: {chosen['face']}, {chosen['eyes']}, {chosen['skin']}, {chosen['mark']}; "
        f"{chosen['build']}, {chosen['age_look']}\n"
        f"- Hair: {chosen['hair_colour']}, {chosen['hair_style']}\n"
        f"- Outfit: {outfit}\n"
        f"- Pose: {chosen['pose']}\n"
        f"- Camera: {chosen['shot']}, from {chosen['camera_angle']}\n"
        f"- Setting: {chosen['setting']}\n"
        f"- Object: {chosen['prop']}\n"
        f"- Colour palette: {chosen['palette']}\n"
        f"- Lighting: {chosen['lighting']}\n"
        f"- Her expression: {chosen['expression']}\n"
        f"- Art flavour: {chosen['art_flavour']}\n"
        "Do not substitute any of them for something more usual: not a default standing pose, "
        "not a default pretty face, not a default gown, not a default camera. If one sits oddly "
        "with the song, bend the song's imagery to fit the look rather than the other way round."
    )
