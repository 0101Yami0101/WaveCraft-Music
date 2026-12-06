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
    render_bg_loop     GPU (H100). Animates the artwork into the video's
                       looping background (wan_loop.py); /bgloop switches
                       between Lightning (default), the 40-step version, and
                       the still artwork. Falls back to the still on failure.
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
    # Shorts: librosa ranks the song's best stretch; onnxruntime runs the
    # anime face detector that decides where the vertical crop sits.
    "librosa>=0.10",
    "onnxruntime>=1.18",
    # Shorts from already-published videos: pulls the video back down.
    "yt-dlp[default]>=2026.8.19",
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
    "social",       # posting Shorts to other platforms (services/social_bridge.py)
    "profiles",     # ...and this channel's settings for it
]

_FACE_MODEL_URL = (
    "https://huggingface.co/deepghs/anime_face_detection/resolve/main/"
    "face_detect_v1.4_s/model.onnx"
)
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
        .apt_install("ffmpeg", "fonts-dejavu-core", "curl", "unzip")
        .pip_install(*_RUNTIME_DEPS)
        .run_commands(
            "mkdir -p /root/assets/fonts",
            f"curl -fsSL -o /root/assets/fonts/Anton-Regular.ttf {_ANTON_URL} || true",
            # Baked in rather than fetched per run: ~45 MB, and a Short
            # should not depend on HuggingFace being reachable at publish.
            # yt-dlp solves YouTube's JS challenge with deno; without a JS
            # runtime most formats are withheld.
            "curl -fsSL https://deno.land/install.sh | sh -s -- -y",
            "ln -sf /root/.deno/bin/deno /usr/local/bin/deno",
            "mkdir -p /root/models",
            f"curl -fsSL -o /root/models/anime_face.onnx {_FACE_MODEL_URL}",
        )
        .env({
            "SHORT_FACE_MODEL": "/root/models/anime_face.onnx",
            # librosa's numba kernels take ~1 min to compile on first use;
            # caching them on the volume pays that once, not per container.
            "NUMBA_CACHE_DIR": "/data/.numba_cache",
            "YTAUTO_DATA_DIR": "/data",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        })
    )


# The project folder, so `modal deploy` works from anywhere (the repo root
# holds several channels now), not only from inside wavecraft/.
_HERE = os.path.dirname(os.path.abspath(__file__))


def _with_project_files(image: modal.Image) -> modal.Image:
    """Attach the local project as the final layer of an image build."""
    for path in _PROJECT_DIRS:
        image = image.add_local_dir(os.path.join(_HERE, path), f"/root/{path}",
                                    ignore=["chrome_profile", "__pycache__"])
    for path in _PROJECT_FILES:
        image = image.add_local_file(os.path.join(_HERE, path), f"/root/{path}")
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

# The background loop's image (wan_loop.py): the artwork animated by Wan 2.2.
# Kept apart from the pipeline's images, and layer-for-layer the same as
# loopvid.py's, so the two share one cached build. The weights are read
# from the Volume (/data/hf), downloaded there once.
wan_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git")
    .pip_install(
        "torch==2.7.1", "diffusers>=0.35", "transformers>=4.50", "accelerate",
        "sentencepiece", "ftfy", "protobuf", "imageio", "imageio-ffmpeg",
        "Pillow", "requests", "huggingface_hub", "numpy",
    )
    .env({"HF_HOME": "/data/hf", "HF_HUB_ENABLE_HF_TRANSFER": "0"})
    .pip_install("peft")           # the Lightning add-on loads through it
    .pip_install("fastapi")        # this module imports it at the top
    .pip_install("opencv-python-headless>=4.10,<5")   # wan_loop.motion_score's optical flow
    .add_local_python_source("wan_loop")
)

app = modal.App(APP_NAME)
volume = modal.Volume.from_name(f"{APP_NAME}-data", create_if_missing=True)
# Cross-container locks (see _take_publish_lock). A Dict, not a Volume file:
# Volume writes are last-writer-wins, so they can't make anything exclusive.
publish_locks = modal.Dict.from_name(f"{APP_NAME}-locks", create_if_missing=True)
secrets = [modal.Secret.from_name(APP_NAME)]
# Social logins (SOCIAL_WAVECRAFT_...), kept apart so adding one never means
# re-entering every key in the main secret.
social_secrets = [modal.Secret.from_name(f"{APP_NAME}-social")]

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
# BACKGROUND LOOP (GPU)
# ============================================================

LOOPS_DIR = "/data/loops"
BG_LOOP_OVERRIDE_PATH = "/data/telegram/bg_loop_override.json"
BG_LOOP_MODES = ("lightning", "full", "off")


@app.function(
    image=wan_image,
    gpu=os.getenv("YTAUTO_LOOP_GPU", "H100"),
    volumes={"/data": volume},
    timeout=1800,
    memory=98304,      # CPU offload parks the two 14B experts in RAM
)
def render_bg_loop(run_id: str, recipe: str = "lightning") -> str:
    """
    Animate a song's artwork into the video's background loop (wan_loop.py).
    Only reads the song's bg.png; writes /data/loops/<run_id>.mp4.
    """
    from pathlib import Path

    import wan_loop

    volume.reload()
    bg = Path(f"/data/songs/{run_id}/bg.png")
    # Re-makes a clip that moves too much, or keeps its calm opening; raises
    # only if no try is usable, and _animated_background then falls back to
    # the still artwork. Raised as a plain RuntimeError: the publish container
    # has no wan_loop module, so it can't unpickle wan_loop.TooMuchMotion and
    # would report a deserialization error instead of the reason.
    try:
        frames, _, _ = wan_loop.animate_calm(bg.read_bytes(), recipe)
    except wan_loop.TooMuchMotion as exc:
        raise RuntimeError(f"the animation moved too much: {exc}") from None
    out = wan_loop.write_loop(frames, f"{LOOPS_DIR}/{run_id}.mp4")
    volume.commit()
    return str(out)


# ============================================================
# PIPELINE (CPU)
# ============================================================

PENDING_REQUEST_PATH = "/data/telegram/pending_request.json"


def _take_pending_telegram_request() -> tuple[str | None, str | None]:
    """
    Pop the Telegram-queued (request, lyrics) pair, if any — used once, then
    deleted, so an unattended second run on a day nobody texts the bot falls
    straight through to SONG_REQUEST, then a freshly rolled brief.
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


SHORT_LIMIT_OVERRIDE_PATH = "/data/telegram/short_limit_override.json"


def _daily_short_limit() -> int:
    from services import settings
    return settings.get("short_limit")

SHORT_DELAY_OVERRIDE_PATH = "/data/telegram/short_delay_override.json"


def _short_delay_hours() -> int:
    """
    How long after its full video a Short goes public (0 = together). The
    Short is still uploaded in the same pass; YouTube publishes it itself at
    that time (upload_vid.scheduled_status), so nothing has to run then.
    """
    from services import settings
    return settings.get("short_delay")

def _shorts_enabled() -> bool:
    return os.environ.get("YTAUTO_SHORTS_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")


def _max_awaiting_art() -> int:
    from services import settings
    return settings.get("backlog_cap")

def _daily_upload_limit() -> int:
    from services import settings
    return settings.get("daily_limit")

def _bg_loop_mode() -> str:
    """
    How the video's background moves: "lightning" (the Wan 2.2 loop, 4 steps,
    ~$0.30 a video; the default), "full" (the 40-step version, ~$1 a video)
    or "off" (the still artwork). /bgloop on Telegram wins over YTAUTO_BG_LOOP.
    """
    from services import settings
    return settings.get("bg_loop")

def _animated_background(meta: dict) -> str | None:
    """
    The song's artwork as a looping clip, or None to use the still artwork.
    Never raises: a failed animation must not hold up the upload, so it
    falls back to the still and says so on Telegram.
    """
    from pathlib import Path

    mode = _bg_loop_mode()
    if mode == "off":
        return None
    try:
        print(f"  Animating the artwork (Wan 2.2, {mode})...")
        path = render_bg_loop.remote(meta["run_id"], mode)
        volume.reload()
        if not Path(path).is_file():
            raise RuntimeError("the clip wasn't on the volume afterwards")
        return path
    except Exception as exc:
        print(f"  Background animation failed ({exc}); using the still artwork")
        owner = _owner_chat_id()
        if owner:
            _telegram_send(owner, f"Couldn't animate the background for {meta.get('song_name')} "
                                  f"({str(exc)[:200]}), so it went out with the still artwork.")
        return None


SHARING_OVERRIDE_PATH = "/data/telegram/sharing_override.json"


def _sharing_enabled() -> bool:
    """Whether published Shorts get posted to the other platforms. /sharing on|off wins over YTAUTO_SHARING."""
    from services import settings
    return settings.get("sharing") == "on"

def _queue_share(short_id: str, clip, details) -> None:
    """
    Park a just-uploaded Short for posting elsewhere once it is public
    (services/social_bridge.py).

    `details` is a function returning the title, description and so on, and
    it is called in here on purpose: this runs straight after a successful
    upload, and nothing about sharing, not even working out a title, may
    raise and disturb the bookkeeping that follows. So it never raises.
    """
    try:
        if not _sharing_enabled():
            return
        from services import social_bridge

        social_bridge.enqueue(short_id, clip, **details())
        print(f"  Queued for sharing once it's public: {short_id}")
    except Exception as exc:
        print(f"  Couldn't queue {short_id} for sharing ({exc})")


def _spawn_share_pass() -> None:
    """Kick off a sharing round now. Never raises, for the same reason."""
    try:
        if _sharing_enabled():
            share_pass.spawn()
    except Exception as exc:
        print(f"  Couldn't start a sharing round ({exc}); the next scheduled one will pick it up")


SONG_CRON = os.getenv("YTAUTO_SONG_CRON", "0 3 * * *")       # make a song
SHARE_CRON = os.getenv("YTAUTO_SHARE_CRON", "*/30 * * * *")  # look for Shorts that have gone public
PUBLISH_CRON = os.getenv("YTAUTO_PUBLISH_CRON", "0 15 * * *")  # release a video


YOUTUBE_TITLE_LIMIT = 100


def _ensure_tagline(meta: dict) -> str:
    """
    The catchy third part of the video title, written once and kept.

    Songs queued before titles took this shape have no tagline, so one is
    written at publish time from what the song already has and saved back —
    cheaper and more consistent than regenerating it per upload.
    """
    tagline = (meta.get("tagline") or "").strip()
    if tagline:
        return tagline
    try:
        from services import llm, songstore

        out = llm.chat_json(
            "Write the hook half of a YouTube music video title, in this shape:\n"
            "  Veil of Devotion - Fusion Metal - Absolute Loyalty Becomes Absolute Ruin\n"
            "  Shattered Pact - Heavy Metal Fusion - The Cost Of Betrayal\n\n"
            f"SONG: {meta.get('song_name')}\nGENRE: {meta.get('genre')}\n"
            f"ABOUT: {meta.get('description')}\nLYRICS:\n{(meta.get('lyrics') or '')[:1500]}\n\n"
            "Return ONLY {\"tagline\": \"...\"} — Title Case, 3-8 words, no ending "
            "punctuation, saying what the song is about in a way that invites a click. "
            "Do not restate the song name.",
            temperature=0.85,
            schema={"type": "OBJECT", "properties": {"tagline": {"type": "STRING"}},
                    "required": ["tagline"]},
        )
        tagline = str(out["tagline"]).strip().strip('"')
        meta["tagline"] = tagline
        songstore.write_meta(meta["run_id"], meta)
        volume.commit()
    except Exception as exc:
        print(f"  No tagline could be written ({exc}) — falling back to name and genre")
        tagline = ""
    return tagline


def _video_title(meta: dict, suffix: str = "") -> str:
    """"Name - Genre - Catchy Line", trimmed to YouTube's 100-character cap."""
    parts = [str(meta.get("song_name") or "").strip()]
    if meta.get("genre"):
        parts.append(str(meta["genre"]).strip())
    tagline = _ensure_tagline(meta)
    if tagline:
        parts.append(tagline)

    title = " - ".join(p for p in parts if p)
    room = YOUTUBE_TITLE_LIMIT - (len(suffix) + 1 if suffix else 0)

    # Over the cap, drop the whole tagline rather than cut it mid-word —
    # "The Cost Of Betra" reads like a mistake, "Name - Genre" does not.
    if len(title) > room and len(parts) > 2:
        title = " - ".join(parts[:2])
    title = title[:room].strip()
    return f"{title} {suffix}".strip() if suffix else title


def _owner_chat_id() -> int | None:
    """The bot owner's chat, for messages nobody asked for (Short picks)."""
    import json
    from pathlib import Path

    p = Path(TELEGRAM_OWNER_PATH)
    try:
        return int(json.loads(p.read_text(encoding="utf-8"))["owner_id"])
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None


def _prepare_short(run_id: str, notify: bool = True) -> dict:
    """
    Rank the song's best stretches, cut a preview clip of each, and record
    them as the song's Short candidates. With `notify`, the clips go to the
    bot owner with buttons to pick one; no answer means option 1.
    """
    from services import songstore
    from services.highlights import cut_clip, find_highlights

    d = songstore.song_dir(run_id)
    audio = d / songstore.AUDIO_NAME
    candidates = find_highlights(audio, n=3)
    for k, c in enumerate(candidates):
        cut_clip(audio, c["start"], c["end"], d / songstore.short_candidate_name(k))
    meta = songstore.set_short_candidates(run_id, candidates)
    volume.commit()
    print(f"Short candidates for {run_id}: "
          + ", ".join(f"{c['start']:.0f}-{c['end']:.0f}s" for c in candidates))
    if notify:
        _send_short_candidates(meta)
    return meta


def _safe_prepare_short(run_id: str, notify: bool = True) -> None:
    """Shorts are a bonus — a failure here must never cost the song itself."""
    if not _shorts_enabled():
        return
    try:
        _prepare_short(run_id, notify=notify)
    except Exception as exc:
        print(f"Short preparation failed for {run_id} (song unaffected): {exc}")


def _send_short_candidates(meta: dict, chat_id: int | None = None) -> None:
    from services import songstore
    from services.highlights import fmt_time

    chat_id = chat_id or _owner_chat_id()
    if not chat_id:
        return
    run_id = meta["run_id"]
    d = songstore.song_dir(run_id)
    candidates = meta["short"]["candidates"]

    _telegram_send(chat_id, f"✂️ Short options for \"{meta['song_name']}\" ({meta['genre']}):")
    for k, c in enumerate(candidates):
        clip = d / songstore.short_candidate_name(k)
        if clip.is_file():
            _telegram_send_audio(
                chat_id, clip,
                f"{meta['song_name']} - option {k + 1} ({fmt_time(c['start'])}-{fmt_time(c['end'])})",
            )
    buttons = [
        [{"text": f"Option {k + 1}", "callback_data": f"pk|{run_id}|{k}"} for k in range(len(candidates))],
        [{"text": "No Short for this one", "callback_data": f"pk|{run_id}|x"}],
    ]
    current = meta["short"].get("choice")
    note = f"Currently: option {current + 1}." if current is not None else "No pick yet, so option 1 will be used."
    _telegram_send(chat_id, f"Which one should be the Short? {note}",
                   reply_markup={"inline_keyboard": buttons})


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
    request = request or os.getenv("SONG_REQUEST")

    # Nobody asked for anything: roll a fresh song rather than repeating
    # DEFAULT_REQUEST, which is now only the last-ditch fallback.
    brief_roll = None
    if not request:
        from services import song_brief
        try:
            request, brief_roll = song_brief.make_brief()
        except Exception as exc:
            print(f"Could not roll a song brief ({exc}); using DEFAULT_REQUEST.")
            request = DEFAULT_REQUEST

    # A short idea (rolled, or queued from Telegram) becomes a full lyric
    # sheet in the house format. Your own lyrics, or a full sheet you pasted,
    # pass through as written.
    from services import lyric_writer
    request, lyrics = lyric_writer.prepare(request, lyrics, brief_roll)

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
    if brief_roll:
        # Only now, so a run that failed before the song existed doesn't
        # use up a genre or theme.
        song_brief.remember(brief_roll, request)
    volume.commit()

    print(f"Song {run_id} ready for artwork: {text['song_name']} ({text['genre']})")
    _safe_prepare_short(run_id)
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


# ============================================================
# SHORTS FROM ALREADY-PUBLISHED VIDEOS
# ============================================================
#
# Songs published before Shorts existed have no audio or artwork left on the
# volume, so the published video itself is pulled back down and cut up.
# Unlike new songs, nothing here publishes on its own: the rendered Short is
# sent to Telegram and only goes out on an explicit Publish tap.
#
# The video must be Public or Unlisted — YouTube's API has no download
# endpoint, and yt-dlp can only see private videos with account cookies.
#
# The download is the one step that often cannot run here: YouTube answers
# most datacenter IPs with "Sign in to confirm you're not a bot". It is still
# tried first, since some IPs get through, and when it is refused the bot
# points at old_short.py, which downloads on the workstation's residential IP
# and hands the file to old_short_make below — everything after the
# download runs here either way.

OLDSHORT_ROOT = "/data/oldshorts"
_YT_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")


def _youtube_id(text: str) -> str | None:
    text = (text or "").strip()
    m = _YT_ID_RE.search(text)
    if m:
        return m.group(1)
    return text if re.fullmatch(r"[A-Za-z0-9_-]{11}", text) else None


def _oldshort_dir(vid: str):
    from pathlib import Path

    return Path(OLDSHORT_ROOT) / vid


def _read_job(vid: str) -> dict | None:
    import json

    f = _oldshort_dir(vid) / "job.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_job(job: dict) -> None:
    import json

    d = _oldshort_dir(job["vid"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.json").write_text(json.dumps(job, indent=2), encoding="utf-8")


def _friendly_download_error(exc: Exception) -> str:
    msg = str(exc)
    if "Private video" in msg:
        return ("That video is private, so it can't be downloaded. Set it to Unlisted "
                "(or Public) in YouTube Studio, then send the command again.")
    if "unavailable" in msg.lower():
        return "YouTube says that video is unavailable — deleted, or the link is wrong."
    if "not a bot" in msg.lower() or "sign in" in msg.lower():
        return ("YouTube blocked the download from the cloud — it challenges datacenter IPs. "
                "Run this on your PC instead and the preview will still come here:\n\n"
                "python old_short.py <the same link>")
    return f"Couldn't download it: {msg[:300]}"


def _download_video(url: str, dest_dir) -> tuple:
    """Best ≤1080p mp4 plus the metadata the Short's title/description reuse."""
    from pathlib import Path

    import yt_dlp

    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "format": ("bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]"
                   "/best[height<=1080][ext=mp4]/best[height<=1080]"),
        "merge_output_format": "mp4",
        "outtmpl": str(dest_dir / "source.%(ext)s"),
        "quiet": True,
        "noprogress": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    path = dest_dir / "source.mp4"
    if not path.is_file():
        path = next(dest_dir.glob("source.*"))
    return path, info


def _telegram_send_video(chat_id: int, path, caption: str, reply_markup: dict | None = None) -> None:
    import json
    from pathlib import Path

    import requests

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return
    data = {"chat_id": chat_id, "caption": caption, "supports_streaming": "true"}
    if reply_markup:
        data["reply_markup"] = json.dumps(reply_markup)
    try:
        with open(path, "rb") as fh:
            body = requests.post(
                f"https://api.telegram.org/bot{token}/sendVideo",
                data=data, files={"video": (Path(path).name, fh, "video/mp4")}, timeout=300,
            ).json()
        if not body.get("ok"):
            print(f"Telegram sendVideo rejected: {body.get('description')}")
            _telegram_send(chat_id, f"Couldn't send the preview video: {body.get('description')}")
    except Exception as exc:
        print(f"Telegram sendVideo failed: {exc}")
        _telegram_send(chat_id, f"Couldn't send the preview video: {exc}")


def _oldshort_buttons(vid: str, n_candidates: int) -> dict:
    rows = [[{"text": "✅ Publish", "callback_data": f"os|{vid}|pub"}]]
    if n_candidates > 1:
        rows.append([{"text": "🔁 Try the next option", "callback_data": f"os|{vid}|nx"}])
    rows.append([{"text": "❌ Discard", "callback_data": f"os|{vid}|del"}])
    return {"inline_keyboard": rows}


@app.function(
    image=cpu_image,
    cpu=4.0,
    memory=8192,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=3600,
)
def old_short_make(chat_id: int | None, url: str, k: int = 0, span: list | None = None) -> dict:
    """
    Pull a published video (once — later options reuse the download), rank
    its best stretches, render option `k` as a Short and send the preview to
    Telegram with Publish / Try next / Discard buttons.
    """
    import shutil
    import time
    from pathlib import Path

    from config import LOGO_PATH
    from services.highlights import find_highlights, fmt_time
    from services.shorts import make_preview, render_short_from_video

    volume.reload()
    chat_id = chat_id or _owner_chat_id()
    vid = _youtube_id(url)
    if not vid:
        if chat_id:
            _telegram_send(chat_id, "That doesn't look like a YouTube link or video id.")
        return {"error": "bad url"}

    d = _oldshort_dir(vid)
    job = _read_job(vid) or {"vid": vid, "url": f"https://youtu.be/{vid}", "created_at": time.time()}
    if job.get("status") == "published":
        # Asked again on purpose, so make another: the earlier one may have
        # been deleted on YouTube, which nothing here can see. It is only a
        # preview until Publish is tapped, so this can't double-post by itself.
        earlier = job.pop("short_video_id", None)
        if earlier:
            job.setdefault("earlier_shorts", []).append(earlier)
        job.pop("published_at", None)
        job["status"] = "review"
        if chat_id and earlier:
            _telegram_send(chat_id, "You've published a Short from this video before "
                                    f"(https://youtube.com/shorts/{earlier}). Making another one.")

    src = d / "source.mp4"
    work = Path("/tmp") / f"oldshort_{vid}"
    if not src.is_file():
        print(f"Downloading {job['url']}...")
        try:
            downloaded, info = _download_video(job["url"], work)
        except Exception as exc:
            print(f"Download failed: {exc}")
            if chat_id:
                _telegram_send(chat_id, _friendly_download_error(exc))
            shutil.rmtree(d, ignore_errors=True)
            volume.commit()
            return {"error": str(exc)}
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(downloaded, src)
        job.update(
            title=info.get("title") or vid,
            description=info.get("description") or "",
            tags=info.get("tags") or [],
        )

    if not job.get("candidates"):
        print("Ranking the best stretches...")
        try:
            job["candidates"] = find_highlights(src, n=3)
        except Exception as exc:
            if chat_id:
                _telegram_send(chat_id, f"Couldn't find a usable part of that video: {exc}")
            shutil.rmtree(d, ignore_errors=True)
            volume.commit()
            return {"error": str(exc)}

    candidates = job["candidates"]
    if span:
        candidates.append({"start": float(span[0]), "end": float(span[1]),
                           "duration": float(span[1]) - float(span[0]), "custom": True})
        k = len(candidates) - 1
    k = k % len(candidates)
    pick = candidates[k]
    print(f"Rendering option {k + 1}: {pick['start']:.1f}s-{pick['end']:.1f}s")
    try:
        video, scratch = render_short_from_video(
            video_path=src, start=pick["start"], end=pick["end"], run_id=vid,
            work_dir=work, logo_path=LOGO_PATH if LOGO_PATH.exists() else None,
        )
        shutil.copy2(video, d / "short.mp4")
        make_preview(video, d / "preview.mp4")
    except Exception as exc:
        if chat_id:
            _telegram_send(chat_id, f"Rendering the Short failed: {exc}")
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)

    job.update(k=k, status="review")
    _write_job(job)
    volume.commit()

    if chat_id:
        caption = (f"✂️ Short from \"{job['title']}\"\n"
                   f"Option {k + 1} of {len(candidates)} "
                   f"({fmt_time(pick['start'])}-{fmt_time(pick['end'])}). Publish it?")
        _telegram_send_video(chat_id, d / "preview.mp4", caption, _oldshort_buttons(vid, len(candidates)))
    return job


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=4096,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=1800,
)
def old_short_publish(chat_id: int | None, vid: str) -> dict:
    """Upload a reviewed Short. Only ever reached from the Publish button."""
    import time

    from pipeline import CHANNEL_BLURB
    from upload.upload_vid import upload_video

    volume.reload()
    chat_id = chat_id or _owner_chat_id()
    job = _read_job(vid)
    d = _oldshort_dir(vid)
    final = d / "short.mp4"
    if not job or not final.is_file():
        if chat_id:
            _telegram_send(chat_id, "That Short isn't there any more — make it again with /oldshort.")
        return {"error": "missing"}

    # The source video's own title already reads "Name - Genre - Catchy Line"
    # (older ones used pipes and a channel suffix), so reuse it rather than
    # inventing a different one for the same song.
    raw = job["title"]
    separator = "|" if "|" in raw and " - " not in raw else "-"
    parts = [x.strip() for x in raw.split(separator) if "wavecraft" not in x.lower()]
    parts = [x for x in parts if x]
    title = " - ".join(parts) if parts else raw
    if len(title) + 8 > YOUTUBE_TITLE_LIMIT and len(parts) > 2:
        title = " - ".join(parts[:2])
    plain_title = title
    title = f"{title} #Shorts"[:YOUTUBE_TITLE_LIMIT]

    blurb = job.get("description", "").split("\n\n.\n.\n")[0].strip()
    tags = list(job.get("tags") or [])
    tags_str = " ".join(f"#{t}" for t in tags)
    description = f"{blurb}\n\n" if blurb else ""
    if job.get("url"):
        description += f"▶ Full song: {job['url']}\n\n"
    description += f".\n.\n\n{CHANNEL_BLURB}{tags_str} #Shorts"

    try:
        video_id = upload_video(
            video_path=str(final), title=title, description=description,
            tags=tags + ["Shorts"], thumbnail_path=None,
        )
    except Exception as exc:
        job["status"] = "review"
        _write_job(job)
        volume.commit()
        if chat_id:
            _telegram_send(chat_id, f"Upload failed, nothing was published: {exc}")
        raise

    job.update(status="published", short_video_id=video_id, published_at=time.time())
    _write_job(job)
    _queue_share(video_id, final, lambda: dict(
        title=plain_title, description=blurb, tags=tags, full_id=job["vid"] if job.get("url") else "",
        name=parts[0] if parts else plain_title, genre=parts[1] if len(parts) > 1 else ""))
    for name_ in ("source.mp4", "short.mp4", "preview.mp4"):
        (d / name_).unlink(missing_ok=True)
    volume.commit()

    if chat_id:
        _telegram_send(chat_id, f"✅ Short published: https://youtube.com/shorts/{video_id}")
    _spawn_share_pass()
    return job


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=4096,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=900,
)
def rescene(run_id: str, chat_id: int | None = None) -> dict:
    """
    Rewrite a queued song's artwork scene, rolling a fresh look for it.

    The scene is written when the song is made, so a song already sitting in
    the queue keeps whatever look it was given — including songs written
    before the variety roll existed. This re-rolls one, and is also the
    escape hatch when a scene simply comes out dull.
    """
    from bg_process.bg import generate_bg_prompt
    from services import songstore

    volume.reload()
    meta = songstore.read_meta(run_id)
    if meta.get("status") not in (songstore.STATUS_AWAITING_ART, songstore.STATUS_READY):
        return {"error": "that song's artwork is already done"}

    scene = generate_bg_prompt(meta.get("lyrics") or "", meta.get("request") or "")
    meta["scene"] = scene
    songstore.write_meta(run_id, meta)
    volume.commit()

    chat_id = chat_id or _owner_chat_id()
    if chat_id:
        _telegram_send(chat_id, f"New look for \"{meta['song_name']}\":\n\n{scene}")
    return {"run_id": run_id, "scene": scene}


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=4096,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=1800,
)
def shorts_backfill(notify: bool = True) -> list:
    """
    Give songs queued before Shorts existed their candidates, and send them
    to Telegram for a pick. Songs already published have had their audio
    freed, so only the ones still awaiting art or ready are eligible.
    """
    from services import songstore

    volume.reload()
    done = []
    for status in (songstore.STATUS_AWAITING_ART, songstore.STATUS_READY):
        for m in songstore.list_songs(status):
            if "short" in m:
                continue
            if not (songstore.song_dir(m["run_id"]) / songstore.AUDIO_NAME).is_file():
                continue
            try:
                meta = _prepare_short(m["run_id"], notify=notify)
                done.append({"run_id": m["run_id"], "song_name": m["song_name"],
                             "candidates": meta["short"]["candidates"]})
            except Exception as exc:
                print(f"{m['run_id']}: {exc}")
                done.append({"run_id": m["run_id"], "song_name": m["song_name"], "error": str(exc)})
    return done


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


PUBLISH_LOCK_KEY = "publish"
PUBLISH_LOCK_STALE_SECONDS = 3 * 3600    # longer than any function that publishes can run


def _take_publish_lock() -> bool:
    """
    Only one publish pass at a time, across every container. Two passes
    running together (the cron, /publish, and the workstation's trigger
    after uploading art) could each pick the same ready song and upload it
    to YouTube twice. The Dict's put-if-absent is atomic; a lock older than
    any pass can run is a crashed one and is taken over.
    """
    import time

    now = time.time()
    if publish_locks.put(PUBLISH_LOCK_KEY, now, skip_if_exists=True):
        return True
    held_since = publish_locks.get(PUBLISH_LOCK_KEY)
    if held_since is not None and now - held_since > PUBLISH_LOCK_STALE_SECONDS:
        print("Taking over a publish lock left by a pass that never finished.")
        publish_locks.pop(PUBLISH_LOCK_KEY, None)
        return publish_locks.put(PUBLISH_LOCK_KEY, now, skip_if_exists=True)
    return False


class PublishBusy(RuntimeError):
    """Another publish pass holds the lock."""


def _publish_pass_impl(limit: int | None) -> list:
    """Stage 3, under the publish lock. Raises PublishBusy if another pass is running."""
    if not _take_publish_lock():
        raise PublishBusy("Another publish pass is already running.")
    try:
        return _publish_pass_unlocked(limit)
    finally:
        publish_locks.pop(PUBLISH_LOCK_KEY, None)


def _publish_pass_unlocked(limit: int | None) -> list:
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

    from services import settings

    limit = _daily_upload_limit() if limit is None else limit
    # Pinned first, then newest/oldest per the `order` setting; held songs wait.
    ready = songstore.ordered(songstore.list_songs(songstore.STATUS_READY), settings.get("order"))
    batch = ready[:limit]
    if ready:
        print(f"{len(ready)} ready, publishing {len(batch)} (limit {limit})")
    else:
        print("Nothing ready to publish — waiting on artwork from the workstation.")

    published = []
    for meta in batch:
        run_id = meta["run_id"]
        d = songstore.song_dir(run_id)
        print(f"\n=== Publishing {run_id}: {meta['song_name']} ===")

        bg_loop = _animated_background(meta) or generate_loop_bg_video(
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
            title=_video_title(meta),
            description=(
                f"{meta['description']}\n\n.\n.\n\n{CHANNEL_BLURB}{tags_str}"
            ),
            tags=meta["tags"],
            thumbnail_path=str(d / songstore.THUMB_NAME),
        )

        # A song queued before Shorts existed has no candidates yet; rank
        # them now, while the audio is still here — mark_published would
        # otherwise free it. No Telegram pick in this case: #1 is used.
        if _shorts_enabled() and "short" not in meta:
            _safe_prepare_short(run_id, notify=False)

        songstore.mark_published(run_id, video_id)
        # The animated background is kept while the song's Short is still to
        # come, so the Short can move the same way; _publish_shorts removes it.
        keep_loop = (Path(bg_loop).parent == Path(LOOPS_DIR)
                     and songstore.short_pending(songstore.read_meta(run_id)))
        for scrap in (video_path,) if keep_loop else (video_path, bg_loop):
            Path(scrap).unlink(missing_ok=True)
        volume.commit()

        published.append({"run_id": run_id, "video_id": video_id, "kind": "video"})
        print(f"Published: https://youtu.be/{video_id}")

    remaining = len(ready) - len(batch)
    if remaining:
        print(f"{remaining} still pooled for the next pass.")

    if _shorts_enabled():
        published += _publish_shorts(_daily_short_limit())
    return published


def _publish_shorts(limit: int) -> list:
    """
    Release Shorts for songs whose full video is already up, oldest first,
    at most `limit` per pass. Runs after the full-video step, so a song
    published a moment ago is eligible — its Short can link to it.
    """
    import time
    from pathlib import Path

    from config import LOGO_PATH, TEMP_DIR
    from pipeline import CHANNEL_BLURB
    from services import short_thumbs, songstore
    from services.shorts import render_short, short_thumbnail
    from upload.upload_vid import upload_video

    pending = [m for m in songstore.list_songs(songstore.STATUS_PUBLISHED) if songstore.short_pending(m)]
    # Saved animated backgrounds belong to songs whose Short is still to come.
    # Any other (its Short was skipped, or the song deleted) is left over —
    # once it's a few hours old, so one a video is being made from right now
    # is never touched.
    waiting_ids = {m["run_id"] for m in pending}
    loops_dir = Path(LOOPS_DIR)
    for stale in (loops_dir.glob("*.mp4") if loops_dir.is_dir() else []):
        if stale.stem not in waiting_ids and time.time() - stale.stat().st_mtime > 6 * 3600:
            stale.unlink(missing_ok=True)
    if not pending:
        print("No Shorts waiting.")
        volume.commit()
        return []
    batch = pending[:limit]
    print(f"\n{len(pending)} Short(s) waiting, publishing {len(batch)} (limit {limit})")

    out = []
    for meta in batch:
        run_id = meta["run_id"]
        d = songstore.song_dir(run_id)
        audio, bg = d / songstore.AUDIO_NAME, d / songstore.BG_NAME
        if not audio.is_file() or not bg.is_file():
            print(f"  {run_id}: audio or artwork missing — skipping its Short for good")
            songstore.set_short_choice(run_id, "skip")
            volume.commit()
            continue

        short = meta["short"]
        k = short["choice"] if short.get("choice") is not None else 0
        pick = short["candidates"][k]
        how = "your pick" if short.get("choice") is not None else "auto, no pick made"
        print(f"\n=== Short for {meta['song_name']}: option {k + 1} ({how}), "
              f"{pick['start']:.1f}s-{pick['end']:.1f}s ===")

        saved_loop = Path(LOOPS_DIR) / f"{run_id}.mp4"
        video, scratch = render_short(
            audio_path=audio, bg_path=bg,
            start=pick["start"], end=pick["end"],
            run_id=run_id, work_dir=TEMP_DIR,
            logo_path=LOGO_PATH if LOGO_PATH.exists() else None,
            loop_path=saved_loop if saved_loop.is_file() else None,
        )

        # The cover: the original artwork with the Short's border, not a soft
        # frame of the loop. Set later by share_pass, once YouTube has
        # processed the Short (services/short_thumbs.py).
        thumb = None
        try:
            thumb = short_thumbnail(
                clip_path=scratch[0], bg_path=bg, run_id=run_id, work_dir=TEMP_DIR,
                logo_path=LOGO_PATH if LOGO_PATH.exists() else None,
            )
            scratch.append(thumb)
        except Exception as exc:
            print(f"  Couldn't build the Short's thumbnail ({exc}); YouTube will pick a frame.")

        tags_str = " ".join(f"#{t}" for t in meta["tags"])
        full = meta.get("video_id")
        description = f"{meta['description']}\n\n"
        if full:
            description += f"▶ Full song: https://youtu.be/{full}\n\n"
        description += f".\n.\n\n{CHANNEL_BLURB}{tags_str} #Shorts"

        # Goes public N hours after its full video, scheduled on YouTube's
        # side. A Short uploaded late anyway (daily Short limit, a backlog)
        # is past that time and simply goes public now.
        delay = _short_delay_hours()
        public_at = (meta.get("published_at") or time.time()) + delay * 3600 if delay else None
        video_id = upload_video(
            video_path=str(video),
            title=_video_title(meta, suffix="#Shorts"),
            description=description,
            tags=list(meta["tags"]) + ["Shorts"],
            thumbnail_path=None,
            publish_at=public_at,
        )
        from upload.upload_vid import scheduled_status
        scheduled = bool(scheduled_status(public_at))
        songstore.mark_short_published(run_id, video_id)
        if thumb:
            try:
                short_thumbs.enqueue(video_id, thumb)
            except Exception as exc:
                print(f"  Couldn't queue the Short's thumbnail ({exc}).")
        _queue_share(video_id, video, lambda: dict(
            title=_video_title(meta), description=meta.get("description", ""), tags=meta.get("tags", []),
            full_id=full or "", name=meta.get("song_name", ""), genre=meta.get("genre", ""),
            tagline=meta.get("tagline", "")))
        for f in scratch:
            Path(f).unlink(missing_ok=True)
        saved_loop.unlink(missing_ok=True)
        volume.commit()

        out.append({"run_id": run_id, "video_id": video_id, "kind": "short",
                    "public_at": public_at if scheduled else None})
        print(f"Short published: https://youtube.com/shorts/{video_id}")
    if out:
        _spawn_share_pass()       # posts at once if uploads are public; otherwise the cron catches it later
    return out


@app.function(
    image=cpu_image,
    cpu=4.0,
    memory=8192,
    volumes={"/data": volume},
    secrets=secrets,
    timeout=7200,          # up to 45 min waiting on another pass, plus the pass itself
    schedule=modal.Cron(PUBLISH_CRON),
)
def publish_pass(limit: int | None = None, wait_minutes: int = 0) -> list:
    """
    The cron, and the workstation's trigger right after it uploads artwork.

    A pass already running chose its songs when it started, so it may not
    include one that became ready since. With `wait_minutes` (the
    workstation's trigger uses it), this waits for that pass to finish and
    then runs its own, rather than leaving the song for tomorrow's cron.
    """
    import time

    deadline = time.time() + wait_minutes * 60
    while True:
        try:
            results = _publish_pass_impl(limit)
            chat_id = _owner_chat_id()
            if results and chat_id:
                _telegram_send(chat_id, _published_text(results))
            return results
        except PublishBusy as exc:
            if time.time() >= deadline:
                print(f"{exc} Leaving anything still ready for the next pass.")
                return []
            print(f"{exc} Waiting for it to finish...")
            time.sleep(60)


def _short_thumb_pass() -> None:
    """Set queued Short thumbnails whose Shorts YouTube has had time to process."""
    try:
        from services import short_thumbs
        from upload.upload_vid import set_thumbnail

        for line in short_thumbs.process(set_thumbnail):
            print(" ", line)
        volume.commit()
    except Exception as exc:              # never let this stop the sharing below
        print(f"Short thumbnail pass failed: {exc}")


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=2048,
    volumes={"/data": volume},
    secrets=secrets + social_secrets,
    timeout=1800,
    schedule=modal.Cron(SHARE_CRON),
)
def share_pass(check_only: bool = False, probe: str = "") -> list:
    """
    Post queued Shorts that have gone public to the other platforms
    (Facebook Page and Instagram Reels, per profiles/wavecraft.toml), and
    tell the owner on Telegram. Shorts still private are left for next time.

    `check_only` posts nothing: it just tests each platform's login from
    here, to confirm a deployment has the profile and the secret it needs.
    """
    from services import social_bridge

    volume.reload()
    if check_only:
        lines = social_bridge.check()
        if probe:      # can this server ask YouTube whether a video is public? (it must, to know when to post)
            from social.runner import youtube_status

            lines.append(f"YouTube says {probe} is public: {youtube_status(probe)}")
        return lines
    _short_thumb_pass()           # independent of sharing: it's YouTube's own cover
    if not _sharing_enabled():
        print("Sharing is off.")
        return []
    owner = _owner_chat_id()
    results = social_bridge.process(notify=(lambda text: _telegram_send(owner, text)) if owner else None)
    for line in results:
        print(" ", line)
    volume.commit()
    return results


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
    except PublishBusy:
        _telegram_send(chat_id, "A publish is already running; it will release what's ready. "
                                "Try /publish again once it's done if anything is left.")
        return
    except Exception as exc:
        _telegram_send(chat_id, f"Publish failed: {exc}")
        raise

    if not results:
        _telegram_send(chat_id, "Nothing was ready to publish.")
    else:
        _telegram_send(chat_id, _published_text(results))


def _published_text(results: list) -> str:
    import time

    def line(r: dict) -> str:
        link = f"https://youtu.be/{r['video_id']}"
        if r.get("kind") != "short":
            return link
        if r.get("public_at"):
            hours = max(0.0, (r["public_at"] - time.time()) / 3600)
            return f"{link} (Short, scheduled: goes public in {hours:.1f} h)"
        return f"{link} (Short)"

    return f"Published {len(results)} video(s):\n" + "\n".join(line(r) for r in results)


# ============================================================
# TELEGRAM (custom prompts/lyrics for the next run)
# ============================================================

TELEGRAM_OWNER_PATH = "/data/telegram/owner_id.json"
_LYRICS_MARKER = re.compile(r"(?im)^\s*lyrics\s*:\s*$")


def _telegram_api(method: str, **payload) -> dict:
    import requests

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return {}
    try:
        resp = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=15)
        body = resp.json()
        if not body.get("ok"):
            # Telegram answers 200-with-ok:false for bad payloads (a malformed
            # keyboard, an edit to an unchanged message) — log it, or it is silent.
            print(f"Telegram {method} rejected: {body.get('description')}")
        return body
    except Exception as exc:
        print(f"Telegram {method} failed: {exc}")
        return {}


def _telegram_send(chat_id: int, text: str, reply_markup: dict | None = None) -> None:
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    _telegram_api("sendMessage", **payload)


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
/song [idea] — generate a new song right now (optionally with a fresh brief; add a "LYRICS:" line for your own verses). Left blank, it uses your last-queued idea, or else rolls a fresh random song.
/publish [n] — publish now instead of waiting for the evening cron; n overrides how many get released
/limit <n>, /limit reset — change (or reset) how many videos get published per day
/cap <n>, /cap reset — change (or reset) the artwork-backlog cap that pauses new songs
/sharing on|off — post each Short to the Facebook Page and Instagram once it's public on YouTube (checked every 30 minutes)
/share — check right now for Shorts that have gone public, and post them
/bgloop lightning|full|off — how the video background moves: the animated loop (4-step Lightning, ~$0.30 a video, the default), the 40-step version (~$1), or the still artwork

/lmtest — send the LM comparison renders sitting on the volume, so you can A/B them by ear

Shorts:
/shorts — songs whose Short is still to come, numbered, with the option picked so far
/short <n> — resend the Short options for that song so you can (re)pick
/cut <n> <start>-<end> — use your own stretch instead, e.g. /cut 1 1:30-2:00 (5s to 3min)
/shortlimit <n>, /shortlimit reset — how many Shorts get published per day
/shortdelay <hours>, /shortdelay reset — how long after its video a Short goes public (default 6; 0 = together). YouTube publishes it on schedule by itself.
Each new song's 3 best stretches arrive here automatically with buttons to pick one. No pick = option 1.
/oldshort <link> — make a Short from an already-published video (Public/Unlisted). You get a preview; it only publishes when you tap Publish.
/oldshorts — old-video Shorts still waiting for your decision
/oldcut <link> <start>-<end> — render an old-video Short from your own stretch

Cleanup:
/next <n> — make that song next, for artwork and for publishing
/hold <n>, /unhold <n> — keep a song out of automatic artwork and publishing, or let it back in
/order newest|oldest — which song goes first when none is pinned (default newest)
/status — queue, what's next, and every setting in one message
/settings — every setting with its default; /set <name> <value> or /set <name> reset changes one
/delete <n> — permanently remove that queued song (audio + artwork + record) — see /queue for numbers
/delete_all — remove every queued song in one go (asks you to confirm first)
/pending — show the creative brief queued for the next scheduled song, if any
/cancel — clear that queued brief, so the next song is a fresh random one

/rescene <n> — roll a fresh look (hair, outfit, palette, setting) for a song that has no artwork yet
/help — this message

Plain text with no leading "/" queues a creative brief for the next scheduled song, same as /song but without running it immediately."""


def _numbered_songs() -> tuple[list, list]:
    """
    (awaiting artwork, ready to publish), each in the order they'll be taken
    (/next pins first, then the `order` setting), held songs last. One
    numbering for /queue, /listen, /delete, /rescene, /next, /hold and /unhold.
    """
    from services import settings, songstore

    order = settings.get("order")
    return (songstore.ordered(songstore.list_songs(songstore.STATUS_AWAITING_ART), order, include_held=True),
            songstore.ordered(songstore.list_songs(songstore.STATUS_READY), order, include_held=True))


def _queue_summary_text() -> str:
    import time as _time

    from services import settings, songstore

    awaiting, ready = _numbered_songs()
    published = songstore.list_songs(songstore.STATUS_PUBLISHED)

    def mark(s: dict) -> str:
        return "📌 " if s.get("pinned_at") else ("⏸ " if s.get("held") else "")

    lines = []
    if not awaiting and not ready:
        lines.append("Queue is empty — nothing awaiting artwork or ready to publish.")
    else:
        if awaiting:
            lines.append(f"🎼 Awaiting artwork ({len(awaiting)}), in the order they'll be offered:")
            for i, s in enumerate(awaiting, 1):
                age_h = (_time.time() - s.get("created_at", _time.time())) / 3600
                lines.append(f"  {i}. {mark(s)}{s['song_name']} — {s['genre']} ({age_h:.0f}h old)")
        if ready:
            offset = len(awaiting)
            lines.append(f"\n🎨 Ready to publish ({len(ready)}), in publishing order:")
            for i, s in enumerate(ready, 1):
                stamp = s.get("art_attached_at", s.get("created_at", _time.time()))
                age_h = (_time.time() - stamp) / 3600
                lines.append(f"  {offset + i}. {mark(s)}{s['song_name']} — {s['genre']} ({age_h:.0f}h since art)")

    lines.append(f"\n✅ Published total: {len(published)}")
    lines.append(f"Order: {settings.get('order')} first | Daily upload limit: {_daily_upload_limit()} | "
                 f"Artwork backlog cap: {_max_awaiting_art()}")
    if awaiting or ready:
        lines.append("\n📌 = pinned with /next, ⏸ = held. /listen <n> previews a song.")
    return "\n".join(lines)


def _apply_setting(name: str, value: str) -> str:
    """/set and its shortcuts: change or reset one setting, and say what it is now."""
    from services import settings

    try:
        if value.lower() in ("reset", "default", "clear"):
            now = settings.reset(name)
            verb = "reset to"
        elif value == "?":
            return f"{name} = {settings.get(name)}\n{settings.SETTINGS[name].help}"
        else:
            now = settings.set_value(name, value)
            verb = "set to"
    except (ValueError, KeyError) as exc:
        return str(exc).strip("'")
    volume.commit()
    return f"{name} {verb} {now}."


def _status_text() -> str:
    """/status: the queue, what goes next, and every setting, in one message."""
    from services import settings

    awaiting, ready = _numbered_songs()
    nxt_art = next((s for s in awaiting if not s.get("held")), None)
    nxt_pub = next((s for s in ready if not s.get("held")), None)
    lines = [_queue_summary_text(), ""]
    lines.append(f"Next artwork: {nxt_art['song_name'] if nxt_art else '(none waiting)'}")
    lines.append(f"Next to publish: {nxt_pub['song_name'] if nxt_pub else '(none ready)'}")
    lines.append("")
    lines.append("⚙️ Settings:")
    lines += [f"  {line.splitlines()[0]}" for line in settings.describe()]
    lines.append("\n/settings explains each one; /set <name> <value> changes it.")
    return "\n".join(lines)


def _nth_active_song(idx: int) -> dict | None:
    """The song number <idx> in /queue (see _numbered_songs)."""
    awaiting, ready = _numbered_songs()
    combined = awaiting + ready
    if 1 <= idx <= len(combined):
        return combined[idx - 1]
    return None


def _pending_art_songs() -> list:
    """Songs still to be drawn — the numbering /queue shows and /rescene uses."""
    awaiting, ready = _numbered_songs()
    return awaiting + ready


def _pending_shorts() -> list:
    """Songs with a Short still to come — the numbering /shorts and /short use."""
    from services import songstore

    return [m for m in songstore.list_songs() if songstore.short_pending(m)]


def _handle_callback(cq: dict) -> None:
    """A tap on one of the Short-option buttons: "pk|<run_id>|<index or x>"."""
    from services import songstore

    reply = "Ignored."
    owner = _owner_chat_id()
    parts = (cq.get("data") or "").split("|")

    if owner is None or cq.get("from", {}).get("id") != owner:
        reply = "Not your bot."
    elif len(parts) == 3 and parts[0] == "pk":
        run_id, choice = parts[1], parts[2]
        try:
            meta = songstore.read_meta(run_id)
            if (meta.get("short") or {}).get("status") == songstore.SHORT_PUBLISHED:
                reply = "That Short is already published."
            else:
                meta = songstore.set_short_choice(run_id, "skip" if choice == "x" else int(choice))
                volume.commit()
                reply = ("No Short for this one." if choice == "x"
                         else f"Option {int(choice) + 1} it is.")
                msg = cq.get("message") or {}
                if msg:
                    _telegram_api(
                        "editMessageText",
                        chat_id=msg["chat"]["id"], message_id=msg["message_id"],
                        text=f"\"{meta['song_name']}\": {reply}",
                    )
        except FileNotFoundError:
            reply = "That song no longer exists."
        except Exception as exc:
            reply = f"Could not save that: {exc}"

    elif len(parts) == 3 and parts[0] == "os":
        reply = _handle_oldshort_tap(parts[1], parts[2], owner, cq.get("message") or {})

    elif len(parts) == 3 and parts[0] == "da":
        reply = _handle_delete_all_tap(parts[1], parts[2], cq.get("message") or {})

    _telegram_api("answerCallbackQuery", callback_query_id=cq["id"], text=reply)


DELETE_ALL_CONFIRM_SECONDS = 600     # an old "Yes, delete all" button stops working after this


def _delete_all_prompt() -> tuple[str, dict | None]:
    """The /delete_all message: what would go, with Yes / Cancel buttons (none if the queue is empty)."""
    import time

    from services import songstore

    waiting = songstore.list_songs(songstore.STATUS_AWAITING_ART)
    ready = songstore.list_songs(songstore.STATUS_READY)
    songs = waiting + ready
    if not songs:
        return "The queue is already empty: no songs are waiting for artwork or ready to publish.", None

    lines = [f"Delete ALL {len(songs)} queued song(s)? This removes their audio, artwork and records for good."]
    if waiting:
        lines += ["", f"Awaiting artwork ({len(waiting)}):"]
        lines += [f"  • {m['song_name']} ({m.get('genre', '')})" for m in waiting]
    if ready:
        lines += ["", f"Ready to publish, artwork done ({len(ready)}):"]
        lines += [f"  • {m['song_name']} ({m.get('genre', '')})" for m in ready]
    lines += ["", "Published songs, and any brief you've queued for the next song, are not touched."]
    stamp = int(time.time())
    buttons = {"inline_keyboard": [[
        {"text": f"🗑 Yes, delete all {len(songs)}", "callback_data": f"da|yes|{stamp}"},
        {"text": "Cancel", "callback_data": f"da|no|{stamp}"},
    ]]}
    return "\n".join(lines)[:3900], buttons


def _handle_delete_all_tap(action: str, stamp: str, msg: dict) -> str:
    """A tap on /delete_all's Yes or Cancel. Deletes every song not yet published."""
    import time

    from services import songstore

    def finish(text: str) -> str:
        if msg:      # replace the question and drop the buttons, so it can't be tapped twice
            _telegram_api("editMessageText", chat_id=msg["chat"]["id"], message_id=msg["message_id"],
                          text=text, reply_markup={"inline_keyboard": []})
        return text[:190]

    if action != "yes":
        return finish("Cancelled. Nothing was deleted.")
    if not stamp.isdigit() or time.time() - int(stamp) > DELETE_ALL_CONFIRM_SECONDS:
        return finish("That confirmation is too old, so nothing was deleted. Send /delete_all again.")

    volume.reload()
    songs = songstore.list_songs(songstore.STATUS_AWAITING_ART) + songstore.list_songs(songstore.STATUS_READY)
    gone = [m["song_name"] for m in songs if songstore.delete_song(m["run_id"])]
    volume.commit()
    if not gone:
        return finish("The queue was already empty. Nothing was deleted.")
    return finish(f"Deleted {len(gone)} queued song(s): " + ", ".join(gone) + ".")


def _handle_oldshort_tap(vid: str, action: str, owner: int, msg: dict) -> str:
    import shutil

    job = _read_job(vid)
    if not job:
        return "That Short is gone (discarded, or never made)."
    status = job.get("status")
    if status == "published":
        return "Already published."
    if status == "publishing":
        return "Already publishing."

    if action == "pub":
        job["status"] = "publishing"
        _write_job(job)
        volume.commit()
        old_short_publish.spawn(owner, vid)
        note = "Publishing — the link follows shortly."
    elif action == "nx":
        old_short_make.spawn(owner, job["vid"], int(job.get("k", 0)) + 1)
        note = "Rendering the next option — a new preview is on its way."
    elif action == "del":
        shutil.rmtree(_oldshort_dir(vid), ignore_errors=True)
        volume.commit()
        note = "Discarded."
    else:
        return "Ignored."

    # Strip the buttons so an old preview can't be tapped twice.
    if msg:
        _telegram_api(
            "editMessageCaption",
            chat_id=msg["chat"]["id"], message_id=msg["message_id"],
            caption=f"{msg.get('caption', '')}\n\n→ {note}",
            reply_markup={"inline_keyboard": []},
        )
    return note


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

    if update.get("callback_query"):
        _handle_callback(update["callback_query"])
        return {"ok": True}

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

    elif cmd in ("queue", "list"):
        _telegram_send(chat_id, _queue_summary_text())

    elif cmd == "status":
        _telegram_send(chat_id, _status_text())

    elif cmd in ("next", "pin", "hold", "unhold"):
        arg = rest.strip()
        song = _nth_active_song(int(arg)) if arg.isdigit() else None
        if song is None:
            _telegram_send(chat_id, f"Usage: /{cmd} <number> (see /queue for the numbers).")
        else:
            from services import songstore
            name = song["song_name"]
            if cmd in ("next", "pin"):
                songstore.pin(song["run_id"])
                note = f"📌 \"{name}\" is next, for artwork and for publishing."
            elif cmd == "hold":
                songstore.set_held(song["run_id"], True)
                note = f"⏸ \"{name}\" is held: no artwork prompt and no publishing until /unhold."
            else:
                songstore.set_held(song["run_id"], False)
                note = f"\"{name}\" is back in the queue."
            volume.commit()
            _telegram_send(chat_id, note + "\n\n" + _queue_summary_text())

    elif cmd == "order":
        _telegram_send(chat_id, _apply_setting("order", rest.strip() or "?"))

    elif cmd == "settings":
        from services import settings
        _telegram_send(chat_id, "⚙️ Settings (change with /set <name> <value>, or /set <name> reset):\n\n"
                                + "\n".join(settings.describe()))

    elif cmd == "set":
        parts = rest.split()
        if len(parts) != 2:
            _telegram_send(chat_id, "Usage: /set <name> <value>, or /set <name> reset. See /settings.")
        else:
            _telegram_send(chat_id, _apply_setting(parts[0].lower(), parts[1]))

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
        if rest.strip().lower() == "all":              # "/delete all" means /delete_all
            text, buttons = _delete_all_prompt()
            _telegram_send(chat_id, text, buttons)
        elif not rest.strip().isdigit():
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

    elif cmd in ("delete_all", "deleteall", "clearqueue"):
        text, buttons = _delete_all_prompt()
        _telegram_send(chat_id, text, buttons)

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

    elif cmd == "shorts":
        from services.highlights import fmt_time

        waiting = _pending_shorts()
        if not waiting:
            _telegram_send(chat_id, "No Shorts waiting.")
        else:
            lines = [f"✂️ Shorts waiting ({len(waiting)}), limit {_daily_short_limit()}/day:"]
            for i, m in enumerate(waiting, 1):
                short = m["short"]
                k = short.get("choice")
                c = short["candidates"][k if k is not None else 0]
                picked = f"option {k + 1}" if k is not None else "option 1 (auto)"
                where = "full video up" if m.get("status") == "published" else "full video not out yet"
                lines.append(f"  {i}. {m['song_name']} — {picked}, "
                             f"{fmt_time(c['start'])}-{fmt_time(c['end'])} ({where})")
            lines.append("\n/short <number> to hear the options again and re-pick.")
            _telegram_send(chat_id, "\n".join(lines))

    elif cmd == "short":
        waiting = _pending_shorts()
        if not rest.strip().isdigit() or not 1 <= int(rest.strip()) <= len(waiting):
            _telegram_send(chat_id, "Usage: /short <number> — see /shorts for the numbers.")
        else:
            _send_short_candidates(waiting[int(rest.strip()) - 1], chat_id=chat_id)

    elif cmd == "oldshort":
        vid = _youtube_id(rest)
        if not vid:
            _telegram_send(chat_id, "Usage: /oldshort <YouTube link> — the video must be Public or Unlisted.")
        else:
            old_short_make.spawn(chat_id, rest.strip())
            _telegram_send(chat_id, "Pulling that video — the Short preview arrives here in a few minutes. "
                                    "Nothing is published until you tap Publish.")

    elif cmd == "oldshorts":
        from pathlib import Path as _Path

        root = _Path(OLDSHORT_ROOT)
        jobs = [_read_job(p.name) for p in sorted(root.iterdir())] if root.is_dir() else []
        waiting = [j for j in jobs if j and j.get("status") in ("review", "publishing")]
        if not waiting:
            _telegram_send(chat_id, "No old-video Shorts waiting for a decision.")
        else:
            lines = ["Old-video Shorts waiting:"]
            for j in waiting:
                lines.append(f"  • {j.get('title', j['vid'])} — {j['status']} ({j.get('url') or j['vid']})")
            lines.append("\nSend /oldshort <link or id> again to get its preview and buttons back.")
            _telegram_send(chat_id, "\n".join(lines))

    elif cmd == "rescene":
        songs = _pending_art_songs()
        if not rest.strip().isdigit() or not 1 <= int(rest.strip()) <= len(songs):
            _telegram_send(chat_id, "Usage: /rescene <number> — see /queue for the numbers. "
                                    "Rolls a fresh look for a song that has no artwork yet.")
        else:
            rescene.spawn(songs[int(rest.strip()) - 1]["run_id"], chat_id)
            _telegram_send(chat_id, "Rolling a new look — the new scene arrives in a moment.")

    elif cmd == "cut":
        from services import songstore
        from services.audio import probe_duration
        from services.highlights import cut_clip, fmt_time, parse_span

        bits = rest.split(None, 1)
        waiting = _pending_shorts()
        if len(bits) < 2 or not bits[0].isdigit() or not 1 <= int(bits[0]) <= len(waiting):
            _telegram_send(chat_id, "Usage: /cut <number> <start>-<end>, e.g. /cut 1 1:30-2:00\n"
                                    "See /shorts for the numbers. Up to 3 minutes.")
        else:
            meta = waiting[int(bits[0]) - 1]
            run_id = meta["run_id"]
            audio = songstore.song_dir(run_id) / songstore.AUDIO_NAME
            if not audio.is_file():
                _telegram_send(chat_id, "That song's audio is gone, so it can't be re-cut.")
            else:
                try:
                    start, end = parse_span(bits[1], probe_duration(audio))
                except ValueError as exc:
                    _telegram_send(chat_id, str(exc))
                else:
                    meta, idx = songstore.add_short_candidate(
                        run_id, {"start": round(start, 3), "end": round(end, 3),
                                 "duration": round(end - start, 3), "custom": True})
                    songstore.set_short_choice(run_id, idx)
                    clip = cut_clip(audio, start, end,
                                    songstore.song_dir(run_id) / songstore.short_candidate_name(idx))
                    volume.commit()
                    _telegram_send_audio(chat_id, clip,
                                         f"{meta['song_name']} - your cut ({fmt_time(start)}-{fmt_time(end)})")
                    _telegram_send(chat_id, f"Locked in: {fmt_time(start)}-{fmt_time(end)} "
                                            f"({end - start:.0f}s) is what gets published. "
                                            f"/cut again to change it, or /short {bits[0]} to go back to the "
                                            "suggested options.")

    elif cmd == "oldcut":
        bits = rest.split(None, 1)
        vid = _youtube_id(bits[0]) if bits else None
        if len(bits) < 2 or not vid:
            _telegram_send(chat_id, "Usage: /oldcut <link or id> <start>-<end>, e.g. "
                                    "/oldcut 9NFymiJutGQ 1:30-2:00 (up to 3 minutes)")
        else:
            from services.highlights import parse_span

            try:
                start, end = parse_span(bits[1])
            except ValueError as exc:
                _telegram_send(chat_id, str(exc))
            else:
                old_short_make.spawn(chat_id, vid, 0, [start, end])
                _telegram_send(chat_id, "Rendering your cut — the preview arrives shortly.")

    elif cmd == "shortlimit":
        arg = rest.strip().lower()
        if arg in ("reset", "default", "clear"):
            _write_int_override(SHORT_LIMIT_OVERRIDE_PATH, None)
            _telegram_send(chat_id, f"Daily Short limit reset to default ({_daily_short_limit()}).")
        elif arg.isdigit():
            _write_int_override(SHORT_LIMIT_OVERRIDE_PATH, int(arg))
            _telegram_send(chat_id, f"Daily Short limit set to {arg}.")
        else:
            _telegram_send(chat_id, "Usage: /shortlimit <number>, or /shortlimit reset")

    elif cmd == "shortdelay":
        arg = rest.strip().lower().rstrip("h")
        if arg in ("reset", "default", "clear"):
            _write_int_override(SHORT_DELAY_OVERRIDE_PATH, None)
            _telegram_send(chat_id, f"Short delay reset to default ({_short_delay_hours()} h after the video).")
        elif arg.isdigit() and int(arg) <= 72:
            _write_int_override(SHORT_DELAY_OVERRIDE_PATH, int(arg))
            when = "together with the video" if int(arg) == 0 else f"{arg} h after the video"
            _telegram_send(chat_id, f"Shorts now go public {when}.")
        else:
            _telegram_send(chat_id, "Usage: /shortdelay <hours 0-72>, or /shortdelay reset "
                                    f"(now: {_short_delay_hours()} h)")

    elif cmd == "share":
        from services import social_bridge

        waiting = social_bridge.pending()
        if not _sharing_enabled():
            _telegram_send(chat_id, "Sharing is off. Turn it on with /sharing on.")
        elif not waiting:
            _telegram_send(chat_id, "No Shorts are waiting to be shared.")
        else:
            share_pass.spawn()
            names = "\n".join(f"  • {w.get('name') or w.get('title')}" for w in waiting)
            _telegram_send(chat_id, f"Checking {len(waiting)} Short(s) now:\n{names}\n\n"
                                    "Any that are public get posted to Facebook and Instagram; "
                                    "private ones keep waiting.")

    elif cmd == "sharing":
        arg = rest.strip().lower()
        if arg in ("on", "off"):
            _write_int_override(SHARING_OVERRIDE_PATH, arg)
            _telegram_send(chat_id, "Sharing is on: each Short is posted to Facebook and Instagram once it's public."
                           if arg == "on" else "Sharing is off: nothing is posted to Facebook or Instagram.")
        else:
            _telegram_send(chat_id, f"Sharing is {'on' if _sharing_enabled() else 'off'}. Usage: /sharing on | off")

    elif cmd == "bgloop":
        arg = rest.strip().lower()
        if arg in BG_LOOP_MODES:
            _write_int_override(BG_LOOP_OVERRIDE_PATH, arg)
            _telegram_send(chat_id, {
                "lightning": "Video backgrounds: animated loop, Lightning (4 steps, ~$0.30 a video).",
                "full": "Video backgrounds: animated loop, full 40-step version (~$1 a video).",
                "off": "Video backgrounds: the still artwork, no animation.",
            }[arg])
        elif arg in ("reset", "default"):
            _write_int_override(BG_LOOP_OVERRIDE_PATH, None)
            _telegram_send(chat_id, f"Video backgrounds reset to the default: {_bg_loop_mode()}.")
        else:
            _telegram_send(chat_id, f"Video backgrounds are currently: {_bg_loop_mode()}.\n"
                                    "Usage: /bgloop lightning | full | off | reset")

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

    from services import settings

    volume.reload()
    songs = songstore.list_songs(status if status != "all" else None)
    if status in (songstore.STATUS_AWAITING_ART, songstore.STATUS_READY):
        # In the order they'll be taken (pins, then the `order` setting);
        # held songs are left out, so the art agent never offers them.
        songs = songstore.ordered(songs, settings.get("order"))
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
                # What the YouTube title and description are built from, so
                # the workstation can show and edit them (local_art.py).
                "tagline": s.get("tagline", ""),
                "description": s.get("description", ""),
                "tags": s.get("tags", []),
                "pinned": bool(s.get("pinned_at")),
            }
            for s in songs
        ],
    }


# The parts of a song's record the workstation may change before it is
# published. Everything else (audio, scene, Short picks, status) is off limits.
EDITABLE_DETAILS = ("song_name", "genre", "tagline", "description", "tags")


def _clean_details(changes: dict) -> dict:
    """Validate edited details; raises ValueError saying what's wrong."""
    unknown = sorted(set(changes) - set(EDITABLE_DETAILS))
    if unknown:
        raise ValueError(f"can't change: {', '.join(unknown)}")
    clean = {}
    for key, value in changes.items():
        if key == "tags":
            if not isinstance(value, (list, tuple)):
                raise ValueError("tags must be a list")
            tags = [str(t).strip().lstrip("#").strip() for t in value]
            clean["tags"] = [t for i, t in enumerate(tags) if t and t.lower() not in {x.lower() for x in tags[:i]}]
        else:
            clean[key] = " ".join(str(value).split()) if key != "description" else str(value).strip()
    if "song_name" in clean and not clean["song_name"]:
        raise ValueError("the song needs a name")
    if "genre" in clean and not clean["genre"]:
        raise ValueError("the song needs a genre")
    return clean


@app.function(image=cpu_image, volumes={"/data": volume}, secrets=secrets)
def update_song_details(run_id: str, changes: dict) -> dict:
    """
    Save name / genre / catchy line / description / tags edited on the
    workstation, so the title, description and Short that publish_pass builds
    use them. Only for songs not yet published: after that the title is on
    YouTube, where this pipeline's login can't edit it.
    """
    from services import songstore

    volume.reload()
    if not songstore.song_dir(run_id).is_dir():
        raise FileNotFoundError(f"No such song: {run_id}")
    meta = songstore.read_meta(run_id)
    if meta.get("status") == songstore.STATUS_PUBLISHED:
        raise ValueError(f"{meta.get('song_name')} is already published; edit it in YouTube Studio")

    clean = _clean_details(changes)
    changed = {k: v for k, v in clean.items() if meta.get(k) != v}
    if changed:
        meta.update(changed)
        meta["details_edited_at"] = __import__("time").time()
        songstore.write_meta(run_id, meta)
        volume.commit()
        print(f"{run_id}: updated {', '.join(changed)}")
    # A plain preview: _video_title would write a missing catchy line with the
    # LLM, which a save has no business doing.
    title = " - ".join(str(meta.get(k) or "").strip() for k in ("song_name", "genre", "tagline")
                       if str(meta.get(k) or "").strip())[:YOUTUBE_TITLE_LIMIT]
    return {"run_id": run_id, "changed": sorted(changed), "title": title,
            **{k: meta.get(k) for k in EDITABLE_DETAILS}}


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
    # Never pull a published song back to `ready`: the next publish pass would
    # upload it to YouTube a second time. (Replacing the artwork of a song
    # that is already `ready` is fine: the video is only rendered at publish.)
    if meta.get("status") == songstore.STATUS_PUBLISHED:
        raise ValueError(f"{meta.get('song_name')} is already published; its artwork can't be changed here")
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
    _safe_prepare_short(run_id)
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
    elif action == "oldshort":
        if not request:
            raise SystemExit("Pass the video: --action oldshort --request <YouTube link>")
        job = old_short_make.remote(None, request)
        print(job.get("error") or f"Preview for \"{job.get('title')}\" sent to Telegram — "
                                    "tap Publish there to release it.")
    elif action == "shortprep":
        for item in shorts_backfill.remote():
            if "error" in item:
                print(f"  {item['song_name']}: FAILED — {item['error']}")
                continue
            spans = ", ".join(f"{c['start']:.0f}-{c['end']:.0f}s" for c in item["candidates"])
            print(f"  {item['song_name']}: {spans}")
        print("Options sent to Telegram.")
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
            f"Unknown action {action!r} — use 'song', 'publish', 'shortprep', 'oldshort', 'lmtest' or 'lmbench'"
        )
