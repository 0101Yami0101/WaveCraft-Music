"""
Custom thumbnails for Shorts, set once YouTube has processed the Short.

A Short's own cover used to be a frame YouTube picked from the video, and
since the background became the animated loop that frame is softer than
the artwork. The thumbnail is now a still built from the original artwork
with the same border and logos (visuals/render.py: render_still). YouTube
only applies a Short's custom thumbnail after processing finishes (set
earlier, it may silently not stick), so it is queued here at upload and the
30-minute share_pass cron sets it once the Short is old enough.

Nothing here may break publishing: a Short whose thumbnail never sets just
keeps the frame YouTube chose, as before. If YouTube refuses outright (403:
custom Short thumbnails not allowed for this channel), it stops trying.

    enqueue(video_id, png)       right after a Short's upload
    process(set_thumbnail)       from share_pass, every 30 minutes
"""
import json
import shutil
import time
from pathlib import Path

from config import DATA_DIR

WAIT_SECONDS = 30 * 60          # give YouTube time to finish processing first
MAX_ATTEMPTS = 6                # failed tries (3 hours at 30 min) before giving up
GIVE_UP_AFTER_SECONDS = 2 * 24 * 3600


def queue_dir() -> Path:
    return Path(DATA_DIR) / "short_thumbs"


def enqueue(video_id: str, image_path, now: float | None = None) -> None:
    d = queue_dir()
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(image_path, d / f"{video_id}.png")
    record = {"video_id": video_id, "queued_at": now if now is not None else time.time(), "attempts": 0}
    (d / f"{video_id}.json").write_text(json.dumps(record), encoding="utf-8")


def _status(exc: Exception) -> int | None:
    """The HTTP status of a googleapiclient HttpError (or anything shaped like one)."""
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _drop(video_id: str) -> None:
    for suffix in (".png", ".json"):
        (queue_dir() / f"{video_id}{suffix}").unlink(missing_ok=True)


def process(set_thumbnail, now: float | None = None) -> list[str]:
    """Try every queued thumbnail that has waited long enough. Returns what happened, one line each."""
    now = time.time() if now is None else now
    d = queue_dir()
    if not d.is_dir():
        return []
    lines = []
    for record_path in sorted(d.glob("*.json")):
        try:
            item = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record_path.unlink(missing_ok=True)
            continue
        vid = item["video_id"]
        image = d / f"{vid}.png"
        if not image.is_file():
            _drop(vid)
            continue
        if now - item["queued_at"] < WAIT_SECONDS:
            continue
        try:
            set_thumbnail(vid, image)
        except Exception as exc:
            status = _status(exc)
            item["attempts"] = item.get("attempts", 0) + 1
            if status == 403:
                lines.append(f"Short {vid}: YouTube refused a custom thumbnail (403), keeping its own frame.")
                _drop(vid)
            elif item["attempts"] >= MAX_ATTEMPTS or now - item["queued_at"] > GIVE_UP_AFTER_SECONDS:
                lines.append(f"Short {vid}: gave up on the thumbnail after {item['attempts']} tries ({exc}).")
                _drop(vid)
            else:
                lines.append(f"Short {vid}: thumbnail try {item['attempts']} failed ({exc}); will retry.")
                record_path.write_text(json.dumps(item), encoding="utf-8")
            continue
        lines.append(f"Short {vid}: custom thumbnail set.")
        _drop(vid)
    return lines
