"""
The fan-out: one release to every platform that's switched on, each on its
own, so one failing never stops the rest.

Safe to run again: the ledger skips what's already posted and retries what
failed. Nothing is posted while the YouTube video is still private.
"""
import shutil
from dataclasses import dataclass, field

from social import http, media
from social.hub import Hub
from social.ledger import Ledger
from social.platforms import REGISTRY
from social.platforms.base import Context
from social.tokens import TokenStore

ICONS = {"posted": "✅", "already": "☑️", "failed": "❌", "skipped": "⏭️", "dry-run": "📝"}
RETRY_WAITS = (15, 60)                 # seconds before the 2nd and 3rd try of a temporary failure


@dataclass
class Outcome:
    platform: str
    status: str                        # posted | already | failed | skipped | dry-run
    url: str = ""
    detail: str = ""


@dataclass
class Report:
    release: object
    outcomes: list = field(default_factory=list)
    waiting: str = ""                  # why nothing went out yet (e.g. the video is still private)

    @property
    def failed(self) -> list:
        return [o for o in self.outcomes if o.status == "failed"]

    def summary(self) -> str:
        lines = [f"{self.release.name}  {self.release.youtube_url}"]
        if self.waiting:
            return "\n".join(lines + [f"⏳ {self.waiting}"])
        for o in self.outcomes:
            if o.status == "dry-run":
                body = "\n".join(f"      {line}" for line in o.detail.splitlines())
                lines.append(f"{ICONS[o.status]} {o.platform}:\n{body}")
                continue
            extra = " · ".join(x for x in (o.url, o.detail) if x)
            lines.append(f"{ICONS.get(o.status, '·')} {o.platform}: {o.status}" + (f" · {extra}" if extra else ""))
        return "\n".join(lines)


def youtube_status(video_id: str) -> tuple:
    """(watchable by link, title or reason). Uses YouTube's oEmbed, which needs no login."""
    try:
        r = http.call("GET", "https://www.youtube.com/oembed", timeout=30, accept=(400, 401, 403, 404),
                      params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"})
    except http.PlatformError as exc:
        return False, f"couldn't reach YouTube to check the video is public ({exc})"
    if r.status_code == 200:
        return True, http.json_of(r).get("title", "")
    if r.status_code in (401, 403):
        return False, "the video is private (or scheduled); sharing waits until it's public"
    return False, f"YouTube doesn't know video {video_id} (deleted, or a wrong id)"


def _preview(post) -> str:
    if post.extra.get("preview"):
        return post.extra["preview"]
    clip = f"[clip: {post.clip.name}, {post.clip.stat().st_size / 1e6:.1f} MB]\n" if post.clip else ""
    return f"{clip}{post.text}" if post.text else f"{clip}(no text)"


def _publish(platform, post, release, ctx, log):
    for attempt in range(len(RETRY_WAITS) + 1):
        try:
            return platform.publish(post, release, ctx)
        except http.PlatformError as exc:
            if not exc.retryable or attempt == len(RETRY_WAITS):
                raise
            wait = RETRY_WAITS[attempt]
            log(f"  {platform.label}: {exc}; trying again in {wait}s")
            http.SLEEP(wait)


def share(release, profile, *, only=None, dry_run: bool = False, force: bool = False,
          check_public: bool = True, log=print) -> Report:
    """
    Post `release` everywhere `profile` has switched on (or just `only`).
    `force` posts again where it's already up; `dry_run` shows the posts
    without sending anything.
    """
    report = Report(release)
    ledger = Ledger(profile.data_dir / "ledger.json")
    tokens = TokenStore(profile.data_dir / "tokens.json")

    if check_public:
        ok, why = youtube_status(release.youtube_id)
        if not ok:
            report.waiting = why
            return report
    if not dry_run:
        ledger.remember(release)

    work = profile.data_dir / "work" / release.key
    teaser = None
    if release.clip:
        try:
            teaser = media.normalize(release.clip, profile.teaser_seconds, work)
        except http.PlatformError as exc:
            log(f"  teaser: {exc}; posting links only")

    clip_url = _update_hub(release, profile, ledger, teaser, report, dry_run, log)

    for cfg in profile.enabled(only):
        cls = REGISTRY.get(cfg.name)
        if cls is None:
            report.outcomes.append(Outcome(cfg.name, "skipped", detail="no such platform"))
            continue
        platform = cls(cfg, profile, tokens, log)
        if ledger.posted(release.key, cfg.name) and not force:
            report.outcomes.append(Outcome(cfg.name, "already", url=ledger.status(release.key, cfg.name).get("url", "")))
            continue
        gaps = platform.missing()
        if gaps and not dry_run:
            report.outcomes.append(Outcome(cfg.name, "skipped", detail="not set up: " + ", ".join(gaps)))
            continue

        ctx = Context(profile=profile, work_dir=work, teaser=teaser, clip_url=clip_url)
        try:
            post = platform.compose(release, ctx)
            if dry_run:                                 # a preview works before the set-up is done
                note = f"(not set up yet: {', '.join(gaps)})\n" if gaps else ""
                report.outcomes.append(Outcome(cfg.name, "dry-run", detail=note + _preview(post)))
                continue
            log(f"→ {platform.label}")
            done = _publish(platform, post, release, ctx, log)
        except http.Skip as exc:
            report.outcomes.append(Outcome(cfg.name, "skipped", detail=str(exc)))
            continue
        except Exception as exc:                        # noqa: BLE001 — one platform never stops the rest
            detail = str(exc) if isinstance(exc, http.PlatformError) else f"{type(exc).__name__}: {exc}"
            if not dry_run:
                ledger.record(release.key, cfg.name, "failed", detail=detail)
            report.outcomes.append(Outcome(cfg.name, "failed", detail=detail))
            continue
        ledger.record(release.key, cfg.name, "posted", done.url, done.note)
        report.outcomes.append(Outcome(cfg.name, "posted", url=done.url, detail=done.note))

    if not report.failed:
        shutil.rmtree(work, ignore_errors=True)         # the teaser copies are only needed for retries
    return report


def _update_hub(release, profile, ledger, teaser, report, dry_run, log) -> str:
    """Put a new release on the hub. Returns the teaser's public URL while it's the newest, else ''."""
    hub = Hub(profile, log)
    if not hub.enabled or dry_run:
        return ""
    gaps = hub.missing()
    if gaps:
        report.outcomes.append(Outcome("hub", "skipped", detail="not set up: " + ", ".join(gaps)))
        return ""
    known = [r.get("key") for r in hub.releases()]
    if release.key in known:
        # Already on it. Only the newest release keeps its clip there.
        return hub.clip_url(release.key) if known[0] == release.key and teaser else ""
    try:
        log("→ hub")
        url = hub.publish(release, teaser)
    except http.PlatformError as exc:
        ledger.record(release.key, "hub", "failed", detail=str(exc))
        report.outcomes.append(Outcome("hub", "failed", detail=str(exc)))
        return ""
    ledger.record(release.key, "hub", "posted", hub.url)
    report.outcomes.append(Outcome("hub", "posted", url=hub.url))
    return url
