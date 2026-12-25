"""
One narration track from the per-scene WAVs, placed by the timeline, then
loudness-normalised for YouTube (-14 LUFS) with FFmpeg. All inputs here are
audio we generated ourselves, plus (Shorts) a background music track that was
re-encoded by FFmpeg when it was added to the library (voice/music.py).
"""
import subprocess
import tempfile
from pathlib import Path

import config

TARGET_LUFS = -14


SFX_VOLUME = 0.24            # effects sit well under the voice (15% down, owner 2026-12-17: they dulled first words)
MUSIC_VOLUME = 0.2           # music sits under everything (services/settings.py music_volume overrides it)
MUSIC_FADE_IN, MUSIC_FADE_OUT = 0.3, 0.5     # short: a Short loops straight back to its start


def narration_track(wavs: dict, timeline: dict, out: Path, ffmpeg: str | None = None, sfx: bytes | None = None,
                    music: bytes | None = None, music_volume: float | None = None) -> Path:
    """Each scene's WAV delayed to its audio_start, mixed (+ the effects track, + music ducked under the voice:
    quieter while words are spoken, up again in the pauses and on the end card), normalised; written to `out`."""
    exe = ffmpeg or config.FFMPEG or "ffmpeg"
    seconds = timeline["seconds"]
    with tempfile.TemporaryDirectory() as tmp:
        inputs, filters = [], []
        for i, s in enumerate(timeline["scenes"]):
            path = Path(tmp) / f"{s['id']}.wav"
            path.write_bytes(wavs[s["id"]])
            inputs += ["-i", str(path)]
            ms = int(s["audio_start"] * 1000)
            filters.append(f"[{i}:a]adelay={ms}|{ms},apad[a{i}]")
        n = len(timeline["scenes"])
        voices = "".join(f"[a{i}]" for i in range(n))
        keys = (["[key]"] if music else []) + (["[fxkey]"] if sfx else [])
        if keys:
            # the voices first as one stream: it's both heard and the key that ducks the music and the effects
            filters.append(f"{voices}amix=inputs={n}:normalize=0:duration=longest,asplit={1 + len(keys)}[voice]"
                           + "".join(keys))
            mixed, count = ["[voice]"], 1
        else:
            mixed, count = [f"[a{i}]" for i in range(n)], n
        k = n
        if sfx:
            path = Path(tmp) / "sfx.wav"
            path.write_bytes(sfx)
            inputs += ["-i", str(path)]
            filters.append(f"[{k}:a]aresample=48000,volume={SFX_VOLUME},apad[fxr];"       # dips under every word
                           f"[fxr][fxkey]sidechaincompress=threshold=0.03:ratio=3:attack=10:release=250[fx]")
            mixed.append("[fx]")
            count += 1
            k += 1
        if music:
            path = Path(tmp) / "music.m4a"
            path.write_bytes(music)
            inputs += ["-stream_loop", "-1", "-i", str(path)]             # loops if the Short outlasts the track
            vol = MUSIC_VOLUME if music_volume is None else music_volume
            filters.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=mono,volume={vol},"
                           f"afade=t=in:d={MUSIC_FADE_IN},afade=t=out:st={max(0.0, seconds - MUSIC_FADE_OUT):.2f}:"
                           f"d={MUSIC_FADE_OUT},atrim=0:{seconds}[bed];"
                           f"[bed][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[duck]")
            mixed.append("[duck]")
            count += 1
        if music:
            # The voice and effects are normalised on their own, THEN the music goes under them at a fixed level:
            # normalising everything together turned the music up in every pause (loudnorm rides the gain).
            spoken = [x for x in mixed if x != "[duck]"]
            graph = ";".join(filters) + f";{''.join(spoken)}amix=inputs={len(spoken)}:normalize=0:duration=longest," \
                    f"atrim=0:{seconds},loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11[norm];" \
                    f"[norm][duck]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.89:level=false[out]"
        else:
            graph = ";".join(filters) + f";{''.join(mixed)}amix=inputs={count}:normalize=0:duration=longest," \
                    f"atrim=0:{seconds},loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11[out]"
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([exe, "-nostdin", "-v", "error", "-y", *inputs, "-filter_complex", graph,
                        "-map", "[out]", "-ar", "48000", "-ac", "1", str(out)], check=True, timeout=900)
    return out
