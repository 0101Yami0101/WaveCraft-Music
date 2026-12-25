"""Deterministic camera contract shared by the shot audit and Reel."""
import math

PUSH = 0.04


def camera_duration(distance: float) -> int:
    return round(max(12, min(24, 12 + distance / 180)))


def camera_ease(frame: float, duration: int) -> float:
    q = max(0.0, min(1.0, frame / max(1, duration)))
    return 1.0 - math.exp(-8.0 * q) * (1.0 + 8.0 * q)


def camera_move(frame: float, source: dict, target: dict) -> dict:
    distance = math.hypot(target["x"] - source["x"], target["y"] - source["y"])
    p = camera_ease(frame, camera_duration(distance))
    return {"x": source["x"] + (target["x"] - source["x"]) * p,
            "y": source["y"] + (target["y"] - source["y"]) * p,
            "zoom": math.exp(math.log(source["zoom"]) + (math.log(target["zoom"]) - math.log(source["zoom"])) * p)}


def beat_length(beats: list, index: int) -> int:
    return (beats[index + 1]["start_frame"] - beats[index]["start_frame"]
            if index + 1 < len(beats) else beats[index]["frames"])


def camera_at(beats: list, beat_index: int, local: float) -> dict:
    target = beats[beat_index]["state"]["camera"]
    if beat_index == 0:
        source = {**target, "zoom": target["zoom"] * 1.35}
    else:
        source = camera_at(beats, beat_index - 1, beat_length(beats, beat_index - 1))
    out = camera_move(local, source, target)
    out["zoom"] *= 1.0 + PUSH * min(1.0, max(0.0, local / max(1, beat_length(beats, beat_index))))
    return out


def drift(camera: dict, frame: float) -> dict:
    return {"x": camera["x"] + math.sin(frame / 110.0) * 14 / camera["zoom"],
            "y": camera["y"] + math.cos(frame / 130.0) * 10 / camera["zoom"],
            "zoom": camera["zoom"] * (1.0 + math.sin(frame / 150.0) * 0.012)}
