"""
OmniteK settings: paths and environment helpers.

Everything is relative to this folder, so the project runs from anywhere and
can be moved. In the cloud, OMNITEK_DATA_DIR points the data folder at the
Modal Volume.
"""
import os
import shutil
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def env_int(name: str, default: int) -> int:
    try:
        return int(env_str(name, str(default)))
    except ValueError:
        return default


def env_required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def find_tool(name: str, env_var: str) -> str | None:
    """A command-line tool from its env var, then PATH; None if neither has it."""
    explicit = os.getenv(env_var, "").strip()
    if explicit and Path(explicit).exists():
        return explicit
    return shutil.which(name)


DATA_DIR = Path(env_str("OMNITEK_DATA_DIR", str(BASE_DIR / "data")))
LLM_BACKEND = env_str("LLM_BACKEND", "gemini")
FFMPEG = find_tool("ffmpeg", "FFMPEG_PATH")
FFPROBE = find_tool("ffprobe", "FFPROBE_PATH")
CLAMSCAN = find_tool("clamscan", "CLAMSCAN_PATH")
