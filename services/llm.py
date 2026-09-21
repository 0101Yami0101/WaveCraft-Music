"""
Text generation — replaces the local Ollama server with a hosted free tier.

Backends (LLM_BACKEND):
    gemini  Google AI Studio. 1500 req/day free on 2.5-flash, no card.
            Supports native JSON mode, so the model cannot reply with prose.
    groq    Groq. 30 req/min free, no card. OpenAI-compatible, JSON mode.
    ollama  The original local server — kept so the pipeline still runs
            fully offline on the workstation.

All three are reached through chat_json(), which guarantees a dict back or
raises. The pipeline makes 2-4 calls per run, so every free tier above has
several hundred times the headroom needed for one song a day.
"""
import json
import os
import re
import time
from typing import Optional

import requests

from config import LLM_BACKEND, env_int, env_required, env_str

_TIMEOUT = env_int("LLM_TIMEOUT_SEC", 120)
_MAX_ATTEMPTS = env_int("LLM_MAX_ATTEMPTS", 3)

# gemini-2.5-flash is blocked for new API keys as of this writing (Google's
# own 404 names its replacement) - confirmed live against the actual API,
# not from documentation, which lags these deprecations.
GEMINI_MODEL = env_str("GEMINI_MODEL", "gemini-3.6-flash")
GROQ_MODEL = env_str("GROQ_MODEL", "llama-3.3-70b-versatile")
OLLAMA_MODEL = env_str("OLLAMA_MODEL", "mistral:7b-instruct")

_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
_OLLAMA_URL = "http://localhost:11434/api/chat"


# ============================================================
# JSON EXTRACTOR
# ============================================================

def extract_json(text: str):
    """
    Pull the first valid JSON value out of a model reply.

    Native JSON mode makes this a no-op on Gemini and Groq, but Ollama and
    the occasional markdown-fenced reply still need the fallbacks.
    """
    try:
        return json.loads(text)
    except Exception:
        pass

    # Strip markdown fences, then retry whole-string parsing.
    fenced = re.sub(r"^\s*```(?:json)?|```\s*$", "", text.strip(), flags=re.MULTILINE)
    try:
        return json.loads(fenced)
    except Exception:
        pass

    # Last resort: brace matching, so nested objects survive (the old
    # non-greedy regex truncated any JSON containing a sub-object).
    for opener, closer in (("{", "}"), ("[", "]")):
        start = fenced.find(opener)
        if start == -1:
            continue
        depth = 0
        for i, ch in enumerate(fenced[start:], start):
            if ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(fenced[start:i + 1])
                    except Exception:
                        break

    raise ValueError(f"Could not extract valid JSON from LLM output:\n{text[:500]}")


# ============================================================
# BACKENDS
# ============================================================

# Tried in order after GEMINI_MODEL itself. This is a same-key, same-provider
# fallback for demand-based 503s on one specific model — observed live from
# a Modal container (likely a busier regional pool than a home connection
# reaches) even while the model tested fine directly moments later. Cheaper
# and faster than waiting on cross-provider fallback to matter.
# Verified live against this key: gemini-flash-latest was itself 503'd
# (demand affects more than one model at once, not just GEMINI_MODEL) and
# gemini-2.5-flash-lite is blocked for new keys the same way gemini-2.5-flash
# was — these two were not.
_GEMINI_MODEL_FALLBACKS = ["gemini-3.1-flash-lite", "gemini-3.5-flash"]
_GEMINI_RETRYABLE_STATUS = {429, 500, 503}


def _gemini_request(model: str, prompt: str, temperature: float, schema: Optional[dict]) -> str:
    config: dict = {"temperature": temperature}
    if schema is not None:
        config["responseMimeType"] = "application/json"
        # An empty dict means "JSON mode, but let the model pick the shape".
        if schema:
            config["responseSchema"] = schema

    resp = requests.post(
        _GEMINI_URL.format(model=model),
        headers={"x-goog-api-key": env_required("GEMINI_API_KEY")},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": config,
        },
        timeout=_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()

    candidates = payload.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {payload}")
    parts = candidates[0].get("content", {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts)
    if not text.strip():
        reason = candidates[0].get("finishReason", "unknown")
        raise RuntimeError(f"Gemini returned empty text (finishReason={reason})")
    return text


def _call_gemini(prompt: str, temperature: float, schema: Optional[dict]) -> str:
    models = [GEMINI_MODEL] + [m for m in _GEMINI_MODEL_FALLBACKS if m != GEMINI_MODEL]

    last_error: Optional[Exception] = None
    for i, model in enumerate(models):
        try:
            return _gemini_request(model, prompt, temperature, schema)
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            last_error = exc
            if status not in _GEMINI_RETRYABLE_STATUS or i == len(models) - 1:
                raise
            print(f"  Gemini model '{model}' returned {status} — trying '{models[i + 1]}'")

    raise last_error  # pragma: no cover — loop always returns or raises above


def _call_groq(prompt: str, temperature: float, schema: Optional[dict]) -> str:
    body: dict = {
        "model": GROQ_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
    }
    if schema is not None:
        body["response_format"] = {"type": "json_object"}

    resp = requests.post(
        _GROQ_URL,
        headers={"Authorization": f"Bearer {env_required('GROQ_API_KEY')}"},
        json=body,
        timeout=_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _call_ollama(prompt: str, temperature: float, schema: Optional[dict]) -> str:
    body: dict = {
        "model": OLLAMA_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "options": {"temperature": temperature},
        "keep_alive": 0,
        "stream": False,
    }
    if schema is not None:
        body["format"] = "json"

    resp = requests.post(_OLLAMA_URL, json=body, timeout=_TIMEOUT)
    resp.raise_for_status()
    return resp.json()["message"]["content"]


_BACKENDS = {
    "gemini": _call_gemini,
    "groq": _call_groq,
    "ollama": _call_ollama,
}

# Automatic fallback order when the primary backend is unreachable — this
# is what stands between a transient provider outage (Gemini's own 503s
# under demand have already been observed live) and a failed unattended
# cron run with no one to retry it. A backend only enters this list if its
# key is actually configured, so with no GROQ_API_KEY set this is a no-op
# and behaviour is unchanged.
_FALLBACK_ORDER = ["gemini", "groq"]

_BACKEND_KEY_ENV = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}


def _backend_configured(name: str) -> bool:
    key_env = _BACKEND_KEY_ENV.get(name)
    return key_env is None or bool(os.getenv(key_env, "").strip())


# ============================================================
# PUBLIC API
# ============================================================

def chat(prompt: str, temperature: float = 0.85, schema: Optional[dict] = None) -> str:
    """
    Send one prompt and return the raw reply text.

    Retries the configured backend (LLM_BACKEND) with exponential backoff,
    then — only for gemini/groq, and only if the other one has a key
    configured — falls through to it as a last resort, so a single
    provider's outage does not fail an entire unattended cron run.

    `schema` selects the output mode: None for free text, {} for JSON mode
    with no fixed shape, or a JSON-schema dict to constrain the fields.
    """
    if LLM_BACKEND not in _BACKENDS:
        raise RuntimeError(
            f"Unknown LLM_BACKEND '{LLM_BACKEND}'. Use one of: {', '.join(_BACKENDS)}"
        )

    if LLM_BACKEND in _FALLBACK_ORDER:
        order = [LLM_BACKEND] + [
            b for b in _FALLBACK_ORDER if b != LLM_BACKEND and _backend_configured(b)
        ]
    else:
        order = [LLM_BACKEND]

    last_error: Optional[Exception] = None
    for backend_name in order:
        backend = _BACKENDS[backend_name]
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                result = backend(prompt, temperature, schema)
                if backend_name != LLM_BACKEND:
                    print(f"  Recovered using fallback backend '{backend_name}'")
                return result
            except Exception as exc:
                last_error = exc
                print(f"  LLM attempt {attempt}/{_MAX_ATTEMPTS} failed ({backend_name}): {exc}")
                if attempt < _MAX_ATTEMPTS:
                    time.sleep(2 ** attempt)
        if backend_name != order[-1]:
            print(f"  '{backend_name}' exhausted, falling back to next backend...")

    raise RuntimeError(f"LLM call failed on every backend tried: {order}") from last_error


def chat_json(prompt: str, temperature: float = 0.85, schema: Optional[dict] = None):
    """
    Send one prompt and return parsed JSON.

    Passing `schema` turns on the backend's structured-output mode, which is
    why this is far more reliable than the original regex-scrape of a 7B
    model's prose.
    """
    raw = chat(prompt, temperature=temperature, schema=schema if schema else {})
    return extract_json(raw.strip())
