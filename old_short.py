"""
Make a Short from a video that is already on the channel.

Only the download happens here. YouTube refuses most cloud (datacenter) IPs
with "Sign in to confirm you're not a bot", so the video is pulled on this
machine's residential connection and handed to Modal, which ranks the best
stretch, renders the Short and sends a preview to Telegram. Nothing is
published until you tap Publish there.

    python old_short.py https://youtu.be/VIDEOID

The video must be Public or Unlisted, unless you pass your browser's sign-in
(--cookies-from-browser firefox|edge|chrome), which also gets past YouTube's
bot check when it rate-limits this connection. Try /oldshort <link> on
Telegram first: it
does the whole thing in the cloud when YouTube lets it, and points here when
it doesn't.

    python old_short.py --file some_video.mp4 --title "Song | Genre | WaveCraft Music"

uses a video you already have instead of downloading one.
"""
import argparse
import json
import shutil
import sys
import time
import uuid
from pathlib import Path

from config import FFMPEG_PATH, SHARED_DIR, ensure_dirs, env_str

APP_NAME = env_str("YTAUTO_MODAL_APP", "ytauto")


def youtube_id(text: str):
    import re

    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})", text or "")
    if m:
        return m.group(1)
    return text.strip() if re.fullmatch(r"[A-Za-z0-9_-]{11}", (text or "").strip()) else None


def download(url: str, dest: Path, cookies_from_browser: str = "", cookies_file: str = "") -> tuple[Path, dict]:
    import yt_dlp

    dest.mkdir(parents=True, exist_ok=True)
    opts = {
        "format": ("bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]"
                   "/best[height<=1080][ext=mp4]/best[height<=1080]"),
        "merge_output_format": "mp4",
        "outtmpl": str(dest / "source.%(ext)s"),
        "ffmpeg_location": str(Path(FFMPEG_PATH).parent),
        "noprogress": False,
    }
    # YouTube withholds most formats without a JS runtime; this machine has Node.
    node = shutil.which("node")
    if node:
        opts["js_runtimes"] = {"node": {"path": node}}
    # Signed-in cookies get past YouTube's bot check and rate limits, and let
    # your own private videos download. yt-dlp can only read Chrome's cookie
    # store while Chrome is closed; Firefox and Edge have no such lock.
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    if cookies_file:
        opts["cookiefile"] = cookies_file

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    path = dest / "source.mp4"
    if not path.is_file():
        path = next(dest.glob("source.*"))
    return path, info


def hand_to_modal(vid: str, source: Path, job: dict, span: list | None = None) -> dict:
    import modal

    job_file = source.with_name("job.json")
    job_file.write_text(json.dumps(job, indent=2), encoding="utf-8")

    size_mb = source.stat().st_size / 1e6
    print(f"Uploading {size_mb:.1f} MB to the Modal volume...")
    volume = modal.Volume.from_name(f"{APP_NAME}-data")
    with volume.batch_upload(force=True) as batch:
        batch.put_file(str(source), f"/oldshorts/{vid}/source.mp4")
        batch.put_file(str(job_file), f"/oldshorts/{vid}/job.json")

    print("Ranking and rendering on Modal (a few minutes)...")
    make = modal.Function.from_name(APP_NAME, "old_short_make")
    return make.remote(None, vid, 0, span)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("link", nargs="?", help="YouTube link or video id")
    ap.add_argument("--file", help="use this video file instead of downloading")
    ap.add_argument("--title", help="title to use with --file, e.g. 'Song | Genre | WaveCraft Music'")
    ap.add_argument("--keep", action="store_true", help="keep the downloaded video on disk")
    ap.add_argument("--cookies-from-browser", default="",
                    help="e.g. firefox, edge, chrome (Chrome must be closed) — fixes bot checks, allows private videos")
    ap.add_argument("--cookies", default="", help="path to a cookies.txt export instead")
    ap.add_argument("--cut", help="use your own stretch instead of the auto-picked best part, "
                                  "e.g. 1:30-2:00 (5 seconds to 3 minutes)")
    args = ap.parse_args()

    # Checked first, so a bad span fails in a second rather than after a
    # download or a large upload.
    span = None
    if args.cut:
        from services.highlights import parse_span

        try:
            span = list(parse_span(args.cut))      # same limits the bot enforces: 5s to 3min
        except ValueError as exc:
            print(f"--cut: {exc}", file=sys.stderr)
            return 1

    ensure_dirs()
    if args.file:
        vid = "L" + uuid.uuid4().hex[:10]       # 11 chars, the shape of a YouTube id
        work = SHARED_DIR / "oldshort" / vid
        work.mkdir(parents=True, exist_ok=True)
        source = work / "source.mp4"
        shutil.copy2(args.file, source)
        job = {"vid": vid, "url": None, "title": args.title or Path(args.file).stem,
               "description": "", "tags": [], "created_at": time.time()}
    else:
        vid = youtube_id(args.link or "")
        if not vid:
            ap.error("give a YouTube link or id, or --file")
        work = SHARED_DIR / "oldshort" / vid
        url = f"https://youtu.be/{vid}"
        print(f"Downloading {url}...")
        try:
            source, info = download(url, work, args.cookies_from_browser, args.cookies)
        except Exception as exc:
            if "Private video" in str(exc):
                print("\nThat video is private. Either set it to Unlisted in YouTube Studio, or "
                      "run again with --cookies-from-browser firefox (or edge).", file=sys.stderr)
            elif "not a bot" in str(exc) or "429" in str(exc):
                print("\nYouTube is rate-limiting this connection. Wait a while, or run again "
                      "with --cookies-from-browser firefox (or edge).", file=sys.stderr)
            else:
                print(f"\nDownload failed: {exc}", file=sys.stderr)
            return 1
        job = {"vid": vid, "url": url, "title": info.get("title") or vid,
               "description": info.get("description") or "", "tags": info.get("tags") or [],
               "created_at": time.time()}

    result = hand_to_modal(vid, source, job, span)
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)

    if result.get("error"):
        print(f"\nModal couldn't make it: {result['error']}", file=sys.stderr)
        return 1
    print(f"\nPreview for \"{result.get('title')}\" sent to Telegram — "
          "tap Publish, Try the next option, or Discard there.")
    print(f"Video id: {vid}  (to re-cut it later: /oldcut {vid} 1:30-2:00)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
