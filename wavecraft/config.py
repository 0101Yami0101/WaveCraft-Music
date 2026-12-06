"""
Central configuration — environment helpers, paths, and tool discovery.

Every module reads its settings through here so the pipeline behaves the
same on a Windows workstation and inside a Linux container: nothing is
hardcoded to a drive letter, and every external binary is looked up at
import time rather than assumed.
"""
import os
import shutil
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


# ============================================================
# ENV HELPERS
# ============================================================

def env_str(name: str, default: str) -> str:
    v = os.getenv(name)
    return default if v is None or not v.strip() else v.strip()


def env_bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def env_int(name: str, default: int) -> int:
    v = os.getenv(name)
    if v is None:
        return default
    try:
        return int(v)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    v = os.getenv(name)
    if v is None:
        return default
    try:
        return float(v)
    except ValueError:
        return default


def env_required(name: str) -> str:
    """Return an env var or fail loudly — used for API keys."""
    v = os.getenv(name)
    if v is None or not v.strip():
        raise RuntimeError(
            f"Missing required environment variable: {name}. "
            f"Set it in .env locally, or as a Modal/Actions secret in the cloud."
        )
    return v.strip()


# ============================================================
# EXTERNAL BINARIES
# ============================================================

def _find_binary(name: str, env_var: str) -> str:
    """
    Resolve an external tool, in order of preference:
      1. an explicit path in the environment
      2. the copy bundled in ./ffmpeg (Windows workstation)
      3. whatever is on PATH (Linux container, Homebrew, etc.)
    """
    override = os.getenv(env_var)
    if override and Path(override).exists():
        return override

    suffix = ".exe" if os.name == "nt" else ""
    bundled = BASE_DIR / "ffmpeg" / f"{name}{suffix}"
    if bundled.exists():
        return str(bundled)

    found = shutil.which(name)
    if found:
        return found

    raise RuntimeError(
        f"Could not find '{name}'. Install FFmpeg and put it on PATH, "
        f"or set {env_var} to its full path."
    )


FFMPEG_PATH = _find_binary("ffmpeg", "FFMPEG_PATH")
FFPROBE_PATH = _find_binary("ffprobe", "FFPROBE_PATH")


# ============================================================
# PROJECT PATHS
# ============================================================

ASSETS_DIR = BASE_DIR / "assets"
DATA_DIR = Path(env_str("YTAUTO_DATA_DIR", str(BASE_DIR / "data")))
TEMP_DIR = DATA_DIR / "temp"
SHARED_DIR = DATA_DIR / "shared"

LOGO_PATH = ASSETS_DIR / "logo.png"


def ensure_dirs() -> None:
    """Create the working directories the pipeline writes into."""
    for d in (DATA_DIR, TEMP_DIR, SHARED_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ============================================================
# BACKEND SELECTION
# ============================================================

# "local"  → AceStep Gradio server on this machine (needs CUDA)
# "fal"    → fal.ai hosted ACE-Step  (~$0.036 per 3-minute song)
MUSIC_BACKEND = env_str("MUSIC_BACKEND", "local")

# "together"   → Together AI FLUX.1-schnell-Free (free, native 16:9)
# "cloudflare" → Workers AI flux-1-schnell (free, square only → cropped)
IMAGE_BACKEND = env_str("IMAGE_BACKEND", "cloudflare")

# "gemini" → Google AI Studio (1500 req/day free)
# "groq"   → Groq (30 req/min free)
# "ollama" → local Ollama, the original behaviour
LLM_BACKEND = env_str("LLM_BACKEND", "gemini")
