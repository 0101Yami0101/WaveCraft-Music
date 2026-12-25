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

    # Keep authored cinematography on the compiler input.  The previous
    # shorthand copied only narration/actions, so the renderer silently lost
    # explicit close/two-shot/split decisions and re-inferred a different shot.
    stage_beats = []
    for s in script["scenes"]:
        beat = {"say": s["narration"], "do": s.get("do", [])}
        for key in ("shot", "on", "split", "cut", "scene", "focus"):
            if key in s:
                beat[key] = s[key]
        stage_beats.append(beat)
    states, notes = stage.compile_beats(stage_beats, aspect,
                                        seed=script.get("title", ""))
    placed = {s["id"]: s for s in timeline["scenes"]}
    beats = [{"id": s["id"], "say": s["narration"], "start_frame": placed[s["id"]]["start_frame"],
              "frames": placed[s["id"]]["frames"], "state": state}
             for s, state in zip(script["scenes"], states)]
    from script import series as series_lib
    return {
        "title": script["title"],
        "series": series_lib.SERIES.get(script.get("series") or "", {}).get("name", ""),
        "question": " ".join(str(script.get("question") or "").split())[:90],   # shown on screen over the last line
        "theme": theme,
        "audio": audio_name,
        "timeline": {"fps": timeline["fps"], "total_frames": timeline["total_frames"],
                     "outro_frames": timeline.get("outro_frames", 0)},
        "beats": beats,
        "aspect": aspect if aspect in stage.VIEWS else "landscape",
        "view": stage.VIEWS.get(aspect, stage.VIEWS["landscape"]),
        "captions": _captions(script, placed, words or {}),
        "chapters": timeline["chapters"],
        "notes": notes,
        # objects drawn for this story (video/objects.py), only the ones it uses: {library name: svg}
        "objects": {k: v for k, v in (objects or {}).items()
                    if any(f"obj:{k}|" in str(b["state"]) for b in beats)},
        # places drawn for this story (video/objects.py, kind "scene"): {library name: svg}
        "scenes": {k: v for k, v in (scenes or {}).items()
                   if any(str(b["state"].get("set", "")).startswith(f"scene:{k}|") for b in beats)},
    }


# Caption punch (owner, 2026-12-08, growth plan step 3): each sentence's key word, and any number, is shown
# bigger and in gold. The writer names the key word ("key"); if it doesn't (or the line was rewritten since),
# the sentence's number, else its longest meaningful word.
_STOP = set("""the a an and or but so to of in on at for with from by is are was were be been being it its it's
this that these those your you you're we they he she his her their our not no yes just very really what which who
how why when where then than as into over under up down out about after before while because can could will would
should may might do does did have has had there here one all any some more most much many every each own same
such only also even still ever never again ago""".split())


def _bare(word: str) -> str:
    import re
    return re.sub(r"^[^\w$%]+|[^\w%]+$", "", str(word)).lower()


def key_word(sentence: str, asked: str | None = None) -> str | None:
    """The one word of a sentence the captions punch (bare, lower case), or None."""
    import re
    words = [_bare(w) for w in str(sentence).split()]
    words = [w for w in words if w]
    if asked and _bare(asked) in words:
        return _bare(asked)
    numbers = [w for w in words if re.search(r"\d", w)]
    if numbers:
        return numbers[0]
    meaningful = [w for w in words if w not in _STOP and len(w) >= 5]
    return max(meaningful, key=len) if meaningful else None


def _captions(script: dict, placed: dict, words: dict) -> list[dict]:
    """Burned-in caption words on the timeline; "k": 1 marks each sentence's key word (its first time said)."""
    keys = {s["id"]: key_word(s["narration"], s.get("key")) for s in script.get("scenes", [])}
    out = []
    for sid, line in words.items():
        if sid not in placed:
            continue
        key, marked = keys.get(sid), False
        for w, s, e in line:
            item = {"w": w, "s": round(placed[sid]["audio_start"] + s, 3), "e": round(placed[sid]["audio_start"] + e, 3)}
            if key and not marked and _bare(w) == key:
                item["k"], marked = 1, True
            out.append(item)
    return out
