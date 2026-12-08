"""
Everything the Remotion renderer needs for one episode, as one JSON object
(render/src/Root.tsx reads it): the script's scenes placed on the timeline,
the theme, the chapters and the narration file name.
"""


def build(script: dict, timeline: dict, theme: dict, audio_name: str | None = "voice.wav") -> dict:
    placed = {s["id"]: s for s in timeline["scenes"]}
    scenes = []
    for s in script["scenes"]:
        p = placed[s["id"]]
        scenes.append({"id": s["id"], "visual": s["visual"], "narration": s["narration"],
                       "start_frame": p["start_frame"], "frames": p["frames"]})
    return {
        "title": script["title"],
        "theme": theme,
        "audio": audio_name,
        "timeline": {"fps": timeline["fps"], "total_frames": timeline["total_frames"]},
        "scenes": scenes,
        "chapters": timeline["chapters"],
    }


def build_reel(script: dict, timeline: dict, theme: dict, audio_name: str | None = "voice.wav",
               aspect: str = "landscape", words: dict | None = None, objects: dict | None = None,
               scenes: dict | None = None) -> dict:
    """Props for the continuous Reel composition: one stage state per beat (sentence), placed on the timeline.
    aspect "portrait" = a 1080x1920 Short; words = {line id: [[word, start, end], ...]} (seconds into that line's
    audio) for burned-in captions, placed on the timeline here."""
    from video import stage

    states, notes = stage.compile_beats([{"say": s["narration"], "do": s.get("do", [])} for s in script["scenes"]], aspect,
                                        seed=script.get("title", ""))
    placed = {s["id"]: s for s in timeline["scenes"]}
    beats = [{"id": s["id"], "say": s["narration"], "start_frame": placed[s["id"]]["start_frame"],
              "frames": placed[s["id"]]["frames"], "state": state}
             for s, state in zip(script["scenes"], states)]
    return {
        "title": script["title"],
        "theme": theme,
        "audio": audio_name,
        "timeline": {"fps": timeline["fps"], "total_frames": timeline["total_frames"],
                     "outro_frames": timeline.get("outro_frames", 0)},
        "beats": beats,
        "aspect": aspect if aspect in stage.VIEWS else "landscape",
        "view": stage.VIEWS.get(aspect, stage.VIEWS["landscape"]),
        "captions": [{"w": w, "s": round(placed[sid]["audio_start"] + s, 3), "e": round(placed[sid]["audio_start"] + e, 3)}
                     for sid, line in (words or {}).items() if sid in placed for w, s, e in line],
        "chapters": timeline["chapters"],
        "notes": notes,
        # objects drawn for this story (video/objects.py), only the ones it uses: {library name: svg}
        "objects": {k: v for k, v in (objects or {}).items()
                    if any(f"obj:{k}|" in str(b["state"]) for b in beats)},
        # places drawn for this story (video/objects.py, kind "scene"): {library name: svg}
        "scenes": {k: v for k, v in (scenes or {}).items()
                   if any(str(b["state"].get("set", "")).startswith(f"scene:{k}|") for b in beats)},
    }
