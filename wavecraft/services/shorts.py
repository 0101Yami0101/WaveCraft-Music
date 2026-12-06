"""
Render the Short: the chosen highlight, vertical, with the same look as the
full video — the same drifting background, vignette pulse and logo auras,
because it goes through the very same renderer at 1080x1920.

The only new step is the crop. The artwork is landscape and a 9:16 slice
keeps about a third of its width, so where that slice sits decides whether
the Short shows her face or half of it. It is centred on her face, found by
an anime face detector (deepghs/anime_face_detection, YOLOv8, run on CPU
through onnxruntime). Two cheaper approaches were tried first and rejected:
following image detail chased the sparkles instead of the face, and OpenCV's
LBP anime cascade found faces in 1 of 14 of the channel's own artworks.

No face found → plain centre crop, since the scene prompt already asks for a
centred or centre-right character.
"""
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from config import BASE_DIR, env_float
from services.highlights import cut_clip

SHORT_W, SHORT_H = 1080, 1920

FACE_MODEL_URL = (
    "https://huggingface.co/deepghs/anime_face_detection/resolve/main/"
    "face_detect_v1.4_s/model.onnx"
)
# The model's own published threshold (face_detect_v1.4_s/threshold.json).
FACE_THRESHOLD = env_float("SHORT_FACE_THRESHOLD", 0.307)
_INFER_SIZE = 640

# Where the face sits vertically in the Short, as a fraction from the top —
# a little above centre, which leaves room for the player UI at the bottom.
FACE_Y_TARGET = env_float("SHORT_FACE_Y", 0.38)


def _face_model_path() -> Path:
    """
    Baked into the Modal image at build time (SHORT_FACE_MODEL); on the
    workstation it is fetched once into the gitignored .cache/. Kept out of
    assets/ because that directory is mounted into every deploy.
    """
    env = os.getenv("SHORT_FACE_MODEL")
    if env and Path(env).is_file():
        return Path(env)
    local = BASE_DIR / ".cache" / "models" / "anime_face_v1.4_s.onnx"
    if not local.is_file():
        import requests

        local.parent.mkdir(parents=True, exist_ok=True)
        print("Downloading anime face model (one time, ~45 MB)...")
        with requests.get(FACE_MODEL_URL, stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(local, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    fh.write(chunk)
    return local


@lru_cache(maxsize=1)
def _face_session():
    import onnxruntime as ort

    return ort.InferenceSession(str(_face_model_path()), providers=["CPUExecutionProvider"])


def find_face(img: Image.Image):
    """
    The most confident face as (cx, cy, w, h) in image pixels, or None.

    Letterboxed to 640 the way YOLOv8 was trained; its output is
    [1, 5, anchors] of (cx, cy, w, h, confidence) in letterbox pixels.
    """
    W, H = img.size
    scale = _INFER_SIZE / max(W, H)
    canvas = Image.new("RGB", (_INFER_SIZE, _INFER_SIZE), (114, 114, 114))
    canvas.paste(img.resize((round(W * scale), round(H * scale)), Image.Resampling.BILINEAR), (0, 0))
    x = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[np.newaxis] / 255.0

    out = _face_session().run(None, {"images": x})[0][0]
    rows = out.T if out.shape[0] < out.shape[1] else out
    best = rows[int(np.argmax(rows[:, 4]))]
    if best[4] < FACE_THRESHOLD:
        return None
    cx, cy, w, h = (float(v) / scale for v in best[:4])
    return cx, cy, w, h


def _safe_find_face(img: Image.Image):
    try:
        return find_face(img)
    except Exception as exc:                # a broken detector must not block the Short
        print(f"  Face detection failed, centre-cropping: {exc}")
        return None


def _crop_window(W: int, H: int, face, width: int = SHORT_W, height: int = SHORT_H,
                 avoid_x: int = 0) -> tuple[int, int, int, int]:
    """
    (left, top, crop_w, crop_h) of the 9:16 window, centred on `face` when
    there is one. `avoid_x` keeps the window that many pixels clear of both
    side edges where possible — used for old videos, whose logos are burnt
    into the top corners and would otherwise sit beside the new ones.
    """
    target_ratio = width / height
    if W / H > target_ratio:
        crop_w, crop_h = round(H * target_ratio) // 2 * 2, H
    else:                                   # already narrower than 9:16
        crop_w, crop_h = W, round(W / target_ratio) // 2 * 2

    if face:
        cx, cy, _, _ = face
        left, top = cx - crop_w / 2, cy - crop_h * FACE_Y_TARGET
        print(f"  Face at ({cx:.0f}, {cy:.0f}) — cropping around it")
    else:
        left, top = (W - crop_w) / 2, (H - crop_h) / 2
        print("  No face found — centre crop")

    lo, hi = avoid_x, W - avoid_x - crop_w
    if hi < lo:
        lo, hi = 0, W - crop_w
    left = int(np.clip(round(left), lo, hi))
    top = int(np.clip(round(top), 0, H - crop_h))
    return left, top, crop_w, crop_h


def vertical_crop(src, dst, width: int = SHORT_W, height: int = SHORT_H) -> Path:
    img = Image.open(src).convert("RGB")
    W, H = img.size
    left, top, crop_w, crop_h = _crop_window(W, H, _safe_find_face(img), width, height)

    out = img.crop((left, top, left + crop_w, top + crop_h))
    out = out.resize((width, height), Image.Resampling.LANCZOS)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    out.save(dst)
    return dst


def vertical_loop(loop_path, art_path, dst, width: int = SHORT_W, height: int = SHORT_H) -> Path:
    """
    The full video's animated background, cropped to 9:16 for the Short.

    The window is worked out on the artwork, exactly as vertical_crop does,
    so the Short frames the same part of the picture whether it moves or
    not. It is applied to the loop as fractions of its size, because the
    loop is a smaller (and very slightly squashed) copy of the artwork;
    scaling the result to 9:16 undoes that, as the full video's render does.
    """
    import subprocess

    from config import FFMPEG_PATH

    img = Image.open(art_path).convert("RGB")
    W, H = img.size
    left, top, crop_w, crop_h = _crop_window(W, H, _safe_find_face(img), width, height)

    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    crop = f"crop=iw*{crop_w / W:.6f}:ih*{crop_h / H:.6f}:iw*{left / W:.6f}:ih*{top / H:.6f}"
    subprocess.run(
        [FFMPEG_PATH, "-y", "-v", "error", "-i", str(loop_path), "-an",
         "-vf", f"{crop},scale={width}:{height}:flags=lanczos,setsar=1",
         "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p", str(dst)],
        check=True, capture_output=True,
    )
    return dst


def render_short(*, audio_path, bg_path, start: float, end: float, run_id: str,
                 work_dir, logo_path=None, loop_path=None) -> tuple[Path, list[Path]]:
    """
    Returns (video_path, scratch_files) — the caller deletes the scratch
    once the upload has gone through.

    `loop_path` is the full video's animated background, when there is one:
    the Short then moves the same way. Without it (or if cropping it fails)
    the Short is built on the still artwork, as it always was.
    """
    from bg_process.video_gen import generate_loop_bg_video
    from visuals.render import generate_music_video

    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)

    clip = cut_clip(audio_path, start, end, work / f"{run_id}_short.mp3")
    vbg = vertical_crop(bg_path, work / f"{run_id}_short_bg.png")

    loop = None
    if loop_path and Path(loop_path).is_file():
        try:
            loop = str(vertical_loop(loop_path, bg_path, work / f"{run_id}_short_loop.mp4"))
            print("  Using the full video's animated background")
        except Exception as exc:
            print(f"  Couldn't crop the animated background ({exc}); using the still artwork")
    if loop is None:
        loop = generate_loop_bg_video(
            image_path=str(vbg),
            run_id=f"{run_id}_short",
            output_dir=str(work),
            width=SHORT_W,
            height=SHORT_H,
        )
    video = Path(generate_music_video(
        audio_path=str(clip),
        output_path=str(work / f"{run_id}_short.mp4"),
        bg_image=str(vbg),
        bg_video=loop,
        logo_path=str(logo_path) if logo_path else None,
        width=SHORT_W,
        height=SHORT_H,
        color_from=str(bg_path),         # the full artwork: same border colour as the full video
    ))
    return video, [clip, vbg, Path(loop), video]


def short_thumbnail(*, clip_path, bg_path, run_id: str, work_dir, logo_path=None) -> Path:
    """
    The Short's thumbnail: the same 9:16 crop of the ORIGINAL artwork the
    Short uses, with the Short's border glow and logos drawn on it by the
    renderer itself (render_still), frozen at a lively moment of the clip.
    Full quality, unlike a frame cut from the encoded, loop-based video.
    """
    from visuals.render import render_still

    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    vbg = vertical_crop(bg_path, work / f"{run_id}_thumb_bg.png")
    out = work / f"{run_id}_short_thumb.png"
    try:
        render_still(
            audio_path=str(clip_path),
            output_path=str(out),
            bg_image=str(vbg),
            logo_path=str(logo_path) if logo_path else None,
            width=SHORT_W,
            height=SHORT_H,
            color_from=str(bg_path),     # the full artwork, as render_short does
        )
    finally:
        vbg.unlink(missing_ok=True)
    return out


# ============================================================
# SHORTS FROM ALREADY-PUBLISHED VIDEOS
# ============================================================

# Burnt-in logos in an old video sit in its top corners; this is how far in
# from each side they reach on a 1920-wide render (LOGO_MARGIN + logo width).
def _burnt_logo_reach(logo_path, video_width: int) -> int:
    if not logo_path or not Path(logo_path).is_file():
        return 0
    from visuals.render import LOGO_MARGIN, _logo_geometry

    target_w = _logo_geometry(Image.open(logo_path), 1920)[0]
    return round((LOGO_MARGIN + target_w + 10) * video_width / 1920)


def render_short_from_video(*, video_path, start: float, end: float, run_id: str,
                            work_dir, logo_path=None) -> tuple[Path, list[Path]]:
    """
    A Short from a finished 16:9 video rather than from its artwork, for
    songs published before Shorts existed — their artwork and audio were
    freed after upload, so the published video is all that is left.

    The chosen stretch of the video itself becomes the moving background:
    cropped to 9:16 around her face, kept clear of the burnt-in corner
    logos, then passed through the normal renderer so it gets the same
    vignette, glow and logo auras as every other Short. The old video's own
    vignette is still faintly present at the top and bottom edges, which is
    why these are reviewed on Telegram before anything is published.
    """
    import subprocess

    from bg_process.video_gen import motion_enabled
    from config import FFMPEG_PATH
    from visuals.render import generate_music_video

    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    dur = end - start

    clip = cut_clip(video_path, start, end, work / f"{run_id}_short.mp3")

    frame = work / f"{run_id}_frame.png"
    subprocess.run(
        [FFMPEG_PATH, "-y", "-v", "error", "-ss", f"{start + dur / 2:.3f}",
         "-i", str(video_path), "-frames:v", "1", str(frame)],
        check=True, capture_output=True,
    )
    img = Image.open(frame).convert("RGB")
    W, H = img.size
    left, top, cw, ch = _crop_window(W, H, _safe_find_face(img),
                                     avoid_x=_burnt_logo_reach(logo_path, W))

    still = work / f"{run_id}_short_still.png"
    img.crop((left, top, left + cw, top + ch)).resize(
        (SHORT_W, SHORT_H), Image.Resampling.LANCZOS).save(still)

    # With motion off, the still is the background. Reusing the source
    # video's pixels would drag its own baked-in drift into the Short —
    # including the old jagged zoompan drift of anything published before
    # that was fixed, which no amount of fixing here can undo.
    scratch = [clip, frame, still]
    moving = None
    if motion_enabled():
        moving = work / f"{run_id}_short_bg.mp4"
        subprocess.run(
            [FFMPEG_PATH, "-y", "-v", "error",
             "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(video_path), "-an",
             "-vf", f"crop={cw}:{ch}:{left}:{top},scale={SHORT_W}:{SHORT_H}:flags=lanczos,setsar=1",
             "-c:v", "libx264", "-crf", "14", "-preset", "veryfast", "-pix_fmt", "yuv420p",
             str(moving)],
            check=True, capture_output=True,
        )
        scratch.append(moving)

    video = Path(generate_music_video(
        audio_path=str(clip),
        output_path=str(work / f"{run_id}_short.mp4"),
        bg_image=str(still),
        bg_video=str(moving) if moving else None,
        logo_path=str(logo_path) if logo_path else None,
        width=SHORT_W,
        height=SHORT_H,
    ))
    return video, scratch + [video]


def make_preview(video_path, dst) -> Path:
    """
    A small copy for Telegram review. Bots cannot upload over 50 MB, and a
    phone screen does not need 1080x1920 to judge a crop or a pick.
    """
    import subprocess

    from config import FFMPEG_PATH

    dst = Path(dst)
    subprocess.run(
        [FFMPEG_PATH, "-y", "-v", "error", "-i", str(video_path),
         "-vf", "scale=540:960", "-c:v", "libx264", "-crf", "28", "-preset", "veryfast",
         "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(dst)],
        check=True, capture_output=True,
    )
    return dst
