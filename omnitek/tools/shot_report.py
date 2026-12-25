"""Audit the portrait cinematography contract for the AI-language fixture."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from video import stage
from tools.camera_contract import camera_at, drift

FPS = 25
DEFAULT_BEAT_FRAMES = 85  # fallback for callers that provide no timeline
FIXTURE_STARTS = (0, 114, 221, 328, 436, 543, 651, 758, 866, 973, 1080, 1188)
PORTRAIT_SCREEN = {"w": 1080, "h": 1920}
PORTRAIT_WORD_CAPTION = (1360, 1630)  # Reel.tsx: view.cy + view.h / 2 + 50


def render_scene_beats(beats):
    """Build the exact beat shape consumed by props.build_reel/as_reel_script."""
    return [{"say": b.get("say", ""), "do": b.get("do", []), **stage.camera_of(b)} for b in beats]


def _framed(state):
    on = state.get("on")
    if state.get("shot") == "two-shot" or isinstance(on, list):
        return list(on or [])
    if on:
        return [on]
    if state.get("shot") == "wide" and state.get("scene") and state.get("touched"):
        return list(state["touched"])
    return list(state.get("actors", {}))


def _inside(box, cam, view):
    hw, hh = view["w"] / (2 * cam["zoom"]), view["h"] / (2 * cam["zoom"])
    return (box[0] >= cam["x"] - hw and box[1] <= cam["x"] + hw and
            box[2] >= cam["y"] - hh and box[3] <= cam["y"] + hh)


def _screen_box(box, cam, view):
    """Map a stage/world box through the same portrait camera coordinates as Reel."""
    return (view["cx"] + (box[0] - cam["x"]) * cam["zoom"],
            view["cx"] + (box[1] - cam["x"]) * cam["zoom"],
            view["cy"] + (box[2] - cam["y"]) * cam["zoom"],
            view["cy"] + (box[3] - cam["y"]) * cam["zoom"])


def _rects_overlap(a, b):
    return a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]


def _spring(frame, fps=30, damping=14, stiffness=85):
    """Small deterministic approximation of Remotion's spring for audit boxes."""
    if frame <= 0:
        return 0.0
    rate = min(0.42, 0.5 * damping / fps + 0.015 * stiffness / fps)
    return 1.0 - (1.0 + rate * frame) * pow(2.718281828, -rate * frame)


def _timeline(states, beats):
    starts = [b.get("start_frame") for b in beats]
    if all(isinstance(x, (int, float)) for x in starts):
        starts = [int(x) for x in starts]
    elif len(states) == len(FIXTURE_STARTS):
        starts = list(FIXTURE_STARTS)
    else:
        starts = [i * DEFAULT_BEAT_FRAMES for i in range(len(states))]
    rows = []
    for i, state in enumerate(states):
        end = starts[i + 1] if i + 1 < len(starts) else starts[i] + DEFAULT_BEAT_FRAMES
        rows.append({"start_frame": starts[i], "frames": max(1, end - starts[i]), "state": state})
    return rows


def _actor_at(states, index, fraction, beat_frames=None):
    """Actor box after the same beat-boundary blend/entrance that Reel uses."""
    out = {}
    current = states[index].get("actors", {})
    previous = states[index - 1].get("actors", {}) if index else {}
    frames = beat_frames or _timeline(states, [{}] * len(states))[index]["frames"]
    local = frames * fraction
    for aid, a in current.items():
        old = previous.get(aid)
        if old:
            p = _spring(local)
            x, y = old["x"] + (a["x"] - old["x"]) * p, old["y"] + (a["y"] - old["y"]) * p
        else:
            x, y = a["x"], a["y"]
            enter = a.get("enter")
            if enter:
                delay = 4
                q = max(0.0, local - delay)
                slide = 1.0 - _spring(q, damping=15, stiffness=70)
                dx, dy = {"left": (-1300, 0), "right": (1300, 0), "top": (0, -1300), "bottom": (0, 1300)}.get(enter, (0, 0))
                x += dx * slide
                y += dy * slide
        out[aid] = dict(a, x=x, y=y)
    return out


def audit(states, beats, aspect="portrait"):
    """Return human-readable failures for subjects, bounds, and comparisons."""
    view = stage.VIEWS[aspect]
    issues = []
    comparison_words = {"or", "versus", "vs", "compare", "comparison", "either"}
    timeline = _timeline(states, beats)
    for number, (state, beat) in enumerate(zip(states, beats), 1):
        actors = _actor_at(states, number - 1, 0.50, timeline[number - 1]["frames"])
        framed = _framed(state)
        missing = [aid for aid in framed if aid not in actors]
        if missing:
            issues.append(f"{number:02d} framed subject not on stage: {', '.join(missing)}")
        visible = list(dict.fromkeys([aid for aid in framed + list(state.get("split") or []) if aid in actors]))
        words = set(str(beat.get("say", "")).lower().replace("'", " ").split())
        if words & comparison_words and len(visible) < 2:
            issues.append(f"{number:02d} comparison has only one subject visible")
        for fraction in (0.25, 0.50, 0.85):
            beat_frames = timeline[number - 1]["frames"]
            local = beat_frames * fraction
            frame = timeline[number - 1]["start_frame"] + local
            cam = drift(camera_at(timeline, number - 1, local), frame)
            actors = _actor_at(states, number - 1, fraction, beat_frames)
            split = state.get("split") or []
            for aid in visible:
                a = actors[aid]
                box = (a["x"] - a["w"] / 2, a["x"] + a["w"] / 2,
                       a["y"] - a["h"] / 2, a["y"] + a["h"] / 2 + 40)
                if aid in split:
                    pane_w = view["w"] / max(1, len(split))
                    pane_cam = {"x": a["x"], "y": a["y"], "zoom": min(1.35, pane_w / (a["w"] + 120), view["h"] / (a["h"] + 180))}
                    pane_view = {"w": pane_w, "h": view["h"]}
                    if not _inside(box, pane_cam, pane_view):
                        issues.append(f"{number:02d} split pane outside frame at {fraction:.0%}: {aid}")
                elif not _inside(box, cam, view):
                    issues.append(f"{number:02d} subject/label outside frame at {fraction:.0%}: {aid}")
                if aspect == "portrait" and aid not in (state.get("split") or []):
                    sx0, sx1, sy0, sy1 = _screen_box(box, cam, {**view, "cx": 540, "cy": 790})
                    if sy1 > PORTRAIT_WORD_CAPTION[0] and sy0 < PORTRAIT_WORD_CAPTION[1]:
                        issues.append(f"{number:02d} subject enters caption band at {fraction:.0%}: {aid}")
                    if sx0 < 0 or sx1 > PORTRAIT_SCREEN["w"] or sy0 < 0 or sy1 > PORTRAIT_SCREEN["h"]:
                        issues.append(f"{number:02d} visible subject cut off at {fraction:.0%}: {aid}")
        if state.get("split") and aspect == "portrait":
            pane_w = PORTRAIT_SCREEN["w"] / len(state["split"])
            for aid in state["split"]:
                a = actors.get(aid)
                if not a:
                    continue
                scale = max(1.48, min(1.6, PORTRAIT_SCREEN["h"] / (a["h"] + 180)))
                if a["h"] * scale / PORTRAIT_SCREEN["h"] < 0.35:
                    issues.append(f"{number:02d} split pane subject too small: {aid}")
                if a["w"] * scale > pane_w + 24:
                    issues.append(f"{number:02d} split pane subject too wide: {aid}")
        for motion in state.get("motions", []):
            if motion.get("type") not in {"talk", "think", "scramble", "bubble"}:
                continue
            aid = motion.get("id")
            if aid not in actors:
                continue
            width = max(180, len(str(motion.get("text") or "?")) * 34 + 60)
            for fraction in (0.25, 0.50, 0.85):
                if not motion.get("at", 0) <= fraction <= motion.get("at", 0) + motion.get("dur", 1):
                    continue
                beat_frames = timeline[number - 1]["frames"]
                local = beat_frames * fraction
                frame = timeline[number - 1]["start_frame"] + local
                actors = _actor_at(states, number - 1, fraction, beat_frames)
                a = actors[aid]
                left = a["x"] + 30 - width * 0.2
                top = a["y"] - a["h"] * 0.48 - 150
                final_cam = drift(camera_at(timeline, number - 1, local), frame)
                final_view = view
                if aid in (state.get("split") or []):
                    pane_w = view["w"] / len(state["split"])
                    zoom = min(1.35, pane_w / (a["w"] + 120), view["h"] / (a["h"] + 180))
                    final_cam = {"x": a["x"], "y": a["y"], "zoom": zoom}
                    final_view = {"w": pane_w, "h": view["h"]}
                hw, hh = final_view["w"] / (2 * final_cam["zoom"]), final_view["h"] / (2 * final_cam["zoom"])
                x0, x1 = final_cam["x"] - hw + 18, final_cam["x"] + hw - width - 18
                y0, y1 = final_cam["y"] - hh + 18, final_cam["y"] + hh - 112 - 18
                clamped_left = max(x0, min(left, x1))
                clamped_top = max(y0, min(top, y1))
                if not _inside((clamped_left, clamped_left + width, clamped_top, clamped_top + 112), final_cam, final_view):
                    issues.append(f"{number:02d} bubble outside frame at {fraction:.0%}: {aid}")
        # Bubbles and stamps are independent foreground layers in Reel.tsx;
        # audit their actual world rectangles while their animation windows overlap.
        bubbles = [m for m in state.get("motions", []) if m.get("type") == "talk" and m.get("text")]
        stamps = [f for f in state.get("fx", []) if f.get("type") == "stamp"]
        for bubble in bubbles:
            a = actors.get(bubble.get("id"))
            if not a:
                continue
            width = max(180, len(str(bubble.get("text"))) * 34 + 60)
            raw_left = a["x"] + 30 - width * 0.2
            # Reel clamps the bubble to the current camera bounds.  That
            # clamp is what can make a distant reply collide with a nearby
            # stamp in a close shot, so include it in the audit geometry.
            frame_left = state["camera"]["x"] - view["w"] / (2 * state["camera"]["zoom"]) + 18
            frame_right = state["camera"]["x"] + view["w"] / (2 * state["camera"]["zoom"]) - width - 18
            clamped_left = max(frame_left, min(raw_left, frame_right))
            bubble_rect = (clamped_left,
                           clamped_left + width,
                           a["y"] - a["h"] * 0.48 - 150,
                           a["y"] - a["h"] * 0.48 - 38)
            b0, b1 = bubble.get("at", 0), bubble.get("at", 0) + bubble.get("dur", 1)
            for stamp in stamps:
                if stamp.get("id") not in actors:
                    continue
                s = actors[stamp["id"]]
                stamp_rect = (s["x"] + s["w"] / 2 + 10, s["x"] + s["w"] / 2 + 210,
                              s["y"] - s["h"] / 2 - 170, s["y"] - s["h"] / 2 + 30)
                s0, s1 = stamp.get("at", 0), stamp.get("at", 0) + 0.22
                if b0 < s1 and s0 < b1 and _rects_overlap(bubble_rect, stamp_rect):
                    issues.append(f"{number:02d} bubble overlaps stamp: {bubble.get('id')} / {stamp.get('id')}")
    return issues


def main():
    path = Path(__file__).parents[1] / "data" / "test_scripts" / "ai-own-language.json"
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    beats = data["short"]["beats"]
    # Keep this report on the same authored-scene path as props.build_reel:
    # camera_of carries beat-level cinematography before stage compilation.
    scene_beats = render_scene_beats(beats)
    states, notes = stage.compile_beats(scene_beats, aspect="portrait", seed=data["short"].get("title", ""))
    issues = audit(states, scene_beats)
    for number, state in enumerate(states, 1):
        cam = state["camera"]
        ids = _framed(state)
        sizes = [state["actors"][aid]["h"] * cam["zoom"] / 1080 for aid in ids if aid in state["actors"]]
        size = ",".join(f"{value:.3f}" for value in sizes) or "-"
        samples = []
        for fraction in (0.25, 0.50, 0.85):
            timeline = _timeline(states, beats)
            local = timeline[number - 1]["frames"] * fraction
            samples.append(drift(camera_at(timeline, number - 1, local),
                                 timeline[number - 1]["start_frame"] + local))
        sample_text = "/".join(f"{c['zoom']:.2f}" for c in samples)
        print(f"{number:02d} shot={state.get('shot')} on={state.get('on')} cut={state.get('cut')} "
              f"split={state.get('split')} scene={state.get('scene')} "
              f"camera=({cam['x']:.1f},{cam['y']:.1f},{cam['zoom']:.3f}) samples25/50/85z={sample_text} size={size}")
    print("shot_report: PASS" if not issues else "shot_report: FAIL")
    for issue in issues:
        print(f"- {issue}")
    if notes:
        print(f"stage notes: {len(notes)}")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
