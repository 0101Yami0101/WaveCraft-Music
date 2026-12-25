"""
A human-sounding narrator: Qwen3-TTS (Apache 2.0, January 2026).

Kokoro reads evenly, like a script. Qwen3-TTS takes a plain-language
description of HOW to say each line ("amused", "building tension"), so the
script can carry a delivery note per sentence, like directing a voice actor.

Safety: the three model repos are safetensors only (checked 2026-12-01),
pinned to exact commits, ungated, baked into the image at build time and
loaded offline. No pickle files, no trust_remote_code.
"""

import re
from pathlib import Path

from voice.qwen_models import MODEL_DIR, REPOS, download  # noqa: F401  (model files live there; see why)

# The OmniteK narrator, described the way you'd brief a voice actor.
PERSONA = ("A warm, natural male narrator in his early thirties with a clear mid-range voice. He sounds like a real "
           "person excitedly explaining something cool to a friend: conversational, relaxed, a smile in his voice, "
           "natural breaths and small pauses, never robotic or announcer-like.")
REFERENCE_LINE = ("Okay, so here's the thing nobody tells you about chatbots. They're actually kind of slow, "
                  "and the reason why is honestly pretty funny.")

# The demo's opening lines with a delivery note each (what the script writer will add per sentence).
SAMPLE = [
    ("Every time a chatbot answers you, it writes the reply one word at a time.", "Curious and intriguing, like letting someone in on a secret."),
    ("The. Cat. Sat. On. The. One word, then the next.", "Playful and deliberately slow, tapping out each word."),
    ("And for every single word, the model's whole brain is hauled out of memory.", "Building tension, a little incredulous."),
    ("Billions of numbers, moved again, and again, and again.", "Exasperated, stressing the repetition."),
    ("The maths is lightning fast. The memory is painfully slow.", "Punchy contrast: quick and bright, then slow and heavy."),
    ("So this giant spends most of its time just sitting there, waiting.", "Wry and amused."),
    ("Speculative decoding brings in a tiny, speedy helper.", "Excited reveal, energy lifting."),
]


# A dry, sarcastic narrator who throws in silly asides (the jokes come from the script; the voice sells them).
SARCASTIC_PERSONA = ("A dry, witty male narrator in his early thirties with a deadpan, sarcastic sense of humour, like a "
                     "smart friend who can't resist a joke. Conversational and relaxed, an eye-roll in his voice, quick "
                     "asides tossed off under his breath, comic timing with small pauses, a cocky roast-comic edge "
                     "when he's annoyed. Never robotic.")
SARCASTIC_REFERENCE = ("Oh good, another tech trend that's definitely going to change everything. Okay, fine. "
                       "Let's see what all the fuss is about.")
SARCASTIC = [
    ("Every time a chatbot answers you, it writes the reply one word at a time. Like a very expensive typewriter.",
     "Matter-of-fact, then a dry deadpan aside."),
    ("The. Cat. Sat. On. The. Riveting stuff, I know.",
     "Mock-dramatic and slow on each word, then flat and sarcastic."),
    ("And for every single word, the model hauls its entire brain out of memory. Every. Single. Word.",
     "Incredulous, building to exasperated emphasis."),
    ("Billions of numbers, moved again, and again, and again. Somewhere, a GPU is filing a complaint.",
     "Weary repetition, then a quick joke muttered under the breath."),
    ("The maths is lightning fast. The memory? Not so much.",
     "Bright and quick, then a smug pause before the punchline."),
    ("So this giant, very expensive chip spends most of its day just... waiting. Relatable, honestly.",
     "Wry and amused, with a little chuckle on the last two words."),
    ("Enter speculative decoding: the tiny, over-caffeinated intern who guesses ahead.",
     "Big playful reveal with a smirk."),
]
STYLES = {"normal": (PERSONA, REFERENCE_LINE, SAMPLE), "sarcastic": (SARCASTIC_PERSONA, SARCASTIC_REFERENCE, SARCASTIC)}

# Indian English narrators, described for the VoiceDesign model (accent test, 2026-12-01: the owner
# asked whether we can have one). Three strengths, picked by ear; "uncle" also gets Indian phrasing
# in the words themselves (accent_lines), since a voice description can't change the script.
ACCENTS = {
    "mild": ("A male narrator in his early thirties from Bangalore with a clear, light Indian English accent. "
             "Dry, sarcastic and quick-witted, like a tech YouTuber roasting his own subject. Conversational, "
             "relaxed pace, an eye-roll in his voice. Natural and human, never robotic."),
    "strong": ("A male narrator in his thirties with a strong, warm Indian English accent: retroflex t and d, "
               "rolled r, Indian rhythm and intonation. Sarcastic, cocky and a little aggressive, like a stand-up "
               "comic from Mumbai roasting technology. Expressive, punchy, natural and human."),
    "uncle": ("A loud, theatrical middle-aged Indian uncle with a thick Indian English accent and big sing-song "
              "intonation, outraged and sarcastic, like he is ranting about technology on a family WhatsApp call. "
              "Very expressive, comic timing, natural and human."),
}
UNCLE_PHRASES = [("Right now,", "Arre, listen. Right now,"), ("Here's the deal.", "See, the matter is simple, yaar."),
                 ("Congrats, humanity.", "Wah, congratulations, humanity."), ("Riveting stuff.", "Very exciting, no?"),
                 ("Get that garbage out of here.", "Chalo, get that garbage out of here.")]


def accent_lines(lines: list[tuple[str, str]], accent: str) -> list[tuple[str, str]]:
    """The test lines for an accent; the uncle gets Indian phrasing in the words too."""
    if accent != "uncle":
        return list(lines)
    out = []
    for text, note in lines:
        for plain, local in UNCLE_PHRASES:
            text = text.replace(plain, local)
        out.append((text, note))
    return out


# Voices the channel can use (services/settings.py "voice"); kokoro is handled by voice/speak.py.
VOICES = {"ryan": ("custom", "Ryan"), "aiden": ("custom", "Aiden"), "designed": ("design", None),
          "indian": ("design", None), "british": ("design", None)}
# "british" = the channel narrator (owner's pick from the 2026-12-05 casting, cast-3): locked to voice/refs/british.wav
# and cloned for every line (setting voice_lock "clone"), so the voice and its calm delivery never change.
VOICE_PERSONAS = {"indian": ACCENTS["strong"],
                  "british": "A soft-spoken British man in his thirties, dry and understated, quietly amused, measured pace."}      # designed voices with a fixed description instead of the tone's
# The deadpan narrator (owner, 2026-12-05): "a calm voice like Daily Dose of Internet's narrator ... stays calm
# throughout but still calmly acts out the jokes ... a nonchalant character who throws unexpected jokes". Calm
# delivery is also what keeps the voice steady: big emotions are where the model shifts pitch.
DEADPAN_PERSONA = ("A calm, soft-spoken, nonchalant male narrator in his early thirties. Relaxed and unbothered, quietly "
                   "amused, the same low-key energy in every line; he throws away outrageous jokes as if they were obvious "
                   "facts, never raising his voice. Natural and human, never robotic.")
CALM = ("Calm, relaxed and nonchalant, the same low-key energy and pitch in every sentence; jokes thrown away deadpan, "
        "as an unbothered aside, never louder or higher.")
# Big emotions turned into their calm versions (deadpan tone): the joke stays, the voice doesn't jump.
CALM_WORDS = {
    "excited": "quietly amused", "excitedly": "quietly", "enthusiastic": "mildly interested", "energetic": "relaxed",
    "aggressive": "flatly dismissive", "aggressively": "flatly", "angry": "unimpressed", "furious": "unimpressed",
    "annoyed": "mildly unimpressed", "exasperated": "mildly unimpressed", "outraged": "unimpressed",
    "triumphant": "quietly smug", "proud": "quietly smug", "gleeful": "quietly amused", "playful": "dry",
    "mock-dramatic": "mock-serious", "dramatic": "mock-serious", "theatrical": "mock-serious", "big": "calm",
    "punchy": "matter-of-fact", "confident": "matter-of-fact", "bright": "light", "upbeat": "light", "hype": "dry",
    "shocked": "mildly surprised", "incredulous": "mildly surprised", "cocky": "quietly smug", "savage": "dry",
}
_CALM_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, CALM_WORDS), key=len, reverse=True)) + r")\b", re.IGNORECASE)


def calm_note(note: str) -> str:
    """A feeling note with its big emotions swapped for calm ones ("Excited reveal" -> "quietly amused reveal")."""
    return _CALM_RE.sub(lambda m: CALM_WORDS[m.group(0).lower()], str(note or ""))


TONES = {
    "deadpan": {"persona": DEADPAN_PERSONA, "default_note": "Calm, nonchalant and deadpan."},
    "sarcastic": {"persona": SARCASTIC_PERSONA, "default_note": "Dry, sarcastic and a little aggressive, like a roast."},
    "normal": {"persona": PERSONA, "default_note": "Warm, natural and conversational."},
}
BATCH = 8
SPEED = 1.0                 # narration tempo: the voice's natural pace (owner, 2026-12-05: "normal speed")
EDGE_PAD = 0.06             # seconds of silence kept at each end of a line after trimming
SILENCE = 0.02              # below this fraction of the line's peak counts as silence


def trim(samples, sr: int):
    """The line without the dead air the model leaves before and after it."""
    import numpy as np

    data = np.asarray(samples, dtype=np.float32)
    if not data.size:
        return data
    loud = np.flatnonzero(np.abs(data) > float(np.abs(data).max()) * SILENCE)
    if not loud.size:
        return data
    pad = int(sr * EDGE_PAD)
    return data[max(0, loud[0] - pad):min(data.size, loud[-1] + pad + 1)]


def tempo_filter(speed: float) -> str:
    """ffmpeg atempo chain for a speed (each atempo stage takes 0.5-2.0)."""
    speed = max(0.5, min(float(speed), 4.0))
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2.0
    parts.append(f"atempo={speed:.4f}")
    return ",".join(parts)


def shift_filter(sr: int, semitones: float, speed: float) -> str:
    """ffmpeg filter: pitch moved by `semitones`, overall tempo `speed`."""
    if abs(semitones) < 0.05:
        return tempo_filter(speed)
    rate = 2 ** (semitones / 12)                  # resampling moves pitch AND speed by `rate`; atempo undoes the speed part
    return f"asetrate={round(sr * rate)},aresample={sr},{tempo_filter(speed / rate)}"


def faster(wav: bytes, speed: float, semitones: float = 0.0) -> bytes:
    """The WAV sped up (pitch kept), and optionally pitch-corrected (ffmpeg, in the Narrator container)."""
    if abs(speed - 1.0) < 1e-3 and abs(semitones) < 0.05:
        return wav
    import io
    import subprocess

    import soundfile as sf

    sr = sf.info(io.BytesIO(wav)).samplerate
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "wav", "-i", "pipe:0", "-filter:a", shift_filter(sr, semitones, speed),
                          "-f", "wav", "pipe:1"], input=wav, capture_output=True, check=True, timeout=120)
    return out.stdout


def finish(samples, sr: int, speed: float = SPEED) -> tuple[bytes, float]:
    """A generated line ready for the timeline: trimmed, sped up, as (WAV bytes, seconds)."""
    import io

    import soundfile as sf

    wav, seconds = wav_bytes(trim(samples, sr), sr)
    if abs(speed - 1.0) < 1e-3:
        return wav, seconds
    fast = faster(wav, speed)
    info = sf.info(io.BytesIO(fast))
    return fast, round(info.frames / info.samplerate, 3)


# Even pacing (owner, 2026-12-01: "whispering ... too slow, then normal, then slows again on a joke").
# Every line is acted separately, so a quiet or comic note can make the model drag. After generation:
# long pauses inside a line are cut down, then any line slower than the episode's typical pace is sped
# up towards it. Lines at or above that pace keep the global SPEED only.
MAX_PAUSE = 0.3             # seconds: longer pauses inside a line are shortened to this
PACE_SLACK = 0.93           # a line may run this much slower than the typical pace before it's evened out
PACE_MAX = 1.0             # ...and is sped up by at most this much (1.0 = never: the owner wants the natural pace, 2026-12-05)
WINDOW = 0.02               # seconds per loudness window when looking for pauses


def tighten(samples, sr: int, max_pause: float = MAX_PAUSE):
    """The line trimmed at both ends, with every pause inside it cut to at most `max_pause`."""
    import numpy as np

    data = trim(samples, sr)
    win = max(1, int(sr * WINDOW))
    n = data.size // win
    if n < 3:
        return data
    rms = np.sqrt((data[:n * win].reshape(n, win) ** 2).mean(axis=1))
    quiet = rms < float(rms.max()) * 0.03
    keep = max(1, int(max_pause / WINDOW))
    parts, i = [], 0
    while i < n:
        j = i
        while j < n and quiet[j] == quiet[i]:
            j += 1
        if quiet[i] and j - i > keep:              # a long pause: keep its start and end, drop the middle
            head = keep // 2
            parts += [data[i * win:(i + head) * win], data[(j - (keep - head)) * win:j * win]]
        else:
            parts.append(data[i * win:j * win])
        i = j
    parts.append(data[n * win:])
    return np.concatenate(parts)


def tighten_inside(samples, sr: int, max_pause: float):
    """Pauses inside a clip longer than `max_pause` shortened to it; its ends left as they are (a sentence cut from
    one whole take keeps its natural breathing room)."""
    import numpy as np

    data = np.asarray(samples, dtype=np.float32)
    win = max(1, int(sr * WINDOW))
    n = data.size // win
    if n < 3:
        return data
    rms = np.sqrt((data[:n * win].reshape(n, win) ** 2).mean(axis=1))
    quiet = rms < float(rms.max()) * 0.03
    keep = max(1, int(max_pause / WINDOW))
    spoken = np.flatnonzero(~quiet)
    if spoken.size == 0:
        return data
    first, last = int(spoken[0]), int(spoken[-1])
    parts, i = [data[:first * win]], first
    while i <= last:
        j = i
        while j <= last and quiet[j] == quiet[i]:
            j += 1
        if quiet[i] and j - i > keep:
            head = keep // 2
            parts += [data[i * win:(i + head) * win], data[(j - (keep - head)) * win:j * win]]
        else:
            parts.append(data[i * win:j * win])
        i = j
    parts.append(data[(last + 1) * win:])
    return np.concatenate(parts)


def syllables(text: str) -> int:
    """Rough English syllable count (vowel groups), for comparing how fast lines are spoken."""
    total = 0
    for word in re.findall(r"[A-Za-z']+|\d+", text):
        if word.isdigit():
            total += 2 * len(word)
            continue
        w = word.lower()
        groups = len(re.findall(r"[aeiouy]+", w))
        if w.endswith("e") and groups > 1 and not w.endswith(("le", "ee")):
            groups -= 1                            # silent e: "make", "time"
        elif w.endswith("ed") and groups > 1 and not w.endswith(("ted", "ded")):
            groups -= 1                            # "resolved", "hauled" (but "wasted" keeps it)
        total += max(1, groups)
    return max(1, total)


def pace_factors(rates: list[float], speed: float = SPEED) -> list[float]:
    """Tempo per line from its speaking rate (syllables a second): slow lines are lifted towards the
    typical (median) rate, never slowed below `speed`, and never sped up more than PACE_MAX on top."""
    if not rates:
        return []
    ordered = sorted(rates)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    target = median * PACE_SLACK
    return [round(speed * min(PACE_MAX, max(1.0, target / r)), 3) if r > 0 else speed for r in rates]


def finish_all(texts: list[str], takes: list, sr: int, speed: float = SPEED,
               shifts: list[float] | None = None, groups: list[int] | None = None) -> list[tuple[bytes, float]]:
    """Every generated line ready for the timeline, paced evenly (and pitch-corrected by `shifts` semitones):
    [(WAV bytes, seconds)] in order."""
    import io

    import soundfile as sf

    tight = [tighten(t, sr) for t in takes]
    # pace is measured per take (lines voiced together keep one speed, so a chunk doesn't change pace mid-flow)
    groups = groups if groups is not None else list(range(len(tight)))
    syl, dur = {}, {}
    for text, t, g in zip(texts, tight, groups):
        syl[g] = syl.get(g, 0) + syllables(text)
        dur[g] = dur.get(g, 0.0) + len(t) / sr
    keys = sorted(syl)
    factor_of = dict(zip(keys, pace_factors([syl[g] / max(0.3, dur[g]) for g in keys], speed)))
    out = []
    shifts = shifts or [0.0] * len(tight)
    for t, factor, shift in zip(tight, [factor_of[g] for g in groups], shifts):
        wav, seconds = wav_bytes(t, sr)
        if abs(factor - 1.0) >= 1e-3 or abs(shift) >= 0.05:
            wav = faster(wav, factor, shift)
            info = sf.info(io.BytesIO(wav))
            seconds = round(info.frames / info.samplerate, 3)
        out.append((wav, seconds))
    return out


# Every line is generated on its own, so each note starts from the same anchor: the acting changes
# line to line, the voice itself shouldn't (owner noticed the voice "changing" per sentence, 2026-12-01).
STEADY = ("Same narrator voice, pitch and pace as the rest of the video; keep a brisk, even pace, "
          "even when quiet or delivering a joke.")


# Locked voices (owner, 2026-12-02: "it sounds like different people are talking"). Acting each line
# separately lets the voice drift, so a voice can be locked to ONE reference clip: every line is then
# generated by cloning that clip (Qwen3-TTS Base), so it's one person for the whole video and every
# episode. The clip lives with the code in voice/refs/<voice>.wav (+ .txt, its exact words); make one
# with `modal run modal_app.py::voice_ref`. The trade-off: clones don't take per-line acting notes, they
# keep the reference's delivery (and follow the words and punctuation).
REF_DIR = Path(__file__).parent / "refs"
# The owner liked this line's delivery (about 01:08 in the 2026-12-02 demo), so references are made from it.
REF_LINE = ("Then the big model checks all five in a single pass, like a teacher with a red pen and zero patience.",
            "Clear and satisfied, then a mean little smile.")
# Casting (2026-12-05): the owner wants a DIFFERENT, calmer voice than the Ryan preset. Each description makes a new
# voice (VoiceDesign); the one the owner picks is locked by cloning its clip, so it stays one person every line.
CASTING = [
    ("laidback", "A calm, soft-spoken young man in his twenties with a gentle, low-key American voice, slightly breathy, "
                 "relaxed and quietly amused, like a laid-back internet narrator who's half-smiling."),
    ("baritone", "A deep, smooth baritone man in his forties, calm, warm and unhurried, like a late-night radio host."),
    ("british", "A soft-spoken British man in his thirties, dry and understated, quietly amused, measured pace."),
    ("mellow", "A mellow, slightly raspy man in his thirties, relaxed and nonchalant, like a podcaster who has seen it all."),
    ("composed", "A calm, clear woman in her thirties with a low, composed voice and dry wit, quietly unimpressed."),
    ("aussie", "A gentle, quiet man with a light Australian accent, laid-back, easygoing and amused."),
]
# Round 2 (2026-12-05): the owner picked "british" (cast-3) as closest; these are variations around it.
CASTING_BRITISH = [
    ("calmer", "A very calm, soft-spoken British man in his thirties, gentle and unhurried, dry and understated, quietly "
               "amused, relaxed measured pace."),
    ("deeper", "A soft-spoken British man in his thirties with a deeper, lower voice, dry and understated, quietly amused, "
               "measured pace."),
    ("deep-older", "A calm British man in his forties with a deep, warm, low voice, soft-spoken, dry and understated, unhurried."),
    ("younger", "A soft-spoken British man in his mid-twenties, light and relaxed, dry and understated, quietly amused."),
    ("smiling", "A soft-spoken British man in his thirties, dry wit with a smile always in his voice, gently amused, "
                "measured pace."),
    ("velvet", "A smooth, velvety, soft-spoken British man in his thirties, calm and intimate like a late-night documentary "
               "narrator, dry humour."),
    ("gravel", "A soft-spoken British man in his thirties with a slight gravel in his low voice, laid-back, dry and understated."),
]
CAST_SETS = {"first": CASTING, "british": CASTING_BRITISH}
CLONE_DEMO_LINE = "This memory transfer is so slow, yo mama's old Bluetooth speaker gets higher throughput."
CAST_LINE = ("So this ridiculously expensive chip spends most of its day just sitting there, waiting for memory. "
             "Honestly? Relatable. Anyway, here's how the trick works.")

# Reference lines by style. "calm" (2026-12-05): the owner wants a calmer, less "AI default" narrator, like the one
# moment of a 2 Dec demo they liked; candidates are made in this style and the OWNER picks one by ear.
REF_STYLES = {
    "smug": REF_LINE,
    "calm": ("So this ridiculously expensive chip spends most of its day just sitting there, waiting for memory. "
             "Honestly? Relatable. Anyway, here's how the trick works.",
             "Calm, relaxed and nonchalant, soft-spoken and unhurried, quietly amused; the joke thrown away deadpan."),
}


def locked_ref(voice: str) -> tuple[bytes, str] | None:
    """(reference WAV, its exact words) when `voice` is locked to a clip, else None."""
    wav, txt = REF_DIR / f"{voice}.wav", REF_DIR / f"{voice}.txt"
    if wav.exists() and txt.exists():
        return wav.read_bytes(), txt.read_text(encoding="utf-8").strip()
    return None


# ---------------------------------------------------------------- mood library (lock "moods")
# Copying one clip keeps the voice but loses the acting (owner, 2026-12-05: "almost no acting ... can't both be
# kept?"). A clone prompt has two separable parts: the speaker embedding (WHO) and the clip's speech codes (HOW).
# So every line takes WHO from the locked clip and HOW from a mood clip that matches its feeling. Mood clips are
# made once in the same voice and kept only if the speaker encoder agrees they're the same person.
MOODS = {
    "amused": ("Oh, this is genuinely hilarious. A giant chip, waiting around like it's queuing for coffee.",
               "quietly amused, a slight smile in the voice, no laughing"),     # "trying not to laugh" made it laugh
    "smug": ("Naturally, the tiny model was right all along. I'd say I'm surprised, but I'm really not.",
             "quietly smug and self-satisfied, unhurried"),
    "mock_serious": ("And so, the great memory crisis began. Nobody was prepared. Least of all the chip.",
                     "mock-serious, like a solemn documentary, deadpan"),
    "unimpressed": ("Billions of dollars, and it still types like my nan on a tablet. Brilliant. Truly brilliant.",
                    "dry and unimpressed, flat sarcasm"),
    "surprised": ("Wait, it checks all five at once? In one go? Okay, that's actually clever.",
                  "mildly surprised and genuinely intrigued, a little lift"),
}
MOOD_WORDS = [                                   # feeling words -> mood (first match wins); anything else: calm
    ("surprised", ("surpris", "intrigu", "shock", "incredul", "curious", "interested")),
    ("smug", ("smug", "proud", "cocky", "triumph", "self-satisf")),
    ("mock_serious", ("mock", "dramatic", "solemn", "serious", "theatric")),
    ("unimpressed", ("unimpress", "annoy", "exasperat", "dismiss", "fed up", "bored", "sarcas", "weary")),
    ("amused", ("amus", "playful", "gleeful", "cheeky", "wry", "grin", "smil", "joke", "light")),
]
MOOD_MIN_MATCH = 0.9            # a mood clip must sound this much like the locked voice (speaker encoder, cosine)
# Forcing the locked clip's fingerprint onto a mood clip flattened the acting (measured 2026-12-05: pitch movement
# fell on 4 of 5 moods, e.g. amused 4.5 -> 3.0 semitones), so mood clips are used as they are; the speaker check
# when they're made (all >= 0.98) keeps them the same voice. The owner accepted the slight change for the acting.
MOOD_SWAP = False
DRY_WORDS = ("deadpan", "dry", "flat", "unbothered", "matter-of-fact", "bored")


def mood_for(feeling: str) -> str:
    """Which mood clip a line's feeling note uses ("quietly smug" -> "smug"); "calm" when nothing fits."""
    low = str(feeling or "").lower()
    for mood, words in MOOD_WORDS:
        if any(w in low for w in words):
            return mood
    return "calm"


def line_mood(feeling: str, joke: bool = False) -> str:
    """The mood for a line. Only real jokes are acted (owner, 2026-12-05: "no unnecessary acting ... just act where
    there's an actual funny joke"): every other line is calm, whatever its feeling. A joke takes the mood its feeling
    names; a dry or unlabelled one gets dry sarcasm or quiet amusement."""
    if not joke:
        return "calm"
    mood = mood_for(feeling)
    if mood == "calm" and joke:
        return "unimpressed" if any(w in str(feeling).lower() for w in DRY_WORDS) else "amused"
    return mood


NO_LAUGH = " Never laugh, chuckle or giggle; no laughter sounds, just the words."
LAUGH_WORDS = {"ha", "haha", "hahaha", "hah", "heh", "hehe", "laugh", "laughs", "laughing", "laughter", "chuckle",
               "chuckles", "chuckling", "giggle", "giggles"}


# Voice lab (owner, 2026-12-09: the video's voice "sounds nothing like the one we locked", "almost no acting",
# "switching to another between sentences"). A whole script read in ONE take can't switch voices mid-way.
WHOLE_READ = ("Reading a short, funny tech explainer in one go: calm and understated on the facts, quietly amused and "
              "wry on the jokes, mock-serious on the dramatic lines, natural human pacing with small pauses between "
              "sentences.")
LAB_MIX = ("unimpressed", "amused")    # mood clips joined after the locked clip for the "mixed" reference


def coverage(heard: list[tuple[str, float, float]], text: str) -> float:
    """Share of the script's words the recogniser heard in a take (a skipped or garbled stretch lowers it)."""
    got = {t for word, _, _ in heard for t in _tokens(word)}
    said = _tokens(text)
    return sum(1 for t in said if t in got) / max(1, len(said))


def acting(persona: str, mood: str) -> str:
    """The direction an acted line is performed with: how its mood clip was made, and never a laugh
    (owner, 2026-12-05: laughs kept slipping in)."""
    return f"{persona} For this line: {MOODS[mood][1]}.{NO_LAUGH}"


def laughs(heard: list[tuple[str, float, float]], text: str) -> bool:
    """True when the recogniser heard laughter in a take: a laugh word (or a bracketed sound) the script doesn't have."""
    said = set(_tokens(text))
    for word, _, _ in heard:
        if re.search(r"[\[(]", word):
            return True
        if any(tok in LAUGH_WORDS and tok not in said for tok in _tokens(word)):
            return True
    return False


def mood_dir(voice: str) -> Path:
    return REF_DIR / f"{voice}-moods"


def mood_refs(voice: str) -> dict[str, tuple[bytes, str]]:
    """The voice's mood clips: {mood: (WAV, its words)}; empty if none were made."""
    folder, out = mood_dir(voice), {}
    for mood in MOODS:
        wav, txt = folder / f"{mood}.wav", folder / f"{mood}.txt"
        if wav.exists() and txt.exists():
            out[mood] = (wav.read_bytes(), txt.read_text(encoding="utf-8").strip())
    return out


# How a voice is kept the same person (setting "voice_lock"):
#   anchor  every line is ACTED (preset voice + its delivery note: laughs, sighs, sarcasm), TAKES times. The kept take
#           is the one closest to the locked voice (Qwen's own speaker encoder) AND to the episode's pitch centre
#           (the median pitch of every take): the reference only says WHO; its own pitch is one acted moment, so
#           steering every line to it shifted a whole demo up 2 semitones (2026-12-04). A kept take still more
#           than PITCH_OK off the centre is nudged back. Acting and one voice.
#   clone   every line is a clone of the reference: the steadiest voice, but no per-line acting.
#   off     acted, one take, no checks (the voice can drift line to line).
LOCKS = ("acted", "moods", "anchor", "clone", "off")
ACTED_TAKES = 4             # "acted": takes per acted line, the one most like the locked voice is kept (as for the mood clips)
HOOK_CALM = 1               # the opening line is always said straight (an acted opener laughed, 2026-12-05)
TAKES = 3
PITCH_OK = 1.5              # semitones off the episode's pitch centre before a line is corrected...
PITCH_MAX = 1.5             # ...and at most this much (more would sound processed)
PITCH_WEIGHT = 0.03         # take choice: this much voice similarity is worth one semitone closer to the centre


def semitones(f_target: float, f_now: float) -> float:
    """How many semitones to move f_now to reach f_target."""
    import math

    if f_target <= 0 or f_now <= 0:
        return 0.0
    return 12 * math.log2(f_target / f_now)


def pitch_fix(diff: float) -> float:
    """The correction for a line `diff` semitones off: none if close enough, else capped."""
    if abs(diff) < PITCH_OK:
        return 0.0
    return round(max(-PITCH_MAX, min(PITCH_MAX, diff)), 2)


def best_take(scores: list[float]) -> int:
    return max(range(len(scores)), key=lambda i: scores[i])


CALM_WEIGHT = 0.012          # deadpan: this much voice similarity is worth one semitone less pitch swing in a take


def take_score(similarity: float, pitch: float, centre: float, spread: float = 0.0) -> float:
    """How good a take is: sounds like the locked voice, at the episode's usual pitch, and (for the calm narrator)
    with the least pitch swing inside it (`spread`, semitones)."""
    score = similarity - PITCH_WEIGHT * abs(semitones(centre, pitch)) if pitch > 0 and centre > 0 else similarity
    return score - CALM_WEIGHT * max(0.0, spread)


def pitch_spread(samples, sr: int) -> float:
    """How much the pitch moves inside a take: the spread (std) of its voiced pitch, in semitones."""
    import librosa
    import numpy as np

    f0, voiced, _ = librosa.pyin(np.asarray(samples, dtype=np.float32), fmin=65, fmax=400, sr=sr, frame_length=2048)
    f0 = f0[voiced & ~np.isnan(f0)] if f0 is not None else np.array([])
    return float(np.std(12 * np.log2(f0 / np.median(f0)))) if f0.size > 5 else 0.0


def pitch_centre(pitches: list[float]) -> float:
    found = sorted(p for p in pitches if p > 0)
    return found[len(found) // 2] if found else 0.0


def median_pitch(samples, sr: int) -> float:
    """Median voice pitch (Hz) of a line, voiced parts only (librosa pYIN, in the cloud image)."""
    import librosa
    import numpy as np

    y = np.asarray(samples, dtype=np.float32)
    f0, voiced, _ = librosa.pyin(y, fmin=65, fmax=400, sr=sr, frame_length=2048)
    f0 = f0[voiced & ~np.isnan(f0)] if f0 is not None else np.array([])
    return float(np.median(f0)) if f0.size else 0.0


def pick_take(durations: list[float]) -> int:
    """Index of the most typical take (median length): no rushed or dragged reading."""
    order = sorted(range(len(durations)), key=lambda i: durations[i])
    return order[len(order) // 2]


# ---------------------------------------------------------------- directions: feelings, not voice descriptions
# Words that describe the VOICE (pitch, loudness, breathiness, speed, noises) make the model recast the speaker
# and invent long laughs; directions keep only the feeling (owner, 2026-12-04). Enforced here, whatever wrote them.
VOICE_PHRASES = ["under the breath", "under his breath", "under her breath", "tapping out each word", "a beat of pause",
                 "beat of pause", "drawn out", "drawn-out", "slow-clap", "slow clap", "in a whisper", "leaning in"]
VOICE_WORDS = ["whisper", "whispered", "whispering", "whispery", "hushed", "low", "lower", "deep", "deeper", "high",
               "higher", "pitch", "pitched", "slow", "slowly", "slower", "fast", "faster", "loud", "loudly", "louder",
               "quiet", "quietly", "soft", "softly", "breathy", "raspy", "gravelly", "husky", "nasal", "shout", "shouting",
               "yell", "yelling", "scream", "mutter", "muttered", "muttering", "mumble", "mumbled", "laugh", "laughs",
               "laughing", "laughter", "chuckle", "chuckles", "chuckling", "giggle", "giggling", "snort", "cough",
               "coughing", "sigh", "sighs", "sighing", "gasp", "pause", "pauses", "breath", "breathe", "voice"]
_VOICE_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, VOICE_WORDS), key=len, reverse=True)) + r")\b", re.IGNORECASE)


def clean_note(note: str) -> str:
    """A delivery note reduced to its feeling ("Low and conspiratorial, leaning in" -> "conspiratorial")."""
    text = str(note or "")
    for phrase in VOICE_PHRASES:
        text = re.sub(re.escape(phrase), " ", text, flags=re.IGNORECASE)
    text = _VOICE_RE.sub(" ", text)
    text = re.sub(r"'[^']*'", " ", text)                              # quoted words ("land 'nothing' flat")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\b(?:a little |a bit )?(?:on|at|for|over) the (?:last|first|next|final) (?:\w+ )?(?:words?|line|bit)\b", " ",
                  text, flags=re.IGNORECASE)                            # "...on the last two words"
    text = re.sub(r"\b(?:land|hitting|hit|stressing|stress)\b(?:\s+it)?(?:\s+(?:flat|hard))?", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:energy|a little|a bit)\s*(?=[,;.]|$)", " ", text, flags=re.IGNORECASE)   # orphans left behind
    text = re.sub(r"\b(a|an|the|with|and|then|on|in|of|to|little)\s*(?=[,;.]|$)", " ", text, flags=re.IGNORECASE)
    parts = [p.strip(" -") for p in re.split(r"[,;.]", text)]
    parts = [re.sub(r"^(and|with)\s+", "", p, flags=re.IGNORECASE).strip() for p in parts]
    parts = [re.sub(r"\s+", " ", p) for p in parts if len(re.findall(r"[A-Za-z]{3,}", p)) >= 1]
    return ", ".join(parts)[:160]


def plan(lines: list[dict], voice: str, tone: str) -> tuple[str, str | None, list[str]]:
    """(model, speaker, each line's feeling) for a list of {"id", "text", "note"} lines."""
    model, speaker = VOICES[voice]
    t = TONES.get(tone, TONES["normal"])
    return model, speaker, [clean_note(l.get("note") or "") or t["default_note"] for l in lines]


def direction(feelings: list[str], voice: str, tone: str, model: str) -> str:
    """The instruction for one take covering one or more lines, each with its feeling."""
    t = TONES.get(tone, TONES["normal"])
    seen = []
    for f in feelings:
        if f not in seen:
            seen.append(f)
    if tone == "deadpan":
        seen = [calm_note(f) for f in seen]
    feel = seen[0] if len(seen) == 1 else "Sentence by sentence: " + "; then ".join(seen)
    if model == "design":
        return f"{VOICE_PERSONAS.get(voice, t['persona'])} For this part: {feel}"
    return f"{CALM if tone == 'deadpan' else STEADY} {feel}"


# ---------------------------------------------------------------- a few sentences per take
# Each take is a fresh performance with no memory of the last, so voicing one sentence at a time let the voice
# change every few seconds. Lines are voiced in chunks of up to CHUNK_LINES sentences and split back at the pauses.
CHUNK_LINES = 3
CHUNK_WORDS = 45
MIN_GAP = 0.12              # seconds of quiet that can be a sentence break


def chunk_lines(texts: list[str], most: int = CHUNK_LINES, words: int = CHUNK_WORDS) -> list[list[int]]:
    """Consecutive line indexes grouped into chunks of at most `most` lines and about `words` words."""
    groups, cur, count = [], [], 0
    for i, text in enumerate(texts):
        n = len(text.split())
        if cur and (len(cur) >= most or count + n > words):
            groups.append(cur)
            cur, count = [], 0
        cur.append(i)
        count += n
    if cur:
        groups.append(cur)
    return groups


def choose_splits(gaps: list[tuple[float, float]], targets: list[float]) -> list[float] | None:
    """Where to cut between sentences: for each expected boundary (in order), the pause closest to it, longer pauses
    preferred. gaps are (centre, length) in seconds. None if there aren't enough pauses."""
    cuts, after = [], -1.0
    for k, target in enumerate(targets):
        left = len(targets) - k - 1                                   # pauses still needed after this one
        options = [g for g in gaps if g[0] > after]
        options = options[:len(options) - left] if left else options
        if not options:
            return None
        best = min(options, key=lambda g: abs(g[0] - target) - 0.5 * g[1])
        cuts.append(best[0])
        after = best[0]
    return cuts


def split_take(samples, sr: int, weights: list[float]) -> list | None:
    """One take of several sentences cut into one clip per sentence, at the pauses nearest where each sentence
    should end (by its share of the syllables). None when it can't be split believably."""
    import numpy as np

    data = np.asarray(samples, dtype=np.float32)
    if len(weights) == 1:
        return [data]
    win = max(1, int(sr * WINDOW))
    n = data.size // win
    if n < 10:
        return None
    rms = np.sqrt((data[:n * win].reshape(n, win) ** 2).mean(axis=1))
    loud = np.flatnonzero(rms >= float(rms.max()) * 0.03)
    if not loud.size:
        return None
    first, last = int(loud[0]), int(loud[-1])
    quiet = rms < float(rms.max()) * 0.03
    gaps, i = [], first
    while i <= last:
        if quiet[i]:
            j = i
            while j <= last and quiet[j]:
                j += 1
            if (j - i) * WINDOW >= MIN_GAP:
                gaps.append((((i + j) / 2) * WINDOW, (j - i) * WINDOW))
            i = j
        else:
            i += 1
    total = sum(weights)
    span = (last - first) * WINDOW
    targets, acc = [], 0.0
    for w in weights[:-1]:
        acc += w
        targets.append(first * WINDOW + span * acc / total)
    cuts = choose_splits(gaps, targets)
    if cuts is None:
        return None
    edges = [0] + [int(c * sr) for c in cuts] + [data.size]
    pieces = [data[a:b] for a, b in zip(edges, edges[1:])]
    expected = [span * w / total for w in weights]
    for piece, want in zip(pieces, expected):                          # a cut in the wrong place shows up as a
        if piece.size / sr < 0.35 or not 0.4 <= (piece.size / sr) / max(want, 0.1) <= 2.5:   # badly sized piece
            return None
    return pieces


# ---------------------------------------------------------------- sentence segments, cut by word timings
# A take of several sentences is cut where the speech recogniser (voice/aligner_models.py) heard one sentence end and
# the next begin, never at a mere pause ("Congrats, | humanity" was cut at its comma, 2026-12-04). And a run of tiny
# sentences ("The. Cat. Sat. On. The.") is voiced on its own: in the same take its choppy delivery leaked into
# the sentences around it.
SEG_GAP = 0.12              # seconds of silence between two segments of the same line
STACCATO_WORDS = 1          # one-word sentences ("The. Cat. Sat.").
STACCATO_RUN = 3            # ...this many in a row are voiced on their own
SNAP = 0.25                 # a cut moves to the quietest moment within this many seconds
PAUSE = 0.12                # ...of a stretch at least this long (a pause, never a consonant's gap)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", str(text).strip()) if s]


def segments(texts: list[str]) -> list[dict]:
    """Each line's text as segments, in order: {"line": index, "text", "alone": bool}. Consecutive ordinary sentences
    of a line stay one segment; a staccato run (STACCATO_RUN+ sentences of <= STACCATO_WORDS words) is its own."""
    out = []
    for li, text in enumerate(texts):
        sents = _sentences(text) or [str(text)]
        short = [len(s.split()) <= STACCATO_WORDS for s in sents]
        runs, i = [], 0                                # staccato runs: (first, past-last) sentence index
        while i < len(sents):
            if not short[i]:
                i += 1
                continue
            j = i
            while j < len(sents) and short[j]:
                j += 1
            if j - i >= STACCATO_RUN:
                runs.append((i, j))
            i = j
        pos = 0
        for a, b in runs + [(len(sents), len(sents))]:
            if a > pos:
                out.append({"line": li, "text": " ".join(sents[pos:a]), "alone": False})
            if b > a:
                out.append({"line": li, "text": " ".join(sents[a:b]), "alone": True})
            pos = b
    return out


def chunk_segments(segs: list[dict], most: int = CHUNK_LINES, words: int = CHUNK_WORDS) -> list[list[int]]:
    """Segment indexes grouped into takes: up to `most` segments and about `words` words, staccato ones alone."""
    groups, cur, count = [], [], 0
    for i, seg in enumerate(segs):
        n = len(seg["text"].split())
        if seg["alone"]:
            if cur:
                groups.append(cur)
            groups.append([i])
            cur, count = [], 0
            continue
        if cur and (len(cur) >= most or count + n > words):
            groups.append(cur)
            cur, count = [], 0
        cur.append(i)
        count += n
    if cur:
        groups.append(cur)
    return groups


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", str(text).lower().replace("’", "'"))


def cut_times(heard: list[tuple[str, float, float]], seg_texts: list[str], slack: int = 2) -> list[float] | None:
    """Seconds to cut a take of `seg_texts` between segments, from the recogniser's words ((text, start, end)).
    Each cut sits between the last word heard of one segment and the first of the next. None when the words heard
    don't line up with the script closely enough around every cut (so the take isn't trusted)."""
    import difflib

    script, bounds = [], []
    for k, text in enumerate(seg_texts):
        if k:
            bounds.append(len(script))
        script += _tokens(text)
    words = [(tok, s, e) for w, s, e in heard for tok in _tokens(w)]
    if not script or not words:
        return None
    match = difflib.SequenceMatcher(None, script, [w[0] for w in words], autojunk=False)
    where = {}
    for a, b, size in match.get_matching_blocks():
        for n in range(size):
            where[a + n] = b + n
    if len(where) < 0.6 * len(script):
        return None
    cuts = []
    for b in bounds:
        before = [i for i in where if b - slack <= i < b]
        after = [i for i in where if b <= i < b + slack]
        if not before or not after:
            return None
        end, start = words[where[max(before)]][2], words[where[min(after)]][1]
        if start < end - 0.05:
            return None
        cuts.append((end + max(start, end)) / 2)
    if any(c2 <= c1 for c1, c2 in zip(cuts, cuts[1:])):
        return None
    return cuts


def word_times(heard: list[tuple[str, float, float]], text: str) -> list[tuple[str, float, float]]:
    """Caption timings: the script's own words (spelled as written) with the times the recogniser heard them;
    words it missed or misheard are placed in between their neighbours."""
    import difflib

    written = re.findall(r"\S+", str(text))
    flat, owner = [], []
    for wi, w in enumerate(written):
        for tok in _tokens(w):
            flat.append(tok)
            owner.append(wi)
    words = [(tok, s, e) for w, s, e in heard for tok in _tokens(w)]
    times: list = [None] * len(written)
    if flat and words:
        match = difflib.SequenceMatcher(None, flat, [w[0] for w in words], autojunk=False)
        for a, b, size in match.get_matching_blocks():
            for n in range(size):
                wi, (_, s, e) = owner[a + n], words[b + n]
                t = times[wi]
                times[wi] = (min(s, t[0]), max(e, t[1])) if t else (s, e)
        first_tok = {}
        for n, wi in enumerate(owner):
            first_tok.setdefault(wi, n)
        matched = {a + n for a, _, size in match.get_matching_blocks() for n in range(size)}
        for wi in range(1, len(written)):              # a word whose start was misheard ("30,000" for "thirty-...")
            if times[wi] and first_tok.get(wi) not in matched and times[wi - 1]:   # starts where the last one ended
                times[wi] = (times[wi - 1][1], times[wi][1])
    known = [i for i, t in enumerate(times) if t]
    end_all = max((w[2] for w in words), default=0.3 * len(written))
    if not known:                                      # nothing matched: spread the words evenly
        step = end_all / max(1, len(written))
        return [(w, round(i * step, 3), round((i + 1) * step, 3)) for i, w in enumerate(written)]
    for i, t in enumerate(times):
        if t:
            continue
        before = max((k for k in known if k < i), default=None)
        after = min((k for k in known if k > i), default=None)
        lo = times[before][1] if before is not None else 0.0
        hi = times[after][0] if after is not None else max(lo + 0.25, end_all)
        first = before + 1 if before is not None else 0
        last = after - 1 if after is not None else len(written) - 1
        span = max(1, last - first + 1)
        step = max(0.0, hi - lo) / span
        times[i] = (lo + (i - first) * step, lo + (i - first + 1) * step)
    return [(w, round(s, 3), round(e, 3)) for w, (s, e) in zip(written, times)]


def split_at_times(samples, sr: int, cuts: list[float]) -> list:
    """The take cut at `cuts` (seconds), each moved to the quietest moment within SNAP of it."""
    import numpy as np

    data = np.asarray(samples, dtype=np.float32)
    win = max(1, int(sr * WINDOW))
    n = data.size // win
    rms = np.sqrt((data[:n * win].reshape(n, win) ** 2).mean(axis=1)) if n else np.zeros(0)
    # the quietest STRETCH, not the quietest instant: a cut snapped into the tiny silence inside a word (the "p" of
    # "Replit's", 2026-12-23: the voice dipped mid-word). Loudness is averaged over PAUSE seconds first, so only a
    # real pause between words can win.
    k = max(1, int(PAUSE / WINDOW))
    calm = np.convolve(rms, np.ones(k) / k, mode="same") if n >= k else rms
    edges = [0]
    for c in cuts:
        lo, hi = max(0, int((c - SNAP) / WINDOW)), min(n, int((c + SNAP) / WINDOW) + 1)
        frame = lo + int(np.argmin(calm[lo:hi])) if hi > lo else int(c / WINDOW)
        edges.append(max(edges[-1] + 1, min(data.size - 1, frame * win + win // 2)))
    edges.append(data.size)
    return [data[a:b] for a, b in zip(edges, edges[1:])]


def join_segments(pieces: list, sr: int):
    """A line's segments joined back into one clip, each trimmed, with a short natural gap between them."""
    import numpy as np

    if len(pieces) == 1:
        return np.asarray(pieces[0], dtype=np.float32)
    gap = np.zeros(int(sr * SEG_GAP), dtype=np.float32)
    parts = []
    for k, p in enumerate(pieces):
        parts += ([gap] if k else []) + [trim(p, sr)]
    return np.concatenate(parts)


def wav_bytes(samples, sr: int) -> tuple[bytes, float]:
    import io

    import numpy as np
    import soundfile as sf

    data = np.asarray(samples, dtype=np.float32)
    buf = io.BytesIO()
    sf.write(buf, data, sr, format="WAV")
    return buf.getvalue(), round(len(data) / sr, 3)


def join(wavs, sr: int, gap: float = 0.35) -> bytes:
    """Lines joined with short pauses, as one WAV."""
    import io

    import numpy as np
    import soundfile as sf

    pause = np.zeros(int(sr * gap), dtype=np.float32)
    parts = []
    for w in wavs:
        parts += [np.asarray(w, dtype=np.float32), pause]
    buf = io.BytesIO()
    sf.write(buf, np.concatenate(parts), sr, format="WAV")
    return buf.getvalue()
