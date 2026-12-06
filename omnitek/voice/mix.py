"""
One narration track from the per-scene WAVs, placed by the timeline, then
loudness-normalised for YouTube (-14 LUFS) with FFmpeg. All inputs here are
audio we generated ourselves.
"""
import subprocess
import tempfile
from pathlib import Path

import config

TARGET_LUFS = -14


SFX_VOLUME = 0.28            # effects sit well under the voice


def narration_track(wavs: dict, timeline: dict, out: Path, ffmpeg: str | None = None, sfx: bytes | None = None) -> Path:
    """Each scene's WAV delayed to its audio_start, mixed (+ the effects track), normalised; written to `out` (WAV)."""
    exe = ffmpeg or config.FFMPEG or "ffmpeg"
    with tempfile.TemporaryDirectory() as tmp:
        inputs, filters = [], []
        for i, s in enumerate(timeline["scenes"]):
            path = Path(tmp) / f"{s['id']}.wav"
            path.write_bytes(wavs[s["id"]])
            inputs += ["-i", str(path)]
            ms = int(s["audio_start"] * 1000)
            filters.append(f"[{i}:a]adelay={ms}|{ms},apad[a{i}]")
        n = len(timeline["scenes"])
        if sfx:
            path = Path(tmp) / "sfx.wav"
            path.write_bytes(sfx)
            inputs += ["-i", str(path)]
            filters.append(f"[{n}:a]aresample=48000,volume={SFX_VOLUME},apad[a{n}]")
            n += 1
        mix = "".join(f"[a{i}]" for i in range(n))
        graph = ";".join(filters) + f";{mix}amix=inputs={n}:normalize=0:duration=longest," \
                f"atrim=0:{timeline['seconds']},loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11[out]"
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([exe, "-nostdin", "-v", "error", "-y", *inputs, "-filter_complex", graph,
                        "-map", "[out]", "-ar", "48000", "-ac", "1", str(out)], check=True, timeout=900)
    return out
