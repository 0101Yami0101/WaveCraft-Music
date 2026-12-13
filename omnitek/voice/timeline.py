"""
From a script plus per-scene narration audio, the episode timeline that the
renderer follows: when each scene starts and how long it lasts, with
breathing room between scenes and a longer pause at chapter changes.

Pure arithmetic, so it's tested without any audio.
"""
FPS = 30
SCENE_GAP = 0.35            # seconds of silence between scenes
REEL_GAP = 0.18             # ...between sentences of a reel (each beat is one sentence, so less air)
CHAPTER_GAP = 0.9           # ...and between chapters
LEAD_IN = 0.6               # before the first word
TAIL = 1.5                  # after the last word, for the ending to land
REEL_LEAD_IN = 0.3          # a reel opens straight on the hook (no logo first)
REEL_TAIL = 0.6             # a reel goes almost straight from the last word to the logo card...
OUTRO = 2.5                 # ...which closes the video: the very last frame is the logo
SHORT_OUTRO = 0.0           # no end card on a Short: its last line loops straight back into its first (owner,
                            # 2026-12-09: "we don't need the logo at the end, it makes it not loop"); the corner mark stays
SHORT_TAIL = 0.8            # ...and a short hold on the final picture so the ending lands before the replay
                            # (owner, 2026-12-09: 0.35 s felt like the video was chopped off)
OLD_SHORT_OUTRO = 1.0       # what Shorts had before 2026-12-09 (the fix tool rebuilds their timing with it)


def build(script: dict, durations: dict[str, float], lead_in: float = LEAD_IN, gap: float = SCENE_GAP,
          outro: float = 0.0, tail: float = TAIL) -> dict:
    """
    durations: scene id -> seconds of narration audio.
    Returns {"fps", "total_frames", "outro_frames", "scenes": [{id, start, frames, audio_start, audio_seconds, gap_after}],
    "chapters": [...]} where a scene's frames run from its audio start until the next scene's; the last scene runs
    to the end, including `outro` seconds for the end card.
    """
    scenes = script["scenes"]
    t = lead_in
    placed = []
    for i, s in enumerate(scenes):
        seconds = durations[s["id"]]
        nxt = scenes[i + 1] if i + 1 < len(scenes) else None
        after = tail if nxt is None else (CHAPTER_GAP if nxt.get("beat") != s.get("beat") else gap)
        placed.append({"id": s["id"], "audio_start": round(t, 3), "audio_seconds": round(seconds, 3), "gap_after": after})
        t += seconds + after
    t += outro

    out, chapters = [], []
    for i, p in enumerate(placed):
        start = 0.0 if i == 0 else p["audio_start"] - placed[i - 1]["gap_after"] / 2   # visuals change mid-pause
        end = t if i == len(placed) - 1 else placed[i + 1]["audio_start"] - p["gap_after"] / 2
        p["start_frame"] = round(start * FPS)
        p["frames"] = max(1, round(end * FPS) - p["start_frame"])
        out.append(p)
        beat = scenes[i].get("beat", "")
        if beat and (not chapters or chapters[-1]["title"] != beat):
            chapters.append({"title": beat, "start": round(start, 2)})
    return {"fps": FPS, "total_frames": round(t * FPS), "outro_frames": round(outro * FPS), "seconds": round(t, 2),
            "scenes": out, "chapters": chapters}


def youtube_chapters(timeline: dict) -> str:
    """'0:00 Title' lines for the description (YouTube needs the first at 0:00, each at least 10 s)."""
    lines, last = [], -10.0
    for c in timeline["chapters"]:
        start = 0.0 if not lines else c["start"]
        if start - last < 10 and lines:
            continue
        minutes, seconds = divmod(int(start), 60)
        lines.append(f"{minutes}:{seconds:02d} {c['title']}")
        last = start
    return "\n".join(lines) if len(lines) >= 3 else ""
