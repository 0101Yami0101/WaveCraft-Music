"""
YTAuto pipeline — generate a song, build its video, upload it.

Four checkpointed steps, down from five: the waveform render and the logo
overlay are now one pass. Every backend (music, LLM, images) is selected by
environment variable, so this same file runs on the workstation with local
AceStep and Ollama, or in a container with hosted APIs.
"""
import os
import shutil

from config import BASE_DIR, DATA_DIR, LOGO_PATH, SHARED_DIR, TEMP_DIR, ensure_dirs
from bg_process.bg import generate_bg_image_and_details
from bg_process.video_gen import generate_loop_bg_video
from checkpoint import CheckpointManager
from services.music import generate_song
from upload.upload_vid import upload_video
from visuals.render import generate_music_video

# ============================================================
# CONFIGURATION
# ============================================================

# Resume from the last successful step if the pipeline was interrupted.
# Set to False to always run the full pipeline from scratch.
CHECKPOINT_ENABLED = True

# Delete all intermediate/temp files once the video is uploaded.
# Final video and thumbnail are included when True.
# Set to False to keep the final video and thumbnail locally.
CLEANUP_AFTER_UPLOAD = True

DEFAULT_REQUEST = (
    "Punk Rock song about Dreams."
    "Guitar riff intros and outros. Classic drums. Flute music in middle and flute music ad-libs"
    "Chill but energetic music with upbeat and jolly vibe"
    "Emotional, energetic, motivational, Lively"
)

CHANNEL_BLURB = (
    "Dive into the sound of emotion, rhythm, and atmosphere with WaveCraft Music.\n\n"
    "From late-night drives to quiet moments of reflection, every track is crafted "
    "to take you somewhere else.\n\n"
    "Let the music carry you — whether you're chasing memories, creating new ones, "
    "or just vibing in the moment.\n\n"
    "🔔 Subscribe for new music regularly\n"
    "🎧 Turn up the volume and feel the wave\n"
)


# ============================================================
# CLEANUP
# ============================================================

def _prune_empty_audio_dir(audio_path) -> None:
    """Remove the audio's parent folder if it is now empty and not shared."""
    if not audio_path:
        return

    audio_dir = os.path.abspath(os.path.dirname(audio_path))
    protected = {os.path.abspath(str(p)) for p in (BASE_DIR, DATA_DIR, TEMP_DIR, SHARED_DIR)}
    protected.add(os.path.abspath(os.path.join(str(BASE_DIR), "temp")))

    if audio_dir in protected or not os.path.isdir(audio_dir):
        return

    try:
        if not os.listdir(audio_dir):
            os.rmdir(audio_dir)
            print(f"  Folder: {os.path.basename(audio_dir)}")
    except OSError as e:
        print(f"  Skipped {os.path.basename(audio_dir)}: {e}")


def _cleanup_run(
    audio_path=None,
    bg_image_path=None,
    bg_loop_video_path=None,
    final_video_path=None,
    thumbnail_path=None,
    chk: CheckpointManager | None = None,
):
    """Delete intermediate and (optionally) final output files."""
    print("\nCleaning up pipeline data...")

    intermediates = [bg_image_path, bg_loop_video_path, audio_path]

    finals = [final_video_path, thumbnail_path] if CLEANUP_AFTER_UPLOAD else []

    for item in intermediates + finals:
        if not item:
            continue
        try:
            if os.path.isdir(item):
                shutil.rmtree(item)
                print(f"  Folder: {os.path.basename(item)}")
            elif os.path.exists(item):
                os.remove(item)
                print(f"  File:   {os.path.basename(item)}")
        except Exception as e:
            print(f"  Skipped {os.path.basename(str(item))}: {e}")

    # AceStep drops its audio in a per-run subfolder. Remove that folder only
    # once it is empty and only when it is not a directory the pipeline shares
    # — the previous version rmtree'd the audio file's parent unconditionally,
    # which takes everything else in it too if the audio is not in a folder
    # of its own.
    _prune_empty_audio_dir(audio_path)

    if chk:
        chk.delete()

    print("Cleanup complete\n")


# ============================================================
# PIPELINE
# ============================================================

def init_pipeline(request: str | None = None, custom_lyrics: str | None = None):
    """
    `custom_lyrics`, when given, is used verbatim instead of LLM-written
    lyrics — the rest of the song (caption, bpm, key, artwork) is still
    auto-composed to match `request`'s mood.
    """
    request = request or os.getenv("SONG_REQUEST")
    brief_roll = None
    if not request:
        from services import song_brief
        try:
            request, brief_roll = song_brief.make_brief()
            song_brief.remember(brief_roll, request)
        except Exception as exc:
            print(f"Could not roll a song brief ({exc}); using DEFAULT_REQUEST.")
            request = DEFAULT_REQUEST

    from services import lyric_writer
    request, custom_lyrics = lyric_writer.prepare(request, custom_lyrics, brief_roll)
    total_steps = 4

    ensure_dirs()

    print("=" * 60)
    print("  YTAuto Pipeline")
    print(f"  Checkpoints : {'ON' if CHECKPOINT_ENABLED else 'OFF'}")
    print(f"  Auto-cleanup: {'ON' if CLEANUP_AFTER_UPLOAD else 'OFF'}")
    print("=" * 60 + "\n")

    chk = CheckpointManager(enabled=CHECKPOINT_ENABLED)

    # ----------------------------------------------------------
    # RESUME: find existing incomplete run
    # ----------------------------------------------------------
    run_id = None
    if CHECKPOINT_ENABLED:
        run_id, _ = chk.find_latest()
        if run_id:
            chk.load(run_id)
            print(f"Resuming pipeline run: {run_id}\n")

    step_num = 0

    # ----------------------------------------------------------
    # STEP — Audio generation
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("audio_generated"):
        print(f"Step {step_num}/{total_steps}: Generating audio...")
        result = generate_song(request, lyrics=custom_lyrics)

        audio_path = result["audio_path"]
        lyrics = result["lyrics"]
        run_id = os.path.splitext(os.path.basename(audio_path))[0]

        chk.new(run_id)
        chk.save("audio_generated", {
            "audio_path": audio_path,
            "lyrics": lyrics,
        })
    else:
        d = chk.get("audio_generated")
        audio_path = d["audio_path"]
        lyrics = d["lyrics"]
        print(f"Step {step_num}/{total_steps}: Audio already generated — skipping.\n")

    # ----------------------------------------------------------
    # STEP — Background artwork, thumbnail & song details
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("bg_image_created"):
        print(f"Step {step_num}/{total_steps}: Generating artwork & song details...")
        bg_result = generate_bg_image_and_details(run_id, lyrics, request)
        bg_image_path = bg_result["bg_image_path"]
        bg_loop_video_path = bg_result["bg_loop_video_path"]
        thumbnail_path = bg_result["thumbnail_path"]
        song_name     = bg_result["song_name"]
        description   = bg_result["description"]
        genre         = bg_result["genre"]
        tags          = bg_result["tags"]
        chk.save("bg_image_created", {
            "bg_image_path": bg_image_path,
            "bg_loop_video_path": bg_loop_video_path,
            "thumbnail_path": thumbnail_path,
            "song_name":     song_name,
            "description":   description,
            "genre":         genre,
            "tags":          tags,
        })
    else:
        d             = chk.get("bg_image_created")
        bg_image_path = d["bg_image_path"]
        bg_loop_video_path = d.get("bg_loop_video_path")
        if not bg_loop_video_path or not os.path.exists(bg_loop_video_path):
            print("Rebuilding loop background clip from existing bg image...")
            bg_loop_video_path = generate_loop_bg_video(
                image_path=bg_image_path,
                run_id=run_id,
                output_dir=str(TEMP_DIR),
            )
        thumbnail_path = d.get("thumbnail_path")
        if not thumbnail_path:
            raise RuntimeError(
                "Checkpoint is from an older pipeline run and has no "
                "thumbnail_path. Please restart from bg_image_created step."
            )
        song_name     = d["song_name"]
        description   = d["description"]
        genre         = d["genre"]
        tags          = d["tags"]
        print(f"Step {step_num}/{total_steps}: Artwork already created — skipping.\n")

    # ----------------------------------------------------------
    # STEP — Video render (vignette + logo auras, single encode)
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("video_rendered"):
        print(f"Step {step_num}/{total_steps}: Rendering video...")
        final_video_path = generate_music_video(
            audio_path=audio_path,
            output_path=str(TEMP_DIR / f"{run_id}_final.mp4"),
            bg_image=bg_image_path,
            bg_video=bg_loop_video_path,
            logo_path=str(LOGO_PATH) if LOGO_PATH.exists() else None,
            rate=30,
        )
        chk.save("video_rendered", {"final_video_path": final_video_path})
    else:
        final_video_path = chk.get("video_rendered")["final_video_path"]
        print(f"Step {step_num}/{total_steps}: Video already rendered — skipping.\n")

    # ----------------------------------------------------------
    # STEP — YouTube upload
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("uploaded"):
        print(f"Step {step_num}/{total_steps}: Uploading to YouTube...")
        tags_str = " ".join(f"#{tag}" for tag in tags)
        description_full = (
            f"{description}\n\n"
            ".\n.\n\n"
            f"{CHANNEL_BLURB}{tags_str}"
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
        video_id = chk.get("uploaded")["video_id"]
        print(f"Step {step_num}/{total_steps}: Already uploaded — skipping.\n")

    # ----------------------------------------------------------
    # DONE
    # ----------------------------------------------------------
    chk.complete()
    print("\nPipeline executed successfully")

    _cleanup_run(
        audio_path=audio_path,
        bg_image_path=bg_image_path,
        bg_loop_video_path=bg_loop_video_path,
        final_video_path=final_video_path,
        thumbnail_path=thumbnail_path,
        chk=chk,
    )

    return video_id
