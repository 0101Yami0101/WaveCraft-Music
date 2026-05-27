import os
import shutil

from acestep.generate_music import AceStepGenerator
from visuals.seewav_standalone import generate_waveform_video
from bg_process.bg import generate_bg_image_and_details
from fg_process.logo_overlay import create_aura_logo_video
from upload.upload_vid import upload_video
from acestep.acestep_manager import start_acestep, stop_acestep, is_acestep_running
from checkpoint import CheckpointManager

# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Resume from the last successful step if the pipeline was interrupted.
# Set to False to always run the full pipeline from scratch.
CHECKPOINT_ENABLED = True

# Delete all intermediate/temp files once the video is uploaded.
# Final video and thumbnail are included when True.
# Set to False to keep the final video and thumbnail locally.
CLEANUP_AFTER_UPLOAD = True

ACESTEP_CHECKPOINTS = r"D:\CODE\Python\Projects\AceStep\checkpoints"


# ============================================================
# CLEANUP
# ============================================================

def _cleanup_run(
    audio_path=None,
    bg_image_path=None,
    wave_video_path=None,
    afterlogo_video_path=None,
    final_video_path=None,
    thumbnail_path=None,
    chk: CheckpointManager | None = None,
):
    """Delete intermediate and (optionally) final output files."""
    print("\n🧹 Cleaning up pipeline data...")

    intermediates = [bg_image_path, wave_video_path]
    # Only treat afterlogo as an intermediate if it isn't the final video.
    if afterlogo_video_path and afterlogo_video_path != final_video_path:
        intermediates.append(afterlogo_video_path)

    # AceStep writes audio to a temp subfolder — delete the whole folder
    audio_dir = os.path.dirname(audio_path) if audio_path else None
    gradio_tmp = os.path.join(BASE_DIR, "temp")
    if audio_dir and os.path.isdir(audio_dir) and audio_dir not in (BASE_DIR, gradio_tmp):
        intermediates.append(audio_dir)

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

def init_pipeline():
    request = (
        "Song name and about is 'Alone'. Future Bass + Festival Trap + EDM song. "
        "About 142 BPM, D Major Key, 4/4 time signature, Emotional Melodic Intro, "
        "Energetic Bass drops, Uplifting yet lonely atmosphere, Big festival-style synths. "
        "Nostalgic, emotional, energetic, motivational"
    )

    total_steps = 5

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
            print(f"🔄 Resuming pipeline run: {run_id}\n")

    step_num = 0

    # ----------------------------------------------------------
    # STEP — Audio generation
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("audio_generated"):
        print(f"▶  Step {step_num}/{total_steps}: Generating audio...")
        acestep_proc = None
        try:
            if not is_acestep_running():
                acestep_proc = start_acestep()
            else:
                print("⚡ AceStep already running")

            generator = AceStepGenerator()
            generator.initialize(ACESTEP_CHECKPOINTS)
            result = generator.generate_song(request)
        finally:
            if acestep_proc:
                stop_acestep(acestep_proc)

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
        print(f"⏭️  Step {step_num}/{total_steps}: Audio already generated — skipping.\n")

    # ----------------------------------------------------------
    # STEP — Background image & song details
    # ----------------------------------------------------------
    step_num += 1
    if not chk.is_done("bg_image_created"):
        print(f"▶  Step {step_num}/{total_steps}: Generating background image & song details...")
        bg_result = generate_bg_image_and_details(run_id, lyrics, request)
        bg_image_path = bg_result["bg_image_path"]
        thumbnail_path = bg_result["thumbnail_path"]
        song_name     = bg_result["song_name"]
        description   = bg_result["description"]
        genre         = bg_result["genre"]
        tags          = bg_result["tags"]
        chk.save("bg_image_created", {
            "bg_image_path": bg_image_path,
            "thumbnail_path": thumbnail_path,
            "song_name":     song_name,
            "description":   description,
            "genre":         genre,
            "tags":          tags,
        })
    else:
        d             = chk.get("bg_image_created")
        bg_image_path = d["bg_image_path"]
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
        print(f"⏭️  Step {step_num}/{total_steps}: Background image already created — skipping.\n")

    # ----------------------------------------------------------
    # STEP — Waveform visualizer (over the static bg image)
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
    # STEP — Logo overlay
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
    # STEP — YouTube upload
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
    print("\n✅ Pipeline executed successfully")

    _cleanup_run(
        audio_path=audio_path,
        bg_image_path=bg_image_path,
        wave_video_path=wave_video_path,
        afterlogo_video_path=afterlogo_video_path,
        final_video_path=final_video_path,
        thumbnail_path=thumbnail_path,
        chk=chk,
    )
