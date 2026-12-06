"""
YTAuto's side of sharing: Shorts waiting to be posted on other platforms.

A Short is uploaded to YouTube as Private and made public later, by hand.
So when one is uploaded, its clip and details are parked here; `process`
runs every so often, and the first time it finds the Short public it posts
the clip (social/, profile "wavecraft") and tells the owner on Telegram.

    enqueue(...)   called right after a Short's upload
    process(...)   called by the share_pass cron and by /share

The queue is a folder of <short id>.json + <short id>.mp4 pairs under
DATA_DIR/social/queue, so it can be inspected with `ls` like the song queue.
Nothing here may ever break publishing: callers wrap enqueue in try/except.
"""
import json
import shutil
import time
from pathlib import Path

from config import DATA_DIR

PROFILE = "wavecraft"
GIVE_UP_AFTER_DAYS = 30        # a Short that never goes public stops being watched
MAX_ATTEMPTS = 12              # failed posting rounds before giving up on one (6 hours at 30 min)


def queue_dir() -> Path:
    return Path(DATA_DIR) / "social" / "queue"


def _item_path(short_id: str) -> Path:
    return queue_dir() / f"{short_id}.json"


def _clip_path(short_id: str) -> Path:
    return queue_dir() / f"{short_id}.mp4"


def enqueue(short_id: str, clip, *, title: str, description: str = "", tags=(), full_id: str = "",
            name: str = "", genre: str = "", tagline: str = "") -> Path:
    """
    Park a just-uploaded Short for sharing once it is public.

    `title` and `description` are the Short's own as posted on YouTube (the
    title without its "#Shorts"), so the posts elsewhere say the same thing.
    """
    queue_dir().mkdir(parents=True, exist_ok=True)
    if clip and Path(clip).is_file():
        shutil.copy2(clip, _clip_path(short_id))
    item = {
        "short_id": short_id, "full_id": full_id or "", "title": title, "description": description or "",
        "tags": list(tags or []), "name": name or title, "genre": genre or "", "tagline": tagline or "",
        "queued_at": time.time(), "attempts": 0, "last_error": "",
    }
    _item_path(short_id).write_text(json.dumps(item, indent=2, ensure_ascii=False), encoding="utf-8")
    return _item_path(short_id)


def pending() -> list:
    """Queued Shorts, oldest first."""
    items = []
    for path in sorted(queue_dir().glob("*.json")) if queue_dir().is_dir() else []:
        try:
            items.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(items, key=lambda i: i.get("queued_at", 0))


def _drop(short_id: str) -> None:
    _item_path(short_id).unlink(missing_ok=True)
    _clip_path(short_id).unlink(missing_ok=True)


def _channel_footer() -> str:
    from pipeline import CHANNEL_BLURB

    return CHANNEL_BLURB.strip()


def check() -> list:
    """Each switched-on platform's login, tested from wherever this runs. For checking a deployment."""
    from social import load_profile
    from social.platforms import REGISTRY
    from social.tokens import TokenStore

    profile = load_profile(PROFILE, data_dir=Path(DATA_DIR) / "social")
    tokens = TokenStore(profile.data_dir / "tokens.json")
    out = []
    for cfg in profile.enabled():
        platform = REGISTRY[cfg.name](cfg, profile, tokens)
        gaps = platform.missing()
        if gaps:
            out.append(f"{platform.label}: NOT SET UP, needs {', '.join(gaps)}")
            continue
        try:
            out.append(f"{platform.label}: OK, {platform.check()}")
        except Exception as exc:                        # noqa: BLE001 — report every platform
            out.append(f"{platform.label}: FAILED, {exc}")
    return out


def process(notify=None, log=print, footer: str | None = None) -> list:
    """
    Post every queued Short that has gone public. Returns one line per
    queued Short saying what happened. `notify(text)` messages the owner.
    """
    from social import Release, load_profile, share
    from social.runner import youtube_status

    items = pending()
    if not items:
        log("No Shorts waiting to be shared.")
        return []
    profile = load_profile(PROFILE, data_dir=Path(DATA_DIR) / "social")
    if not profile.enabled():
        log("No platform is switched on in the profile; leaving the queue alone.")
        return []
    footer = _channel_footer() if footer is None else footer

    results = []
    for item in items:
        sid, label = item["short_id"], item.get("name") or item.get("title") or item["short_id"]

        if time.time() - item.get("queued_at", 0) > GIVE_UP_AFTER_DAYS * 86400:
            _drop(sid)
            results.append(f"{label}: gave up, not public after {GIVE_UP_AFTER_DAYS} days")
            if notify:
                notify(f"Stopped waiting to share the Short for \"{label}\": it hasn't been made public "
                       f"in {GIVE_UP_AFTER_DAYS} days.")
            continue

        if not youtube_status(sid)[0]:
            results.append(f"{label}: waiting, the Short isn't public yet")
            continue

        # The link people follow: the full song if it is public too, else the Short itself.
        full = item.get("full_id") or ""
        target = full if full and youtube_status(full)[0] else sid
        clip = _clip_path(sid)
        release = Release(
            id=sid,                                      # one ledger entry per Short, whatever it links to
            youtube_id=target, short_id=sid,
            name=item.get("name") or "", genre=item.get("genre") or "", tagline=item.get("tagline") or "",
            title=item.get("title") or "", description=item.get("description") or "",
            tags=list(item.get("tags") or []), footer=footer,
            clip=str(clip) if clip.is_file() else "",
        )
        log(f"Sharing the Short for {label} ({sid})...")
        report = share(release, profile, check_public=False, log=log)
        done = [o for o in report.outcomes if o.status in ("posted", "already")]
        lines = "\n".join(f"{'✅' if o in done else '❌'} {o.platform}: {o.url or o.detail or o.status}"
                          for o in report.outcomes if o in done or o.status == "failed")

        if report.failed:
            item["attempts"] = int(item.get("attempts", 0)) + 1
            error = "; ".join(f"{o.platform}: {o.detail}" for o in report.failed)
            gave_up = item["attempts"] >= MAX_ATTEMPTS
            if notify and (error != item.get("last_error") or gave_up):      # say it once, not every round
                notify(f"Sharing the Short for \"{label}\" didn't fully work:\n{lines}\n\n"
                       + ("Giving up on it." if gave_up else "I'll try the failed ones again on the next round."))
            item["last_error"] = error
            if gave_up:
                _drop(sid)
            else:
                _item_path(sid).write_text(json.dumps(item, indent=2, ensure_ascii=False), encoding="utf-8")
            results.append(f"{label}: {'gave up' if gave_up else 'will retry'} ({error})")
        else:
            _drop(sid)
            if done and notify:
                notify(f"Shared the Short for \"{label}\":\n{lines}")
            results.append(f"{label}: shared" if done else f"{label}: nothing to post to")
    return results
