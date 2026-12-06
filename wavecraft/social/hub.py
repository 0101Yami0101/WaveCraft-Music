"""
The hub: one free page for every bio, on Cloudflare Pages.

  /              the latest teaser, "Watch the full song", earlier songs
  /latest        -> the newest full video
  /subscribe     -> the channel, with YouTube's subscribe prompt
  /s/<song>      -> that song's full video

It also serves the newest teaser at a public URL (/c/<video id>.mp4), which
is where Threads, and Instagram under Instagram Login, fetch video from.

Deploys with Cloudflare's own `wrangler` CLI through npx, so Node.js has to
be installed, with an API token allowed to edit Pages.
"""
import html
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from social import http, media
from social.http import PlatformError

PAGES_FILE_MB = 24               # Cloudflare Pages serves files up to 25 MiB


class Hub:
    def __init__(self, profile, log=print):
        self.profile = profile
        self.cfg = profile.hub
        self.log = log
        self.state_path = profile.data_dir / "hub.json"
        self.site_dir = profile.data_dir / "hub_site"

    @property
    def enabled(self) -> bool:
        return self.cfg.enabled

    @property
    def url(self) -> str:
        return self.profile.hub_url

    def missing(self) -> list:
        where = f"(profiles/{self.profile.name}.toml)"
        gaps = [f"[hub] {k} {where}" for k in ("url", "project") if not self.cfg.get(k)]
        if not self.profile.youtube_channel:
            gaps.append(f"[channel] youtube {where}")
        gaps += [self.cfg.env_name(k) for k in ("api_token", "account_id") if not self.cfg.secret(k)]
        if not shutil.which("npx"):
            gaps.append("Node.js (npx), which runs Cloudflare's wrangler")
        return gaps

    # --- what's on it ---

    def releases(self) -> list:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8")).get("releases", [])
        except (OSError, ValueError):
            return []

    def with_release(self, release) -> list:
        """The hub's list with this release on top."""
        rest = [r for r in self.releases() if r.get("key") != release.key]
        slug = release.slug
        if slug in {r.get("slug") for r in rest}:           # two songs with one name
            slug = f"{slug}-{release.key.lower()[:6]}"
        entry = {"key": release.key, "name": release.name, "genre": release.genre,
                 "tagline": release.tagline, "youtube": release.youtube_url,
                 "thumbnail": release.thumbnail_url, "slug": slug, "at": time.time()}
        return [entry] + rest

    def _save(self, releases: list) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps({"releases": releases, "updated": time.time()},
                                              indent=2, ensure_ascii=False), encoding="utf-8")

    def clip_url(self, key: str) -> str:
        return f"{self.url}/c/{key}.mp4"

    # --- build and deploy ---

    def build(self, releases: list, clip=None) -> Path:
        """Write the site. Keeps the newest release's clip from the last build if no new one is given."""
        site = self.site_dir
        clips = site / "c"
        clips.mkdir(parents=True, exist_ok=True)
        latest = releases[0]["key"] if releases else None
        for old in clips.glob("*.mp4"):                     # only the newest clip is ever needed
            if old.stem != latest:
                old.unlink()
        if clip and latest:
            small = media.fit(clip, self.profile.teaser_seconds, PAGES_FILE_MB, Path(clip).parent)
            shutil.copy2(small, clips / f"{latest}.mp4")
        has_clip = bool(latest) and (clips / f"{latest}.mp4").is_file()

        show = int(self.cfg.get("show", 12))
        (site / "index.html").write_text(
            page(self.profile, releases[:show], has_clip, str(self.cfg.get("analytics_token", ""))),
            encoding="utf-8")
        (site / "_redirects").write_text(redirects(self.profile, releases), encoding="utf-8")
        return site

    def deploy(self, site: Path) -> None:
        npx = shutil.which("npx")
        if not npx:
            raise PlatformError("the hub deploys with Cloudflare's wrangler, which needs Node.js (npx)")
        env = {**os.environ,
               "CLOUDFLARE_API_TOKEN": self.cfg.secret("api_token"),
               "CLOUDFLARE_ACCOUNT_ID": self.cfg.secret("account_id")}
        cmd = [npx, "--yes", str(self.cfg.get("wrangler", "wrangler@4")), "pages", "deploy", str(site),
               "--project-name", str(self.cfg.get("project")),
               "--branch", str(self.cfg.get("branch", "main")), "--commit-dirty=true"]
        run = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=900)
        if run.returncode:
            raise PlatformError(f"hub deploy failed: {(run.stderr or run.stdout).strip()[-400:]}",
                                retryable=True)

    def publish(self, release, teaser=None) -> str:
        """Put a release on top of the hub. Returns its clip's public URL, or ''."""
        releases = self.with_release(release)
        self.deploy(self.build(releases, teaser))
        self._save(releases)
        if not teaser:
            return ""
        url = self.clip_url(release.key)

        # Pages goes live within seconds; make sure before handing the URL to Meta.
        def live():
            try:
                return http.call("HEAD", url, timeout=30).status_code == 200
            except PlatformError:
                return False

        http.wait_until(live, timeout=120, every=5, what="the hub going live")
        return url


def redirects(profile, releases: list) -> str:
    lines = []
    if releases:
        lines.append(f"/latest {releases[0]['youtube']} 302")
    if profile.subscribe_url:
        lines.append(f"/subscribe {profile.subscribe_url} 302")
    for r in releases[:1900]:                          # Pages allows 2,000 static redirects
        lines.append(f"/s/{r['slug']} {r['youtube']} 302")
    return "\n".join(lines) + "\n"


def page(profile, releases: list, has_clip: bool, analytics_token: str = "") -> str:
    e = html.escape
    channel = e(profile.channel)
    if releases:
        top = releases[0]
        media_tag = (f'<video src="c/{e(top["key"])}.mp4" poster="{e(top["thumbnail"])}" '
                     f'autoplay muted loop playsinline controls></video>' if has_clip else
                     f'<img class="wide" src="{e(top["thumbnail"])}" alt="">')
        about = " · ".join(e(x) for x in (top.get("genre"), top.get("tagline")) if x)
        subscribe = ('<a class="btn quiet" href="/subscribe">Subscribe on YouTube</a>'
                     if profile.subscribe_url else "")
        latest = f"""
  <section>
    {media_tag}
    <p class="song">{e(top['name'])}</p>
    <p class="about">{about}</p>
    <a class="btn" href="{e(top['youtube'])}">▶ Watch the full song on YouTube</a>
    {subscribe}
  </section>"""
        og = (f'<meta property="og:title" content="{e(top["name"])} · {channel}">\n'
              f'<meta property="og:description" content="{e(top.get("tagline") or "")}">\n'
              f'<meta property="og:image" content="{e(top["thumbnail"])}">')
    else:
        latest, og = "<p class=\"about\">The first song is on its way.</p>", ""

    earlier = "".join(
        f'\n    <li><a href="{e(r["youtube"])}"><img src="{e(r["thumbnail"])}" alt="" loading="lazy">'
        f'<span>{e(r["name"])}<small>{e(r.get("genre") or "")}</small></span></a></li>'
        for r in releases[1:])
    earlier = f"\n  <h2>Earlier songs</h2>\n  <ul>{earlier}\n  </ul>" if earlier else ""
    footer = f"\n  <footer>{e(profile.disclosure)}</footer>" if profile.disclosure else ""
    beacon = (f"\n<script defer src=\"https://static.cloudflareinsights.com/beacon.min.js\" "
              f"data-cf-beacon='{{\"token\": \"{e(analytics_token)}\"}}'></script>" if analytics_token else "")

    return f"""<!doctype html>
<html lang="{e(profile.language)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{channel}</title>
<meta name="description" content="New music from {channel}: the latest song and everything before it.">
{og}
<meta name="theme-color" content="#0b0b10">
<style>
  :root {{ color-scheme: dark; --bg: #0b0b10; --card: #17171f; --text: #f3f1f8; --muted: #a4a0b3; --accent: #e0457b; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--text);
         font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }}
  main {{ max-width: 460px; margin: 0 auto; padding: 24px 16px 48px; }}
  h1 {{ font-size: 18px; letter-spacing: .04em; text-align: center; margin: 0 0 16px; }}
  video, img.wide {{ display: block; width: 100%; border-radius: 16px; background: #000; object-fit: cover; }}
  video {{ aspect-ratio: 9 / 16; }}
  img.wide {{ aspect-ratio: 16 / 9; }}
  .song {{ font-size: 22px; font-weight: 700; margin: 14px 0 2px; }}
  .about {{ color: var(--muted); margin: 0 0 14px; }}
  .btn {{ display: block; text-align: center; padding: 14px; border-radius: 12px; margin: 10px 0;
         background: var(--accent); color: #fff; font-weight: 600; text-decoration: none; }}
  .btn.quiet {{ background: var(--card); color: var(--text); }}
  h2 {{ font-size: 13px; text-transform: uppercase; letter-spacing: .1em; color: var(--muted); margin: 32px 0 8px; }}
  ul {{ list-style: none; margin: 0; padding: 0; }}
  li a {{ display: flex; gap: 12px; align-items: center; padding: 8px; border-radius: 12px;
         color: var(--text); text-decoration: none; }}
  li a:hover {{ background: var(--card); }}
  li img {{ width: 96px; aspect-ratio: 16 / 9; object-fit: cover; border-radius: 8px; flex: none; }}
  li small {{ display: block; color: var(--muted); }}
  footer {{ color: var(--muted); font-size: 13px; text-align: center; margin-top: 32px; }}
</style>
</head>
<body>
<main>
  <h1>{channel}</h1>{latest}{earlier}{footer}
</main>{beacon}
</body>
</html>
"""
