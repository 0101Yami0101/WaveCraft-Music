"""What the Meta platforms (Facebook, Instagram, Threads) have in common."""
import time
from pathlib import Path

from social import http

GRAPH_VERSION = "v25.0"
REFRESH_EVERY = 7 * 86400


def graph(cfg, host: str = "graph.facebook.com") -> str:
    return f"https://{host}/{cfg.get('graph_version', GRAPH_VERSION)}"


def refresh_weekly(platform, url: str, grant: str) -> None:
    """
    Keep a 60-day token alive by swapping it for a fresh one once a week.
    Meta won't refresh a token under a day old; that just waits for the
    next run. A failed refresh never blocks a post: the current token is
    still good.
    """
    env = platform.cfg.secret("access_token")
    last = platform.tokens.refreshed_at(platform.name, "access_token", env)
    if last and time.time() - last < REFRESH_EVERY:
        return
    try:
        out = http.json_of(http.call("GET", url, params={"grant_type": grant,
                                                         "access_token": platform.token()}))
    except http.PlatformError as exc:
        platform.log(f"  {platform.label}: token not refreshed this time ({exc})")
        return
    if out.get("access_token"):
        platform.tokens.put(platform.name, "access_token", out["access_token"], env, out.get("expires_in"))


def upload(url: str, token: str, path) -> dict:
    """Meta's resumable upload (rupload.facebook.com), sending the whole file at once."""
    size = Path(path).stat().st_size
    with open(path, "rb") as fh:
        return http.json_of(http.call(
            "POST", url, data=fh,
            headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}))


def permalink(url: str, token: str) -> str:
    """The post's public link. Best effort: the post is already up if this fails."""
    try:
        return http.json_of(http.call("GET", url, params={"fields": "permalink",
                                                          "access_token": token})).get("permalink", "")
    except http.PlatformError:
        return ""
