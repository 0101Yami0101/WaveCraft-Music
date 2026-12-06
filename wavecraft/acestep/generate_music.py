"""
Client for the AceStep-1.5 REST API server (`acestep-api`), not its Gradio
UI. The Gradio app exposes its internals as auto-numbered `/lambda_N`
endpoints that renumber on any UI change — two of them had already drifted
from what this file originally called (a removed "text to metadata"
endpoint, and checkpoint-argument semantics that changed). The REST API is
what AceStep ships specifically to avoid that: a documented, versioned
contract (`GenerateMusicRequest`), auto-downloads its own checkpoints, and
auto-initializes at server startup — no separate init call needed at all.

Contract (from acestep/api_server.py in the AceStep-1.5 source):
    POST /release_task    body: GenerateMusicRequest fields as JSON
                          -> {"data": {"task_id": ..., "status": "queued"}}
    POST /query_result    body: {"task_id_list": '["<id>"]'}
                          -> {"data": [{"status": 0|1|2, "file": <path>, ...}]}
                             0 = queued/running, 1 = succeeded, 2 = failed
    GET  /health          -> {"data": {"models_initialized": bool}}
"""
import json
import time

import requests

from config import env_bool as _env_bool
from config import env_float as _env_float
from config import env_int as _env_int
from config import env_str as _env_str

_POLL_INTERVAL_SEC = 3
_JOB_TIMEOUT_SEC = _env_int("ACESTEP_JOB_TIMEOUT_SEC", 1800)

# AceStep renders a fixed-length canvas and pads whatever the song does not
# fill, so this is a ceiling to compose within, not the finished length —
# services/audio.py trims the dead air afterwards. Erring long is safe
# (trimmed away); erring short truncates the song mid-phrase, so the floor
# stays generous.
_MIN_DURATION = _env_float("ACESTEP_MIN_DURATION", 150.0)
_MAX_DURATION = _env_float("ACESTEP_MAX_DURATION", 240.0)

class AceStepGenerator:
    def __init__(self, base_url=None):
        self.base_url = (base_url or _env_str("ACESTEP_BASE_URL", "http://127.0.0.1:7860")).rstrip("/")
        self.initialized = True  # the server initializes itself at startup

    # Kept for interface compatibility with the pipeline — the REST server
    # loads its models during its own startup lifespan, before it ever
    # accepts a connection, so there is nothing left to do here beyond
    # confirming that actually happened.
    def initialize(self, checkpoint_path=None):
        resp = requests.get(f"{self.base_url}/health", timeout=30)
        resp.raise_for_status()
        data = resp.json().get("data", {})
        if not data.get("models_initialized"):
            raise RuntimeError(f"AceStep server is up but models are not initialized: {data}")
        print("AceStep server ready:", data)

    def generate_song(self, query, lyrics=None):
        """
        `lyrics`, when given, is sung verbatim — caption/bpm/key/time
        signature are still composed by the LLM to match `query`'s mood.
        """
        metadata = self.generate_metadata(query, lyrics)
        result = self.generate_audio(metadata)
        result["lyrics"] = metadata["lyrics"]
        return result

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    # AceStep-1.5's own "compose caption/lyrics from a free-text brief"
    # feature does not exist in its current API (its generate_music service
    # takes caption/lyrics/bpm as INPUTS, not something it derives from a
    # request string) — so this uses the LLM backend the rest of the
    # pipeline already relies on (services/llm.py) instead.
    _METADATA_SCHEMA = {
        "type": "OBJECT",
        "properties": {
            "caption": {"type": "STRING"},
            "lyrics": {"type": "STRING"},
            "bpm": {"type": "INTEGER"},
            "key": {"type": "STRING"},
            "time_signature": {"type": "STRING"},
            "duration_seconds": {"type": "INTEGER"},
        },
        "required": ["caption", "lyrics", "bpm", "key", "time_signature", "duration_seconds"],
    }

    _FIXED_LYRICS_SCHEMA = {
        "type": "OBJECT",
        "properties": {
            k: v for k, v in _METADATA_SCHEMA["properties"].items() if k != "lyrics"
        },
        "required": ["caption", "bpm", "key", "time_signature", "duration_seconds"],
    }

    def generate_metadata(self, query, lyrics=None):
        from services import llm as _llm

        if lyrics:
            return self._metadata_for_lyrics(query, lyrics)

        print("Generating metadata via LLM...")
        prompt = f"""You are composing control parameters for an AI music generation model.

USER REQUEST: {query}

Return ONLY valid JSON with this exact structure:
{{
  "caption": "a dense, comma-separated tag string describing genre, instruments, mood and vocal style",
  "lyrics": "full song lyrics with [verse], [chorus], [bridge] section markers",
  "bpm": 120,
  "key": "C Major",
  "time_signature": "4/4",
  "duration_seconds": 180
}}

Requirements:
- caption: 10-18 comma-separated tags. Cover, in this order: genre and subgenre, lead
  instrumentation, rhythm/groove feel, vocal type and delivery, production character
  (e.g. "warm analog tape", "tight modern mix", "lo-fi room reverb"), and overall mood.
  Concrete sonic descriptors only — no sentences, no story, no adjectives about the
  listener's feelings.
- lyrics: 2-3 verses with a repeated chorus, matching the requested mood and instrumentation.
  Use [inst] for instrumental passages the request asks for. Use whatever section markers
  suit THIS song — if the request asks for a guitar riff intro or a flute break, say so in
  the marker (e.g. "[Guitar Riff Intro]", "[Flute Solo]") rather than forcing a generic shape.
- bpm: an integer tempo that fits the requested genre and energy.
- key: a real musical key and mode, e.g. "C Major", "A Minor".
- time_signature: almost always "4/4" unless the request clearly implies otherwise.
- duration_seconds: how long THIS song should actually run, given the lyrics you just wrote
  and the tempo you chose. Count the sections: a verse or chorus at your bpm is roughly
  25-40 seconds. Add an intro and outro. Be honest — an over-estimate leaves dead air at the
  end, an under-estimate cuts the song off mid-phrase. Between {_MIN_DURATION:.0f} and {_MAX_DURATION:.0f}.
- RETURN ONLY VALID JSON"""

        data = _llm.chat_json(prompt, temperature=0.9, schema=self._METADATA_SCHEMA)
        return self._finish_metadata(data, str(data["lyrics"]).replace("\\n", "\n"))

    def _metadata_for_lyrics(self, query, lyrics):
        """
        Lyrics are already written (yours, or services/lyric_writer.py's), so
        only the controls are composed, and the length is sized to THESE
        lyrics rather than to a set the LLM would have written and thrown away.
        """
        from services import llm as _llm

        print("Generating metadata for the supplied lyrics via LLM...")
        prompt = f"""You are composing control parameters for an AI music generation model.
The lyrics are already written; do not change them.

USER REQUEST (the sound): {query}

LYRICS:
{lyrics}

Return ONLY valid JSON:
{{
  "caption": "a dense, comma-separated tag string describing genre, instruments, mood and vocal style",
  "bpm": 120,
  "key": "C Major",
  "time_signature": "4/4",
  "duration_seconds": 180
}}

Requirements:
- caption: 10-18 comma-separated tags. Cover, in this order: genre and subgenre, lead
  instrumentation, rhythm/groove feel, vocal type and delivery, production character, and
  overall mood. Concrete sonic descriptors only, no sentences.
- bpm, key, time_signature: use the ones the request states, if it states them; otherwise
  choose ones that fit the genre and energy.
- duration_seconds: how long THESE lyrics take to perform at that tempo. Count every section,
  including the bracketed instrumental ones (intros, solos, breaks, builds usually take
  8-20 seconds each). Be honest: an over-estimate leaves dead air, an under-estimate cuts the
  song off. Between {_MIN_DURATION:.0f} and {_MAX_DURATION:.0f}.
- RETURN ONLY VALID JSON"""
        data = _llm.chat_json(prompt, temperature=0.5, schema=self._FIXED_LYRICS_SCHEMA)
        return self._finish_metadata(data, lyrics)

    def _finish_metadata(self, data, lyrics):
        # An explicit ACESTEP_META_DURATION still wins, for pinning the old
        # fixed-length behaviour; otherwise the length is the one the LLM
        # sized to the lyrics it just wrote, clamped to sane bounds.
        pinned = _env_float("ACESTEP_META_DURATION", 0.0)
        if pinned > 0:
            duration = pinned
        else:
            duration = max(_MIN_DURATION, min(_MAX_DURATION, float(data["duration_seconds"])))

        metadata = {
            "caption": data["caption"],
            "lyrics": lyrics,
            "bpm": int(data["bpm"]),
            "duration": duration,
            "key": data["key"],
            "vocal_language": _env_str("ACESTEP_META_VOCAL_LANG", "en"),
            "time_signature": data["time_signature"],
        }

        print(
            f"Metadata: caption={metadata['caption'][:80]}... "
            f"bpm={metadata['bpm']} key={metadata['key']} canvas={duration:.0f}s"
        )
        return metadata

    # ------------------------------------------------------------------
    # Audio
    # ------------------------------------------------------------------

    def generate_audio(self, metadata):
        print("Submitting generation job...")

        # Field names and defaults follow GenerateMusicRequest
        # (acestep/api/http/release_task_models.py) directly, rather than
        # the ~50 positional param_N guesses the old Gradio-lambda call
        # needed — this schema is documented and versioned.
        payload = {
            "prompt": metadata["caption"],
            "lyrics": metadata["lyrics"],
            "bpm": metadata["bpm"],
            "key_scale": metadata["key"],
            "time_signature": metadata["time_signature"],
            "vocal_language": metadata["vocal_language"],
            "audio_duration": metadata["duration"],
            "task_type": "text2music",
            "audio_format": _env_str("ACESTEP_AUDIO_FORMAT", "mp3"),
            # 8 steps is not a speed compromise here: acestep-v15-turbo is a
            # distilled model trained for exactly 8, and raising it degrades
            # output rather than improving it. Turbo also has no CFG, so
            # guidance_scale and `shift` are inert — they are still sent,
            # and only start mattering if ACESTEP_CONFIG_PATH is pointed at
            # a base/sft checkpoint (those want ~50 steps).
            "inference_steps": _env_int("ACESTEP_INFERENCE_STEPS", 8),
            "guidance_scale": _env_float("ACESTEP_GUIDANCE_SCALE", 7.0),
            "use_random_seed": _env_bool("ACESTEP_USE_RANDOM_SEED", True),
            # With thinking on, the 5Hz LM writes the composition (the audio
            # codes the DiT then realises) — so on turbo these LM sampling
            # knobs, not the diffusion ones, are what actually move quality.
            "thinking": _env_bool("ACESTEP_THINKING", True),
            "lm_temperature": _env_float("ACESTEP_LM_TEMPERATURE", 0.85),
            "lm_cfg_scale": _env_float("ACESTEP_LM_CFG_SCALE", 2.5),
            "lm_top_p": _env_float("ACESTEP_LM_TOP_P", 0.9),
            "lm_repetition_penalty": _env_float("ACESTEP_LM_REPETITION_PENALTY", 1.0),
            # Off on purpose. With use_cot_caption on (AceStep's own
            # default), the 5Hz LM rewrites the caption and its version
            # REPLACES the one sent here:
            #     if params.use_cot_caption:
            #         dit_input_caption = lm_generated_metadata.get("caption", dit_input_caption)
            #     (acestep/inference.py)
            # Everything specific in the brief — "flute ad-libs in the
            # middle", "guitar riff intro" — lives in that caption, so
            # letting it be rewritten is what made those requests vanish.
            # The trade-off: the LM's own caption is arguably better shaped
            # for the DiT, so set ACESTEP_USE_COT_CAPTION=true to hand
            # phrasing back to it. bpm/key/duration/lyrics are unaffected
            # either way — those are only filled in when NOT supplied.
            "use_cot_caption": _env_bool("ACESTEP_USE_COT_CAPTION", False),
            "use_cot_language": _env_bool("ACESTEP_USE_COT_LANGUAGE", False),
            "infer_method": _env_str("ACESTEP_INFER_METHOD", "ode"),
            # Without this the server's own default batch size generates
            # multiple songs per job (observed: 2), silently doubling GPU
            # time for output the pipeline only ever uses one of.
            "batch_size": _env_int("ACESTEP_BATCH_SIZE", 1),
        }

        resp = requests.post(f"{self.base_url}/release_task", json=payload, timeout=60)
        resp.raise_for_status()
        envelope = resp.json()
        if envelope.get("error"):
            raise RuntimeError(f"AceStep rejected the job: {envelope['error']}")
        task_id = envelope["data"]["task_id"]
        print(f"Job queued: {task_id}")

        audio_path = self._poll_until_done(task_id)
        print("Audio generated:", audio_path)
        return {"audio_path": audio_path}

    @staticmethod
    def _resolve_audio_path(raw_path: str) -> str:
        """
        Turn whatever /v1/audio path AceStep returns into a real filesystem
        path.

        The server wraps local paths as "/v1/audio?path=<url-encoded-path>"
        for remote HTTP clients to fetch (see _path_to_audio_url in AceStep's
        api_server.py). We are running in the same container as the AceStep
        process, so the decoded path is directly readable — no HTTP round
        trip needed.
        """
        if "path=" in raw_path:
            from urllib.parse import parse_qs, urlparse

            query = parse_qs(urlparse(raw_path).query)
            decoded = query.get("path", [None])[0]
            if decoded:
                return decoded
        return raw_path

    def _poll_until_done(self, task_id: str) -> str:
        deadline = time.time() + _JOB_TIMEOUT_SEC
        while time.time() < deadline:
            resp = requests.post(
                f"{self.base_url}/query_result",
                json={"task_id_list": json.dumps([task_id])},
                timeout=30,
            )
            resp.raise_for_status()
            results = resp.json().get("data", [])
            if not results:
                raise RuntimeError(f"AceStep returned no result for task {task_id}")

            item = results[0]
            status = item.get("status")
            if status == 1:
                # Two response shapes exist: a finished job's "result" field
                # may be a JSON string wrapping a list of per-song dicts
                # (each with its own "file"), or "file" may sit directly on
                # `item`. Handle both rather than assume one.
                songs = item.get("result")
                if isinstance(songs, str):
                    try:
                        songs = json.loads(songs)
                    except json.JSONDecodeError:
                        songs = None

                raw_path = None
                if isinstance(songs, list) and songs:
                    raw_path = songs[0].get("file")
                if not raw_path:
                    raw_path = item.get("file")

                if not raw_path:
                    raise RuntimeError(f"AceStep job succeeded but returned no file: {item}")
                return self._resolve_audio_path(raw_path)
            if status == 2:
                raise RuntimeError(f"AceStep job failed: {item}")

            time.sleep(_POLL_INTERVAL_SEC)

        raise TimeoutError(f"AceStep job {task_id} did not finish within {_JOB_TIMEOUT_SEC}s")
