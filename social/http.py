"""
The one place HTTP happens, so every platform reports errors the same way
and the tests can swap the transport for a fake.
"""
import time

import requests

SESSION = requests.Session()
SLEEP = time.sleep                     # the tests replace this to skip waiting
TIMEOUT = 180

# Meta's "slow down" error codes, which arrive as 400/403 rather than 429.
_META_THROTTLED = {1, 2, 4, 17, 32, 341, 613}


class PlatformError(Exception):
    """A post failed. `retryable` says whether trying again later could help."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class Skip(PlatformError):
    """Not a failure: this platform just can't take this release (e.g. video-only, and no clip)."""


def call(method: str, url: str, *, accept: tuple = (), timeout: int = TIMEOUT, **kwargs):
    """
    One request. Any 2xx (or a status listed in `accept`) comes back as the
    response; anything else raises PlatformError with the platform's own
    explanation, marked retryable when it looks temporary.
    """
    try:
        r = SESSION.request(method, url, timeout=timeout, **kwargs)
    except requests.RequestException as exc:          # DNS, reset, timeout
        raise PlatformError(f"network error: {exc}", retryable=True) from exc
    if 200 <= r.status_code < 300 or r.status_code in accept:
        return r
    raise PlatformError(f"HTTP {r.status_code}: {describe(r)}", retryable=_retryable(r))


def json_of(r) -> dict:
    try:
        return r.json()
    except ValueError:
        raise PlatformError(f"unexpected reply: {r.text[:200]}") from None


def describe(r) -> str:
    """The human part of an error reply, whichever platform sent it."""
    try:
        body = r.json()
    except ValueError:
        return (r.text or r.reason or "")[:300]
    if not isinstance(body, dict):
        return str(body)[:300]
    err = body.get("error")
    if isinstance(err, dict):                                  # Meta Graph
        return err.get("error_user_msg") or err.get("message") or str(err)
    if isinstance(err, str):                                   # Bluesky, Mastodon
        detail = body.get("message") or body.get("error_description") or ""
        return f"{err}: {detail}" if detail else err
    if "description" in body:                                  # Telegram
        return str(body["description"])
    meta = body.get("meta")                                    # Tumblr
    if isinstance(meta, dict):
        errors = body.get("errors") or []
        detail = errors[0].get("detail", "") if errors and isinstance(errors[0], dict) else ""
        return f"{meta.get('msg', '')} {detail}".strip()
    if "message" in body:
        return str(body["message"])
    return str(body)[:300]


def _retryable(r) -> bool:
    if r.status_code in (408, 429) or r.status_code >= 500:
        return True
    try:
        err = r.json().get("error")
    except (ValueError, AttributeError):
        return False
    if isinstance(err, dict):
        return bool(err.get("is_transient")) or err.get("code") in _META_THROTTLED
    return False


def wait_until(check, *, timeout: int = 600, every: int = 5, what: str = "processing"):
    """Call `check()` until it returns something truthy, then return that."""
    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result:
            return result
        if time.monotonic() > deadline:
            raise PlatformError(f"{what} took longer than {timeout // 60} min", retryable=True)
        SLEEP(every)
