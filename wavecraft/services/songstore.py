"""
The song queue — one directory per song on the shared volume, with a status
field that drives the whole hybrid pipeline.

    awaiting_art  audio + metadata exist; needs artwork from the PC
    ready         artwork uploaded; eligible for the next publish pass
    published     on YouTube; media files freed, record kept

Deliberately files-on-disk rather than a database: the Modal Volume is
already mounted by every function that needs it, a run that dies halfway
leaves a readable state behind, and the whole queue can be inspected with
`ls`.
"""
import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

STATUS_AWAITING_ART = "awaiting_art"
STATUS_READY = "ready"
STATUS_PUBLISHED = "published"

AUDIO_NAME = "audio.mp3"
BG_NAME = "bg.png"
THUMB_NAME = "thumbnail.png"
META_NAME = "song.json"


def songs_root(data_dir: str = "/data") -> Path:
    root = Path(data_dir) / "songs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def song_dir(run_id: str, data_dir: str = "/data") -> Path:
    return songs_root(data_dir) / run_id


def new_run_id() -> str:
    """Sortable id — the publish pass releases oldest-first."""
    return f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


# ============================================================
# READ
# ============================================================

def read_meta(run_id: str, data_dir: str = "/data") -> dict:
    return json.loads((song_dir(run_id, data_dir) / META_NAME).read_text(encoding="utf-8"))


def write_meta(run_id: str, meta: dict, data_dir: str = "/data") -> None:
    d = song_dir(run_id, data_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / META_NAME).write_text(json.dumps(meta, indent=2), encoding="utf-8")


def list_songs(status: Optional[str] = None, data_dir: str = "/data") -> list[dict]:
    """All songs, oldest first, optionally filtered by status."""
    out = []
    for d in sorted(songs_root(data_dir).iterdir()):
        meta_path = d / META_NAME
        if not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if status is None or meta.get("status") == status:
            out.append(meta)
    return out


# ============================================================
# WRITE
# ============================================================

def create_song(
    *,
    request: str,
    lyrics: str,
    scene: str,
    song_name: str,
    genre: str,
    tags: list,
    description: str,
    audio_bytes: bytes,
    tagline: str = "",
    data_dir: str = "/data",
) -> str:
    """Record a freshly generated song as awaiting artwork. Returns its run_id."""
    run_id = new_run_id()
    d = song_dir(run_id, data_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / AUDIO_NAME).write_bytes(audio_bytes)

    write_meta(run_id, {
        "run_id": run_id,
        "status": STATUS_AWAITING_ART,
        "created_at": time.time(),
        "request": request,
        "lyrics": lyrics,
        # `scene` is written by the LLM in the cloud so the PC step only has
        # to drive the browser — it never needs the lyrics or an LLM itself.
        "scene": scene,
        "song_name": song_name,
        "genre": genre,
        # The "Name - Genre - Catchy Line" video title's third part.
        "tagline": tagline,
        "tags": tags,
        "description": description,
    }, data_dir)
    return run_id


def attach_art(run_id: str, bg_bytes: bytes, thumb_bytes: bytes, data_dir: str = "/data") -> dict:
    """Store artwork from the PC and promote the song to `ready`."""
    d = song_dir(run_id, data_dir)
    if not d.is_dir():
        raise FileNotFoundError(f"No such song: {run_id}")

    (d / BG_NAME).write_bytes(bg_bytes)
    (d / THUMB_NAME).write_bytes(thumb_bytes)

    meta = read_meta(run_id, data_dir)
    meta["status"] = STATUS_READY
    meta["art_attached_at"] = time.time()
    write_meta(run_id, meta, data_dir)
    return meta


def delete_song(run_id: str, data_dir: str = "/data") -> bool:
    """
    Permanently remove a song — its audio, artwork and metadata.

    For a cleanup command: discarding a song generated from a stale or
    unwanted prompt before it wastes a publish slot, or one whose artwork
    turned out wrong and isn't worth redoing. Returns False if it did not
    exist (already deleted, or the id was wrong).
    """
    d = song_dir(run_id, data_dir)
    if not d.is_dir():
        return False
    shutil.rmtree(d)
    return True


# ============================================================
# ORDER: WHICH SONG GOES NEXT
# ============================================================
#
# Artwork and publishing both take the first song of ordered(). A song
# pinned with /next goes first (the latest pin first); the rest follow the
# `order` setting, newest or oldest first. A held song is skipped by
# everything automatic until it's released, and listed last.

def ordered(songs: list[dict], order: str = "newest", include_held: bool = False) -> list[dict]:
    live = [s for s in songs if not s.get("held")]
    pinned = sorted((s for s in live if s.get("pinned_at")), key=lambda s: s["pinned_at"], reverse=True)
    rest = sorted((s for s in live if not s.get("pinned_at")),
                  key=lambda s: s.get("created_at") or 0, reverse=(order != "oldest"))
    held = sorted((s for s in songs if s.get("held")), key=lambda s: s.get("created_at") or 0)
    return pinned + rest + (held if include_held else [])


def pin(run_id: str, data_dir: str = "/data") -> dict:
    """Make this song the next one for artwork and publishing (and release any hold)."""
    meta = read_meta(run_id, data_dir)
    meta["pinned_at"] = time.time()
    meta.pop("held", None)
    write_meta(run_id, meta, data_dir)
    return meta


def set_held(run_id: str, held: bool, data_dir: str = "/data") -> dict:
    """Keep a song out of automatic artwork and publishing, or let it back in."""
    meta = read_meta(run_id, data_dir)
    if held:
        meta["held"] = True
        meta.pop("pinned_at", None)
    else:
        meta.pop("held", None)
    write_meta(run_id, meta, data_dir)
    return meta


def mark_published(run_id: str, video_id: str, data_dir: str = "/data") -> dict:
    """
    Record the upload and free the heavy media.

    The volume's free tier is 10 GB and AceStep's checkpoints already use
    most of it, so published songs keep their metadata but drop the audio,
    background and thumbnail — except that a song whose Short is still to
    come keeps its audio and background, which the Short is cut from.
    """
    meta = read_meta(run_id, data_dir)
    meta["status"] = STATUS_PUBLISHED
    meta["video_id"] = video_id
    meta["published_at"] = time.time()
    meta.pop("pinned_at", None)         # a pin only matters while it's queued
    write_meta(run_id, meta, data_dir)

    d = song_dir(run_id, data_dir)
    (d / THUMB_NAME).unlink(missing_ok=True)
    if not short_pending(meta):
        _free_media(d)
    return meta


# ============================================================
# SHORTS
# ============================================================
#
# meta["short"] = {
#     "status":     "pending" | "published" | "skipped",
#     "candidates": [{"start", "end", "duration", "score", ...}, ...],
#     "choice":     index into candidates, or None (= use #0),
#     "video_id":   set once uploaded,
# }
# Songs from before Shorts existed have no "short" key and are left alone.

SHORT_PENDING = "pending"
SHORT_PUBLISHED = "published"
SHORT_SKIPPED = "skipped"


def short_candidate_name(k: int) -> str:
    return f"short_cand_{k}.mp3"


def short_pending(meta: dict) -> bool:
    return (meta.get("short") or {}).get("status") == SHORT_PENDING


def _free_media(d: Path) -> None:
    for name in (AUDIO_NAME, BG_NAME, THUMB_NAME):
        (d / name).unlink(missing_ok=True)
    for clip in d.glob("short_cand_*.mp3"):
        clip.unlink(missing_ok=True)


def set_short_candidates(run_id: str, candidates: list, data_dir: str = "/data") -> dict:
    meta = read_meta(run_id, data_dir)
    meta["short"] = {"status": SHORT_PENDING, "candidates": candidates,
                     "choice": None, "video_id": None}
    write_meta(run_id, meta, data_dir)
    return meta


def add_short_candidate(run_id: str, candidate: dict, data_dir: str = "/data") -> tuple[dict, int]:
    """Append a hand-picked stretch to the candidate list. Returns (meta, index)."""
    meta = read_meta(run_id, data_dir)
    short = meta.get("short") or {"status": SHORT_PENDING, "candidates": [], "choice": None,
                                  "video_id": None}
    short.setdefault("candidates", []).append(candidate)
    meta["short"] = short
    write_meta(run_id, meta, data_dir)
    return meta, len(short["candidates"]) - 1


def set_short_choice(run_id: str, choice, data_dir: str = "/data") -> dict:
    """`choice` is a candidate index, or "skip" for no Short at all."""
    meta = read_meta(run_id, data_dir)
    short = meta.get("short") or {}
    if choice == "skip":
        short["status"] = SHORT_SKIPPED
        short["choice"] = None
        meta["short"] = short
        write_meta(run_id, meta, data_dir)
        if meta.get("status") == STATUS_PUBLISHED:
            _free_media(song_dir(run_id, data_dir))
        return meta

    if not 0 <= int(choice) < len(short.get("candidates") or []):
        raise ValueError(f"No candidate {choice} for {run_id}")
    short["choice"] = int(choice)
    short["status"] = SHORT_PENDING
    meta["short"] = short
    write_meta(run_id, meta, data_dir)
    return meta


def mark_short_published(run_id: str, video_id: str, data_dir: str = "/data") -> dict:
    meta = read_meta(run_id, data_dir)
    meta["short"]["status"] = SHORT_PUBLISHED
    meta["short"]["video_id"] = video_id
    meta["short"]["published_at"] = time.time()
    write_meta(run_id, meta, data_dir)
    if meta.get("status") == STATUS_PUBLISHED:
        _free_media(song_dir(run_id, data_dir))
    return meta
