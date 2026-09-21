"""
Modal deployment — runs the whole pipeline on a schedule, off your machine.

Why Modal: the Starter plan carries $30 of compute credit that resets
monthly with no card on file, and it allows GPUs and 5 deployed crons. One
run a day costs roughly $0.20, so a daily upload sits inside the free
credit with several times the headroom for retries.

    pip install modal && modal setup
    modal secret create ytauto \
        GEMINI_API_KEY=... TOGETHER_API_KEY=... \
        YOUTUBE_TOKEN_JSON='{...}'          # from: python -m upload.upload_vid --auth
    modal run modal_app.py                  # one run, right now
    modal deploy modal_app.py               # arm the daily cron

The pipeline is a hybrid, because one step cannot run in the cloud: the
ChatGPT artwork flow needs a residential IP and a logged-in browser profile,
and Cloudflare blocks datacenter IPs. So the cloud does everything else and
hands that one step to the workstation:

    1. generate_daily_song   (Modal, cron)  song + scene description
                                            -> status: awaiting_art
    2. local_art.py          (workstation)  ChatGPT makes bg + thumbnail
                                            -> status: ready
    3. publish_pass          (Modal, cron)  render video, upload to YouTube
                                            -> status: published

Songs queue up in /data/songs/<run_id>/, so you can do artwork for ten songs
in one sitting and they will still release at YTAUTO_DAILY_UPLOAD_LIMIT per
day (default 1). Music generation pauses once YTAUTO_MAX_AWAITING_ART songs
are waiting, so the volume cannot fill while you are away.

Functions:

    generate_music     GPU. Your own AceStep server (its REST API, not the
                       Gradio UI — see the note above gpu_image).
    generate_daily_song CPU, cron. Stage 1 above.
    publish_pass       CPU, cron. Stage 3 above.
    api_songs          Web. The workstation's queue of songs needing art.
    api_upload_art     Web. Where the workstation posts the two images back.
    telegram_webhook   Web. Text the bot a prompt (and optionally lyrics)
                       for the next song, used once then discarded.

Manual control:

    modal run modal_app.py                       # make one song now
    modal run modal_app.py --action publish      # release what is ready
    python local_art.py                          # workstation artwork step

One-time setup after `modal deploy` — the deploy output prints each web
function's URL:

    curl "https://api.telegram.org/bot<TOKEN>/setWebhook?url=<webhook URL>"
    # then message the bot; the first sender becomes its owner
    # and put the shared URL prefix in .env as YTAUTO_API_BASE
"""
import os
import re

import modal
from fastapi import Header

APP_NAME = "ytauto"

# Everything the pipeline needs at runtime. Note what is absent: no
# moviepy (the render is pure ffmpeg now), no selenium or
# undetected-chromedriver (no browser to drive), no ollama.
_RUNTIME_DEPS = [
    "numpy>=2.0",
    "pillow>=11.0",
    "scipy>=1.14",
    "tqdm>=4.67",
    "requests>=2.32",
    "python-dotenv>=1.0",
    "google-api-python-client>=2.190",
    "google-auth>=2.40",
    "google-auth-oauthlib>=1.3",
    "fastapi>=0.115",  # only for the telegram_webhook endpoint
]

# Only the local AceStep path needs psutil, for acestep_manager.py's
# subprocess lifecycle handling. Talking to AceStep itself is plain HTTP
# (requests, already in _RUNTIME_DEPS) against its REST API — no
# gradio_client, since that API is not the Gradio UI.
_MUSIC_DEPS = ["psutil>=6.0"]

_PROJECT_FILES = [
    "config.py",
    "checkpoint.py",
    "pipeline.py",
    "main.py",
]
_PROJECT_DIRS = [
    "services",
    "bg_process",
    "visuals",
    "fg_process",
    "upload",
    "acestep",
    "assets",
]

_ANTON_URL = "https://github.com/google/fonts/raw/main/ofl/anton/Anton-Regular.ttf"


def _system_image() -> modal.Image:
    """
    Debian + ffmpeg + a display font for the thumbnail.

    Anton is fetched because it is what a YouTube thumbnail title actually
    wants; fonts-dejavu-core is installed as the fallback the compositor
    looks for if the download ever fails.

    Deliberately does NOT add local project files — Modal requires
    `add_local_*` calls to be the last thing in an image's build chain, so
    any image that needs more `apt`/`pip`/`run_commands` layers on top (the
    GPU image adding AceStep) must get them here, before files are attached.
    """
    return (
        modal.Image.debian_slim(python_version="3.12")
        .apt_install("ffmpeg", "fonts-dejavu-core", "curl")
        .pip_install(*_RUNTIME_DEPS)
        .run_commands(
            "mkdir -p /root/assets/fonts",
            f"curl -fsSL -o /root/assets/fonts/Anton-Regular.ttf {_ANTON_URL} || true",
        )
        .env({
            "YTAUTO_DATA_DIR": "/data",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        })
    )


def _with_project_files(image: modal.Image) -> modal.Image:
    """Attach the local project as the final layer of an image build."""
    for path in _PROJECT_DIRS:
        image = image.add_local_dir(path, f"/root/{path}", ignore=["chrome_profile", "__pycache__"])
    for path in _PROJECT_FILES:
        image = image.add_local_file(path, f"/root/{path}")
    return image


cpu_image = _with_project_files(_system_image())

# The GPU image installs the real AceStep application.
#
# AceStep is NOT a pip-installable library — it is a standalone app, run the
# same way your workstation runs it: `git clone` + `uv sync` (which builds
# its own isolated venv with the CUDA build of torch). The subprocess it
# starts is `uv run acestep-api` — the dedicated REST API server, NOT
# `uv run acestep` (the Gradio UI). The Gradio app's endpoints are
# auto-numbered internals (/lambda_N) meant for its own browser UI, and they
# renumber on any UI change; the REST API is what AceStep ships specifically
# for programmatic use, with a documented, versioned request schema.
#
# `uv sync` is baked in at image-build time (this layer), not run per
# invocation, so the ~multi-GB torch/diffusers/gradio install happens once
# and every cron run after that starts from the cached image.
ACESTEP_REPO = "https://github.com/ACE-Step/ACE-Step-1.5.git"
ACESTEP_CONTAINER_DIR = "/root/AceStep"

# Pinned, not "main": acestep/generate_music.py posts a GenerateMusicRequest
# JSON body to /release_task, a real but actively-developed schema — a
# renamed or removed field on main would break it the same way an earlier
# version of this file already broke against a Gradio-internals approach
# (see git history). This is the exact commit the workstation's own AceStep
# checkout is on (verified via `git log -1` in
# D:\CODE\Python\Projects\AceStep), so the API this container calls is
# identical to the one generate_music.py was written against. Only advance
# this after re-checking GenerateMusicRequest's fields
# (acestep/api/http/release_task_models.py) against the new commit.
ACESTEP_GIT_REF_DEFAULT = "eccbcffaa686d3cc9ddda37fd5a82bd3c579123d"

gpu_image = _with_project_files(
    _system_image()
    .apt_install("git")
    .pip_install(*_MUSIC_DEPS)
    .pip_install("uv")
    .run_commands(
        f"git clone {ACESTEP_REPO} {ACESTEP_CONTAINER_DIR}",
        f"cd {ACESTEP_CONTAINER_DIR} && git checkout {os.getenv('ACESTEP_GIT_REF', ACESTEP_GIT_REF_DEFAULT)}",
        f"cd {ACESTEP_CONTAINER_DIR} && uv sync",
    )
    .env({
        "ACESTEP_DIR": ACESTEP_CONTAINER_DIR,
        "ACESTEP_START_CMD": "uv run acestep-api --host 127.0.0.1 --port 7860",
        "ACESTEP_URL": "http://127.0.0.1:7860",
        # acestep-api's own startup model selection (see
        # acestep/api/startup_model_init.py) — matches the workstation's
        # own .env (ACESTEP_CONFIG_PATH/LM_MODEL_PATH replace what used to
        # be ACESTEP_INIT_MODEL/LM_MODEL under the old Gradio-call scheme).
        "ACESTEP_CONFIG_PATH": "acestep-v15-turbo",
        "ACESTEP_LM_MODEL_PATH": "acestep-5Hz-lm-1.7B",
        "ACESTEP_INIT_LLM": "true",
        "ACESTEP_DEVICE": "cuda",
        "ACESTEP_DOWNLOAD_SOURCE": "huggingface",
        # Keep the Hub cache on ephemeral container disk, NOT the Volume.
        # snapshot_download writes checkpoints straight into checkpoint_dir
        # with local_dir_use_symlinks=False (verified in AceStep's own
        # model_download.py), so HF_HOME barely matters for the checkpoints
        # themselves — this just keeps any incidental cache use off the
        # 10 GB free Volume tier.
        "HF_HOME": "/tmp/hf",
        "HF_HUB_ENABLE_HF_TRANSFER": "1",
    })
)

app = modal.App(APP_NAME)
volume = modal.Volume.from_name(f"{APP_NAME}-data", create_if_missing=True)
secrets = [modal.Secret.from_name(APP_NAME)]

MUSIC_GPU = os.getenv("YTAUTO_MUSIC_GPU", "L4")
CRON_SCHEDULE = os.getenv("YTAUTO_CRON", "0 3 * * *")   # 03:00 UTC daily

# checkpoint_dir is hardcoded throughout AceStep's own source as
# "<its repo root>/checkpoints" — there is no env var anywhere in the app
# that redirects it (confirmed by grepping every ensure_model_downloaded /
# checkpoint_dir call site in the AceStep-1.5 codebase). Without this
# symlink, the ~9.5 GB checkpoint download would land on the container's
# ephemeral disk and repeat on every single cron run instead of being
# reused from the persistent Volume.
VOLUME_CHECKPOINTS_DIR = "/data/acestep/checkpoints"


def _link_checkpoints_to_volume() -> None:
    from pathlib import Path

    volume_dir = Path(VOLUME_CHECKPOINTS_DIR)
    volume_dir.mkdir(parents=True, exist_ok=True)

    repo_checkpoints = Path(ACESTEP_CONTAINER_DIR) / "checkpoints"
    if repo_checkpoints.is_symlink():
        return  # already linked, from this same warm container
    if repo_checkpoints.exists():
        raise RuntimeError(
            f"{repo_checkpoints} already exists and is not the expected "
            f"symlink to the volume — refusing to silently overwrite it."
        )
    repo_checkpoints.symlink_to(volume_dir, target_is_directory=True)
    print(f"Linked {repo_checkpoints} -> {volume_dir}")


# ============================================================
# MUSIC (GPU)
# ============================================================

@app.function(
    image=gpu_image,
    gpu=MUSIC_GPU,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=2700,
)
def generate_music(request: str, lyrics: str | None = None) -> dict:
    """
    Generate the song on a GPU and leave the audio on the shared volume.

    Only used when MUSIC_BACKEND=local. The first invocation downloads the
    AceStep checkpoints into /data, which takes a while; every run after
    that reads them straight off the volume.
    """
    import shutil
    from pathlib import Path

    _link_checkpoints_to_volume()

    os.environ["MUSIC_BACKEND"] = "local"
    from services.music import generate_song

    result = generate_song(request, lyrics=lyrics)

    # Move the audio somewhere the CPU function will find it after commit.
    audio_src = Path(result["audio_path"])
    audio_dst = Path("/data/handoff") / audio_src.name
    audio_dst.parent.mkdir(parents=True, exist_ok=True)
    if audio_src.resolve() != audio_dst.resolve():
        shutil.copy2(audio_src, audio_dst)

    volume.commit()
    return {"audio_path": str(audio_dst), "lyrics": result["lyrics"]}


# ============================================================
# PIPELINE (CPU)
# ============================================================

PENDING_REQUEST_PATH = "/data/telegram/pending_request.json"


def _take_pending_telegram_request() -> tuple[str | None, str | None]:
    """
    Pop the Telegram-queued (request, lyrics) pair, if any — used once, then
    deleted, so an unattended second run on a day nobody texts the bot falls
    straight through to SONG_REQUEST / DEFAULT_REQUEST as before.
    """
    import json
    from pathlib import Path

    path = Path(PENDING_REQUEST_PATH)
    if not path.exists():
        return None, None
    try:
        pending = json.loads(path.read_text(encoding="utf-8"))
        print(f"Using Telegram-queued request: {str(pending.get('request'))[:100]!r}")
        return pending.get("request"), pending.get("lyrics")
    finally:
        path.unlink(missing_ok=True)
        volume.commit()


# Read inside the functions, not here: these come from the Modal secret and
# are meant to be changeable by updating the secret alone. Only the cron
# expressions below have to be module-level, since those are baked in at
# deploy time.
DAILY_LIMIT_OVERRIDE_PATH = "/data/telegram/daily_limit_override.json"
BACKLOG_CAP_OVERRIDE_PATH = "/data/telegram/backlog_cap_override.json"


def _read_int_override(path: str, env_var: str, env_default: str) -> int:
    """
    Shared by the daily-upload-limit and backlog-cap knobs: a Volume file
    written by a Telegram command wins over the env var, so both can be
    tuned from a phone without a workstation redeploy. Missing or corrupt
    falls straight through to the env var.
    """
    import json
    from pathlib import Path

    p = Path(path)
    if p.is_file():
        try:
            return int(json.loads(p.read_text(encoding="utf-8"))["value"])
        except (json.JSONDecodeError, KeyError, ValueError, OSError):
            pass
    return int(os.environ.get(env_var, env_default))


def _write_int_override(path: str, value: int | None) -> None:
    """value=None clears the override, reverting to the env var."""
    import json
    from pathlib import Path

    p = Path(path)
    if value is None:
        p.unlink(missing_ok=True)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"value": value}), encoding="utf-8")
    volume.commit()


def _max_awaiting_art() -> int:
    return _read_int_override(BACKLOG_CAP_OVERRIDE_PATH, "YTAUTO_MAX_AWAITING_ART", "30")


def _daily_upload_limit() -> int:
    return _read_int_override(DAILY_LIMIT_OVERRIDE_PATH, "YTAUTO_DAILY_UPLOAD_LIMIT", "1")

SONG_CRON = os.getenv("YTAUTO_SONG_CRON", "0 3 * * *")       # make a song
PUBLISH_CRON = os.getenv("YTAUTO_PUBLISH_CRON", "0 15 * * *")  # release a video


def _generate_daily_song_impl(request: str | None, lyrics: str | None) -> dict | None:
    """
    Stage 1 of the hybrid pipeline: make one song and park it awaiting art.

    Produces the audio plus everything the workstation needs to drive the
    ChatGPT artwork flow (the scene description and the title), so that step
    never needs the lyrics or an LLM of its own. Shared by the cron and the
    Telegram-triggered on-demand path.
    """
    from bg_process.bg import generate_scene_and_details
    from pipeline import DEFAULT_REQUEST
    from services import songstore

    volume.reload()

    backlog = songstore.list_songs(songstore.STATUS_AWAITING_ART)
    cap = _max_awaiting_art()
    if len(backlog) >= cap:
        print(
            f"{len(backlog)} songs already awaiting art (cap {cap}) — "
            f"skipping generation so the volume does not fill up."
        )
        return None

    if request is None:
        request, lyrics = _take_pending_telegram_request()
    request = request or os.getenv("SONG_REQUEST") or DEFAULT_REQUEST

    print("Generating audio...")
    produced = generate_music.remote(request, lyrics)
    volume.reload()

    from pathlib import Path
    audio_bytes = Path(produced["audio_path"]).read_bytes()
    song_lyrics = produced["lyrics"]

    print("Writing scene description and song details...")
    text = generate_scene_and_details(song_lyrics, request)

    run_id = songstore.create_song(
        request=request,
        lyrics=song_lyrics,
        audio_bytes=audio_bytes,
        **text,
    )
    Path(produced["audio_path"]).unlink(missing_ok=True)
    volume.commit()

    print(f"Song {run_id} ready for artwork: {text['song_name']} ({text['genre']})")
    return {"run_id": run_id, "song_name": text["song_name"], "genre": text["genre"]}


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=4096,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=5400,
    schedule=modal.Cron(SONG_CRON),
)
def generate_daily_song(request: str | None = None, lyrics: str | None = None) -> str | None:
    result = _generate_daily_song_impl(request, lyrics)
    return result["run_id"] if result else None


@app.function(
    image=gpu_image,
    gpu=os.getenv("YTAUTO_LMTEST_GPU", MUSIC_GPU),
    volumes={"/data": volume},
    secrets=secrets,
    timeout=7200,
    memory=32768,
)
def lm_ab_test(request: str, lm_models: list | None = None) -> dict:
    """
    Render the same song with different 5Hz LM checkpoints, to hear what the
    bigger one actually buys.

    On acestep-v15-turbo the diffusion knobs are inert (it is distilled for
    8 steps and has no CFG), so the LM that writes the composition is the
    only real quality lever — which makes it worth measuring rather than
    guessing. The caption, lyrics, bpm, key and duration are generated once
    and reused for every model: otherwise this would compare two different
    songs rather than two LMs.

    The 4B needs ~8.4 GB of weights on top of the DiT. AceStep handles that
    itself on a 24 GB card by auto-enabling CPU offload (and would silently
    downgrade to the 1.7B below 20 GB), so the extra host memory here is not
    optional. Set YTAUTO_LMTEST_GPU to try a larger card without offload.
    """
    import shutil
    from pathlib import Path

    from acestep.acestep_manager import start_acestep, stop_acestep
    from acestep.generate_music import AceStepGenerator
    from services.audio import tidy_generated_audio

    _link_checkpoints_to_volume()
    volume.reload()

    lm_models = lm_models or ["acestep-5Hz-lm-1.7B", "acestep-5Hz-lm-4B"]
    os.environ["MUSIC_BACKEND"] = "local"

    print("Composing one shared metadata set for every model...")
    metadata = AceStepGenerator().generate_metadata(request)

    results = {}
    for lm in lm_models:
        print(f"\n{'=' * 60}\n=== {lm} ===\n{'=' * 60}")
        os.environ["ACESTEP_LM_MODEL_PATH"] = lm
        proc = None
        try:
            proc = start_acestep()
            generator = AceStepGenerator()
            generator.initialize()
            produced = generator.generate_audio(dict(metadata))

            dst = Path("/data/handoff") / f"lmtest-{lm}.mp3"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(produced["audio_path"], dst)
            trim = tidy_generated_audio(dst)

            results[lm] = {"path": str(dst), "trim": trim}
            print(f"{lm} -> {dst} ({trim.get('reason')})")
        except Exception as exc:
            print(f"{lm} FAILED: {exc}")
            results[lm] = {"error": str(exc)}
        finally:
            if proc:
                stop_acestep(proc)

    volume.commit()
    return {
        "caption": metadata["caption"],
        "bpm": metadata["bpm"],
        "key": metadata["key"],
        "canvas_seconds": metadata["duration"],
        "lyrics": metadata["lyrics"],
        "results": results,
    }


LM_BENCH_BRIEFS = [
    "A driving synthwave instrumental about racing through a neon city at night",
    "A tender acoustic ballad about missing someone who moved away, soft female vocals",
    "An aggressive drum and bass track with heavy sub-bass and chopped vocal samples",
]


@app.function(
    image=gpu_image,
    gpu=os.getenv("YTAUTO_LMTEST_GPU", MUSIC_GPU),
    volumes={"/data": volume},
    secrets=secrets,
    timeout=10800,
    memory=32768,
)
def lm_benchmark(briefs: list | None = None, lm_models: list | None = None, keep_audio: bool = False) -> dict:
    """
    Measure both LM checkpoints across several briefs and return the numbers.

    A single pair on one prompt is not evidence — AceStep uses a random seed
    per run, so two renders of the same brief differ anyway. This composes
    each brief's caption/lyrics/bpm/key ONCE, then renders every brief with
    every model, so the only variable across a column is the LM.

    The server is started once per model and reused across briefs, rather
    than restarted per render: loading the 4B is the expensive part, and
    doing it per brief would dominate the runtime.

    Audio is analysed in place and discarded unless keep_audio — the point
    is the measurements, and renders would otherwise pile up on the volume.
    """
    import shutil
    from pathlib import Path

    from acestep.acestep_manager import start_acestep, stop_acestep
    from acestep.generate_music import AceStepGenerator
    from services.audio import analyze, tidy_generated_audio

    _link_checkpoints_to_volume()
    volume.reload()

    briefs = briefs or LM_BENCH_BRIEFS
    lm_models = lm_models or ["acestep-5Hz-lm-1.7B", "acestep-5Hz-lm-4B"]
    os.environ["MUSIC_BACKEND"] = "local"

    print(f"Composing metadata for {len(briefs)} brief(s) — shared by every model...")
    shared = []
    for brief in briefs:
        meta = AceStepGenerator().generate_metadata(brief)
        shared.append({"brief": brief, "metadata": meta})
        print(f"  {brief[:60]}... -> bpm={meta['bpm']} key={meta['key']} canvas={meta['duration']:.0f}s")

    results = {lm: [] for lm in lm_models}
    for lm in lm_models:
        print(f"\n{'=' * 70}\n=== {lm} ===\n{'=' * 70}")
        os.environ["ACESTEP_LM_MODEL_PATH"] = lm
        proc = None
        try:
            proc = start_acestep()
            generator = AceStepGenerator()
            generator.initialize()

            for i, item in enumerate(shared, 1):
                print(f"\n[{i}/{len(shared)}] {item['brief'][:60]}...")
                try:
                    produced = generator.generate_audio(dict(item["metadata"]))
                    dst = Path("/data/handoff") / f"bench-{lm}-{i}.mp3"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(produced["audio_path"], dst)

                    raw = analyze(dst)
                    tidy_generated_audio(dst)
                    trimmed = analyze(dst)

                    results[lm].append({
                        "brief": item["brief"],
                        "canvas": item["metadata"]["duration"],
                        "raw": raw,
                        "trimmed": trimmed,
                    })
                    print(f"    {raw['duration']:.0f}s raw -> {trimmed['duration']:.0f}s trimmed, "
                          f"tail={raw['tail_silence']:.1f}s gaps={raw['mid_gaps']} "
                          f"LUFS={raw['lufs']} LRA={raw['lra']}")
                    if not keep_audio:
                        dst.unlink(missing_ok=True)
                except Exception as exc:
                    print(f"    FAILED: {exc}")
                    results[lm].append({"brief": item["brief"], "error": str(exc)})
        except Exception as exc:
            print(f"{lm} could not start: {exc}")
            results[lm].append({"error": str(exc)})
        finally:
            if proc:
                stop_acestep(proc)

    volume.commit()
    return {"briefs": briefs, "results": results}


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=4096,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=5400,
)
def song_on_demand(chat_id: int, request: str | None = None, lyrics: str | None = None) -> None:
    """Same as generate_daily_song, but for the /song Telegram command — notifies when done."""
    try:
        result = _generate_daily_song_impl(request, lyrics)
    except Exception as exc:
        _telegram_send(chat_id, f"Song generation failed: {exc}")
        raise

    if result is None:
        _telegram_send(chat_id, "Skipped — the artwork backlog is already at its cap. Clear some with /queue first.")
    else:
        _telegram_send(
            chat_id,
            f"🎵 \"{result['song_name']}\" ({result['genre']}) is ready for artwork.\n"
            f"Send /listen to preview it, or head to the PC to run local_art.py.",
        )


def _publish_pass_impl(limit: int | None) -> list:
    """
    Stage 3: turn songs that have artwork into uploaded videos.

    Releases at most YTAUTO_DAILY_UPLOAD_LIMIT per run, oldest first, so a batch of
    artwork done in one sitting drip-feeds to the channel instead of landing
    all at once. Anything left over simply waits for the next pass. Shared
    by the cron and the Telegram-triggered on-demand path.
    """
    from pathlib import Path

    from bg_process.video_gen import generate_loop_bg_video
    from config import LOGO_PATH, TEMP_DIR, ensure_dirs
    from pipeline import CHANNEL_BLURB
    from services import songstore
    from upload.upload_vid import upload_video
    from visuals.render import generate_music_video

    volume.reload()
    ensure_dirs()

    limit = _daily_upload_limit() if limit is None else limit
    ready = songstore.list_songs(songstore.STATUS_READY)
    if not ready:
        print("Nothing ready to publish — waiting on artwork from the workstation.")
        return []

    batch = ready[:limit]
    print(f"{len(ready)} ready, publishing {len(batch)} (limit {limit})")

    published = []
    for meta in batch:
        run_id = meta["run_id"]
        d = songstore.song_dir(run_id)
        print(f"\n=== Publishing {run_id}: {meta['song_name']} ===")

        bg_loop = generate_loop_bg_video(
            image_path=str(d / songstore.BG_NAME),
            run_id=run_id,
            output_dir=str(TEMP_DIR),
        )
        video_path = generate_music_video(
            audio_path=str(d / songstore.AUDIO_NAME),
            output_path=str(TEMP_DIR / f"{run_id}_final.mp4"),
            bg_image=str(d / songstore.BG_NAME),
            bg_video=bg_loop,
            logo_path=str(LOGO_PATH) if LOGO_PATH.exists() else None,
        )

        tags_str = " ".join(f"#{t}" for t in meta["tags"])
        video_id = upload_video(
            video_path=video_path,
            title=f"{meta['song_name']} | {meta['genre']} | WaveCraft Music",
            description=(
                f"{meta['description']}\n\n.\n.\n\n{CHANNEL_BLURB}{tags_str}"
            ),
            tags=meta["tags"],
            thumbnail_path=str(d / songstore.THUMB_NAME),
        )

        songstore.mark_published(run_id, video_id)
        for scrap in (video_path, bg_loop):
            Path(scrap).unlink(missing_ok=True)
        volume.commit()

        published.append({"run_id": run_id, "video_id": video_id})
        print(f"Published: https://youtu.be/{video_id}")

    remaining = len(ready) - len(batch)
    if remaining:
        print(f"{remaining} still pooled for the next pass.")
    return published


@app.function(
    image=cpu_image,
    cpu=4.0,
    memory=8192,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=5400,
    schedule=modal.Cron(PUBLISH_CRON),
)
def publish_pass(limit: int | None = None) -> list:
    return _publish_pass_impl(limit)


@app.function(
    image=cpu_image,
    cpu=4.0,
    memory=8192,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=5400,
)
def publish_on_demand(chat_id: int, limit: int | None = None) -> None:
    """Same as publish_pass, but for the /publish Telegram command — notifies when done."""
    try:
        results = _publish_pass_impl(limit)
    except Exception as exc:
        _telegram_send(chat_id, f"Publish failed: {exc}")
        raise

    if not results:
        _telegram_send(chat_id, "Nothing was ready to publish.")
    else:
        links = "\n".join(f"https://youtu.be/{r['video_id']}" for r in results)
        _telegram_send(chat_id, f"Published {len(results)} video(s):\n{links}")


# ============================================================
# TELEGRAM (custom prompts/lyrics for the next run)
# ============================================================

TELEGRAM_OWNER_PATH = "/data/telegram/owner_id.json"
_LYRICS_MARKER = re.compile(r"(?im)^\s*lyrics\s*:\s*$")


def _telegram_send(chat_id: int, text: str) -> None:
    import requests

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10,
        )
    except Exception as exc:
        print(f"Telegram send failed: {exc}")


def _telegram_send_audio(chat_id: int, path, title: str) -> None:
    import requests

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return
    try:
        with open(path, "rb") as fh:
            requests.post(
                f"https://api.telegram.org/bot{token}/sendAudio",
                data={"chat_id": chat_id, "title": title},
                files={"audio": (f"{title}.mp3", fh, "audio/mpeg")},
                timeout=120,
            )
    except Exception as exc:
        print(f"Telegram audio send failed: {exc}")
        _telegram_send(chat_id, f"Could not send audio for \"{title}\": {exc}")


def _parse_telegram_text(text: str) -> dict:
    """
    Split "<song idea>\\nLYRICS:\\n<verses>" into {"request", "lyrics"}.
    A message with no LYRICS: line is the request alone.
    """
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if _LYRICS_MARKER.match(line):
            return {
                "request": "\n".join(lines[:i]).strip() or None,
                "lyrics": "\n".join(lines[i + 1:]).strip() or None,
            }
    return {"request": text.strip() or None, "lyrics": None}


def _command_and_rest(text: str) -> tuple[str, str]:
    """"/song lofi about rain" -> ("song", "lofi about rain"); "" for plain text."""
    text = text.strip()
    if not text.startswith("/"):
        return "", text
    head, _, rest = text.partition(" ")
    cmd = head[1:].split("@")[0].lower()  # strip leading "/" and any "@botname"
    return cmd, rest.strip()


_HELP_TEXT = """Commands:

/queue — list songs awaiting artwork or ready to publish, numbered
/listen <n> — send that song's audio so you can preview it
/song [idea] — generate a new song right now (optionally with a fresh brief; add a "LYRICS:" line for your own verses). Uses your last-queued idea if you leave it blank.
/publish [n] — publish now instead of waiting for the evening cron; n overrides how many get released
/limit <n>, /limit reset — change (or reset) how many videos get published per day
/cap <n>, /cap reset — change (or reset) the artwork-backlog cap that pauses new songs

/lmtest — send the LM comparison renders sitting on the volume, so you can A/B them by ear

Cleanup:
/delete <n> — permanently remove that queued song (audio + artwork + record) — see /queue for numbers
/pending — show the creative brief queued for the next scheduled song, if any
/cancel — clear that queued brief, falling back to the default

/help — this message

Plain text with no leading "/" queues a creative brief for the next scheduled song, same as /song but without running it immediately."""


def _queue_summary_text() -> str:
    import time as _time

    from services import songstore

    awaiting = songstore.list_songs(songstore.STATUS_AWAITING_ART)
    ready = songstore.list_songs(songstore.STATUS_READY)
    published = songstore.list_songs(songstore.STATUS_PUBLISHED)

    lines = []
    if not awaiting and not ready:
        lines.append("Queue is empty — nothing awaiting artwork or ready to publish.")
    else:
        if awaiting:
            lines.append(f"🎼 Awaiting artwork ({len(awaiting)}):")
            for i, s in enumerate(awaiting, 1):
                age_h = (_time.time() - s.get("created_at", _time.time())) / 3600
                lines.append(f"  {i}. {s['song_name']} — {s['genre']} ({age_h:.0f}h old)")
        if ready:
            offset = len(awaiting)
            lines.append(f"\n🎨 Ready to publish ({len(ready)}):")
            for i, s in enumerate(ready, 1):
                stamp = s.get("art_attached_at", s.get("created_at", _time.time()))
                age_h = (_time.time() - stamp) / 3600
                lines.append(f"  {offset + i}. {s['song_name']} — {s['genre']} ({age_h:.0f}h since art)")

    lines.append(f"\n✅ Published total: {len(published)}")
    lines.append(f"Daily upload limit: {_daily_upload_limit()} | Artwork backlog cap: {_max_awaiting_art()}")
    if awaiting or ready:
        lines.append("\nUse /listen <number> to preview a song before its artwork is done.")
    return "\n".join(lines)


def _nth_active_song(idx: int) -> dict | None:
    """The song /listen <idx> refers to — same numbering as /queue: awaiting_art then ready."""
    from services import songstore

    combined = songstore.list_songs(songstore.STATUS_AWAITING_ART) + songstore.list_songs(songstore.STATUS_READY)
    if 1 <= idx <= len(combined):
        return combined[idx - 1]
    return None


@app.function(image=cpu_image, volumes={"/data": volume}, secrets=secrets)
@modal.fastapi_endpoint(method="POST")
def telegram_webhook(update: dict):
    """
    Receives Telegram's message webhook. The first person to message this
    bot becomes its permanent owner (stored on the Volume) — reasonable for
    a personal bot whose username nobody else knows, and it means there is
    no token/ID to configure by hand. Message the bot right after deploying
    this to claim it before anyone else could.

    Slash commands (see _HELP_TEXT) drive the pipeline directly — checking
    the queue, previewing audio, running a stage on demand, tuning the
    publish rate — so the workstation is only needed for the ChatGPT
    artwork step. Plain text with no command queues a creative brief for
    the next scheduled song, same as before.
    """
    import json
    from pathlib import Path

    message = update.get("message") or update.get("edited_message")
    if not message or "text" not in message:
        return {"ok": True}

    chat_id = message["chat"]["id"]
    from_id = message.get("from", {}).get("id")
    text = message["text"]

    owner_path = Path(TELEGRAM_OWNER_PATH)
    if owner_path.exists():
        owner_id = json.loads(owner_path.read_text(encoding="utf-8"))["owner_id"]
        if from_id != owner_id:
            print(f"Ignoring message from non-owner Telegram user {from_id}")
            return {"ok": True}
    else:
        owner_path.parent.mkdir(parents=True, exist_ok=True)
        owner_path.write_text(json.dumps({"owner_id": from_id}), encoding="utf-8")
        volume.commit()
        _telegram_send(
            chat_id,
            "You're now the only person this bot listens to.\n\n" + _HELP_TEXT,
        )
        return {"ok": True}

    cmd, rest = _command_and_rest(text)

    if cmd in ("start", "help"):
        _telegram_send(chat_id, _HELP_TEXT)

    elif cmd in ("queue", "list", "status"):
        _telegram_send(chat_id, _queue_summary_text())

    elif cmd in ("listen", "audio", "play"):
        if not rest.strip().isdigit():
            _telegram_send(chat_id, "Usage: /listen <number> — see /queue for the numbers.")
        else:
            song = _nth_active_song(int(rest.strip()))
            if song is None:
                _telegram_send(chat_id, "No song with that number. Send /queue to see the current list.")
            else:
                from services import songstore
                audio_path = songstore.song_dir(song["run_id"]) / songstore.AUDIO_NAME
                if not audio_path.is_file():
                    _telegram_send(chat_id, f"No audio on file for \"{song['song_name']}\" anymore.")
                else:
                    _telegram_send_audio(chat_id, audio_path, song["song_name"])

    elif cmd == "song":
        parsed = _parse_telegram_text(rest) if rest.strip() else {"request": None, "lyrics": None}
        song_on_demand.spawn(chat_id, parsed["request"], parsed["lyrics"])
        _telegram_send(chat_id, "Generating a song now — I'll message you when it's ready for artwork.")

    elif cmd == "publish":
        limit = int(rest.strip()) if rest.strip().isdigit() else None
        publish_on_demand.spawn(chat_id, limit)
        _telegram_send(chat_id, "Publishing now — I'll message you with the link(s) shortly.")

    elif cmd == "limit":
        arg = rest.strip().lower()
        if arg in ("reset", "default", "clear"):
            _write_int_override(DAILY_LIMIT_OVERRIDE_PATH, None)
            _telegram_send(chat_id, f"Daily upload limit reset to default ({_daily_upload_limit()}).")
        elif arg.isdigit():
            _write_int_override(DAILY_LIMIT_OVERRIDE_PATH, int(arg))
            _telegram_send(chat_id, f"Daily upload limit set to {arg}.")
        else:
            _telegram_send(chat_id, "Usage: /limit <number>, or /limit reset — e.g. /limit 2")

    elif cmd == "cap":
        arg = rest.strip().lower()
        if arg in ("reset", "default", "clear"):
            _write_int_override(BACKLOG_CAP_OVERRIDE_PATH, None)
            _telegram_send(chat_id, f"Artwork-backlog cap reset to default ({_max_awaiting_art()}).")
        elif arg.isdigit():
            _write_int_override(BACKLOG_CAP_OVERRIDE_PATH, int(arg))
            _telegram_send(chat_id, f"Artwork-backlog cap set to {arg}.")
        else:
            _telegram_send(chat_id, "Usage: /cap <number>, or /cap reset — e.g. /cap 10")

    elif cmd in ("delete", "remove", "discard"):
        if not rest.strip().isdigit():
            _telegram_send(
                chat_id,
                "Usage: /delete <number> — see /queue for the numbers. This permanently removes that song.",
            )
        else:
            song = _nth_active_song(int(rest.strip()))
            if song is None:
                _telegram_send(chat_id, "No song with that number. Send /queue to see the current list.")
            else:
                from services import songstore
                songstore.delete_song(song["run_id"])
                volume.commit()
                _telegram_send(chat_id, f"Deleted \"{song['song_name']}\" — removed from the queue for good.")

    elif cmd in ("lmtest", "tests", "renders"):
        from pathlib import Path as _Path

        handoff = _Path("/data/handoff")
        clips = sorted(handoff.glob("lmtest-*.mp3")) + sorted(handoff.glob("bench-*.mp3"))
        if not clips:
            _telegram_send(
                chat_id,
                "No test renders on the volume. Generate some from the PC with:\n"
                "  modal run modal_app.py --action lmtest",
            )
        else:
            _telegram_send(chat_id, f"Sending {len(clips)} test render(s) — same song, different LM.")
            for clip in clips:
                _telegram_send_audio(chat_id, clip, clip.stem)

    elif cmd == "pending":
        path = Path(PENDING_REQUEST_PATH)
        if not path.is_file():
            _telegram_send(chat_id, "Nothing queued — the next scheduled song will use the default brief.")
        else:
            data = json.loads(path.read_text(encoding="utf-8"))
            msg = f"Request: {data.get('request') or '(default)'}"
            if data.get("lyrics"):
                msg += f"\nLyrics: {len(data['lyrics'])} chars queued, will be sung as-is"
            _telegram_send(chat_id, msg + "\n\nSend /cancel to clear it, or /song to run it now.")

    elif cmd in ("cancel", "clear"):
        path = Path(PENDING_REQUEST_PATH)
        if path.is_file():
            path.unlink()
            volume.commit()
            _telegram_send(chat_id, "Cleared — the next scheduled run will use the default brief.")
        else:
            _telegram_send(chat_id, "Nothing queued to cancel.")

    else:
        # Plain text (or an unrecognized command): queue it as the next brief.
        parsed = _parse_telegram_text(text)
        if not parsed["request"] and not parsed["lyrics"]:
            _telegram_send(chat_id, "That looked empty — send a song idea, or /help for commands.")
        else:
            path = Path(PENDING_REQUEST_PATH)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(parsed), encoding="utf-8")
            volume.commit()

            summary = f"Request: {parsed['request'][:200]}" if parsed["request"] else "Request: (using the default)"
            if parsed["lyrics"]:
                summary += f"\nLyrics: {len(parsed['lyrics'])} chars, will be sung as-is"
            _telegram_send(chat_id, f"Queued for the next scheduled run.\n\n{summary}\n\nOr send /song to run it now.")

    return {"ok": True}


# ============================================================
# WORKSTATION API (artwork handoff)
# ============================================================
#
# The artwork step runs on the workstation because the ChatGPT browser flow
# needs a residential IP and a logged-in profile — Cloudflare blocks
# datacenter IPs, so it cannot run here. These endpoints are how that
# machine collects work and hands results back.


def _check_api_token(authorization: str | None) -> bool:
    expected = os.environ.get("YTAUTO_API_TOKEN", "")
    if not expected:
        print("YTAUTO_API_TOKEN is not set — refusing all API calls")
        return False
    return authorization == f"Bearer {expected}"


@app.function(image=cpu_image, volumes={"/data": volume}, secrets=secrets)
@modal.fastapi_endpoint(method="GET")
def api_songs(status: str = "awaiting_art", authorization: str = Header(default="")):
    """
    List songs, newest work first. Returns the scene description and title
    the workstation needs to drive ChatGPT — no lyrics, no LLM required
    there.
    """
    from fastapi import HTTPException

    from services import songstore

    if not _check_api_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized")

    volume.reload()
    songs = songstore.list_songs(status if status != "all" else None)
    return {
        "count": len(songs),
        "songs": [
            {
                "run_id": s["run_id"],
                "status": s["status"],
                "song_name": s["song_name"],
                "genre": s["genre"],
                "scene": s["scene"],
                "created_at": s.get("created_at"),
                "video_id": s.get("video_id"),
            }
            for s in songs
        ],
    }


@app.function(image=cpu_image, volumes={"/data": volume}, secrets=secrets)
def mark_art_ready(run_id: str) -> dict:
    """
    Promote a song to `ready` after the workstation has written its two
    images straight onto the Volume.

    The artwork is ~2.5 MB per image, and pushing that through a web
    endpoint as base64 exceeds Modal's request body limit (the connection is
    reset). The workstation has authenticated Modal access anyway, so it
    uploads to the Volume with the SDK and calls this to flip the status.
    """
    from services import songstore

    volume.reload()
    d = songstore.song_dir(run_id)
    if not d.is_dir():
        raise FileNotFoundError(f"No such song: {run_id}")

    missing = [n for n in (songstore.BG_NAME, songstore.THUMB_NAME) if not (d / n).is_file()]
    if missing:
        raise FileNotFoundError(f"{run_id} is missing uploaded artwork: {missing}")

    meta = songstore.read_meta(run_id)
    meta["status"] = songstore.STATUS_READY
    meta["art_attached_at"] = __import__("time").time()
    songstore.write_meta(run_id, meta)
    volume.commit()

    print(f"{run_id} ({meta['song_name']}) is ready to publish")
    return {"run_id": run_id, "status": meta["status"], "song_name": meta["song_name"]}


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=4096,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=1800,
)
def import_song(
    audio_name: str,
    request: str,
    lyrics: str = "",
    song_name: str | None = None,
    genre: str | None = None,
    tags: list | None = None,
    description: str | None = None,
) -> dict:
    """
    Register audio that was produced outside the daily cron as a normal
    queue entry, so the rest of the pipeline treats it like any other song.

    The audio is uploaded to /data/handoff/<audio_name> by the workstation
    first (the SDK path, not a web endpoint — see mark_art_ready for why).
    Scene and metadata are written here rather than on the PC because the
    LLM keys live in the Modal secret, and any field passed in explicitly
    overrides what the LLM chose.

    Used to re-run a song whose audio survives but whose artwork did not.
    """
    from pathlib import Path

    from bg_process.bg import generate_scene_and_details
    from services import songstore

    volume.reload()

    audio_path = Path("/data/handoff") / Path(audio_name).name
    if not audio_path.is_file():
        raise FileNotFoundError(f"No uploaded audio at {audio_path}")

    # The scene prompt is written from the lyrics when we have them; for an
    # imported song we often only have the title and blurb, which is enough
    # for the art director prompt to work with.
    source_text = lyrics.strip() or f"{song_name or ''}\n\n{description or ''}".strip()
    if not source_text:
        raise ValueError("Need lyrics, or a title/description, to write the scene from")

    print("Writing scene description and song details...")
    text = generate_scene_and_details(source_text, request)

    if song_name:
        text["song_name"] = song_name
    if genre:
        text["genre"] = genre
    if tags:
        text["tags"] = list(tags)
    if description:
        text["description"] = description

    run_id = songstore.create_song(
        request=request,
        lyrics=lyrics,
        audio_bytes=audio_path.read_bytes(),
        **text,
    )
    audio_path.unlink(missing_ok=True)
    volume.commit()

    print(f"Imported {run_id}: {text['song_name']} ({text['genre']}) — awaiting artwork")
    return {
        "run_id": run_id,
        "song_name": text["song_name"],
        "genre": text["genre"],
        "scene": text["scene"],
    }


@app.function(image=cpu_image, volumes={"/data": volume}, secrets=secrets, timeout=900)
@modal.fastapi_endpoint(method="POST")
def api_upload_art(payload: dict, authorization: str = Header(default="")):
    """
    Receive the two images the workstation generated and promote the song to
    `ready`. Images arrive base64-encoded in JSON — a couple of megabytes
    each, which keeps this a single dependency-free request.
    """
    import base64

    from fastapi import HTTPException

    from services import songstore

    if not _check_api_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized")

    run_id = payload.get("run_id")
    bg_b64 = payload.get("bg_png_b64")
    thumb_b64 = payload.get("thumbnail_png_b64")
    if not (run_id and bg_b64 and thumb_b64):
        raise HTTPException(
            status_code=400,
            detail="run_id, bg_png_b64 and thumbnail_png_b64 are all required",
        )

    volume.reload()
    try:
        meta = songstore.attach_art(
            run_id, base64.b64decode(bg_b64), base64.b64decode(thumb_b64)
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"No such song: {run_id}")
    volume.commit()

    print(f"Artwork attached to {run_id} ({meta['song_name']}) — now ready to publish")
    return {"ok": True, "run_id": run_id, "status": meta["status"]}


# ============================================================
# MANUAL ENTRYPOINTS
# ============================================================

@app.local_entrypoint()
def main(action: str = "song", request: str = "", limit: str = ""):
    """
    Run a stage by hand:

        modal run modal_app.py                          # generate one song
        modal run modal_app.py --action publish         # publish what is ready
        modal run modal_app.py --action song --request "lofi about rain"
    """
    if action == "song":
        run_id = generate_daily_song.remote(request or None)
        print(f"Created: {run_id}" if run_id else "Skipped (backlog at cap)")
    elif action == "publish":
        results = publish_pass.remote(int(limit) if limit else None)
        for r in results:
            print(f"https://youtu.be/{r['video_id']}")
        if not results:
            print("Nothing was ready to publish.")
    elif action == "lmtest":
        from pipeline import DEFAULT_REQUEST

        out = lm_ab_test.remote(request or DEFAULT_REQUEST)
        print(f"\nCaption: {out['caption']}")
        print(f"bpm={out['bpm']} key={out['key']} canvas={out['canvas_seconds']:.0f}s")
        print("\nSame lyrics and metadata for every model — only the LM differs.\n")
        for lm, res in out["results"].items():
            if "error" in res:
                print(f"  {lm}: FAILED — {res['error']}")
            else:
                trim = res["trim"]
                length = trim.get("after") or trim.get("before")
                print(f"  {lm}: {res['path']}  ({length:.0f}s after trim)")
        print("\nDownload both with:  python lm_compare.py --fetch")
    elif action == "lmbench":
        out = lm_benchmark.remote()
        models = list(out["results"])

        def cell(entry, field, source="raw"):
            if "error" in entry:
                return "FAIL"
            value = entry[source].get(field)
            return "-" if value is None else f"{value:g}"

        print("\n" + "=" * 78)
        print("LM BENCHMARK — same caption/lyrics/bpm per row, only the LM differs")
        print("=" * 78)
        for field, label, source in [
            ("tail_silence", "dead air before trim (s, lower=better canvas fill)", "raw"),
            ("duration", "final length after trim (s)", "trimmed"),
            ("mid_gaps", "dropouts mid-song (count, lower=better)", "raw"),
            ("lra", "loudness range LU (higher=more dynamic)", "raw"),
            ("crest_factor", "crest factor (higher=less squashed)", "raw"),
            ("lufs", "integrated loudness LUFS", "raw"),
        ]:
            print(f"\n{label}")
            for lm in models:
                row = "  ".join(cell(e, field, source).rjust(7) for e in out["results"][lm])
                print(f"  {lm:<24} {row}")

        print("\nBriefs, in column order:")
        for i, brief in enumerate(out["briefs"], 1):
            print(f"  {i}. {brief}")
        print("\nThese are failure-mode measurements, not a verdict on which sounds better.")
    else:
        raise SystemExit(
            f"Unknown action {action!r} — use 'song', 'publish', 'lmtest' or 'lmbench'"
        )
