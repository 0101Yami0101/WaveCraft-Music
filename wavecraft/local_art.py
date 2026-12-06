"""
Workstation half of the hybrid pipeline — the artwork step.

Modal generates a song a day and parks it awaiting art. This pulls that
queue, runs the existing ChatGPT browser flow for whichever songs you pick,
and posts the two images back. Modal then publishes them on its own
schedule, at most YTAUTO_DAILY_UPLOAD_LIMIT per day.

This lives on the workstation because the ChatGPT flow needs a residential
IP and your logged-in Chrome profile — Cloudflare blocks datacenter IPs, so
it cannot run in the cloud.

    python local_art.py              # pick songs; Notepad opens with each song's prompts
    python local_art.py --all        # every song awaiting art (no Notepad)
    python local_art.py --all --edit # ...but open Notepad for each first
    python local_art.py --limit 3    # the three oldest
    python local_art.py --list       # just show the queue
    python local_art.py --no-edit    # pick songs but don't open Notepad
    python local_art.py --manual     # upload images you downloaded from ChatGPT yourself
    python local_art.py --details    # just change a song's name / title / description / tags

After you pick songs, Notepad opens once per song with two things in it:

  - the song's details (name, genre, catchy line, tags, description), which
    are what the YouTube title and description are built from. Changes are
    saved to the song in the cloud, so the publish step uses them.
  - the full prompts that will be sent to ChatGPT (the background image, then
    the thumbnail). These only affect this run's artwork.

Change whatever you like, save (Ctrl+S) and close it. Leave it alone and
nothing changes.

Needs YTAUTO_API_BASE and YTAUTO_API_TOKEN in .env (see .env.example).
"""
import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from dataclasses import dataclass, field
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
# EDIT THE SONG'S DETAILS AND PROMPTS IN NOTEPAD
# ============================================================
#
# The file Notepad opens has three parts, each under a ===== line:
#
#   SONG DETAILS   name, genre, catchy line, tags, description: what the
#                  YouTube title and description are built from. Changes are
#                  saved to the song in the cloud, so the publish step uses them.
#   BACKGROUND     the two prompts exactly as they would be sent to ChatGPT.
#   THUMBNAIL      These only affect this run's artwork.
#
# Everything above the first ===== line is instructions and is ignored. The
# background prompt is re-wrapped to fit a window and joined back up when
# read; the thumbnail prompt's and the description's line breaks are kept.

DETAILS_MARK = "===== SONG DETAILS (YouTube title and description) ====="
BG_MARK = "===== BACKGROUND IMAGE PROMPT ====="
TH_MARK = "===== THUMBNAIL PROMPT ====="
QUICK_RETURN_SECONDS = 3         # an editor that returns faster than this isn't telling us when it closes
MAX_TRIES = 3                    # how often to reopen a file that couldn't be read
DETAIL_KEYS = {"name": "song_name", "genre": "genre", "catchy line": "tagline", "tags": "tags"}


class _Skip:
    def __repr__(self) -> str:
        return "SKIP"


SKIP = _Skip()                   # the file was emptied: leave this song alone


@dataclass
class Edit:
    """What came back from Notepad for one song."""
    prompts: tuple | None = None                   # (background, thumbnail); None = the standard ones
    details: dict = field(default_factory=dict)    # only the details that were changed


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _normalise(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


# ---------- song details ----------

def has_details(song: dict) -> bool:
    """False for a queue served by an older deployment, which doesn't send these fields."""
    return "tagline" in song and "description" in song and "tags" in song


def details_text(song: dict) -> str:
    return "\n".join([
        f"Name: {song['song_name']}",
        f"Genre: {song.get('genre') or ''}",
        f"Catchy line: {song.get('tagline') or ''}",
        f"Tags: {', '.join(str(t) for t in song.get('tags') or [])}",
        "Description:",
        (song.get("description") or "").strip(),
    ])


def parse_details(block: str, song: dict) -> dict:
    """
    The details that differ from the song's current ones. A line that was
    deleted leaves that detail as it is. Raises ValueError if the name or
    genre was blanked.
    """
    found, description, in_description = {}, [], False
    for line in _normalise(block).splitlines():
        if in_description:                         # the description runs to the end of the section
            description.append(line)
            continue
        m = re.match(r"\s*(name|genre|catchy line|tags|description)\s*:\s?(.*)$", line, re.IGNORECASE)
        if not m:
            continue
        key, value = m.group(1).lower(), m.group(2)
        if key == "description":
            in_description = True
            if value.strip():
                description.append(value)
        else:
            found[DETAIL_KEYS[key]] = value

    changes = {}
    for name in ("song_name", "genre", "tagline"):
        if name in found and _collapse(found[name]) != _collapse(str(song.get(name) or "")):
            changes[name] = _collapse(found[name])
    if "tags" in found:
        tags = [t.strip().lstrip("#").strip() for t in found["tags"].split(",")]
        tags = [t for t in tags if t]
        if tags != [str(t).strip() for t in song.get("tags") or []]:
            changes["tags"] = tags
    if in_description:
        text = "\n".join(description).strip()
        if text != (song.get("description") or "").strip():
            changes["description"] = text

    if changes.get("song_name") == "":
        raise ValueError("the Name line is empty, and a song needs a name")
    if changes.get("genre") == "":
        raise ValueError("the Genre line is empty, and a song needs a genre")
    return changes


def youtube_title(song: dict) -> str:
    parts = [str(song.get(k) or "").strip() for k in ("song_name", "genre", "tagline")]
    return " - ".join(p for p in parts if p)


def save_details(run_id: str, changes: dict) -> dict:
    """Store edited details on the song in the cloud, where the publish step reads them."""
    import modal

    return modal.Function.from_name(APP_NAME, "update_song_details").remote(run_id, changes)


# ---------- the file ----------

def _header(song: dict, lines: list, problem: str = "") -> list:
    head = [f"# PROBLEM: {problem}", "#"] if problem else []
    return head + [f"# {song['song_name']}" + (f" ({song['genre']})" if song.get("genre") else "")] + lines + [""]


def prompt_file_text(song: dict, bg_prompt: str, thumb_prompt: str, problem: str = "") -> str:
    lines = _header(song, [
        "# Edit anything below, then SAVE (Ctrl+S) and CLOSE this window. Change nothing and nothing changes.",
        "#",
        "# SONG DETAILS: the YouTube title is  Name - Genre - Catchy line.  Changes here are saved to the song.",
        "#   If you change the Name, the title lettered on the thumbnail changes with it.",
        "#   An empty Catchy line gets written automatically when the song is published.",
        '# PROMPTS: what ChatGPT gets. This song\'s own scene is after "Scene to illustrate:" in the first prompt.',
        "#",
        "# To skip this song for now (it stays in the queue): delete everything and save.",
        "# Keep the ===== lines: they tell the parts apart. Lines starting with # up here are ignored.",
    ], problem)
    if has_details(song):
        lines += [DETAILS_MARK, details_text(song), ""]
    lines += [
        BG_MARK,
        textwrap.fill(bg_prompt, width=100, break_long_words=False, break_on_hyphens=False),
        "",
        TH_MARK,
        thumb_prompt,
        "",
    ]
    return "\n".join(lines)


def details_file_text(song: dict, problem: str = "") -> str:
    lines = _header(song, [
        "# Edit the details below, then SAVE (Ctrl+S) and CLOSE this window. Change nothing and nothing changes.",
        "# The YouTube title is  Name - Genre - Catchy line.  The description and tags go under the video.",
        "# Note: this does not redo the thumbnail, so a new Name won't match the lettering on an existing one.",
        "# To leave this song alone: delete everything and save.",
    ], problem)
    return "\n".join(lines + [DETAILS_MARK, details_text(song), ""])


def _only_comments(text: str) -> bool:
    return not [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def parse_prompt_file(text: str):
    """
    (details section or None, background, thumbnail) from the edited file;
    SKIP if it was emptied. Raises ValueError if it can't be read.
    """
    text = _normalise(text)
    has_bg, has_th = BG_MARK in text, TH_MARK in text
    if not has_bg and not has_th and DETAILS_MARK not in text and _only_comments(text):
        return SKIP
    if not (has_bg and has_th) or text.index(BG_MARK) > text.index(TH_MARK):
        raise ValueError("the ===== BACKGROUND and ===== THUMBNAIL lines must both be there, in that order")
    head, rest = text.split(BG_MARK, 1)
    details = head.split(DETAILS_MARK, 1)[1] if DETAILS_MARK in head else None
    bg, thumb = rest.split(TH_MARK, 1)
    bg, thumb = _collapse(bg), thumb.strip()
    if not bg or not thumb:
        raise ValueError("a prompt is empty")
    return details, bg, thumb


def _editor_command() -> list[str]:
    editor = os.getenv("EDITOR") or ("notepad" if os.name == "nt" else "nano")
    return shlex.split(editor, posix=(os.name != "nt"))


def _run_editor(path: Path) -> float:
    """Open the file in the editor and wait for it. Returns how many seconds that took."""
    started = time.monotonic()
    subprocess.run([*_editor_command(), str(path)], check=True)
    return time.monotonic() - started


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:                      # an editor that saved in the Windows code page
        return raw.decode("cp1252", errors="replace")


def _edit_in_notepad(tab_name: str, text: str, parse, fallback, *, ask=None, say=print):
    """
    Open `text` in the editor and return parse(what was saved).

    `parse` raises ValueError to say the file can't be used; the file is then
    reopened with that message at the top and your text intact, a few times,
    before giving up and returning `fallback` (also returned if no editor
    can be opened).
    """
    ask = ask or input
    folder = Path(tempfile.mkdtemp(prefix="ytauto_edit_"))
    safe = re.sub(r"[^\w .-]", "", tab_name).strip() or "song"
    path = folder / f"{safe}.txt"                     # the file name is what the Notepad tab shows
    try:
        for attempt in range(MAX_TRIES):
            path.write_text(text, encoding="utf-8-sig")
            say(f"  Opening '{safe}' in the editor: edit, save (Ctrl+S) and close the window.")
            try:
                took = _run_editor(path)
            except (OSError, subprocess.SubprocessError) as exc:
                say(f"  Couldn't open an editor ({exc}); leaving everything as it is.")
                return fallback
            if took < QUICK_RETURN_SECONDS:
                # Windows 11's tabbed Notepad (and "code" without --wait) hand the file to a
                # running window and exit at once, so there's no way to see when you're done.
                ask("  Your editor doesn't say when it closes. Save the file, close it, "
                    "then press Enter here to continue. ")
            saved = _read_text(path)
            try:
                return parse(saved)
            except ValueError as exc:
                say(f"  Couldn't use that file: {exc}.")
                if attempt + 1 < MAX_TRIES:
                    say("  Reopening it so you can fix that.")
                    body = "\n".join(ln for ln in _normalise(saved).splitlines() if not ln.startswith("# PROBLEM:"))
                    text = f"# PROBLEM: {exc}.\n#\n" + body
        say("  Giving up on that file; leaving everything as it is.")
        return fallback
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def edit_song_prompts(song: dict, *, ask=None, say=print):
    """
    Open this song's details and prompts in the editor. Returns an Edit
    (empty if nothing was changed), or SKIP if the file was emptied.
    """
    from chatgpt.crawler import build_prompts

    name = song["song_name"]
    bg0, th0 = build_prompts(song["scene"], name)

    def parse(saved: str):
        parsed = parse_prompt_file(saved)
        if parsed is SKIP:
            return SKIP
        block, bg, thumb = parsed
        details = parse_details(block, song) if block is not None else {}

        new_name = details.get("song_name", name)
        standard_thumb = build_prompts(song["scene"], new_name)[1]
        if _collapse(bg) == _collapse(bg0):            # untouched: back to the exact original wording
            bg = bg0
        if thumb == th0.strip():                       # untouched: follows the (possibly new) name
            thumb = standard_thumb
        elif new_name != name:                         # hand-edited: carry the new name into it
            thumb = thumb.replace(name, new_name)
        prompts = None if (bg, thumb) == (bg0, standard_thumb) else (bg, thumb)
        return Edit(prompts, details)

    return _edit_in_notepad(f"{name} - song", prompt_file_text(song, bg0, th0), parse, Edit(), ask=ask, say=say)


def edit_song_details(song: dict, *, ask=None, say=print):
    """Open only this song's details. Returns the changed ones (maybe none), or SKIP."""
    def parse(saved: str):
        saved = _normalise(saved)
        if DETAILS_MARK not in saved:
            if _only_comments(saved):
                return SKIP
            raise ValueError("the ===== SONG DETAILS line is missing")
        return parse_details(saved.split(DETAILS_MARK, 1)[1], song)

    return _edit_in_notepad(f"{song['song_name']} - details", details_file_text(song), parse, {}, ask=ask, say=say)


def _apply_details(song: dict, changes: dict, say) -> dict | None:
    """Save changed details to the cloud. Returns the updated song, or None if saving failed."""
    try:
        saved = save_details(song["run_id"], changes)
    except Exception as exc:                            # noqa: BLE001 — report it, don't crash the batch
        say(f"  Couldn't save the new details ({exc}).")
        return None
    say(f"  Saved. YouTube title: {saved.get('title') or youtube_title({**song, **changes})}")
    return {**song, **changes}


def edit_prompts_for(selected: list[dict], regen: bool = False, *, ask=None, say=print) -> tuple[list[dict], dict]:
    """
    Go through the chosen songs one by one, opening each one's file.

    Done up front for every song, so all the editing is in one sitting and
    Chrome can then run through the batch unattended. Songs whose artwork is
    already on disk are left alone. Returns (songs to generate, their edited
    prompts by run_id); songs whose file was emptied are dropped.
    """
    out, edits = [], {}
    for i, song in enumerate(selected, 1):
        run_id = song["run_id"]
        have_art = (SHARED_DIR / f"{run_id}_bg.png").exists() and (SHARED_DIR / f"{run_id}_thumbnail.png").exists()
        if have_art and not regen:
            say(f"[{i}/{len(selected)}] {song['song_name']}: artwork already on disk, nothing to edit")
            out.append(song)
            continue
        say(f"[{i}/{len(selected)}] {song['song_name']}")
        result = edit_song_prompts(song, ask=ask, say=say)
        if result is SKIP:
            say("  Skipped. It stays in the queue.")
            continue
        if result.details:
            updated = _apply_details(song, result.details, say)
            if updated is None:
                # The thumbnail would carry the new name while YouTube got the old one.
                say("  Skipping this song for now, so its title and thumbnail can't disagree.")
                continue
            song = updated
        if result.prompts:
            edits[run_id] = result.prompts
            say("  Using your edited prompts.")
        else:
            say("  Using the standard prompts.")
        out.append(song)
    return out, edits


def details_mode(choice: str | None = None, *, ask=None, say=print) -> int:
    """--details: change a song's name, genre, catchy line, tags or description without redoing its art."""
    ask = ask or input
    songs = [s for s in fetch_queue("all") if s.get("status") in ("awaiting_art", "ready")]
    if not songs:
        say("No songs waiting to be published.")
        return 0
    if not has_details(songs[0]):
        say("The cloud app is an older version that doesn't send song details. Deploy modal_app.py first.")
        return 1

    song = next((s for s in songs if s["run_id"] == choice), None)
    if song is None and choice and choice.isdigit() and 1 <= int(choice) <= len(songs):
        song = songs[int(choice) - 1]
    if song is None:
        say(f"\n{len(songs)} song(s) not yet published:\n")
        for i, s in enumerate(songs, 1):
            say(f"  [{i}] {youtube_title(s)}   ({s['status'].replace('_', ' ')})")
        while song is None:
            raw = ask("\nWhich song's details? (number, blank to cancel): ").strip()
            if not raw:
                say("Cancelled. Nothing was changed.")
                return 0
            if raw.isdigit() and 1 <= int(raw) <= len(songs):
                song = songs[int(raw) - 1]
            else:
                say(f"  Type a number from 1 to {len(songs)}.")

    say(f"\n{song['song_name']}")
    changes = edit_song_details(song, ask=ask, say=say)
    if changes is SKIP or not changes:
        say("  Nothing changed.")
        return 0
    if _apply_details(song, changes, say) is None:
        return 1
    if "song_name" in changes and song.get("status") == "ready":
        say("  Note: this song's thumbnail was already made, so its lettering still shows the old name.")
    return 0


# ============================================================
# ARTWORK
# ============================================================

def make_art(song: dict, regen: bool = False, prompts: tuple | None = None) -> tuple[Path, Path]:
    """
    Drive ChatGPT for one song, exactly as the original pipeline did:
    a background with no text, and a thumbnail with the title composited in.

    `prompts` is an edited (background, thumbnail) pair from Notepad; without
    it the standard prompts are built as always.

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

    bg_prompt, thumb_prompt = prompts if prompts else (None, None)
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
# MANUAL: IMAGES YOU SAVED YOURSELF
# ============================================================
#
# For when ChatGPT made the images but the browser step died before saving
# them, and you downloaded them by hand. They go up exactly as the normal
# flow's would (bg.png and thumbnail.png on the Volume, then the song is
# marked ready), so the rest of the pipeline carries on as usual.

def clean_path(raw: str) -> str:
    """A path as typed, pasted, or dragged into the terminal: drops quotes and PowerShell's '& '."""
    raw = raw.strip()
    if raw.startswith("& "):
        raw = raw[2:].strip()
    return raw.strip("'\"").strip()


def prepare_image(src: str, dest: Path) -> tuple[int, int]:
    """Check the file really is an image and save it as a PNG at `dest`. Returns (width, height)."""
    from PIL import Image, UnidentifiedImageError

    path = Path(src).expanduser()
    if not path.is_file():
        raise ValueError(f"no such file: {path}")
    try:
        with Image.open(path) as img:
            img.load()
            size = img.size
            dest.parent.mkdir(parents=True, exist_ok=True)
            img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB").save(dest, "PNG")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"{path.name} isn't an image this can read ({exc})") from None
    return size


def _ask_image(label: str, run_id: str, kind: str, given: str | None, ask, say) -> tuple[Path, tuple] | None:
    dest = SHARED_DIR / f"{run_id}_{kind}.png"
    while True:
        raw = given if given is not None else ask(f"  {label}: drag the file here or paste its path (blank to cancel): ")
        given = None                                        # a bad --bg/--thumb falls back to asking
        raw = clean_path(raw)
        if not raw:
            return None
        try:
            size = prepare_image(raw, dest)
        except ValueError as exc:
            say(f"  {exc}")
            continue
        w, h = size
        say(f"  OK: {Path(raw).name}, {w}x{h}")
        if w / max(h, 1) < 1.3:
            say(f"  Note: that's not a wide 16:9 picture ({w}x{h}); the video expects landscape.")
        return dest, size


def manual_upload(choice: str | None = None, bg: str | None = None, thumb: str | None = None,
                  yes: bool = False, keep: bool = False, *, ask=None, say=print) -> int:
    """
    Upload a background and thumbnail you saved yourself, for a song awaiting
    art, or to REPLACE the artwork of one that's ready but not yet published
    (the video is only rendered at publish time, so until then it can change).
    """
    ask = ask or input
    songs = [s for s in fetch_queue("all") if s.get("status") in ("awaiting_art", "ready")]
    if not songs:
        say("No songs waiting to be published.")
        return 0

    song = None
    if choice:
        by_id = [s for s in songs if s["run_id"] == choice]
        if by_id:
            song = by_id[0]
        elif choice.isdigit() and 1 <= int(choice) <= len(songs):
            song = songs[int(choice) - 1]
        else:
            say(f"No unpublished song '{choice}'.")
    if song is None:
        say(f"\n{len(songs)} song(s) not yet published:\n")
        for i, s in enumerate(songs, 1):
            state = "has artwork: this would REPLACE it" if s["status"] == "ready" else "awaiting art"
            say(f"  [{i}] {s['song_name']}  ({s['genre']})   {state}")
        say("")
        while song is None:
            raw = ask("Which song are these images for? (number, blank to cancel): ").strip()
            if not raw:
                say("Cancelled. Nothing was uploaded.")
                return 0
            if raw.isdigit() and 1 <= int(raw) <= len(songs):
                song = songs[int(raw) - 1]
            else:
                say(f"  Type a number from 1 to {len(songs)}.")

    run_id = song["run_id"]
    replacing = song.get("status") == "ready"
    say(f"\n{song['song_name']} ({song['genre']})" + ("  [replacing its current artwork]" if replacing else ""))
    got_bg = _ask_image("Background image (the one WITHOUT the title)", run_id, "bg", bg, ask, say)
    if not got_bg:
        say("Cancelled. Nothing was uploaded.")
        return 0
    got_thumb = _ask_image("Thumbnail (the one WITH the title)", run_id, "thumbnail", thumb, ask, say)
    if not got_thumb:
        got_bg[0].unlink(missing_ok=True)
        say("Cancelled. Nothing was uploaded.")
        return 0
    (bg_path, bg_size), (thumb_path, thumb_size) = got_bg, got_thumb

    same = bg_path.read_bytes() == thumb_path.read_bytes()
    if same:
        say("  Warning: those are the same picture twice.")
    say(f"\nReady to upload for '{song['song_name']}':\n"
        f"  background  {bg_size[0]}x{bg_size[1]}\n"
        f"  thumbnail   {thumb_size[0]}x{thumb_size[1]}\n"
        + ("These REPLACE the artwork already uploaded for it. It stays ready to publish."
           if replacing else "The song is then marked ready, and Modal publishes it on its schedule."))
    if not yes and ask("Upload? [y/N]: ").strip().lower() not in ("y", "yes"):
        for p in (bg_path, thumb_path):
            p.unlink(missing_ok=True)
        say("Cancelled. Nothing was uploaded.")
        return 0

    # It may have been published while the files were being picked; uploading
    # then would be pointless (the video is already made), so look once more.
    now = next((s for s in fetch_queue("all") if s["run_id"] == run_id), None)
    if now is None or now.get("status") == "published":
        for p in (bg_path, thumb_path):
            p.unlink(missing_ok=True)
        say("That song " + ("was published in the meantime, so its video is already made." if now else "is gone.")
            + " Nothing was uploaded.")
        return 1

    upload_art(run_id, bg_path, thumb_path)
    if not keep:
        bg_path.unlink(missing_ok=True)
        thumb_path.unlink(missing_ok=True)
    say("Done.")
    return 0


# ============================================================
# MAIN
# ============================================================

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="every song awaiting art")
    ap.add_argument("--limit", type=int, help="the N oldest songs awaiting art")
    ap.add_argument("--list", action="store_true", help="show the queue and exit")
    ap.add_argument("--keep", action="store_true", help="keep local image files after upload")
    ap.add_argument("--regen", action="store_true", help="redo artwork even if it exists on disk")
    ap.add_argument("--edit", action="store_true",
                    help="open each song's prompts in Notepad first, even with --all or --limit")
    ap.add_argument("--no-edit", action="store_true",
                    help="don't open Notepad (the default for --all and --limit)")
    manual = ap.add_argument_group("uploading images you saved yourself (--manual)")
    manual.add_argument("--manual", action="store_true",
                        help="upload a background and thumbnail you downloaded by hand, for a song awaiting art")
    manual.add_argument("--song", help="which song: its number in the queue, or its run id (else you're asked)")
    manual.add_argument("--bg", help="the background image file (else you're asked)")
    manual.add_argument("--thumb", help="the thumbnail image file (else you're asked)")
    manual.add_argument("--yes", action="store_true", help="don't ask before uploading")
    ap.add_argument("--details", action="store_true",
                    help="only edit a song's name, genre, catchy line, tags or description (no artwork); "
                         "works for songs awaiting art and ones ready to publish. --song picks which.")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # a scene may hold characters the console can't show

    if args.details:
        try:
            return details_mode(args.song)
        except KeyboardInterrupt:
            print("\nCancelled. Nothing was changed.")
            return 130

    if args.manual:
        try:
            return manual_upload(args.song, args.bg, args.thumb, yes=args.yes, keep=args.keep)
        except KeyboardInterrupt:
            print("\nCancelled. Nothing was uploaded.")
            return 130

    songs = fetch_queue()

    if args.list:
        show_queue(songs)
        return 0
    chose_interactively = not (args.all or args.limit)
    if args.all:
        selected = songs
    elif args.limit:
        selected = songs[: args.limit]
    else:
        selected = pick(songs)

    if not selected:
        print("Nothing selected.")
        return 0

    # Notepad opens by default when you pick songs yourself; the batch flags
    # run unattended unless --edit is given. It needs a keyboard to answer if
    # the editor doesn't report when it closes, so piped input skips it.
    edits: dict = {}
    if not args.no_edit and (chose_interactively or args.edit):
        if sys.stdin.isatty():
            print()
            try:
                selected, edits = edit_prompts_for(selected, regen=args.regen)
            except KeyboardInterrupt:
                print("\nCancelled. Nothing was generated or changed.")
                return 130
            if not selected:
                print("\nNothing left to generate.")
                return 0
        else:
            print("Input isn't a terminal, so Notepad is skipped.")

    print(f"\nGenerating artwork for {len(selected)} song(s).")
    print("Chrome will open — the first run may ask you to log in to ChatGPT.\n")

    failed = []
    for i, song in enumerate(selected, 1):
        print(f"[{i}/{len(selected)}] {song['song_name']}")
        try:
            bg_path, thumb_path = make_art(song, regen=args.regen, prompts=edits.get(song["run_id"]))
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
