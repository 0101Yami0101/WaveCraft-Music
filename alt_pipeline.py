import os
import shutil

import yt_dlp

from bg_process.bg import (
    generate_bg_prompt,
    is_ollama_running,
    start_ollama_server,
    stop_ollama_server,
)
from chatgpt.crawler import generate_bg_and_thumbnail_images
from visuals.seewav_standalone import generate_waveform_video
from fg_process.logo_overlay import create_aura_logo_video
from upload.upload_vid import upload_video
from checkpoint import CheckpointManager

BASE_DIR  = os.path.dirname(os.path.abspath(__file__))
FFMPEG_DIR = os.path.join(BASE_DIR, "ffmpeg")

# ============================================================
# SETTINGS
# ============================================================

CHECKPOINT_ENABLED   = True
CLEANUP_AFTER_UPLOAD = True
PREVIEW_BEFORE_UPLOAD = True   # Open video + confirm dialog before uploading


# ============================================================
# PREVIEW
# ============================================================

def _preview_and_confirm(video_path: str) -> bool:
    """Open the final video in the default player, then show a Yes/No dialog.
    Returns True to proceed with upload, False to abort."""
    print(f"\n🎬 Opening preview: {os.path.basename(video_path)}")
    os.startfile(video_path)

    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        upload = messagebox.askyesno(
            "YTAuto — Preview",
            f"{os.path.basename(video_path)}\n\nLooks good? Upload to YouTube?",
            icon="question",
            parent=root,
        )
        root.destroy()
        return upload
    except Exception:
        # Fallback: plain terminal prompt if tkinter is unavailable
        ans = input("\nUpload to YouTube? [Y/n]: ").strip().lower()
        return ans in ("", "y", "yes")


# ============================================================
# YOUTUBE DOWNLOAD
# ============================================================

def _download_yt_mp3(url: str) -> str:
    """Download best-quality audio from a YouTube URL and return the mp3 path."""
    out_dir = os.path.join(BASE_DIR, "data", "downloads")
    os.makedirs(out_dir, exist_ok=True)

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(out_dir, "%(id)s.%(ext)s"),
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "320",
        }],
        "ffmpeg_location": FFMPEG_DIR,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        video_id = info["id"]

    mp3_path = os.path.join(out_dir, f"{video_id}.mp3")
    if not os.path.exists(mp3_path):
        raise FileNotFoundError(f"Download finished but MP3 not found at: {mp3_path}")

    return mp3_path


# ============================================================
# INTERACTIVE PROMPTS
# ============================================================

def _ask(prompt: str, required: bool = True) -> str:
    while True:
        value = input(prompt).strip()
        if value or not required:
            return value
        print("  ⚠  This field is required, please enter a value.")


def _collect_inputs() -> dict:
    """Interactively collect the YouTube URL and song metadata from the terminal."""
    print("\n" + "=" * 60)
    print("  YTAuto Alt Pipeline — Interactive Setup")
    print("=" * 60 + "\n")

    # --- YouTube URL ---
    url = _ask("YouTube URL: ")
    print(f"\n⬇  Downloading audio from: {url}")
    audio_path = _download_yt_mp3(url)
    print(f"✅ Downloaded: {os.path.basename(audio_path)}\n")

    print("-" * 60)
    print("  Fill in the song details (press Enter after each field)")
    print("-" * 60 + "\n")

    song_name   = _ask("Song name   : ")
    genre       = _ask("Genre       : ")

    tags_raw    = _ask("Tags        (comma-separated, e.g. EDM, Chill, Dark): ")
    tags        = [t.strip() for t in tags_raw.split(",") if t.strip()]

    description = _ask("Description (1–2 sentences for YouTube): ")

    print("\n  [Optional] Cover-art scene description sent directly to DALL-E.")
    print("  Leave blank to let Ollama generate one from your details above.\n")
    scene       = _ask("Scene       (or leave blank): ", required=False)

    return {
        "audio_path":   audio_path,
        "song_name":    song_name,
        "genre":        genre,
        "tags":         tags,
        "description":  description,
        "scene":        scene,
    }


# ============================================================
# CLEANUP
# ============================================================

def _cleanup_run(
    bg_image_path=None,
    wave_video_path=None,
    afterlogo_video_path=None,
    final_video_path=None,
    thumbnail_path=None,
    chk: CheckpointManager | None = None,
):
    print("\n🧹 Cleaning up pipeline data...")

    intermediates = [bg_image_path, wave_video_path]
    if afterlogo_video_path and afterlogo_video_path != final_video_path:
        intermediates.append(afterlogo_video_path)

    finals = [final_video_path, thumbnail_path] if CLEANUP_AFTER_UPLOAD else []

    for item in intermediates + finals:
        if not item:
            continue
        try:
            if os.path.isdir(item):
                shutil.rmtree(item)
                print(f"  🗑️  Folder: {os.path.basename(item)}")
            elif os.path.exists(item):
                os.remove(item)
                print(f"  🗑️  File:   {os.path.basename(item)}")
        except Exception as e:
            print(f"  ⚠️  Skipped {os.path.basename(str(item))}: {e}")

    if chk:
        chk.delete()

    print("✅ Cleanup complete\n")


# ============================================================
# PIPELINE
# ============================================================

def run_alt_pipeline(
    audio_path: str,
    song_name: str,
    genre: str,
    tags: list,
    description: str,
    scene: str = "",
):
    if not os.path.isfile(audio_path):
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    run_id = os.path.splitext(os.path.basename(audio_path))[0]

    # Fallback request for Ollama when no manual scene is given
    scene_request = f"Song: {song_name}. Genre: {genre}. {description}"
    # No lyrics — feed description so Ollama has mood context
    lrc_substitute = f"[No lyrics available]\n\nSong description: {description}"

    total_steps = 4

    print("\n" + "=" * 60)
    print("  YTAuto Alt Pipeline")
    print(f"  Audio       : {os.path.basename(audio_path)}")
    print(f"  Song        : {song_name} — {genre}")
    print(f"  Checkpoints : {'ON' if CHECKPOINT_ENABLED else 'OFF'}")
    print(f"  Auto-cleanup: {'ON' if CLEANUP_AFTER_UPLOAD else 'OFF'}")
    print("=" * 60 + "\n")

    chk = CheckpointManager(enabled=CHECKPOINT_ENABLED)

    if CHECKPOINT_ENABLED:
        existing_id, _ = chk.find_latest()
        if existing_id == run_id:
            chk.load(run_id)
            print(f"🔄 Resuming pipeline run: {run_id}\n")
        else:
            chk.new(run_id)

    step_num = 0

    # ----------------------------------------------------------
    # STEP 1 — Background image & thumbnail
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("bg_image_created"):
        print(f"▶  Step {step_num}/{total_steps}: Generating background image & thumbnail...")

        if scene:
            print(f"📝 Using provided scene — skipping Ollama.")
        else:
            proc = None
            if not is_ollama_running():
                proc = start_ollama_server()
            else:
                print("⚡ Ollama already running")
            try:
                scene = generate_bg_prompt(lrc_substitute, scene_request)
            finally:
                stop_ollama_server()

        print(f"\n🎬 Scene: {scene}")

        shared_dir = os.path.join(BASE_DIR, "data", "shared")
        os.makedirs(shared_dir, exist_ok=True)
        bg_image_path  = os.path.join(shared_dir, f"{run_id}_bg.png")
        thumbnail_path = os.path.join(shared_dir, f"{run_id}_thumbnail.png")

        print("\n🎨 Generating background + thumbnail via ChatGPT (DALL-E 3)...\n")
        generate_bg_and_thumbnail_images(scene, song_name, bg_image_path, thumbnail_path)

        if not os.path.exists(bg_image_path):
            raise FileNotFoundError(f"ChatGPT did not produce {bg_image_path}")
        if not os.path.exists(thumbnail_path):
            raise FileNotFoundError(f"ChatGPT did not produce {thumbnail_path}")

        print(f"✅ Background image: {bg_image_path}")
        print(f"✅ Thumbnail image : {thumbnail_path}")

        chk.save("bg_image_created", {
            "bg_image_path":  bg_image_path,
            "thumbnail_path": thumbnail_path,
        })
    else:
        d              = chk.get("bg_image_created")
        bg_image_path  = d["bg_image_path"]
        thumbnail_path = d["thumbnail_path"]
        print(f"⏭️  Step {step_num}/{total_steps}: Background image already created — skipping.\n")

    # ----------------------------------------------------------
    # STEP 2 — Waveform visualizer
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("waveform_created"):
        print(f"▶  Step {step_num}/{total_steps}: Generating waveform visualizer...")
        wave_video_path = generate_waveform_video(
            audio_path=audio_path,
            output_path=os.path.join(BASE_DIR, "data", "temp", f"{run_id}_visualiser.mp4"),
            rate=30,
            white_bg=False,
            width=1920,
            height=1080,
            stereo=True,
            bg_image=bg_image_path,
        )
        chk.save("waveform_created", {"wave_video_path": wave_video_path})
    else:
        wave_video_path = chk.get("waveform_created")["wave_video_path"]
        print(f"⏭️  Step {step_num}/{total_steps}: Waveform already created — skipping.\n")

    # ----------------------------------------------------------
    # STEP 3 — Logo overlay
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("logo_overlay_done"):
        print(f"▶  Step {step_num}/{total_steps}: Adding logo overlay...")
        logo_path = os.path.join(BASE_DIR, "assets", "logo.png")
        afterlogo_video_path = create_aura_logo_video(
            wave_video_path,
            logo_path,
            os.path.join(BASE_DIR, "data", "temp", f"{run_id}_visualiser+logo.mp4"),
        )
        chk.save("logo_overlay_done", {"afterlogo_video_path": afterlogo_video_path})
    else:
        afterlogo_video_path = chk.get("logo_overlay_done")["afterlogo_video_path"]
        print(f"⏭️  Step {step_num}/{total_steps}: Logo overlay already done — skipping.\n")

    final_video_path = afterlogo_video_path

    # ----------------------------------------------------------
    # PREVIEW — open video and wait for confirmation
    # ----------------------------------------------------------
    if PREVIEW_BEFORE_UPLOAD and not chk.is_done("uploaded"):
        if not _preview_and_confirm(final_video_path):
            print("\n⛔ Upload cancelled. Pipeline stopped after preview.")
            print("   Run again to resume from the upload step.\n")
            return

    # ----------------------------------------------------------
    # STEP 4 — YouTube upload
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("uploaded"):
        print(f"▶  Step {step_num}/{total_steps}: Uploading to YouTube...")
        tags_str = " ".join(f"#{tag}" for tag in tags)
        description_full = (
            f"{description}\n\n"
            ".\n.\n\n"
            "Dive into the sound of emotion, rhythm, and atmosphere with WaveCraft Music.\n\n"
            "From late-night drives to quiet moments of reflection, every track is crafted "
            "to take you somewhere else.\n\n"
            "Let the music carry you — whether you're chasing memories, creating new ones, "
            "or just vibing in the moment.\n\n"
            "🔔 Subscribe for new music regularly\n"
            f"🎧 Turn up the volume and feel the wave\n{tags_str}"
        )
        video_id = upload_video(
            video_path=final_video_path,
            title=f"{song_name} | {genre} | WaveCraft Music",
            description=description_full,
            tags=tags,
            thumbnail_path=thumbnail_path,
        )
        chk.save("uploaded", {"video_id": video_id})
    else:
        print(f"⏭️  Step {step_num}/{total_steps}: Already uploaded — skipping.\n")

    # ----------------------------------------------------------
    # DONE
    # ----------------------------------------------------------
    chk.complete()
    print("\n✅ Alt pipeline executed successfully")

    _cleanup_run(
        bg_image_path=bg_image_path,
        wave_video_path=wave_video_path,
        afterlogo_video_path=afterlogo_video_path,
        final_video_path=final_video_path,
        thumbnail_path=thumbnail_path,
        chk=chk,
    )


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    inputs = _collect_inputs()
    run_alt_pipeline(**inputs)
