"""
Getting the teaser clip into the shape each platform accepts (ffmpeg).

One teaser is made per release (at most the profile's teaser_seconds, H.264
and AAC 48 kHz, streamable), and a platform with tighter limits gets its own
shorter or smaller copy of that. Copies are cached in the release's work
folder, so five platforms with the same limits share one encode.
"""
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from social.http import PlatformError


def _find(name: str):
    env = os.environ.get(f"{name.upper()}_PATH")
    if env and Path(env).is_file():
        return env
    exe = name + (".exe" if os.name == "nt" else "")
    if name == "ffprobe":
        ff = _find("ffmpeg")
        if ff and Path(ff).with_name(exe).is_file():
            return str(Path(ff).with_name(exe))
    found = shutil.which(name)
    if found:
        return found
    local = Path.cwd() / "ffmpeg" / exe
    return str(local) if local.is_file() else None


def tool(name: str) -> str:
    """ffmpeg / ffprobe: $FFMPEG_PATH, else next to ffmpeg, else PATH, else ./ffmpeg/."""
    found = _find(name)
    if not found:
        raise PlatformError(f"{name} not found; install it or set {name.upper()}_PATH")
    return found


@dataclass
class Clip:
    seconds: float
    width: int
    height: int
    bytes: int

    @property
    def mb(self) -> float:
        return self.bytes / 1e6


def probe(path) -> Clip:
    out = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-show_entries",
         "format=duration,size:stream=codec_type,width,height", "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if out.returncode:
        raise PlatformError(f"can't read {Path(path).name}: {out.stderr.strip()[:200]}")
    info = json.loads(out.stdout or "{}")
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    fmt = info.get("format", {})
    return Clip(
        seconds=float(fmt.get("duration") or 0),
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        bytes=int(fmt.get("size") or Path(path).stat().st_size),
    )


def _fresh(out: Path, src: Path) -> bool:
    return out.is_file() and out.stat().st_mtime >= src.stat().st_mtime


def normalize(src, max_seconds: int, work_dir) -> Path:
    """The teaser every platform starts from."""
    src = Path(src)
    if not src.is_file():
        raise PlatformError(f"clip not found: {src}")
    out = Path(work_dir) / f"teaser_{int(max_seconds)}s.mp4"
    if not _fresh(out, src):
        _encode(src, out, probe(src), max_seconds)
    return out


def fit(src, max_seconds: int, max_mb: float, work_dir) -> Path:
    """This platform's copy of the teaser: shorter or smaller only if it has to be."""
    src = Path(src)
    info = probe(src)
    if info.seconds <= max_seconds + 0.1 and info.mb <= max_mb:
        return src
    out = Path(work_dir) / f"teaser_{int(max_seconds)}s_{int(max_mb)}mb.mp4"
    if not _fresh(out, src):
        _encode(src, out, info, max_seconds, max_mb)
    if probe(out).mb > max_mb:
        raise PlatformError(f"couldn't get the clip under {max_mb} MB")
    return out


def _encode(src: Path, out: Path, info: Clip, max_seconds: float, max_mb: float = 0) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    dur = min(info.seconds, max_seconds) if info.seconds else max_seconds
    cmd = [tool("ffmpeg"), "-y", "-v", "error", "-i", str(src), "-t", f"{dur:.3f}"]

    vf, af = ["format=yuv420p"], []
    if info.seconds > max_seconds + 0.1:               # cut short: fade out instead of stopping dead
        fade = min(1.0, dur / 4)
        vf.insert(0, f"fade=t=out:st={dur - fade:.3f}:d={fade:.3f}")
        af.append(f"afade=t=out:st={dur - fade:.3f}:d={fade:.3f}")
    cmd += ["-vf", ",".join(vf)]
    if af:
        cmd += ["-af", ",".join(af)]

    cmd += ["-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "20"]
    if max_mb:
        # Constrained quality: CRF as usual, but never above the rate that
        # keeps the file under the cap (10% headroom for the container).
        kbps = int(max_mb * 8000 * 0.9 / max(dur, 1)) - 160
        if kbps < 250:
            raise PlatformError(f"{max_mb} MB is too small for {dur:.0f}s of video")
        cmd += ["-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k"]
    cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(out)]

    run = subprocess.run(cmd, capture_output=True, text=True)
    if run.returncode:
        out.unlink(missing_ok=True)
        raise PlatformError(f"ffmpeg failed: {run.stderr.strip()[-300:]}")
