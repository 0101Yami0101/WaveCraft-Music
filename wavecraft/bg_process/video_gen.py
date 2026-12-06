"""
Background motion clip — a short, seamlessly looping video from a still.

The pipeline only needs gentle life behind the waveform, so the default
backend is a supersampled ffmpeg drift: no GPU, no model weights, and no
risk of a diffusion model warping the character's face, which is the usual
failure mode of img2vid on anime portraits.

Backends (BG_MOTION):
    static  No motion at all: the artwork held still. The default, because
            the drift read as jagged on the channel even after the stepping
            was fixed — at these speeds any motion is a pixel or less per
            frame, which is also exactly what YouTube's encoder smears.
    ffmpeg  Slow zoom plus a touch of horizontal drift, looping with no
            visible seam. (The name is historical — the frames are now
            positioned in numpy/PIL and only encoded by ffmpeg.)
    svd     Stable Video Diffusion img2vid, for workstation runs where the
            GPU and the ~10 GB of weights are already sitting there.
            Requires torch + diffusers to be installed already.
"""
import subprocess as sp
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

from config import FFMPEG_PATH, env_float, env_str

SVD_MODEL_ID = env_str("SVD_MODEL_ID", "stabilityai/stable-video-diffusion-img2vid-xt")
BG_MOTION = env_str("BG_MOTION", "static")


def motion_enabled() -> bool:
    return BG_MOTION != "static"

# Motion envelope. Kept deliberately small — this sits under a pulsing
# vignette and the logo auras, so anything stronger reads as a distraction.
ZOOM_AMOUNT = env_float("BG_ZOOM_AMOUNT", 0.03)     # 3% breathing zoom
DRIFT_AMOUNT = env_float("BG_DRIFT_AMOUNT", 0.006)  # 0.6% horizontal travel
# A permanent slight zoom so the drift always has image to move into; at
# zoom 1.0 any sideways motion would pull the frame edge into view.
BASE_ZOOM = 1.0 + 2.2 * DRIFT_AMOUNT


def _run_ffmpeg(cmd: list[str]) -> None:
    proc = sp.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg failed (exit {proc.returncode}):\n{proc.stderr.decode(errors='replace')}"
        )


# ============================================================
# FFMPEG DRIFT
# ============================================================

def _fit_to_aspect(img: Image.Image, width: int, height: int) -> Image.Image:
    """Centre-crop to the output's aspect ratio, keeping every source pixel."""
    W, H = img.size
    target = width / height
    if W / H > target:
        cw = round(H * target)
        return img.crop(((W - cw) // 2, 0, (W - cw) // 2 + cw, H))
    ch = round(W / target)
    return img.crop((0, (H - ch) // 2, W, (H - ch) // 2 + ch))


def _ffmpeg_drift(
    image_path: Path,
    output_path: Path,
    width: int,
    height: int,
    fps: int,
    clip_seconds: float,
) -> None:
    """
    Render one seamless cycle of slow zoom and horizontal drift.

    Looping. The envelopes are periodic over the clip: the zoom follows a
    raised cosine and the drift a sine, so both position *and* velocity
    match at the loop point — no reverse pass, and it eases in and out of
    each turnaround instead of reversing direction abruptly.

    Smoothness. This used to be ffmpeg's zoompan, which snaps its crop to
    whole pixels every frame. At the tiny speeds a background drift moves
    (under one pixel per frame) that snapping IS the motion: measured on
    real artwork, the drift stopped dead 29 times in a 360-frame cycle and
    its frame-to-frame jitter was a quarter of its top speed. Even a 2x
    supersample only shrank the steps. So each frame is now placed exactly
    — an affine resample of the original artwork at fractional-pixel
    offsets and scale (bicubic) — and ffmpeg only encodes the result.
    """
    frames = max(2, int(round(clip_seconds * fps)))
    src = _fit_to_aspect(Image.open(image_path).convert("RGB"), width, height)
    sw, sh = src.size

    cmd = [
        FFMPEG_PATH, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
        "-r", str(fps), "-i", "pipe:0",
        # This clip is decoded and re-encoded into the final video, so it is
        # kept near-lossless to keep generational loss off the base layer.
        "-c:v", "libx264", "-crf", "12", "-preset", "medium", "-pix_fmt", "yuv420p",
        str(output_path.resolve()),
    ]
    proc = sp.Popen(cmd, stdin=sp.PIPE, stderr=sp.PIPE)
    try:
        for i in range(frames):
            phase = 2 * np.pi * i / frames
            zoom = BASE_ZOOM + ZOOM_AMOUNT * (0.5 - 0.5 * np.cos(phase))
            view_w, view_h = sw / zoom, sh / zoom
            left = (sw - view_w) / 2 + DRIFT_AMOUNT * sw * np.sin(phase)
            top = (sh - view_h) / 2
            # PIL's affine maps each OUTPUT pixel to a source position; the
            # offsets stay fractional, which is the whole point.
            frame = src.transform(
                (width, height), Image.Transform.AFFINE,
                (view_w / width, 0, left, 0, view_h / height, top),
                resample=Image.Resampling.BICUBIC,
            )
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        err = proc.stderr.read()
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg failed:\n{err.decode(errors='replace')}")


def _static_clip(image_path: Path, output_path: Path, width: int, height: int, fps: int) -> None:
    """One second of the still artwork; the renderer loops it for the whole song."""
    src = _fit_to_aspect(Image.open(image_path).convert("RGB"), width, height)
    still = output_path.with_suffix(".png")
    src.resize((width, height), Image.Resampling.LANCZOS).save(still)
    _run_ffmpeg([
        FFMPEG_PATH, "-y", "-loglevel", "error",
        "-loop", "1", "-framerate", str(fps), "-i", str(still.resolve()), "-t", "1",
        "-c:v", "libx264", "-crf", "12", "-preset", "medium", "-pix_fmt", "yuv420p",
        str(output_path.resolve()),
    ])
    still.unlink(missing_ok=True)


# ============================================================
# STABLE VIDEO DIFFUSION (workstation only)
# ============================================================

def _make_pingpong_loop(input_path: Path, output_path: Path, fps: int, frames: int) -> None:
    """
    Append a clip's reverse so it loops — only needed for one-way sources
    like SVD, since the ffmpeg backend's envelopes are already periodic.

    Both duplicate frames are trimmed: the reverse's first frame repeats the
    forward pass's last, and its last repeats the forward pass's first once
    the clip loops. Dropping them removes the one-frame hitch at each turn.
    """
    cmd = [
        FFMPEG_PATH, "-y", "-loglevel", "error",
        "-i", str(input_path.resolve()),
        "-filter_complex",
        "[0:v]split[a][b];"
        f"[b]reverse,trim=start_frame=1:end_frame={max(2, frames - 1)},setpts=PTS-STARTPTS[br];"
        "[a][br]concat=n=2:v=1:a=0[v]",
        "-map", "[v]",
        "-r", str(fps),
        "-c:v", "libx264", "-crf", "12", "-preset", "medium",
        "-pix_fmt", "yuv420p",
        str(output_path.resolve()),
    ]
    _run_ffmpeg(cmd)

def _svd_image_to_video(
    image_path: Path,
    output_path: Path,
    fps: int,
    num_frames: int,
) -> None:
    """
    Local img2vid via Stable Video Diffusion.

    Dependencies are not installed on demand — if torch/diffusers are
    missing, that is a setup decision, not something to fix mid-pipeline.
    """
    try:
        import torch
        from diffusers import StableVideoDiffusionPipeline
        from diffusers.utils import export_to_video, load_image
    except ImportError as exc:
        raise RuntimeError(
            "BG_MOTION=svd needs torch + diffusers installed "
            "(pip install torch diffusers accelerate safetensors). "
            "Use BG_MOTION=ffmpeg for the no-GPU path."
        ) from exc

    pipe = StableVideoDiffusionPipeline.from_pretrained(
        SVD_MODEL_ID,
        torch_dtype=torch.float16,
        variant="fp16",
    )
    pipe.enable_model_cpu_offload()
    pipe.enable_vae_slicing()
    pipe.enable_vae_tiling()

    frames = pipe(
        image=load_image(str(image_path)),
        decode_chunk_size=4,
        motion_bucket_id=50,
        noise_aug_strength=0.04,
        num_frames=num_frames,
        generator=torch.manual_seed(42),
    ).frames[0]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    export_to_video(frames, str(output_path), fps=fps)
    if not output_path.exists():
        raise RuntimeError("Stable Video Diffusion produced no output")


# ============================================================
# PUBLIC API
# ============================================================

def generate_loop_bg_video(
    image_path: str,
    run_id: str,
    output_dir: Optional[str] = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    clip_seconds: float = 12.0,
) -> str:
    """
    Create a seamlessly looping background video from a still image.

    `clip_seconds` is the full cycle length on the ffmpeg backend, so the
    default is a 12-second breath rather than the 3-second one the old
    ping-pong produced. Returns the path to the looping clip.
    """
    src = Path(image_path)
    if not src.exists():
        raise FileNotFoundError(f"Input image not found: {src}")

    out_dir = Path(output_dir) if output_dir else (src.parent / "temp")
    out_dir.mkdir(parents=True, exist_ok=True)

    loop_clip = out_dir / f"{run_id}_bg_loop.mp4"
    frames = max(2, int(round(clip_seconds * fps)))

    if BG_MOTION == "ffmpeg":
        print(f"  Generating {clip_seconds:g}s seamless drift clip ({frames} frames)...")
        _ffmpeg_drift(src, loop_clip, width, height, fps, clip_seconds)
    elif BG_MOTION == "static":
        print("  Background motion off (BG_MOTION=static)")
        _static_clip(src, loop_clip, width, height, fps)
    elif BG_MOTION == "svd":
        # SVD output is one-way, so it still needs the reverse to loop.
        motion_clip = out_dir / f"{run_id}_bg_motion.mp4"
        print(f"  Generating motion with Stable Video Diffusion ({frames} frames)...")
        _svd_image_to_video(src, motion_clip, fps, frames)
        _make_pingpong_loop(motion_clip, loop_clip, fps, frames)
        motion_clip.unlink(missing_ok=True)
    else:
        raise RuntimeError(f"Unknown BG_MOTION '{BG_MOTION}'. Use 'ffmpeg', 'static' or 'svd'.")

    return str(loop_clip)
