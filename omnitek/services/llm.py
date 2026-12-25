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
import random
import re
import time
from typing import Optional

import base64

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

# Which models a kind of job tries, in order (OmniteK, 2026-12-05). On the free tier each model has its OWN small
# daily allowance (20 requests), so one episode's ~30 calls emptied the main model and the rest of the work fell to
# the weakest one. Giving each kind of job its own order spreads the load over every model the key may use, and
# keeps the best model for the writing that matters. Override with GEMINI_TIER_<NAME>="model,model,...".
TIERS = {
    "write": ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite"],
    "draw": ["gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.1-flash-lite"],
    "see": ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.1-flash-lite"],
    "light": ["gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.8-flash"],
    # the 3D film (script/film_writer.py): never the lite model, whose plans came out thin (owner, 2026-12-18)
    "film": ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash"],
}
_EXHAUSTED: dict = {}               # model -> time.monotonic() until which it's skipped (its daily quota is gone)
_EXHAUSTED_FOR = 3 * 3600


def tier_models(tier: Optional[str]) -> Optional[list]:
    """The model order for a kind of job, or None for the default chain."""
    if not tier:
        return None
    custom = os.environ.get(f"GEMINI_TIER_{tier.upper()}", "").strip()
    return [m.strip() for m in custom.split(",") if m.strip()] if custom else TIERS.get(tier)
_GEMINI_RETRYABLE_STATUS = {429, 500, 503}


SECOND = "#2"                   # a model name ending in this is asked with the second key (GEMINI_API_KEY_2)


def _key(slot: str = "") -> str:
    name = "GEMINI_API_KEY_2" if slot.endswith(SECOND) else "GEMINI_API_KEY"
    key = os.environ.get(name, "").strip()
    if not key:
        raise NoKey(f"{name} isn't set in this container")
    return key


def _slots(models: list) -> list:
    """Every model, then the same model on the second key if there is one (owner, 2026-12-06: a second project's
    key as extra quota): the best model on either key comes before a weaker one. Our own key is always asked first."""
    if not os.environ.get("GEMINI_API_KEY_2", "").strip():
        return list(models)
    return [s for m in models for s in (m, m + SECOND)]


def _gemini_request(model: str, prompt: str, temperature: float, schema: Optional[dict],
                    timeout: float = _TIMEOUT, images: Optional[list] = None) -> str:
    config: dict = {"temperature": temperature}
    if schema is not None:
        config["responseMimeType"] = "application/json"
        # An empty dict means "JSON mode, but let the model pick the shape".
        if schema:
            config["responseSchema"] = schema

    resp = requests.post(
        _GEMINI_URL.format(model=model.removesuffix(SECOND)),
        headers={"x-goog-api-key": _key(model)},
        json={
            "contents": [{"parts": [{"text": prompt}] + [
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}} for mime, data in images or []]}],
            "generationConfig": config,
        },
        timeout=timeout,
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


# How long one call may keep trying Gemini before giving up (and falling
# back to Groq, if a key is set). Gemini's free tier is served last when
# Google is busy, so a bad hour shows up as waves of 503s and 429s; spacing
# the retries out rides those waves instead of hammering three models at
# once, which also burned the per-minute quota and made the 429s worse.
GEMINI_BUDGET_SEC = env_int("LLM_GEMINI_BUDGET_SEC", 600)
_ROUND_PAUSE_FIRST = 20      # seconds before the second round...
_ROUND_PAUSE_MAX = 120       # ...doubling each round up to this
_BUSY_STATUS = {429, 500, 502, 503, 504}


class NoKey(RuntimeError):
    """No Gemini key in this container: nothing to retry."""


class GeminiBusy(RuntimeError):
    """Every Gemini model stayed busy for the whole budget."""


def _retry_hint(resp) -> float:
    """Seconds Google asked us to wait (Retry-After, or RetryInfo in the body), else 0."""
    if resp is None:
        return 0.0
    try:
        return float(resp.headers.get("Retry-After", ""))
    except (TypeError, ValueError):
        pass
    try:
        for detail in resp.json().get("error", {}).get("details", []):
            delay = str(detail.get("retryDelay", ""))
            if delay.endswith("s"):
                return float(delay[:-1])
    except Exception:
        pass
    return 0.0


def _out_for_today(resp) -> bool:
    """A 429 that means the model's daily quota is gone, not a busy minute."""
    try:
        return "PerDay" in resp.text
    except Exception:
        return False


def _call_gemini(prompt: str, temperature: float, schema: Optional[dict],
                 preferred: Optional[str] = None, deadline: Optional[float] = None, images: Optional[list] = None,
                 tier: Optional[str] = None) -> str:
    """
    One answer from Gemini, patiently.

    Each round tries every model in the chain once. If all are busy, it
    pauses (Google's own retry hint, or 20s doubling to 2 min, plus jitter)
    and goes again, until `deadline` (time.monotonic) or GEMINI_BUDGET_SEC.
    A model that can't serve this key at all (404/403, its daily quota gone,
    or the optional `preferred` model failing in any way) is dropped for the
    rest of the call rather than retried. A 400 means the request itself is
    wrong, and is raised at once.
    """
    started = time.monotonic()
    deadline = deadline if deadline is not None else started + GEMINI_BUDGET_SEC
    chain = tier_models(tier) or [GEMINI_MODEL] + [m for m in _GEMINI_MODEL_FALLBACKS if m != GEMINI_MODEL]
    models = _slots([preferred] + [m for m in chain if m != preferred] if preferred else chain)
    now = time.monotonic()
    dropped: set = {m for m in models if _EXHAUSTED.get(m, 0) > now and m != models[-1]}
    pause = _ROUND_PAUSE_FIRST
    last_error: Optional[Exception] = None
    empty_rounds = 0

    for round_no in range(1, 1000):
        outcomes, hint = [], 0.0
        for model in [m for m in models if m not in dropped]:
            remaining = deadline - time.monotonic()
            if remaining < 10:
                break
            try:
                text = _gemini_request(model, prompt, temperature, schema, timeout=min(_TIMEOUT, remaining), images=images)
                if round_no > 1 or outcomes:
                    print(f"  Gemini answered on '{model}' (round {round_no}).")
                return text
            except requests.HTTPError as exc:
                last_error = exc
                resp = exc.response
                status = resp.status_code if resp is not None else 0
                if status == 429 and _out_for_today(resp):
                    dropped.add(model)
                    _EXHAUSTED[model] = time.monotonic() + _EXHAUSTED_FOR
                    outcomes.append(f"{model} out of quota for today")
                elif status in _BUSY_STATUS:
                    hint = max(hint, _retry_hint(resp))
                    outcomes.append(f"{model} {status}")
                elif status in (403, 404):
                    dropped.add(model)
                    outcomes.append(f"{model} not available to this key ({status})")
                elif model == preferred:
                    dropped.add(model)
                    outcomes.append(f"{model} {status}")
                else:
                    raise
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = exc
                outcomes.append(f"{model} timed out")
            except NoKey:
                raise
            except RuntimeError as exc:      # empty or blocked reply: another model may answer
                last_error = exc
                outcomes.append(f"{model} gave an empty reply")
            if model == preferred:
                dropped.add(model)           # optional extra: one chance per call

        live = [m for m in models if m not in dropped]
        # Every model answering empty isn't "busy": waiting minutes won't change it. Two such rounds and it gives up
        # (OmniteK 2026-12-05: a drawing step sat for half an hour on empty replies).
        empty_rounds = empty_rounds + 1 if outcomes and all("empty reply" in o for o in outcomes) else 0
        if empty_rounds >= 2:
            raise GeminiBusy(f"Gemini kept answering empty ({'; '.join(outcomes)})") from last_error
        wait = min(_ROUND_PAUSE_MAX, max(hint, pause)) + random.uniform(0, 5)
        left = deadline - time.monotonic()
        if not live or left < wait + 15:
            raise GeminiBusy(
                f"Gemini unavailable after {time.monotonic() - started:.0f}s "
                f"({'; '.join(outcomes) or 'no time left'})"
            ) from last_error
        print(f"  Gemini busy ({'; '.join(outcomes)}); trying again in {wait:.0f}s "
              f"(round {round_no + 1}, {left / 60:.1f} min left)")
        time.sleep(wait)
        pause = min(_ROUND_PAUSE_MAX, pause * 2)

    raise GeminiBusy("Gemini retry loop ended")  # pragma: no cover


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

def chat(prompt: str, temperature: float = 0.85, schema: Optional[dict] = None,
         model: Optional[str] = None, budget: Optional[float] = None, tier: Optional[str] = None) -> str:
    """
    Send one prompt and return the raw reply text.

    Gemini gets one patient call (see _call_gemini) lasting up to `budget`
    seconds (default GEMINI_BUDGET_SEC); other backends retry a few times
    with backoff. Then, only for gemini/groq and only if the other has a key
    configured, it falls through to that one as a last resort, so a single
    provider's outage does not fail an entire unattended cron run.

    `model` names a Gemini model to try first for this call (other backends
    ignore it). `schema` selects the output mode: None for free text, {} for
    JSON mode with no fixed shape, or a JSON-schema dict to constrain the
    fields.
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
        try:
            if backend_name == "gemini":
                deadline = time.monotonic() + (budget if budget is not None else GEMINI_BUDGET_SEC)
                result = _call_gemini(prompt, temperature, schema, preferred=model, deadline=deadline, tier=tier)
            else:
                result = _with_retries(_BACKENDS[backend_name], backend_name, prompt, temperature, schema)
            if backend_name != LLM_BACKEND:
                print(f"  Recovered using fallback backend '{backend_name}'")
            return result
        except Exception as exc:
            last_error = exc
            print(f"  {backend_name} failed: {exc}")
            if backend_name != order[-1]:
                print(f"  Falling back to '{order[order.index(backend_name) + 1]}'...")

    raise RuntimeError(f"LLM call failed on every backend tried: {order}") from last_error


def _with_retries(backend, name: str, prompt: str, temperature: float, schema: Optional[dict]) -> str:
    last_error: Optional[Exception] = None
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            return backend(prompt, temperature, schema)
        except Exception as exc:
            last_error = exc
            print(f"  {name} attempt {attempt}/{_MAX_ATTEMPTS} failed: {exc}")
            if attempt < _MAX_ATTEMPTS:
                time.sleep(2 ** attempt)
    raise last_error


def chat_json(prompt: str, temperature: float = 0.85, schema: Optional[dict] = None,
              model: Optional[str] = None, budget: Optional[float] = None, tier: Optional[str] = None):
    """
    Send one prompt and return parsed JSON.

    Passing `schema` turns on the backend's structured-output mode, which is
    why this is far more reliable than the original regex-scrape of a 7B
    model's prose. A reply that still isn't valid JSON (a cut-off answer) is
    asked for once more rather than failing the run.
    """
    for attempt in (1, 2):
        raw = chat(prompt, temperature=temperature, schema=schema if schema else {}, model=model,
                   budget=budget, tier=tier)
        try:
            return extract_json(raw.strip())
        except ValueError:
            if attempt == 2:
                raise
            print("  Reply wasn't valid JSON; asking once more.")


def see_json(prompt: str, images: list, schema: Optional[dict] = None, temperature: float = 0.2,
             budget: Optional[float] = 150, tier: str = "see"):
    """Ask Gemini about pictures (images = [(mime type, bytes)]) and return parsed JSON. Gemini only: the other
    backends can't see images, so a failure here is raised for the caller to handle."""
    deadline = time.monotonic() + (budget if budget is not None else GEMINI_BUDGET_SEC)
    raw = _call_gemini(prompt, temperature, schema if schema else {}, deadline=deadline, images=images, tier=tier)
    return extract_json(raw.strip())


def gemini_json(prompt: str, tier: str, temperature: float = 0.6, schema: Optional[dict] = None,
                budget: Optional[float] = None):
    """Parsed JSON from Gemini's `tier` models only: no other backend stands in (a 3D film written by a small
    fallback model is worse than waiting an hour). Raises GeminiBusy when none of them answers in `budget` s."""
    for attempt in (1, 2):
        deadline = time.monotonic() + (budget if budget is not None else GEMINI_BUDGET_SEC)
        raw = _call_gemini(prompt, temperature, schema if schema else {}, deadline=deadline, tier=tier)
        try:
            return extract_json(raw.strip())
        except ValueError:
            if attempt == 2:
                raise
            print("  Reply wasn't valid JSON; asking once more.")


def tiered(tier: str):
    """chat_json for one kind of job (TIERS): "write", "draw", "see" or "light"."""
    def ask(prompt: str, **kw):
        kw.setdefault("tier", tier)
        return chat_json(prompt, **kw)
    return ask

