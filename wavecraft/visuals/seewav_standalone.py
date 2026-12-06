"""
Vignette-pulse music visualizer — numpy + FFmpeg pipe.

No per-frame PNG files. No Cairo. Pre-computes a static composite array
once, then per frame does a single scalar-multiply + add in numpy and pipes
raw RGB bytes straight into FFmpeg's stdin. Renders a 3-minute song in
under a minute on CPU.
"""
import json
import subprocess as sp
import sys
from pathlib import Path
from typing import Optional, Tuple

try:
    import numpy as np
    import tqdm
    from PIL import Image
except ImportError as e:
    print(f"Missing package: {e}\nInstall: pip install numpy pillow tqdm", file=sys.stderr)
    sys.exit(1)

# ============================================================================
# FFMPEG PATHS  —  resolved from env / bundled copy / PATH, never hardcoded
# ============================================================================
from config import FFMPEG_PATH, FFPROBE_PATH  # noqa: E402
# ============================================================================


# ============================================================================
# AUDIO
# ============================================================================

def read_info(media: Path) -> dict:
    proc = sp.run(
        [FFPROBE_PATH, "-loglevel", "error", str(media),
         "-print_format", "json", "-show_format", "-show_streams"],
        capture_output=True, check=False,
    )
    if proc.returncode:
        raise IOError(f"{media} not found or wrong type.")
    return json.loads(proc.stdout.decode("utf-8"))


def read_audio(audio: Path) -> Tuple[np.ndarray, float]:
    """Return (float32[channels, samples], samplerate)."""
    info   = read_info(audio)
    stream = next(s for s in info["streams"] if s["codec_type"] == "audio")
    ch     = stream["channels"]
    sr     = float(stream["sample_rate"])

    proc = sp.run(
        [FFMPEG_PATH, "-y", "-loglevel", "error",
         "-i", str(audio), "-f", "f32le", "-"],
        check=True, capture_output=True,
    )
    wav = np.frombuffer(proc.stdout, dtype=np.float32)
    return wav.reshape(-1, ch).T, sr


# ============================================================================
# AMPLITUDE CURVE
# ============================================================================

def _amplitude_curve(wav: np.ndarray, sr: float,
                     total_frames: int, rate: int) -> np.ndarray:
    """
    Per-frame amplitude [0, 1] with fast-attack / slow-decay envelope.
    Peak across all channels, no Python loop over samples.
    """
    spf  = max(1, int(sr / rate))               # samples per frame
    mono = np.abs(wav).max(axis=0)              # peak across channels → (samples,)

    # Trim / pad to exact frame count
    needed = total_frames * spf
    if len(mono) < needed:
        mono = np.pad(mono, (0, needed - len(mono)))
    mono = mono[:needed]

    # Reshape to (total_frames, spf) and take mean per frame — no Python loop
    raw = mono.reshape(total_frames, spf).mean(axis=1).astype(np.float32)

    peak = raw.max()
    if peak > 0:
        raw /= peak

    # Attack / decay envelope follower (small Python loop, runs fast at 30fps)
    out   = np.empty_like(raw)
    level = 0.0
    for i, v in enumerate(raw):
        if v >= level:
            level += (v - level) * 0.75    # fast attack
        else:
            level *= 0.90                  # slow decay
        out[i] = level

    return out


# ============================================================================
# DOMINANT COLOR EXTRACTION
# ============================================================================

HUE_BINS = 36                 # 10 degrees each
HUE_PEAK_SPREAD = 1.5         # bins either side of the peak that count as "that colour"


def _dominant_color(flat: np.ndarray) -> np.ndarray:
    """
    The single most prominent colour in the picture, as a vivid (R, G, B)
    float32 in [0, 1]. `flat` is (N, 3) float RGB in [0, 1].

    It is the PEAK of the hue distribution, not its average. Averaging the
    hues of a varied palette lands on a colour nobody painted: lime + blue +
    violet + skin averages out to red-orange, which is how a lime-and-blue
    artwork got an orange border. The peak is always a colour that is
    actually there, and the one there is most of.

    Each pixel counts by its vividness (saturation x brightness) squared.
    By plain area the winner is usually skin and cloth in shadow, a dull
    pinkish-red that covers a lot of any portrait and that nobody would call
    the picture's colour; squaring lets a glow or a lit sky outweigh a larger
    patch of that. (Checked on real artwork: the pick is the same at powers
    2, 3 and 4, and wrong at 1.)
    Falls back to blood-crimson if the image is too dark, or to its boosted
    mean colour if it is too grey to have a hue.
    """
    import colorsys

    value = flat.max(axis=1)
    flat = flat[value > 0.22]                       # drop near-black pixels
    if len(flat) == 0:
        return np.array([0.72, 0.02, 0.08], dtype=np.float32)

    value = flat.max(axis=1)
    chroma = value - flat.min(axis=1)
    sat = chroma / value
    keep = sat > 0.20
    if not keep.any():
        return np.clip(flat.mean(axis=0) * 1.5, 0, 1).astype(np.float32)
    rgb, value, chroma, sat = flat[keep], value[keep], chroma[keep], sat[keep]

    # Hue in [0, 1), vectorised (same definition as colorsys.rgb_to_hsv).
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    hue = np.where(value == r, ((g - b) / chroma) % 6,
                   np.where(value == g, (b - r) / chroma + 2, (r - g) / chroma + 4)) / 6.0
    weight = chroma * chroma

    # Weighted hue histogram, smoothed around the circle so a colour that
    # straddles two bins isn't split in half and beaten by a smaller one.
    hist = np.bincount((hue * HUE_BINS).astype(int) % HUE_BINS, weights=weight, minlength=HUE_BINS)
    smooth = 0.25 * np.roll(hist, 1) + 0.5 * hist + 0.25 * np.roll(hist, -1)
    centre = (np.argmax(smooth) + 0.5) / HUE_BINS

    # The exact shade: the weighted mean of just the pixels around that peak.
    offset = (hue - centre + 0.5) % 1.0 - 0.5       # signed distance around the circle
    near = np.abs(offset) <= HUE_PEAK_SPREAD / HUE_BINS
    dominant_hue = (centre + np.average(offset[near], weights=weight[near])) % 1.0

    return np.array(colorsys.hsv_to_rgb(float(dominant_hue), 0.90, 0.85), dtype=np.float32)


def _extract_dominant_color(bg_image: Path) -> np.ndarray:
    """The most prominent colour of an image file (see _dominant_color)."""
    # Downsampled: only colour statistics are needed.
    img = Image.open(str(bg_image)).convert("RGB").resize((160, 90))
    return _dominant_color(np.array(img, dtype=np.float32).reshape(-1, 3) / 255.0)


def _extract_dominant_color_from_array(img_rgb: np.ndarray) -> np.ndarray:
    """
    Same as _extract_dominant_color, but from a float RGB array.
    Expects shape (H, W, 3), dtype float32 in [0, 1].
    """
    return _dominant_color(img_rgb[::8, ::8].reshape(-1, 3))


# ============================================================================
# VIGNETTE MASK  —  border distance map for expanding glow
# ============================================================================

def _border_distance_map(width: int, height: int) -> np.ndarray:
    """
    Per-pixel normalized distance to the nearest screen edge.
    0 = at the screen border, 1 = at the very center of the frame.
    shape (H, W), float32.
    """
    # Distance from each edge as a fraction of half-width / half-height
    xs = np.linspace(0.0, 1.0, width,  dtype=np.float32)   # 0→left, 1→right
    ys = np.linspace(0.0, 1.0, height, dtype=np.float32)   # 0→top,  1→bottom

    # dist_x: 0 at left/right edge, 0.5 at center column
    dist_x = np.minimum(xs, 1.0 - xs) * 2.0                # (W,)  0→1→0
    # dist_y: 0 at top/bottom edge, 0.5 at center row
    dist_y = np.minimum(ys, 1.0 - ys) * 2.0                # (H,)  0→1→0

    # Combined: minimum so corner stays at 0
    dist = np.minimum(dist_x[np.newaxis, :], dist_y[:, np.newaxis])  # (H, W)
    return dist


# ============================================================================
# CORE RENDERER
# ============================================================================

def visualize(
    audio:    Path,
    out:      Path,
    rate:     int = 30,
    bg_image: Optional[Path] = None,
    bg_video: Optional[Path] = None,
    bg_color: Tuple = (0, 0, 0),
    size:     Tuple[int, int] = (1920, 1080),
) -> None:
    width, height = size

    # --- Audio ---
    print("Reading audio...")
    wav, sr      = read_audio(audio)
    total_dur    = wav.shape[-1] / sr
    total_frames = int(rate * total_dur)
    amps         = _amplitude_curve(wav, sr, total_frames, rate)

    # --- Background source ---
    print("Loading background...")
    use_bg_video = bool(bg_video and bg_video.exists())

    if use_bg_video:
        # Loop video infinitely and decode to raw RGB frames.
        frame_bytes = width * height * 3
        bg_cmd = [
            FFMPEG_PATH, "-loglevel", "error",
            "-stream_loop", "-1",
            "-i", str(bg_video.resolve()),
            "-vf", f"fps={rate},scale={width}:{height}:flags=lanczos",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ]
        bg_proc = sp.Popen(bg_cmd, stdout=sp.PIPE, stderr=sp.PIPE)
        raw = bg_proc.stdout.read(frame_bytes)
        if len(raw) != frame_bytes:
            raise RuntimeError("Failed to decode looping background video frames")
        bg_first = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3).astype(np.float32) / 255.0
    elif bg_image and bg_image.exists():
        bg = (
            np.array(
                Image.open(str(bg_image)).convert("RGB").resize(
                    (width, height), Image.Resampling.LANCZOS
                ),
                dtype=np.float32,
            ) / 255.0
        )
    else:
        bg = np.full((height, width, 3), bg_color, dtype=np.float32)

    # --- Dominant color from the background image ---
    print("Extracting dominant color from background...")
    if use_bg_video:
        vivid_color = _extract_dominant_color_from_array(bg_first)
    elif bg_image and bg_image.exists():
        vivid_color = _extract_dominant_color(bg_image)
    else:
        vivid_color = np.array([0.72, 0.02, 0.08], dtype=np.float32)  # crimson fallback
    base_color  = vivid_color * 0.18   # very dark version — always-on depth layer
    pulse_color = vivid_color          # full vivid — beats

    print(f"  Vignette color: R={vivid_color[0]:.2f} G={vivid_color[1]:.2f} B={vivid_color[2]:.2f}")

    # --- Static base vignette (always-on depth layer) ---
    print("Pre-computing vignettes...")
    # Border distance map: 0 at screen edges, 1 at center
    dist_map = _border_distance_map(width, height)[:, :, np.newaxis]  # (H,W,1)

    # Static base: a thin dark glow permanently hugging the frame border
    _BASE_REACH = 0.10   # base glow extends 10% inward regardless of amplitude
    _BASE_POWER = 3.5
    _BASE_ALPHA = 0.50
    t_base        = np.clip(dist_map / _BASE_REACH, 0.0, 1.0)
    mask_base     = (1.0 - t_base) ** _BASE_POWER
    alpha_base    = mask_base * _BASE_ALPHA
    if use_bg_video:
        bg_composited = None
        color_delta = None
    else:
        bg_composited = bg * (1.0 - alpha_base) + base_color * alpha_base  # H×W×3
        color_delta = (pulse_color - bg_composited)   # H×W×3

    # Equalizer-style expanding glow constants
    _MAX_REACH = 0.40   # on the loudest beat the glow pushes 40% inward
    _PULSE_POWER = 2.5
    _PULSE_ALPHA = 0.85

    # --- FFmpeg pipe (encode in parallel with numpy feed) ---
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_cmd = [
        FFMPEG_PATH, "-y", "-loglevel", "error",
        # video stream from stdin
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{width}x{height}", "-pix_fmt", "rgb24",
        "-r", str(rate), "-i", "pipe:0",
        # audio stream from file
        "-i", str(audio.resolve()),
        # encode
        "-c:v", "libx264", "-crf", "17", "-preset", "fast",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-map", "0:v", "-map", "1:a",
        "-shortest",
        str(out.resolve()),
    ]
    ffmpeg_proc = sp.Popen(ffmpeg_cmd, stdin=sp.PIPE)

    # --- Render loop — pure numpy, no disk I/O per frame ---
    print(f"Rendering {total_frames} frames at {rate} fps (piping to FFmpeg)...")
    try:
        for idx in tqdm.tqdm(range(total_frames), unit=" frames", ncols=80):
            amp  = float(amps[idx])

            if use_bg_video:
                raw = bg_proc.stdout.read(frame_bytes)
                if len(raw) != frame_bytes:
                    raise RuntimeError("Looping background decode ended unexpectedly")
                bg_frame = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3).astype(np.float32) / 255.0
                bg_composited_local = bg_frame * (1.0 - alpha_base) + base_color * alpha_base
                color_delta_local = (pulse_color - bg_composited_local)
            else:
                bg_composited_local = bg_composited
                color_delta_local = color_delta

            if amp < 0.005:
                # Near-silence: no pulse glow, just the static base
                frame = bg_composited_local
            else:
                # Expand reach inward proportional to amplitude
                reach = amp * _MAX_REACH
                t_pulse    = np.clip(dist_map / reach, 0.0, 1.0)
                pulse_mask = (1.0 - t_pulse) ** _PULSE_POWER   # (H,W,1)
                frame = np.clip(
                    bg_composited_local + color_delta_local * pulse_mask * _PULSE_ALPHA,
                    0.0, 1.0,
                )

            ffmpeg_proc.stdin.write((frame * 255).astype(np.uint8).tobytes())
    finally:
        if use_bg_video:
            try:
                bg_proc.stdout.close()
            except Exception:
                pass
            bg_proc.kill()
        ffmpeg_proc.stdin.close()
        ffmpeg_proc.wait()

    if ffmpeg_proc.returncode != 0:
        raise RuntimeError(f"FFmpeg encoding failed (exit {ffmpeg_proc.returncode})")

    print(f"Video saved: {out}")


# ============================================================================
# PUBLIC ENTRY POINT
# ============================================================================

def generate_waveform_video(
    audio_path:  str,
    output_path: str,
    rate:        int = 30,
    white_bg:    bool = False,
    width:       int = 1920,
    height:      int = 1080,
    stereo:      bool = False,       # kept for API compatibility
    bg_video:    Optional[str] = None,  # kept for API compatibility
    bg_image:    Optional[str] = None,
) -> str:
    bg_path = None
    bg_video_path = None
    if bg_image:
        p = Path(bg_image)
        bg_path = p if p.exists() else None
        if not bg_path:
            print(f"Warning: bg_image not found: {bg_image}")
    if bg_video:
        p = Path(bg_video)
        bg_video_path = p if p.exists() else None
        if not bg_video_path:
            print(f"Warning: bg_video not found: {bg_video}")

    visualize(
        audio    = Path(audio_path),
        out      = Path(output_path),
        rate     = rate,
        bg_video = bg_video_path,
        bg_image = bg_path,
        bg_color = (1.0, 1.0, 1.0) if white_bg else (0.0, 0.0, 0.0),
        size     = (width, height),
    )
    return output_path
