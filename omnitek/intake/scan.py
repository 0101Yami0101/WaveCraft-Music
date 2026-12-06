"""
Antivirus scan with ClamAV (open source). Fails closed: if the scanner is
missing, errors, or its virus definitions are stale, the file is treated as
not clean. Nothing gets through unscanned.
"""
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import config

SIGNATURE_DIR = Path("/var/lib/clamav")
MAX_SIGNATURE_AGE_DAYS = 14
SCAN_TIMEOUT = 300


@dataclass
class Verdict:
    clean: bool
    detail: str


def signature_age_days(sig_dir: Path = SIGNATURE_DIR) -> float | None:
    """Age of the newest virus-definition file, or None if there are none."""
    files = [p for p in sig_dir.glob("*.c[vl]d")] if sig_dir.is_dir() else []
    if not files:
        return None
    return (time.time() - max(p.stat().st_mtime for p in files)) / 86400


def scan(path: Path, clamscan: str | None = None, sig_dir: Path = SIGNATURE_DIR) -> Verdict:
    exe = clamscan or config.CLAMSCAN
    if not exe:
        return Verdict(False, "virus scanner not available; refusing unscanned file")
    age = signature_age_days(sig_dir)
    if age is None:
        return Verdict(False, "no virus definitions found; refusing unscanned file")
    if age > MAX_SIGNATURE_AGE_DAYS:
        return Verdict(False, f"virus definitions are {age:.0f} days old; refusing until updated")
    try:
        proc = subprocess.run(
            [exe, "--no-summary", "--infected", "--stdout", str(path)],
            capture_output=True, text=True, timeout=SCAN_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Verdict(False, f"scanner failed ({exc}); refusing")
    if proc.returncode == 0:
        return Verdict(True, "clean")
    if proc.returncode == 1:
        found = proc.stdout.strip().split(": ", 1)[-1] or "malware"
        return Verdict(False, f"infected: {found}")
    return Verdict(False, f"scanner error (exit {proc.returncode}): {proc.stderr.strip()[:200]}")
