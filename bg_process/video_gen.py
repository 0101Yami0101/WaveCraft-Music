"""
Background motion clip — a short, seamlessly looping video from a still.

The pipeline only needs gentle life behind the waveform, so the default
backend is a supersampled ffmpeg drift: no GPU, no model weights, and no
risk of a diffusion model warping the character's face, which is the usual
failure mode of img2vid on anime portraits.

Backends (BG_MOTION):
    ffmpeg  Slow zoom plus a touch of horizontal drift, ping-ponged so it
            loops forever with no visible seam. The default.
    svd     Stable Video Diffusion img2vid, for workstation runs where the
            GPU and the ~10 GB of weights are already sitting there.
            Requires torch + diffusers to be installed already.
"""
import subprocess as sp
from pathlib import Path
from typing import Optional

from config import FFMPEG_PATH, env_float, env_str

SVD_MODEL_ID = env_str("SVD_MODEL_ID", "stabilityai/stable-video-diffusion-img2vid-xt")
BG_MOTION = env_str("BG_MOTION", "ffmpeg")

# Motion envelope. Kept deliberately small — this sits under a pulsing
# vignette and a waveform, so anything stronger reads as a distraction.
ZOOM_AMOUNT = env_float("BG_ZOOM_AMOUNT", 0.05)     # 5% zoom across the clip
DRIFT_AMOUNT = env_float("BG_DRIFT_AMOUNT", 0.012)  # 1.2% horizontal travel
SUPERSAMPLE = 2                                     # render the pan at 2x, then downscale


def _run_ffmpeg(cmd: list[str]) -> None:
    proc = sp.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg failed (exit {proc.returncode}):\n{proc.stderr.decode(errors='replace')}"
        )


# ============================================================
# FFMPEG DRIFT
# ============================================================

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

    Two details matter here:

    Looping. Rather than rendering a one-way pan and appending its reverse,
    the envelopes are periodic over the clip: the zoom follows a raised
    cosine and the drift a sine, so both position *and* velocity match at
    the loop point. That needs no reverse pass — which saves a full
    re-encode generation and the half-gigabyte frame buffer `reverse` would
    hold — and it eases in and out of each turnaround instead of reversing
    direction abruptly the way a ping-pong does.

    Smoothness. zoompan rounds its crop origin to whole source pixels,
    which at 1080p shows up as motion that periodically stalls for a frame.
    Feeding it a 2x-upscaled source makes that rounding sub-pixel; measured
    on real artwork it takes the per-frame motion minimum from 0.00 (frozen
    frames) to 0.58, and cuts jitter about threefold. 4x measured no better
    than 2x, so 2x is where this stops paying.
    """
    frames = max(2, int(round(clip_seconds * fps)))
    src_w, src_h = width * SUPERSAMPLE, height * SUPERSAMPLE

    phase = f"2*PI*on/{frames}"
    zoom_expr = f"1+{ZOOM_AMOUNT}*(0.5-0.5*cos({phase}))"
    x_expr = f"iw/2-(iw/zoom/2)+{DRIFT_AMOUNT}*iw*sin({phase})"
    y_expr = "ih/2-(ih/zoom/2)"

    cmd = [
        FFMPEG_PATH, "-y", "-loglevel", "error",
        "-loop", "1", "-framerate", str(fps), "-i", str(image_path.resolve()),
        "-frames:v", str(frames),
        "-vf", (
            f"scale={src_w}:{src_h}:flags=lanczos,"
            f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}'"
            f":d=1:s={width}x{height}:fps={fps},"
            "format=yuv420p"
        ),
        # This clip is decoded and re-encoded into the final video, so it is
        # kept near-lossless to keep generational loss off the base layer.
        "-c:v", "libx264", "-crf", "12", "-preset", "medium",
        str(output_path.resolve()),
    ]
    _run_ffmpeg(cmd)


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
    elif BG_MOTION == "svd":
        # SVD output is one-way, so it still needs the reverse to loop.
        motion_clip = out_dir / f"{run_id}_bg_motion.mp4"
        print(f"  Generating motion with Stable Video Diffusion ({frames} frames)...")
        _svd_image_to_video(src, motion_clip, fps, frames)
        _make_pingpong_loop(motion_clip, loop_clip, fps, frames)
        motion_clip.unlink(missing_ok=True)
    else:
        raise RuntimeError(f"Unknown BG_MOTION '{BG_MOTION}'. Use 'ffmpeg' or 'svd'.")

    return str(loop_clip)
