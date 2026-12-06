"""
Logins that change at runtime.

Some tokens have to be refreshed every so often (Threads, and Instagram when
it uses Instagram Login). The fresh copy is kept here, because a Modal secret
can't be written to. It is used in place of the environment's copy, unless
the environment has since been given a different token, which means you
replaced it by hand, so yours wins.
"""
import hashlib
import json
import os
import time
from pathlib import Path


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16] if value else ""


class TokenStore:
    def __init__(self, path):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def _record(self, platform: str, key: str, env_value: str) -> dict | None:
        rec = (self.data.get(platform) or {}).get(key)
        if rec and rec.get("source") == _fingerprint(env_value):
            return rec
        return None

    def get(self, platform: str, key: str, env_value: str) -> str:
        rec = self._record(platform, key, env_value)
        return rec["value"] if rec else env_value

    def refreshed_at(self, platform: str, key: str, env_value: str):
        rec = self._record(platform, key, env_value)
        return rec.get("refreshed_at") if rec else None

    def expires_at(self, platform: str, key: str, env_value: str):
        rec = self._record(platform, key, env_value)
        return rec.get("expires_at") if rec else None

    def put(self, platform: str, key: str, value: str, env_value: str, expires_in=None) -> None:
        now = time.time()
        self.data.setdefault(platform, {})[key] = {
            "value": value,
            "source": _fingerprint(env_value),
            "refreshed_at": now,
            "expires_at": now + int(expires_in) if expires_in else None,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
