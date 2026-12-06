"""
Put an existing song back into the queue.

The daily cron is the normal way songs enter the pipeline, but sometimes a
song already exists and only its artwork needs redoing — a track that was
published with art you did not like, or audio produced somewhere else
entirely. This pushes that audio into the queue as `awaiting_art`, after
which it is an ordinary queue entry: pick it in local_art.py, and the
publish pass releases it on the usual schedule.

    # from a file on disk
    python reimport_song.py --audio "D:/songs/track.mp3" --title "Dream Chaser"

    # from a video already on the channel (the audio is re-extracted)
    python reimport_song.py --youtube https://youtu.be/VIDEOID

A private video needs cookies, and yt-dlp can only read Chrome's cookie
database while Chrome is closed:

    python reimport_song.py --youtube <url> --cookies-from-browser chrome

Making the video unlisted for a minute in YouTube Studio avoids that
entirely — an unlisted video downloads with no cookies at all.

Note this creates a *new* upload; it does not replace the old video. Delete
the old one yourself once the replacement looks right.
"""
import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from config import FFMPEG_PATH, SHARED_DIR, ensure_dirs, env_str

APP_NAME = env_str("YTAUTO_MODAL_APP", "ytauto")


# ============================================================
# SOURCES
# ============================================================

def from_youtube(url: str, cookies_from_browser: str = "", cookies_file: str = "") -> tuple[Path, dict]:
    """
    Download a video's audio as mp3 and return it with the video's metadata.

    Titles and descriptions come back from YouTube, so a song that this
    pipeline uploaded keeps the name it was published under.
    """
    import yt_dlp

    ensure_dirs()
    out_stem = SHARED_DIR / f"reimport-{int(time.time())}"

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(out_stem) + ".%(ext)s",
        "ffmpeg_location": str(Path(FFMPEG_PATH).parent),
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "quiet": False,
        "noprogress": False,
    }
    # YouTube gates most formats behind a JS challenge. yt-dlp only enables
    # deno by default; Node is what this machine actually has.
    node = shutil.which("node")
    if node:
        opts["js_runtimes"] = {"node": {"path": node}}
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    if cookies_file:
        opts["cookiefile"] = cookies_file

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)

    audio_path = out_stem.with_suffix(".mp3")
    if not audio_path.is_file():
        raise FileNotFoundError(f"yt-dlp did not produce {audio_path}")

    return audio_path, {
        "song_name": info.get("title") or None,
        "description": info.get("description") or None,
        "tags": info.get("tags") or None,
    }


def from_file(path: str) -> tuple[Path, dict]:
    """Use a local audio file, transcoding to mp3 only if it is not one already."""
    src = Path(path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(src)
    if src.suffix.lower() == ".mp3":
        return src, {}

    ensure_dirs()
    dst = SHARED_DIR / f"reimport-{int(time.time())}.mp3"
    print(f"Transcoding {src.name} to mp3...")
    subprocess.run(
        [FFMPEG_PATH, "-y", "-i", str(src), "-vn", "-b:a", "192k", str(dst)],
        check=True,
        capture_output=True,
    )
    return dst, {}


# ============================================================
# UPLOAD
# ============================================================

def push(audio_path: Path, request: str, lyrics: str, meta: dict) -> dict:
    """Stage the audio on the Volume, then let Modal write the queue entry."""
    import modal

    remote_name = f"reimport-{int(time.time())}.mp3"
    size_mb = audio_path.stat().st_size / 1024 / 1024
    print(f"Uploading {audio_path.name} ({size_mb:.1f} MB) to the Modal volume...")

    volume = modal.Volume.from_name(f"{APP_NAME}-data")
    with volume.batch_upload(force=True) as batch:
        batch.put_file(str(audio_path), f"/handoff/{remote_name}")

    print("Writing scene description and song details on Modal...")
    fn = modal.Function.from_name(APP_NAME, "import_song")
    return fn.remote(
        remote_name,
        request,
        lyrics,
        meta.get("song_name"),
        meta.get("genre"),
        meta.get("tags"),
        meta.get("description"),
    )


# ============================================================
# MAIN
# ============================================================

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--audio", help="local audio file to import")
    src.add_argument("--youtube", help="video URL to re-extract the audio from")

    ap.add_argument("--cookies-from-browser", default="",
                    help="e.g. chrome — needed for a private video, and only works with the browser closed")
    ap.add_argument("--cookies", default="", help="path to a cookies.txt file instead")

    ap.add_argument("--request", default="",
                    help="the original prompt; steers the artwork scene (default: the pipeline's)")
    ap.add_argument("--lyrics-file", help="lyrics text file, if you still have them")
    ap.add_argument("--title", help="override the song title")
    ap.add_argument("--genre", help="override the genre")
    ap.add_argument("--description", help="override the description")
    ap.add_argument("--tags", help="override tags, comma separated")
    ap.add_argument("--keep", action="store_true", help="keep the downloaded audio on disk")
    args = ap.parse_args()

    if args.youtube:
        audio_path, meta = from_youtube(args.youtube, args.cookies_from_browser, args.cookies)
        downloaded = True
    else:
        audio_path, meta = from_file(args.audio)
        downloaded = audio_path.parent == SHARED_DIR

    # Explicit flags win over whatever the source reported.
    if args.title:
        meta["song_name"] = args.title
    if args.genre:
        meta["genre"] = args.genre
    if args.description:
        meta["description"] = args.description
    if args.tags:
        meta["tags"] = [t.strip() for t in args.tags.split(",") if t.strip()]

    lyrics = ""
    if args.lyrics_file:
        lyrics = Path(args.lyrics_file).read_text(encoding="utf-8")

    if not lyrics.strip() and not (meta.get("song_name") or meta.get("description")):
        print(
            "Nothing to write the artwork scene from. Pass --lyrics-file, or at "
            "least --title and --description.",
            file=sys.stderr,
        )
        return 1

    request = args.request or _default_request()
    result = push(audio_path, request, lyrics, meta)

    if downloaded and not args.keep:
        audio_path.unlink(missing_ok=True)

    print(f"\nImported as {result['run_id']}: {result['song_name']} ({result['genre']})")
    print(f"Scene: {result['scene'][:160]}...")
    print("\nNext: python local_art.py    (it will now appear in the queue)")
    return 0


def _default_request() -> str:
    from pipeline import DEFAULT_REQUEST
    return DEFAULT_REQUEST


if __name__ == "__main__":
    sys.exit(main())
