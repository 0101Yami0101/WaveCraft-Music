"""
Small JSON state files on the data folder (the Modal Volume in the cloud).

Writes go to a temp file first and are then renamed over the old one, so a
crash mid-write never leaves a half-written file behind.

    store.read("topics/2026-12-02.json", default={})
    store.write("topics/2026-12-02.json", data)
"""
import json
import os
import tempfile
from pathlib import Path

import config


def path(name: str) -> Path:
    return Path(config.DATA_DIR) / name


def read(name: str, default=None):
    try:
        return json.loads(path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write(name: str, data) -> None:
    target = path(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def listing(folder: str, pattern: str = "*.json") -> list[Path]:
    d = path(folder)
    return sorted(p for p in d.glob(pattern) if not p.name.startswith(".tmp_")) if d.is_dir() else []
