"""
Check a media file's real properties, then rebuild it as a brand-new file.

Re-encoding is the strongest protection here: the output is written fresh by
FFmpeg from decoded pixels and samples, so nothing hidden in the original
(extra data, scripts in metadata, malformed structures aimed at a player)
survives. Metadata is dropped too.

FFmpeg is held to local files only (-protocol_whitelist file): some formats
(playlists, concat lists) can tell FFmpeg to fetch other files or URLs, and a
downloaded file must not be able to do that.
"""
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import config
from intake import policy
from intake.policy import Refused

TIMEOUT = 600
_LOCAL_ONLY = ["-protocol_whitelist", "file"]


@dataclass
class Probe:
    width: int = 0
    height: int = 0
    duration: float = 0.0
    has_video: bool = False
    has_audio: bool = False


def probe(path: Path, ffprobe: str | None = None) -> Probe:
    exe = ffprobe or config.FFPROBE
    if not exe:
        raise Refused("ffprobe not available")
    try:
        proc = subprocess.run(
            [exe, "-v", "error", *_LOCAL_ONLY, "-print_format", "json",
             "-show_streams", "-show_format", str(path)],
            capture_output=True, text=True, timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise Refused("file took too long to inspect") from None
    if proc.returncode != 0:
        raise Refused(f"not a readable media file ({proc.stderr.strip()[:150]})")
    info = json.loads(proc.stdout or "{}")
    out = Probe()
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            out.has_video = True
            out.width = max(out.width, int(s.get("width") or 0))
            out.height = max(out.height, int(s.get("height") or 0))
        elif s.get("codec_type") == "audio":
            out.has_audio = True
    try:
        out.duration = float(info.get("format", {}).get("duration") or 0)
    except ValueError:
        out.duration = 0.0
    return out


def check(p: Probe, kind: str) -> None:
    """Raises Refused if the probed file breaks the policy for its kind."""
    if kind == "image":
        if not p.has_video or not p.width or not p.height:
            raise Refused("no picture in image file")
        if p.width * p.height > policy.MAX_PIXELS:
            raise Refused(f"image too large ({p.width}x{p.height})")
    elif kind == "video":
        if not p.has_video:
            raise Refused("no video stream")
        if max(p.width, p.height) > policy.MAX_VIDEO_SIDE:
            raise Refused(f"video too large ({p.width}x{p.height})")
        if p.duration > policy.MAX_VIDEO_SECONDS:
            raise Refused(f"video too long ({p.duration:.0f}s; limit {policy.MAX_VIDEO_SECONDS}s)")
    elif kind == "audio":
        if not p.has_audio:
            raise Refused("no audio stream")
        if p.duration > policy.MAX_AUDIO_SECONDS:
            raise Refused(f"audio too long ({p.duration:.0f}s)")
    else:
        raise Refused(f"unknown media kind '{kind}'")


def reencode(src: Path, kind: str, dst_dir: Path, ffmpeg: str | None = None) -> Path:
    """A fresh, metadata-free copy: PNG for images, H.264/AAC MP4 for video, WAV for audio."""
    exe = ffmpeg or config.FFMPEG
    if not exe:
        raise Refused("ffmpeg not available")
    common = [exe, "-nostdin", "-v", "error", "-y", *_LOCAL_ONLY, "-i", str(src), "-map_metadata", "-1"]
    if kind == "image":
        dst = dst_dir / "clean.png"
        cmd = common + ["-frames:v", "1", "-vf", "scale='min(iw,4096)':-1", str(dst)]
    elif kind == "video":
        dst = dst_dir / "clean.mp4"
        cmd = common + [
            "-t", str(policy.MAX_VIDEO_SECONDS), "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", "scale='min(iw,1920)':-2", "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(dst),
        ]
    elif kind == "audio":
        dst = dst_dir / "clean.wav"
        cmd = common + ["-t", str(policy.MAX_AUDIO_SECONDS), "-vn", "-c:a", "pcm_s16le", "-ar", "48000", str(dst)]
    else:
        raise Refused(f"unknown media kind '{kind}'")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Refused("re-encode took too long") from None
    if proc.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        raise Refused(f"re-encode failed ({proc.stderr.strip()[:150]})")
    return dst
