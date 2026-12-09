"""
Background music (owner, 2026-12-08, growth plan step 4): a quiet track under the narration, chosen for the Short's
mood, from Kevin MacLeod's catalogue (incompetech.com), licensed Creative Commons Attribution 4.0. The licence lets
monetized YouTube videos use it as long as the description credits the track (Incompetech's FAQ, checked
2026-12-08), so every upload carries `credit()` (services/youtube.py short_metadata).

- select(): from Incompetech's own catalogue (pieces.json: title, feel tags, length, instruments, ISRC), a few
  tracks per MOOD, by its feel tags; instrumental, 1.5-6 minutes, nothing seasonal or horror.
- The download happens in the cloud only (modal_app.py music_setup), and each file is decoded and re-encoded by
  ffmpeg before it's kept, so only plain audio is stored (music/<slug>.m4a; music/library.json).
- pick(): a track of the Short's mood (the comedy judge names it in the call it already makes), not one used in
  the last RECENT videos.
- voice/mix.py lays it under the voice: quiet, ducking while words are spoken, fading in and out.
"""
import random
import re

CATALOG_URL = "https://incompetech.com/music/royalty-free/pieces.json"
MP3_URL = "https://incompetech.com/music/royalty-free/mp3-royaltyfree/"
MOODS = ("curious", "playful", "upbeat", "tense", "calm")
PER_MOOD = 4
RECENT = 6                      # a track isn't used again within this many videos
MIN_SECONDS, MAX_SECONDS = 90, 360
_NOT = re.compile(r"christmas|holiday|halloween|horror|wedding|funeral|vocal|choir|singing|lyrics|national anthem", re.I)

# mood: (any of these feels, all of these too, none of these)
RULES = {
    "curious": ({"Mysterious"}, {"Bouncy", "Grooving", "Relaxed"}, {"Dark", "Eerie", "Unnerving", "Somber", "Aggressive"}),
    "playful": ({"Humorous"}, set(), {"Dark", "Eerie", "Unnerving", "Somber", "Aggressive"}),
    "upbeat": ({"Uplifting"}, {"Bright", "Driving", "Grooving"}, {"Dark", "Eerie", "Unnerving", "Somber"}),
    "tense": ({"Suspenseful"}, {"Driving", "Intense", "Mysterious"}, {"Eerie", "Unnerving", "Aggressive", "Somber"}),
    "calm": ({"Calming", "Relaxed"}, {"Bright", "Uplifting"}, {"Dark", "Eerie", "Unnerving", "Somber", "Mysterious"}),
}


def seconds_of(length: str) -> int:
    """"00:03:45" -> 225."""
    try:
        h, m, s = (int(x) for x in str(length).split(":"))
        return h * 3600 + m * 60 + s
    except ValueError:
        return 0


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")[:60]


def mood_of(piece: dict) -> str | None:
    """Which of MOODS a catalogue piece fits, if any (by its feel tags)."""
    feels = {f.strip() for f in str(piece.get("feel") or "").split(",") if f.strip()}
    for mood, (anyof, also, none) in RULES.items():
        if feels & anyof and (not also or feels & also) and not feels & none:
            return mood
    return None


def usable(piece: dict) -> bool:
    text = " ".join(str(piece.get(k) or "") for k in ("title", "description", "instruments", "feel"))
    return (MIN_SECONDS <= seconds_of(piece.get("length")) <= MAX_SECONDS and bool(piece.get("filename"))
            and str(piece.get("filename")).lower().endswith(".mp3") and not _NOT.search(text))


def clean_title(title) -> str:
    """A catalogue title as it may appear in a video description: letters, digits and plain punctuation only."""
    return " ".join(re.sub(r"[^\w\s'&.,()!?-]", "", str(title or "")).split())[:80]


def select(catalog: list[dict], per_mood: int = PER_MOOD) -> list[dict]:
    """PER_MOOD tracks for each mood, the most recently recorded first (newer recordings, less over-used). The
    catalogue is someone else's data: only dicts with a plain .mp3 file name are considered, titles are cleaned."""
    out = []
    catalog = [p for p in catalog if isinstance(p, dict) and re.fullmatch(r"[\w .,'&()!-]+\.mp3", str(p.get("filename") or ""))
               and clean_title(p.get("title"))]
    for mood in MOODS:
        fits = [p for p in catalog if usable(p) and mood_of(p) == mood]
        fits.sort(key=lambda p: str(p.get("uploaded") or ""), reverse=True)
        for p in fits[:per_mood]:
            out.append({"slug": slug(clean_title(p["title"])), "title": clean_title(p["title"]), "mood": mood,
                        "filename": str(p["filename"]),
                        "seconds": seconds_of(p["length"]), "bpm": str(p.get("bpm") or ""), "feel": str(p.get("feel") or ""),
                        "isrc": str(p.get("isrc") or "")})
    return out


def credit(track: dict) -> str:
    """The credit Incompetech asks for, word for word (their FAQ), with the piece's real title."""
    return (f"{track['title']} Kevin MacLeod (incompetech.com)\n"
            "Licensed under Creative Commons: By Attribution 4.0\n"
            "https://creativecommons.org/licenses/by/4.0/")


def pick(library: list[dict], mood: str | None, recent: list[str], rng: random.Random | None = None) -> dict | None:
    """A track for this mood (else any mood), not among the recently used ones when there's a choice."""
    rng = rng or random.Random()
    if not library:
        return None
    mood = mood if mood in MOODS else "curious"
    for pool in ([t for t in library if t["mood"] == mood], library):
        fresh = [t for t in pool if t["slug"] not in recent[-RECENT:]]
        if fresh or pool:
            return rng.choice(fresh or pool)
    return None
