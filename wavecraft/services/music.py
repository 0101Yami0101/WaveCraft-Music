"""
Music generation.

Backends (MUSIC_BACKEND):
    local   AceStep v1.5-turbo's own REST API server (acestep-api), on this
            machine or on a Modal GPU function — needs CUDA. AceStep manages
            its own checkpoints and LM model (ACESTEP_CONFIG_PATH /
            ACESTEP_LM_MODEL_PATH). Free.
    fal     fal.ai's hosted ACE-Step. No GPU, no weights, no server
            lifecycle — about $0.036 for a three-minute song, so roughly a
            dollar a month at one song a day. Lyrics come from the LLM
            instead of AceStep's own language model.

Both return {"audio_path": str, "lyrics": str}, so the pipeline does not
care which one ran.
"""
import time

import requests

from config import MUSIC_BACKEND, TEMP_DIR, ensure_dirs, env_float, env_int, env_required, env_str
from services import llm

FAL_MODEL = env_str("FAL_MUSIC_MODEL", "fal-ai/ace-step")
FAL_STEPS = env_int("FAL_MUSIC_STEPS", 27)
FAL_GUIDANCE = env_float("FAL_MUSIC_GUIDANCE", 15.0)
FAL_DURATION = env_int("FAL_MUSIC_DURATION", 180)
FAL_POLL_TIMEOUT = env_int("FAL_POLL_TIMEOUT_SEC", 900)

_FAL_QUEUE = "https://queue.fal.run/{model}"

_COMPOSITION_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "tags": {"type": "STRING"},
        "lyrics": {"type": "STRING"},
    },
    "required": ["tags", "lyrics"],
}


# ============================================================
# LOCAL ACESTEP
# ============================================================

def _generate_local(request: str, lyrics: str | None = None) -> dict:
    """
    Drive the local AceStep REST API server, starting it if not already up.

    Which checkpoints and LM model it loads is AceStep's own concern, set
    via ACESTEP_CONFIG_PATH / ACESTEP_LM_MODEL_PATH — its startup lifespan
    downloads and initializes them before the server accepts a connection,
    so there is nothing to pass in here.

    The server is stopped again afterwards so it is not holding VRAM for the
    rest of the pipeline — which on a single-GPU box is what the video stage
    needs back.
    """
    from acestep.acestep_manager import is_acestep_running, start_acestep, stop_acestep
    from acestep.generate_music import AceStepGenerator

    proc = None
    try:
        if is_acestep_running():
            print("AceStep already running")
        else:
            proc = start_acestep()

        generator = AceStepGenerator()
        generator.initialize()
        return generator.generate_song(request, lyrics=lyrics)
    finally:
        if proc:
            stop_acestep(proc)


# ============================================================
# FAL.AI ACE-STEP
# ============================================================

def _compose_with_llm(request: str) -> dict:
    """Ask the LLM for genre tags and structured lyrics for the hosted model."""
    prompt = f"""You are a songwriter preparing input for a music generation model.

USER REQUEST: {request}

Return ONLY valid JSON with this exact structure:
{{
  "tags": "comma-separated genre, instrument and mood tags",
  "lyrics": "full song lyrics with [verse], [chorus] and [bridge] section markers"
}}

Requirements:
- tags: 5-10 comma-separated descriptors covering genre, instrumentation, tempo and mood. No sentences.
- lyrics: a complete song, 2-3 verses with a repeated chorus. Use [verse], [chorus], [bridge]
  markers on their own lines. Use [inst] for instrumental passages the request asks for.
- Match the requested mood and instrumentation precisely.
- RETURN ONLY VALID JSON"""

    composition = llm.chat_json(prompt, temperature=0.9, schema=_COMPOSITION_SCHEMA)
    print(f"  Tags: {composition['tags']}")
    return composition


def _fal_submit_and_wait(payload: dict) -> dict:
    """Submit to fal's queue and poll until the result is ready."""
    headers = {"Authorization": f"Key {env_required('FAL_KEY')}"}
    base = _FAL_QUEUE.format(model=FAL_MODEL)

    submit = requests.post(base, headers=headers, json=payload, timeout=60)
    submit.raise_for_status()
    queued = submit.json()

    status_url = queued.get("status_url") or f"{base}/requests/{queued['request_id']}/status"
    result_url = queued.get("response_url") or f"{base}/requests/{queued['request_id']}"

    deadline = time.time() + FAL_POLL_TIMEOUT
    while time.time() < deadline:
        status = requests.get(status_url, headers=headers, timeout=60).json()
        state = status.get("status")
        if state == "COMPLETED":
            result = requests.get(result_url, headers=headers, timeout=60)
            result.raise_for_status()
            return result.json()
        if state in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"fal job {state}: {status}")
        time.sleep(3)

    raise TimeoutError(f"fal job did not finish within {FAL_POLL_TIMEOUT}s")


def _generate_fal(request: str, lyrics: str | None = None) -> dict:
    ensure_dirs()
    composition = _compose_with_llm(request)
    if lyrics:
        composition["lyrics"] = lyrics

    print(f"Generating {FAL_DURATION}s of audio via {FAL_MODEL}...")
    result = _fal_submit_and_wait({
        "tags": composition["tags"],
        "lyrics": composition["lyrics"],
        "duration": FAL_DURATION,
        "number_of_steps": FAL_STEPS,
        "guidance_scale": FAL_GUIDANCE,
    })

    audio_url = result["audio"]["url"]
    suffix = ".wav" if "wav" in result["audio"].get("content_type", "") else ".mp3"
    run_id = str(result.get("seed", int(time.time())))
    audio_path = TEMP_DIR / f"{run_id}{suffix}"

    with requests.get(audio_url, stream=True, timeout=300) as stream:
        stream.raise_for_status()
        with open(audio_path, "wb") as fh:
            for chunk in stream.iter_content(chunk_size=1 << 16):
                fh.write(chunk)

    print(f"Audio generated: {audio_path}")
    return {"audio_path": str(audio_path), "lyrics": composition["lyrics"]}


# ============================================================
# PUBLIC API
# ============================================================

_BACKENDS = {
    "local": _generate_local,
    "fal": _generate_fal,
}


def generate_song(request: str, lyrics: str | None = None) -> dict:
    """
    Generate a song for `request`.

    `lyrics`, when given, is used verbatim instead of LLM-written lyrics —
    everything else (caption, bpm, key) is still auto-composed to match it.

    Returns {"audio_path": str, "lyrics": str}.
    """
    backend = _BACKENDS.get(MUSIC_BACKEND)
    if backend is None:
        raise RuntimeError(
            f"Unknown MUSIC_BACKEND '{MUSIC_BACKEND}'. Use one of: {', '.join(_BACKENDS)}"
        )
    result = backend(request, lyrics)

    # Both backends render a fixed-length canvas and pad whatever the song
    # does not fill, so the video used to run to the requested duration no
    # matter when the music stopped. Trimming here rather than in either
    # backend keeps the two consistent.
    from services.audio import tidy_generated_audio

    trim = tidy_generated_audio(result["audio_path"])
    if trim.get("trimmed"):
        print(f"  Trimmed: {trim['before']:.1f}s -> {trim['after']:.1f}s ({trim['reason']})")
    else:
        print(f"  No trim: {trim.get('reason')}")

    return result
