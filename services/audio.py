"""
Post-processing for generated audio.

AceStep renders a fixed-length canvas: `audio_duration` is how much audio it
makes, not how long the song turns out to be. If the composition resolves
early, the remainder is silence or a low-level tail — which is why every
video came out at exactly the requested length regardless of when the music
actually stopped. Passing no duration does not help; the API just
substitutes its own fixed default (120s).

So the fix is on this side: find where the music really ends and cut there,
with a short fade so the ending sounds deliberate rather than chopped. The
renderer derives video length straight from the audio file
(`duration = wav.shape[-1] / sr` in visuals/render.py), so trimming the
audio is what makes the video match the song.

Every threshold is deliberately conservative — a wrong trim would cut real
music, so detection has to be obviously right before anything is removed.
"""
import re
import subprocess
from pathlib import Path

from config import FFMPEG_PATH, FFPROBE_PATH, env_bool, env_float

# Level below which audio counts as silence. AceStep's tails are not
# digital silence — they decay into faint noise — so -50dB is too strict to
# catch them and -35dB starts eating quiet outros.
NOISE_FLOOR_DB = env_float("AUDIO_TRIM_NOISE_DB", -45.0)

# How long that quiet has to persist before it counts as the end of the
# song, rather than a rest between phrases.
MIN_SILENCE_SEC = env_float("AUDIO_TRIM_MIN_SILENCE_SEC", 1.0)

# A sliver of the decay is kept so reverb is not clipped mid-tail.
KEEP_TAIL_SEC = env_float("AUDIO_TRIM_KEEP_TAIL_SEC", 0.35)

FADE_SEC = env_float("AUDIO_TRIM_FADE_SEC", 1.2)

# Guard rails: never leave an implausibly short song, and do not bother
# re-encoding to reclaim a second or two.
MIN_KEEP_SEC = env_float("AUDIO_TRIM_MIN_KEEP_SEC", 45.0)
MIN_TRIM_SEC = env_float("AUDIO_TRIM_MIN_TRIM_SEC", 1.5)

_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")


def probe_duration(path) -> float:
    """Length of an audio file in seconds."""
    out = subprocess.run(
        [
            FFPROBE_PATH, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def find_trailing_silence(path, noise_db: float = None, min_silence: float = None) -> float | None:
    """
    Where the closing silence begins, or None if the file ends on music.

    ffmpeg's silencedetect reports each quiet stretch as a `silence_start`
    followed by a `silence_end`. A stretch running to the end of the file
    has no `silence_end` at all — that unmatched start is what we want.
    Silence in the middle of the song (a rest, a breakdown) always gets its
    matching end and is therefore ignored.
    """
    noise_db = NOISE_FLOOR_DB if noise_db is None else noise_db
    min_silence = MIN_SILENCE_SEC if min_silence is None else min_silence

    proc = subprocess.run(
        [
            FFMPEG_PATH, "-hide_banner", "-nostats",
            "-i", str(path),
            "-af", f"silencedetect=noise={noise_db}dB:d={min_silence}",
            "-f", "null", "-",
        ],
        capture_output=True, text=True,
    )
    log = proc.stderr or ""
    starts = [float(v) for v in _SILENCE_START_RE.findall(log)]
    ends = [float(v) for v in _SILENCE_END_RE.findall(log)]

    if not starts:
        return None

    # An unmatched start means silence ran to EOF.
    if len(starts) > len(ends):
        return starts[-1]

    # Some builds do emit a final silence_end at exactly the file's end.
    if ends and abs(ends[-1] - probe_duration(path)) <= 0.35:
        return starts[-1]

    return None


def trim_trailing_silence(path, fade: float = None) -> dict:
    """
    Cut the dead air off the end of a generated track, in place.

    Returns {"trimmed": bool, "before": float, "after": float, "reason": str}
    — callers log it; nothing depends on the trim having happened.
    """
    path = Path(path)
    fade = FADE_SEC if fade is None else fade

    before = probe_duration(path)
    silence_at = find_trailing_silence(path)

    if silence_at is None:
        return {"trimmed": False, "before": before, "after": before,
                "reason": "ends on music"}

    target = min(silence_at + KEEP_TAIL_SEC, before)

    if target < MIN_KEEP_SEC:
        return {"trimmed": False, "before": before, "after": before,
                "reason": f"detected end at {target:.1f}s is implausibly early"}
    if before - target < MIN_TRIM_SEC:
        return {"trimmed": False, "before": before, "after": before,
                "reason": "nothing meaningful to trim"}

    fade = min(fade, max(0.0, target - 0.1))
    tmp = path.with_name(f"{path.stem}_trimmed{path.suffix}")

    cmd = [
        FFMPEG_PATH, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(path),
        "-t", f"{target:.3f}",
    ]
    if fade > 0:
        cmd += ["-af", f"afade=t=out:st={target - fade:.3f}:d={fade:.3f}"]
    if path.suffix.lower() == ".mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    cmd.append(str(tmp))

    subprocess.run(cmd, check=True, capture_output=True)
    tmp.replace(path)

    after = probe_duration(path)
    return {"trimmed": True, "before": before, "after": after,
            "reason": f"cut {before - after:.1f}s of trailing silence"}


_EBUR128_I_RE = re.compile(r"I:\s*(-?[\d.]+)\s*LUFS")
_EBUR128_LRA_RE = re.compile(r"LRA:\s*(-?[\d.]+)\s*LU")
_ASTATS_RE = {
    "peak_db": re.compile(r"Peak level dB:\s*(-?[\d.inf]+)"),
    "rms_db": re.compile(r"RMS level dB:\s*(-?[\d.inf]+)"),
    "crest_factor": re.compile(r"Crest factor:\s*(-?[\d.inf]+)"),
    "flat_factor": re.compile(r"Flat factor:\s*(-?[\d.inf]+)"),
    "dynamic_range": re.compile(r"Dynamic range:\s*(-?[\d.inf]+)"),
}


def _ffmpeg_filter_log(path, audio_filter: str) -> str:
    proc = subprocess.run(
        [
            FFMPEG_PATH, "-hide_banner", "-nostats",
            "-i", str(path), "-af", audio_filter, "-f", "null", "-",
        ],
        capture_output=True, text=True,
    )
    return proc.stderr or ""


def _last_float(pattern: re.Pattern, text: str):
    found = pattern.findall(text)
    if not found:
        return None
    try:
        return float(found[-1])
    except ValueError:  # ffmpeg prints "-inf" on empty channels
        return None


def analyze(path) -> dict:
    """
    Objective measurements for comparing two renders of the same song.

    None of these say "this sounds better" — that stays a listening
    judgement. What they do catch is the ways a weaker composition model
    fails measurably: dead air it could not fill, dropouts mid-song, a
    squashed dynamic range, or a mix pinned to the limiter.

      lufs           integrated loudness (EBU R128)
      lra            loudness range — how much light and shade the
                     arrangement has; a flat song scores low
      crest_factor   peak-to-RMS; low means squashed
      flat_factor    ffmpeg's flatness measure; high means clipped/stuck
      mid_gaps       silent stretches inside the song, i.e. dropouts
      tail_silence   dead air at the end the model could not fill
    """
    path = Path(path)
    duration = probe_duration(path)

    ebur = _ffmpeg_filter_log(path, "ebur128=peak=true")
    astats = _ffmpeg_filter_log(path, "astats=metadata=1:reset=0")

    silence_log = _ffmpeg_filter_log(
        path, f"silencedetect=noise={NOISE_FLOOR_DB}dB:d={MIN_SILENCE_SEC}"
    )
    starts = [float(v) for v in _SILENCE_START_RE.findall(silence_log)]
    ends = [float(v) for v in _SILENCE_END_RE.findall(silence_log)]
    mid_gaps = min(len(starts), len(ends))

    trailing = find_trailing_silence(path)
    tail_silence = round(duration - trailing, 2) if trailing is not None else 0.0

    out = {
        "duration": round(duration, 2),
        "lufs": _last_float(_EBUR128_I_RE, ebur),
        "lra": _last_float(_EBUR128_LRA_RE, ebur),
        "mid_gaps": mid_gaps,
        "tail_silence": tail_silence,
    }
    for name, pattern in _ASTATS_RE.items():
        out[name] = _last_float(pattern, astats)
    return out


def tidy_generated_audio(path) -> dict:
    """
    The one call the pipeline makes. Honours AUDIO_TRIM_SILENCE, and never
    raises: a failed trim leaves the original audio untouched and the run
    carries on, because a slightly long song is much better than no song.
    """
    if not env_bool("AUDIO_TRIM_SILENCE", True):
        return {"trimmed": False, "reason": "disabled"}
    try:
        return trim_trailing_silence(path)
    except Exception as exc:
        print(f"  Silence trim skipped: {exc}")
        return {"trimmed": False, "reason": str(exc)}
