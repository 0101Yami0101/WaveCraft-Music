"""
Fix part of a finished video: re-render some sentences with today's renderer and stitch them back into the video,
keeping everything else, the voice included (owner, 2026-12-08: "clip and re-render just a certain portion of a
video and stitch it back"; the first use replaced the published air-satellites Short's train sentence, whose wheels
orbited one point).

Two ways to know exactly what those frames looked like:
- exact: every render since 2026-12-08 saves its inputs next to the video (<video>.inputs.json: the reel script,
  timeline, caption timings, theme and that video's own drawings), so the part is rebuilt frame-exact;
- rebuilt: older videos have only the script and the voice track. The sentence starts are found in the track (the
  pauses between sentences, matched to where the recogniser hears each sentence begin), the captions are timed the
  way the narrator timed them, and drawings that weren't kept come from `overrides` (else their fallback icons).

The stitch (splice_filter): the new frames fade in over FADE_IN frames as the camera moves into the first sentence,
and hand back HANDOFF frames into the next sentence (the camera already moving away, the next sentence's things not
in yet) over FADE_OUT frames. During both fades the original's caption band is laid on top: the captions are the
same text, so they never show double while the pictures crossfade. The original audio is copied untouched.
modal_app.py: fix (local), /fix (Telegram), _fix_render.
"""
import re

FADE_IN = 10                 # frames: the new part fades in as the camera moves into the first sentence
FADE_OUT = 5                 # frames: and hands back to the original just after the next sentence starts
HANDOFF = 6                  # frames into the next sentence where the original takes over again
FEATHER = 24                 # pixels: a replaced box blends into the original over this much
REACH = 0.6                  # seconds: how far a heard sentence start may be from the pause it really starts at
CAPTION_BAND = {"portrait": (1350, 200)}         # y, height of the burned-in captions (render/src/reel/Reel.tsx)
CHUNK, OVERLAP = 28.0, 4.0   # the recogniser hears at most 30 s at a time


def parse_sentences(text: str, count: int) -> tuple[int, int]:
    """"8", "7-9", "7 to 9" or "7,8,9" (one run of sentences, numbered from 1) -> (first, last)."""
    nums = [int(n) for n in re.findall(r"\d+", str(text or ""))]
    if not nums:
        raise ValueError("say which sentence(s), e.g. 8 or 7-9")
    first, last = (nums[0], nums[-1]) if re.search(r"-|to", str(text)) and len(nums) == 2 else (min(nums), max(nums))
    if len(nums) > 2 and sorted(nums) != list(range(min(nums), max(nums) + 1)):
        raise ValueError("one run of sentences at a time, e.g. 7-9")
    if first > last:
        first, last = last, first
    if first < 1 or last > count:
        raise ValueError(f"the video has sentences 1 to {count}")
    return first, last


def plan(scenes: list[dict], first: int, last: int, total_frames: int) -> dict:
    """Which frames to render and how to stitch them: {"start", "end" (exclusive), "fade_in", "fade_out"}.
    `scenes`: the timeline's scenes in order (start_frame, frames)."""
    start = scenes[first - 1]["start_frame"]
    if last >= len(scenes):                       # to the end of the video: nothing to hand back to
        end, fade_out = total_frames, 0
    else:
        end, fade_out = min(total_frames, scenes[last]["start_frame"] + HANDOFF), FADE_OUT
    return {"start": start, "end": end, "fade_in": 0 if start == 0 else FADE_IN, "fade_out": fade_out}


def splice_filter(p: dict, fps: int, aspect: str = "portrait") -> str:
    """The ffmpeg filter that lays the new part (input 1, its frames starting at p["start"]) into the original
    (input 0), output [v]."""
    st = p["start"] / fps
    length = (p["end"] - p["start"]) / fps
    new = f"[1:v]trim=end_frame={p['end'] - p['start']},format=yuva420p"
    where = "0:0"
    if p.get("region"):                          # only a box of the frame, its edges feathered into the original
        x, y, w, h = p["region"]
        f = max(2, min(FEATHER, w // 4, h // 4))
        new = (f"color=c=white:s={w - 2 * f}x{h - 2 * f}:d={length + 1:.3f}:r={fps},pad={w}:{h}:{f}:{f}:black,"
               f"boxblur={f // 2}:1,format=gray[mask];"
               f"[1:v]trim=end_frame={p['end'] - p['start']},crop={w}:{h}:{x}:{y},format=yuva420p[box];"
               f"[box][mask]alphamerge")
        where = f"{x}:{y}"
    if p["fade_in"]:
        new += f",fade=t=in:st=0:d={p['fade_in'] / fps:.4f}:alpha=1"
    if p["fade_out"]:
        new += f",fade=t=out:st={length - p['fade_out'] / fps:.4f}:d={p['fade_out'] / fps:.4f}:alpha=1"
    new += f",setpts=PTS-STARTPTS+{st:.4f}/TB[ov]"
    windows = []
    if p["fade_in"]:
        windows.append(f"between(t,{st:.4f},{(p['start'] + p['fade_in'] + 2) / fps:.4f})")
    if p["fade_out"]:
        windows.append(f"between(t,{(p['end'] - p['fade_out'] - 2) / fps:.4f},{(p['end'] + 2) / fps:.4f})")
    band = CAPTION_BAND.get(aspect)
    if not band or not windows:
        return f"{new};[0:v][ov]overlay={where}:eof_action=pass:format=auto,format=yuv420p[v]"
    y, h = band
    return (f"[0:v]split[base][src];[src]crop=iw:{h}:0:{y}[band];{new};"
            f"[base][ov]overlay={where}:eof_action=pass:format=auto[mix];"
            f"[mix][band]overlay=0:{y}:enable='{'+'.join(windows)}',format=yuv420p[v]")


def chunks(seconds: float) -> list[tuple[float, float]]:
    """Overlapping stretches of a track short enough for the recogniser."""
    out, t = [], 0.0
    while t < seconds:
        out.append((t, min(seconds, t + CHUNK)))
        if t + CHUNK >= seconds:
            break
        t += CHUNK - OVERLAP
    return out


def merge_heard(parts: list[tuple[tuple[float, float], list]]) -> list:
    """Words heard in overlapping stretches -> one list: each word is kept from the stretch whose own middle part
    it falls in (half the overlap each side), so none is counted twice."""
    out = []
    for n, ((a, b), words) in enumerate(parts):
        lo = a + (OVERLAP / 2 if n else 0)
        hi = b - (OVERLAP / 2 if n < len(parts) - 1 else 0)
        out += [w for w in words if lo <= (w[1] + w[2]) / 2 < hi]
    return sorted(out, key=lambda w: w[1])


def silences(ffmpeg_log: str) -> list[tuple[float, float]]:
    """ffmpeg silencedetect output -> [(start, end)] of every pause."""
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", ffmpeg_log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", ffmpeg_log)]
    return list(zip(starts, ends))


def line_starts(pauses: list[tuple[float, float]], heard_starts: list[float], first_at: float = 0.0) -> list[float]:
    """Where each sentence's audio really starts: the end of the pause nearest where the recogniser heard it
    begin (it is coarse at sentence edges), else what it heard. The first sentence starts at `first_at` (the
    narration track's lead-in) when no pause is near."""
    out = []
    for i, t in enumerate(heard_starts):
        near = [e for _, e in pauses if abs(e - t) <= REACH and (not out or e > out[-1] + 0.2)]
        out.append(min(near, key=lambda e: abs(e - t)) if near else (first_at if i == 0 and first_at else t))
    return out
