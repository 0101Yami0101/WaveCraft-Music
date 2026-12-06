"""
What was posted where, per release. Makes every run safe to repeat: a
platform that already has the post is skipped, one that failed is tried
again. Kept as JSON next to the other sharing state.
"""
import json
import os
import time
from pathlib import Path


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def entry(self, key: str) -> dict:
        return self.data.get(key) or {}

    def status(self, key: str, platform: str) -> dict:
        return (self.entry(key).get("platforms") or {}).get(platform) or {}

    def posted(self, key: str, platform: str) -> bool:
        return self.status(key, platform).get("status") == "posted"

    def remember(self, release) -> None:
        """Keep the release itself, so a later retry can run without the pipeline."""
        e = self.data.setdefault(release.key, {"platforms": {}})
        e["release"] = release.to_dict()
        e.setdefault("first_seen", time.time())
        self._save()

    def record(self, key: str, platform: str, status: str, url: str = "", detail: str = "") -> None:
        platforms = self.data.setdefault(key, {"platforms": {}}).setdefault("platforms", {})
        attempts = (platforms.get(platform) or {}).get("attempts", 0) + 1
        platforms[platform] = {"status": status, "url": url, "detail": detail,
                               "at": time.time(), "attempts": attempts}
        self._save()

    def recent(self, n: int = 10) -> list:
        items = sorted(self.data.items(), key=lambda kv: kv[1].get("first_seen", 0), reverse=True)
        return items[:n]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
