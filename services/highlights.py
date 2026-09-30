"""
Find the best part of a song for a YouTube Short.

"Best" has no single signal, so three cheap ones are combined, and each
catches something the others miss:

    repetition  how much a stretch recurs elsewhere in the song, measured on
                beat-synchronous chroma (harmony). Choruses repeat; verses
                mostly do not. This is what finds the hook.
    energy      loudness. Catches the drop, the big riff, the final chorus.
    punch       onset strength — rhythmic density, so a loud but static pad
                does not beat a driving section of the same level.

Candidates are whole bars (8/12/16/20 of them) starting on a bar line, so a
clip never starts or ends mid-phrase. A small bonus goes to windows whose
end sounds like their start, because Shorts loop and a seamless loop keeps
people replaying. Windows that reach into the closing silence are thrown out.

This only ranks; the pipeline sends the top few to Telegram for a pick and
falls back to #1 when nobody answers. It works best on verse/chorus songs.
On something ambient with no chorus, repetition carries little signal and the
ranking leans on energy — which is where the manual pick earns its keep.
"""
import re
import subprocess
from pathlib import Path

import numpy as np

from config import FFMPEG_PATH, env_float

SR = 22050
HOP = 512

MIN_SEC = env_float("SHORT_MIN_SEC", 20.0)
MAX_SEC = env_float("SHORT_MAX_SEC", 45.0)
TARGET_SEC = env_float("SHORT_TARGET_SEC", 30.0)

# Relative weights of the three signals, plus the loop bonus. Each signal is
# z-scored across all candidate windows first, so these are comparable.
W_REPETITION = 0.40
W_ENERGY = 0.35
W_PUNCH = 0.15
W_LOOP = 0.10

_BAR_OPTIONS = (8, 12, 16, 20)
_MAX_OVERLAP = 0.30           # candidates returned may share at most 30%
_SILENCE_DB = -45.0           # frames quieter than this count as dead air


def _decode(path, sr: int = SR) -> np.ndarray:
    """Mono float32 via ffmpeg — no dependency on libsndfile's mp3 support."""
    proc = subprocess.run(
        [FFMPEG_PATH, "-v", "error", "-i", str(path),
         "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
        capture_output=True, check=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def _zscore(v: np.ndarray) -> np.ndarray:
    sd = v.std()
    return (v - v.mean()) / sd if sd > 1e-9 else np.zeros_like(v)


def _pick_bar_phase(onset_b: np.ndarray) -> int:
    """
    Beat tracking finds beats but not which one is the downbeat. Guess it as
    the phase (0-3) whose beats carry the most onset strength — downbeats
    are usually where the kick and the chord changes land.
    """
    if len(onset_b) < 8:
        return 0
    return int(np.argmax([onset_b[p::4].mean() for p in range(4)]))


def find_highlights(path, n: int = 3) -> list[dict]:
    """
    The top `n` non-overlapping windows, best first:
        [{"start", "end", "duration", "score", "repetition", "energy",
          "punch", "loop"}, ...]
    Times are seconds, rounded to milliseconds.
    """
    import librosa

    y = _decode(path)
    if y.size < SR * MIN_SEC:
        raise ValueError(f"Audio is only {y.size / SR:.1f}s — too short for a Short")

    n_frames = 1 + len(y) // HOP
    _, beats = librosa.beat.beat_track(y=y, sr=SR, hop_length=HOP, units="frames")
    if len(beats) < 32:
        # No usable pulse (ambient, rubato): fall back to a half-second grid
        # so the rest of the maths still has "beats" to work on.
        step = int(round(0.5 * SR / HOP))
        beats = np.arange(0, n_frames, step)

    bounds = librosa.util.fix_frames(beats, x_min=0, x_max=n_frames)
    beat_times = librosa.frames_to_time(bounds, sr=SR, hop_length=HOP)
    n_beats = len(bounds) - 1

    chroma = librosa.feature.chroma_stft(y=y, sr=SR, hop_length=HOP)
    rms_db = librosa.amplitude_to_db(librosa.feature.rms(y=y, hop_length=HOP), ref=np.max)
    onset = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP)[np.newaxis, :]

    chroma_b = librosa.util.sync(chroma, bounds, aggregate=np.median, pad=False)
    rms_b = librosa.util.sync(rms_db, bounds, aggregate=np.mean, pad=False)[0]
    onset_b = librosa.util.sync(onset, bounds, aggregate=np.mean, pad=False)[0]

    # Repetition: stack each beat with the next three so we compare short
    # phrases rather than single chords, then ask how closely each phrase is
    # matched somewhere at least four bars away (nearby beats trivially
    # resemble each other and would swamp the signal).
    phrase = librosa.feature.stack_memory(chroma_b, n_steps=4, mode="edge")
    phrase = phrase / (np.linalg.norm(phrase, axis=0, keepdims=True) + 1e-9)
    sim = phrase.T @ phrase
    idx = np.arange(n_beats)
    sim[np.abs(idx[:, None] - idx[None, :]) < 16] = -1.0
    k = min(3, max(1, n_beats - 16))
    repetition_b = np.sort(sim, axis=1)[:, -k:].mean(axis=1)

    unit = chroma_b / (np.linalg.norm(chroma_b, axis=0, keepdims=True) + 1e-9)
    phase = _pick_bar_phase(onset_b)
    bar_starts = list(range(phase, n_beats, 4))
    song_end = beat_times[-1]

    windows = []
    for i, b0 in enumerate(bar_starts):
        for bars in _BAR_OPTIONS:
            j = i + bars
            if j >= len(bar_starts):
                continue
            b1 = bar_starts[j]
            start, end = float(beat_times[b0]), float(beat_times[b1])
            dur = end - start
            if not (MIN_SEC <= dur <= MAX_SEC):
                continue
            seg = slice(b0, b1)
            # Anything touching the closing silence would end the Short on
            # dead air; the last 3% is usually fade-out even when not silent.
            if end > song_end * 0.97 or (rms_b[seg] < _SILENCE_DB).mean() > 0.10:
                continue
            windows.append({
                "start": start,
                "end": end,
                "duration": dur,
                "repetition": float(repetition_b[seg].mean()),
                "energy": float(rms_b[seg].mean()),
                "punch": float(onset_b[seg].mean()),
                # The Short loops: does its last beat lead back into its first?
                "loop": float(unit[:, b1 - 1] @ unit[:, b0]),
            })

    if not windows:
        raise ValueError("No window of a usable length fits this song")

    cols = {name: _zscore(np.array([w[name] for w in windows]))
            for name in ("repetition", "energy", "punch", "loop")}
    for i, w in enumerate(windows):
        length_pull = abs(w["duration"] - TARGET_SEC) / max(TARGET_SEC, 1.0)
        w["score"] = float(
            W_REPETITION * cols["repetition"][i]
            + W_ENERGY * cols["energy"][i]
            + W_PUNCH * cols["punch"][i]
            + W_LOOP * cols["loop"][i]
            - 0.15 * length_pull
        )

    chosen: list[dict] = []
    for w in sorted(windows, key=lambda w: w["score"], reverse=True):
        clash = any(
            min(w["end"], c["end"]) - max(w["start"], c["start"])
            > _MAX_OVERLAP * min(w["duration"], c["duration"])
            for c in chosen
        )
        if not clash:
            chosen.append(w)
        if len(chosen) == n:
            break

    return [{key: round(val, 3) for key, val in w.items()} for w in chosen]


def cut_clip(src, start: float, end: float, dst, fade_in: float = 0.05, fade_out: float = 0.4) -> Path:
    """
    Extract [start, end) as mp3. The fades are deliberately short: the Short
    loops, and a long fade would put an audible dip at every repeat.
    """
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dur = end - start
    fade_out = min(fade_out, dur / 4)
    subprocess.run(
        [FFMPEG_PATH, "-y", "-v", "error",
         "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
         "-af", f"afade=t=in:d={fade_in:.3f},afade=t=out:st={dur - fade_out:.3f}:d={fade_out:.3f}",
         "-c:a", "libmp3lame", "-b:a", "192k", str(dst)],
        check=True, capture_output=True,
    )
    return dst


# YouTube's own ceiling for a Short. Anything longer is published as a
# normal video, which would quietly defeat the point.
SHORTS_MAX_SEC = 180.0
SHORTS_MIN_SEC = 5.0


def parse_timestamp(text: str) -> float:
    """"95", "1:35" or "1:35.5" -> seconds."""
    text = text.strip()
    if ":" in text:
        mins, _, secs = text.partition(":")
        return int(mins) * 60 + float(secs)
    return float(text)


def parse_span(text: str, audio_duration: float | None = None) -> tuple[float, float]:
    """
    "1:30-2:00", "1:30 2:00" or "90 120" -> (start, end), validated.

    Raises ValueError with something worth showing the user, since this is
    driven straight from a Telegram message.
    """
    parts = [p for p in re.split(r"[-\s]+", text.strip()) if p]
    if len(parts) != 2:
        raise ValueError("Give a start and an end, e.g. 1:30-2:00")
    try:
        start, end = parse_timestamp(parts[0]), parse_timestamp(parts[1])
    except ValueError:
        raise ValueError("Times should look like 1:30 or 90") from None

    if end <= start:
        raise ValueError("The end has to come after the start")
    if start < 0:
        raise ValueError("The start can't be negative")
    length = end - start
    if length < SHORTS_MIN_SEC:
        raise ValueError(f"That's {length:.0f}s — a Short needs at least {SHORTS_MIN_SEC:.0f}s")
    if length > SHORTS_MAX_SEC:
        raise ValueError(
            f"That's {length / 60:.1f} min — YouTube caps a Short at "
            f"{SHORTS_MAX_SEC / 60:.0f} minutes"
        )
    if audio_duration and end > audio_duration + 0.5:
        raise ValueError(f"The song is only {fmt_time(audio_duration)} long")
    return start, end


def fmt_time(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 60}:{seconds % 60:02d}"
