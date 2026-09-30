"""
Workstation half of the hybrid pipeline — the artwork step.

Modal generates a song a day and parks it awaiting art. This pulls that
queue, runs the existing ChatGPT browser flow for whichever songs you pick,
and posts the two images back. Modal then publishes them on its own
schedule, at most YTAUTO_DAILY_UPLOAD_LIMIT per day.

This lives on the workstation because the ChatGPT flow needs a residential
IP and your logged-in Chrome profile — Cloudflare blocks datacenter IPs, so
it cannot run in the cloud.

    python local_art.py              # pick interactively
    python local_art.py --all        # every song awaiting art
    python local_art.py --limit 3    # the three oldest
    python local_art.py --list       # just show the queue

Needs YTAUTO_API_BASE and YTAUTO_API_TOKEN in .env (see .env.example).
"""
import argparse
import sys
import time
from pathlib import Path

import requests

from config import SHARED_DIR, ensure_dirs, env_required, env_str

API_BASE = env_str("YTAUTO_API_BASE", "").rstrip("/")
APP_NAME = env_str("YTAUTO_MODAL_APP", "ytauto")


def _auth_headers() -> dict:
    return {"Authorization": f"Bearer {env_required('YTAUTO_API_TOKEN')}"}


def _endpoint(name: str) -> str:
    """
    Modal gives each web function its own hostname, of the form
    <workspace>--<app>-<function>.modal.run, so YTAUTO_API_BASE holds the
    common prefix and the function name is appended here.
    """
    if not API_BASE:
        raise RuntimeError(
            "YTAUTO_API_BASE is not set. Put the prefix Modal printed at deploy "
            "time in .env, e.g. https://yourname--ytauto"
        )
    return f"{API_BASE}-{name}.modal.run"


# ============================================================
# QUEUE
# ============================================================

def fetch_queue(status: str = "awaiting_art") -> list[dict]:
    resp = requests.get(
        _endpoint("api-songs"),
        params={"status": status},
        headers=_auth_headers(),
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["songs"]


def show_queue(songs: list[dict]) -> None:
    if not songs:
        print("Nothing awaiting artwork.")
        return
    print(f"\n{len(songs)} song(s) awaiting artwork:\n")
    for i, s in enumerate(songs, 1):
        age_h = (time.time() - (s.get("created_at") or time.time())) / 3600
        print(f"  [{i}] {s['song_name']}  ({s['genre']})   {age_h:.0f}h old")
        print(f"      {s['scene'][:110]}...")
    print()


def pick(songs: list[dict]) -> list[dict]:
    """Interactive selection: all, a range, or specific numbers."""
    show_queue(songs)
    if not songs:
        return []
    raw = input(
        "Which to generate art for? "
        "(e.g. 'all', '1', '1,3', '1-3', or blank to cancel): "
    ).strip().lower()

    if not raw:
        return []
    if raw == "all":
        return songs

    chosen: list[int] = []
    for piece in raw.split(","):
        piece = piece.strip()
        if "-" in piece:
            lo, hi = piece.split("-", 1)
            chosen.extend(range(int(lo), int(hi) + 1))
        elif piece.isdigit():
            chosen.append(int(piece))
    return [songs[i - 1] for i in sorted(set(chosen)) if 1 <= i <= len(songs)]


# ============================================================
# ARTWORK
# ============================================================

def edit_prompts(scene: str, song_title: str) -> tuple[str, str]:
    """
    Open both prompts in a text editor and use whatever comes back.

    The scene is written in the cloud hours earlier, so this is the one
    moment the artwork can still be steered by hand before it is generated.
    Saving an unchanged file just sends the defaults.
    """
    import os
    import subprocess
    import tempfile

    from chatgpt.crawler import build_prompts

    bg_prompt, thumb_prompt = build_prompts(scene, song_title)
    sep = "\n\n" + "=" * 70 + "\nTHUMBNAIL PROMPT (below this line)\n" + "=" * 70 + "\n\n"
    header = (
        "# Edit either prompt, save and close to continue. Keep the separator line.\n"
        "# Lines starting with # are dropped.\n\n"
    )

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
        fh.write(header + bg_prompt + sep + thumb_prompt)
        path = fh.name

    editor = os.getenv("EDITOR") or ("notepad" if os.name == "nt" else "nano")
    print(f"  opening the prompts in {editor} — save and close when done")
    try:
        subprocess.run([editor, path], check=True)
        text = Path(path).read_text(encoding="utf-8")
        text = "\n".join(l for l in text.splitlines() if not l.startswith("#"))
        if sep.strip() in text or "THUMBNAIL PROMPT" in text:
            parts = text.split("=" * 70)
            edited_bg = parts[0].strip()
            edited_thumb = parts[-1].strip()
            if edited_bg and edited_thumb:
                return edited_bg, edited_thumb
        print("  separator was lost — using the default prompts")
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"  could not open an editor ({exc}) — using the default prompts")
    finally:
        Path(path).unlink(missing_ok=True)
    return bg_prompt, thumb_prompt


def make_art(song: dict, regen: bool = False, edit: bool = False) -> tuple[Path, Path]:
    """
    Drive ChatGPT for one song, exactly as the original pipeline did:
    a background with no text, and a thumbnail with the title composited in.

    Images already sitting on disk for this run are reused unless `regen` is
    set — so a failed upload can be retried without paying for the whole
    browser flow again.
    """
    from chatgpt.crawler import generate_bg_and_thumbnail_images

    ensure_dirs()
    run_id = song["run_id"]
    bg_path = SHARED_DIR / f"{run_id}_bg.png"
    thumb_path = SHARED_DIR / f"{run_id}_thumbnail.png"

    if not regen and bg_path.exists() and thumb_path.exists():
        print("  reusing artwork already on disk (pass --regen to redo it)")
        return bg_path, thumb_path

    bg_prompt = thumb_prompt = None
    if edit:
        bg_prompt, thumb_prompt = edit_prompts(song["scene"], song["song_name"])

    generate_bg_and_thumbnail_images(
        scene=song["scene"],
        song_title=song["song_name"],
        bg_output_path=str(bg_path),
        thumbnail_output_path=str(thumb_path),
        bg_prompt=bg_prompt,
        thumbnail_prompt=thumb_prompt,
    )
    for p in (bg_path, thumb_path):
        if not p.exists():
            raise FileNotFoundError(f"ChatGPT did not produce {p}")
    return bg_path, thumb_path


def upload_art(run_id: str, bg_path: Path, thumb_path: Path) -> None:
    """
    Write both images straight onto the Modal Volume, then flip the song's
    status.

    Not an HTTP POST: the images are ~2.5 MB each, and base64 in a JSON body
    exceeds Modal's web-endpoint request limit (the connection gets reset
    mid-upload). This machine is already authenticated to Modal, so the SDK
    path is both unlimited and faster.
    """
    import modal

    volume = modal.Volume.from_name(f"{APP_NAME}-data")
    with volume.batch_upload(force=True) as batch:
        batch.put_file(str(bg_path), f"/songs/{run_id}/bg.png")
        batch.put_file(str(thumb_path), f"/songs/{run_id}/thumbnail.png")

    mark_ready = modal.Function.from_name(APP_NAME, "mark_art_ready")
    result = mark_ready.remote(run_id)
    print(f"  uploaded — {run_id} is now {result['status']}")


# ============================================================
# MAIN
# ============================================================

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="every song awaiting art")
    ap.add_argument("--limit", type=int, help="the N oldest songs awaiting art")
    ap.add_argument("--list", action="store_true", help="show the queue and exit")
    ap.add_argument("--keep", action="store_true", help="keep local image files after upload")
    ap.add_argument("--regen", action="store_true", help="redo artwork even if it exists on disk")
    ap.add_argument("--edit", action="store_true",
                    help="open both image prompts in an editor before sending them to ChatGPT")
    args = ap.parse_args()

    songs = fetch_queue()

    if args.list:
        show_queue(songs)
        return 0
    if args.all:
        selected = songs
    elif args.limit:
        selected = songs[: args.limit]
    else:
        selected = pick(songs)

    if not selected:
        print("Nothing selected.")
        return 0

    print(f"\nGenerating artwork for {len(selected)} song(s).")
    print("Chrome will open — the first run may ask you to log in to ChatGPT.\n")

    failed = []
    for i, song in enumerate(selected, 1):
        print(f"[{i}/{len(selected)}] {song['song_name']}")
        try:
            bg_path, thumb_path = make_art(song, regen=args.regen, edit=args.edit)
            upload_art(song["run_id"], bg_path, thumb_path)
            if not args.keep:
                bg_path.unlink(missing_ok=True)
                thumb_path.unlink(missing_ok=True)
        except Exception as exc:
            print(f"  FAILED: {exc}")
            failed.append((song["song_name"], exc))

    done = len(selected) - len(failed)
    print(f"\n{done}/{len(selected)} uploaded. Modal will publish them on its schedule.")
    if failed:
        print("\nFailed:")
        for name, exc in failed:
            print(f"  {name}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
