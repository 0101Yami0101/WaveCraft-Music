"""
python -m social <command>        (run from the repo root; reads .env)

  check     which platforms are set up, and whether their logins work
  post      share a published YouTube video
  retry     try again where a video's sharing failed
  status    what went where, for recent releases
  hub       build the hub page locally (--deploy to publish it)
  auth      one-time login helpers: youtube | meta | threads | tumblr

Examples:
  python -m social check
  python -m social post --youtube https://youtu.be/VIDEOID --clip short.mp4 --dry-run
  python -m social post --youtube VIDEOID --clip short.mp4 --short SHORTID
  python -m social retry --youtube VIDEOID

Everything reads profiles/<profile>.toml (default: wavecraft). Nothing here
touches Modal.
"""
import argparse
import os
import sys
from pathlib import Path

from social import http
from social.hub import Hub
from social.ledger import Ledger
from social.platforms import REGISTRY
from social.profile import load_profile
from social.release import Release, parse_title, video_id
from social.runner import ICONS, share, youtube_status
from social.tokens import TokenStore


def _only(args):
    return [x.strip() for x in args.only.split(",") if x.strip()] if getattr(args, "only", None) else None


# ---------- check ----------

def cmd_check(args, profile) -> int:
    tokens = TokenStore(profile.data_dir / "tokens.json")
    wanted = _only(args)
    bad = 0
    for name, cfg in profile.platforms.items():
        if wanted and name not in wanted:
            continue
        cls = REGISTRY.get(name)
        if cls is None:
            print(f"?  {name}: no such platform")
            continue
        p = cls(cfg, profile, tokens)
        if not cfg.enabled:
            print(f"·  {p.label}: off")
            continue
        gaps = p.missing()
        if gaps:
            print(f"✗  {p.label}: needs {', '.join(gaps)}")
            bad += 1
            continue
        if args.offline:
            print(f"✓  {p.label}: set up (login not tested)")
            continue
        try:
            print(f"✓  {p.label}: {p.check()}")
        except Exception as exc:                        # noqa: BLE001 — report every platform
            print(f"✗  {p.label}: {exc if isinstance(exc, http.PlatformError) else f'{type(exc).__name__}: {exc}'}")
            bad += 1

    hub = Hub(profile)
    if not wanted or "hub" in wanted:
        if not hub.enabled:
            print("·  Hub page: off")
        elif hub.missing():
            print(f"✗  Hub page: needs {', '.join(hub.missing())}")
            bad += 1
        else:
            print(f"✓  Hub page: {hub.url}")
    return 1 if bad else 0


# ---------- post / retry ----------

def cmd_post(args, profile) -> int:
    vid = video_id(args.youtube)
    if not vid:
        print("--youtube needs a YouTube link or video id", file=sys.stderr)
        return 2
    if args.clip and not Path(args.clip).is_file():
        print(f"--clip: no such file: {args.clip}", file=sys.stderr)
        return 2

    name, genre, tagline, title = args.name, args.genre, args.tagline, args.title
    if not (name and genre):
        ok, yt_title = youtube_status(vid)
        if ok:                                          # fill the gaps from the title on YouTube
            n, g, t = parse_title(yt_title)
            name, genre, tagline = name or n, genre or g, tagline or t
            title = title or yt_title
    if not name:
        print("Couldn't read the song's name from YouTube; pass --name (and --genre).", file=sys.stderr)
        return 2

    release = Release(
        youtube_id=vid, name=name, genre=genre or "", tagline=tagline or "", title=title or "",
        description=args.description or "",
        short_id=video_id(args.short) if args.short else "",
        clip=str(Path(args.clip).resolve()) if args.clip else "",
        tags=[t.strip() for t in (args.tags or "").split(",") if t.strip()],
    )
    report = share(release, profile, only=_only(args), dry_run=args.dry_run, force=args.force,
                   check_public=not args.no_public_check)
    print("\n" + report.summary())
    return 1 if (report.failed or report.waiting) else 0


def cmd_retry(args, profile) -> int:
    vid = video_id(args.youtube)
    entry = Ledger(profile.data_dir / "ledger.json").entry(vid)
    if not entry.get("release"):
        print(f"Nothing has been shared for {vid or args.youtube} yet; use `post`.", file=sys.stderr)
        return 2
    release = Release.from_dict(entry["release"])
    if release.clip and not Path(release.clip).is_file():
        print(f"The clip ({release.clip}) is gone, so this round posts links only. "
              f"Pass --clip to use another file.")
        release.clip = ""
    if args.clip:
        release.clip = str(Path(args.clip).resolve())
    report = share(release, profile, only=_only(args), force=args.force)
    print("\n" + report.summary())
    return 1 if (report.failed or report.waiting) else 0


# ---------- status ----------

def cmd_status(args, profile) -> int:
    recent = Ledger(profile.data_dir / "ledger.json").recent(args.last)
    if not recent:
        print("Nothing shared yet.")
        return 0
    for key, entry in recent:
        rel = entry.get("release") or {}
        print(f"\n{rel.get('name', key)}  https://youtu.be/{key}")
        for name, st in (entry.get("platforms") or {}).items():
            print(f"   {ICONS.get(st.get('status'), '·')} {name}: "
                  f"{st.get('url') or st.get('detail') or st.get('status')}")
    return 0


# ---------- hub ----------

def cmd_hub(args, profile) -> int:
    hub = Hub(profile)
    releases = hub.releases()
    site = hub.build(releases)
    print(f"Built {site / 'index.html'} ({len(releases)} song(s)). Open it in a browser to see the page.")
    if args.deploy:
        gaps = hub.missing()
        if gaps:
            print(f"Can't deploy yet; needs {', '.join(gaps)}", file=sys.stderr)
            return 1
        hub.deploy(site)
        print(f"Live at {hub.url}")
    return 0


# ---------- auth helpers ----------

def cmd_auth(args, profile) -> int:
    return {"youtube": _auth_youtube, "meta": _auth_meta, "threads": _auth_threads,
            "tumblr": _auth_tumblr}[args.service](args, profile)


def _env(profile, platform: str, key: str) -> str:
    cfg = profile.platforms.get(platform)
    return cfg.env_name(key) if cfg else key.upper()


def _paste_back(link: str) -> str:
    print(f"\n1. Open this link and allow access:\n\n   {link}\n")
    print("2. The browser then lands on an address that doesn't load (that's expected).")
    print("   Copy that whole address from the address bar and paste it here:")
    return input("> ").strip()


def _auth_youtube(args, profile) -> int:
    from google_auth_oauthlib.flow import InstalledAppFlow

    from social.platforms.youtube import SCOPES

    secrets = Path(args.client_secrets)
    if not secrets.is_file():
        print(f"Needs the OAuth client file from Google Cloud (the one uploads use): {secrets}\n"
              f"Pass --client-secrets PATH.", file=sys.stderr)
        return 2
    creds = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES).run_local_server(port=0)
    path = profile.data_dir / "youtube_token.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(creds.to_json(), encoding="utf-8")
    print(f"\nSaved to {path}; this PC is set.")
    print(f"For the cloud later, the same JSON goes in {_env(profile, 'youtube', 'token_json')}.")
    return 0


def _auth_meta(args, profile) -> int:
    from social.platforms.meta import GRAPH_VERSION

    base = f"https://graph.facebook.com/{GRAPH_VERSION}"
    long_lived = http.json_of(http.call("GET", f"{base}/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": args.app_id,
        "client_secret": args.app_secret, "fb_exchange_token": args.user_token}))["access_token"]
    pages = http.json_of(http.call("GET", f"{base}/me/accounts", params={
        "fields": "id,name,access_token,instagram_business_account{id,username}",
        "access_token": long_lived})).get("data", [])
    if not pages:
        print("This login manages no Pages, or pages_show_list wasn't ticked when the token was made.")
        return 1
    env = _env(profile, "facebook", "page_token")
    for p in pages:
        ig = p.get("instagram_business_account") or {}
        print(f"\nPage: {p['name']}")
        print(f'  page_id = "{p["id"]}"      <- profiles/{profile.name}.toml, [platforms.facebook] and [platforms.instagram]')
        print(f"  Instagram: @{ig['username']} is linked" if ig.get("username")
              else "  Instagram: none linked to this Page yet")
        if not args.save:
            print(f"  {env}={p['access_token']}      <- .env (this Page token doesn't expire)")

    if args.save:
        # Straight into .env, so the token is never shown on screen or copied by hand.
        wanted = (args.page or "").strip().lower()
        chosen = [p for p in pages if wanted in (p["id"], p["name"].lower())] if wanted else pages
        if len(chosen) != 1:
            print(f"\nThis login manages {len(pages)} Pages; say which one with --page \"<name or id>\".")
            return 1
        _set_env_line(Path.cwd() / ".env", env, chosen[0]["access_token"])
        print(f"\nSaved {env} to .env for the Page \"{chosen[0]['name']}\" (this Page token doesn't expire).")
    return 0


def _set_env_line(path: Path, name: str, value: str) -> None:
    """Set NAME=value in a .env file: replaces the line if it's there, else adds it. Other lines are untouched."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == name:
            lines[i] = f"{name}={value}"
            break
    else:
        lines.append(f"{name}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _auth_threads(args, profile) -> int:
    token = args.token
    if not token:                                      # log in through the browser
        from urllib.parse import parse_qs, urlencode, urlparse

        back = _paste_back("https://threads.net/oauth/authorize?" + urlencode({
            "client_id": args.app_id, "redirect_uri": args.redirect,
            "scope": "threads_basic,threads_content_publish", "response_type": "code"}))
        code = parse_qs(urlparse(back).query).get("code", [""])[0]
        if not code:
            print("That address has no ?code= in it; try again.", file=sys.stderr)
            return 1
        token = http.json_of(http.call("POST", "https://graph.threads.net/oauth/access_token", data={
            "client_id": args.app_id, "client_secret": args.app_secret, "grant_type": "authorization_code",
            "redirect_uri": args.redirect, "code": code}))["access_token"]
    try:
        out = http.json_of(http.call("GET", "https://graph.threads.net/access_token", params={
            "grant_type": "th_exchange_token", "client_secret": args.app_secret, "access_token": token}))
        token = out["access_token"]
        print(f"Exchanged for a long-lived token ({int(out.get('expires_in', 0)) // 86400} days; "
              f"refreshed automatically from here on).")
    except http.PlatformError as exc:
        print(f"Couldn't exchange it ({exc}); if it's already long-lived, it's fine as it is.")
    me = http.json_of(http.call("GET", "https://graph.threads.net/v1.0/me", params={
        "fields": "id,username", "access_token": token}))
    print(f"\n@{me.get('username')} (user id {me.get('id')})")
    print(f"{_env(profile, 'threads', 'access_token')}={token}      <- .env")
    return 0


def _auth_tumblr(args, profile) -> int:
    from requests_oauthlib import OAuth1Session

    session = OAuth1Session(args.consumer_key, client_secret=args.consumer_secret, callback_uri=args.redirect)
    session.fetch_request_token("https://www.tumblr.com/oauth/request_token")
    back = _paste_back(session.authorization_url("https://www.tumblr.com/oauth/authorize"))
    session.parse_authorization_response(back)
    tokens = session.fetch_access_token("https://www.tumblr.com/oauth/access_token")
    print("\nPut these in .env:")
    print(f"{_env(profile, 'tumblr', 'consumer_key')}={args.consumer_key}")
    print(f"{_env(profile, 'tumblr', 'consumer_secret')}={args.consumer_secret}")
    print(f"{_env(profile, 'tumblr', 'token')}={tokens['oauth_token']}")
    print(f"{_env(profile, 'tumblr', 'token_secret')}={tokens['oauth_token_secret']}")
    return 0


# ---------- entry ----------

def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # never crash on a console that can't show emoji
    ap = argparse.ArgumentParser(prog="python -m social", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default="wavecraft", help="profiles/<name>.toml (default: wavecraft)")
    sub = ap.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="which platforms are set up, and do their logins work")
    c.add_argument("--only", help="comma-separated platforms")
    c.add_argument("--offline", action="store_true", help="only look at what's configured; no network")

    p = sub.add_parser("post", help="share a published YouTube video")
    p.add_argument("--youtube", required=True, help="the full video's link or id")
    p.add_argument("--clip", help="vertical teaser to post (the Short's file); without it, links only")
    p.add_argument("--short", help="the Short's link or id, if there is one")
    p.add_argument("--name", help="song name (default: read from the YouTube title)")
    p.add_argument("--genre")
    p.add_argument("--tagline")
    p.add_argument("--title")
    p.add_argument("--description", help="a line or two about the song")
    p.add_argument("--tags", help="comma-separated extra tags")
    p.add_argument("--only", help="comma-separated platforms, e.g. bluesky,telegram")
    p.add_argument("--dry-run", action="store_true", help="show each post; send nothing")
    p.add_argument("--force", action="store_true", help="post again where it's already up")
    p.add_argument("--no-public-check", action="store_true", help="don't check the video is public first")

    r = sub.add_parser("retry", help="try again where a video's sharing failed")
    r.add_argument("--youtube", required=True)
    r.add_argument("--clip", help="use this clip instead of the one recorded")
    r.add_argument("--only")
    r.add_argument("--force", action="store_true")

    s = sub.add_parser("status", help="what went where, for recent releases")
    s.add_argument("--last", type=int, default=10)

    h = sub.add_parser("hub", help="build the hub page locally")
    h.add_argument("--deploy", action="store_true", help="and publish it to Cloudflare Pages")

    a = sub.add_parser("auth", help="one-time login helpers")
    a.add_argument("service", choices=["youtube", "meta", "threads", "tumblr"])
    a.add_argument("--client-secrets", default="upload/client_secrets.json", help="youtube: the OAuth client file")
    a.add_argument("--app-id", help="meta / threads: the Meta app's id")
    a.add_argument("--app-secret", help="meta / threads: the app's secret")
    a.add_argument("--user-token", help="meta: a user token from the Graph API Explorer")
    a.add_argument("--save", action="store_true",
                   help="meta: write the Page token into .env instead of printing it")
    a.add_argument("--page", help="meta, with --save: which Page (name or id), if the login manages several")
    a.add_argument("--token", help="threads: a token from the app's Threads settings (else: browser login)")
    a.add_argument("--consumer-key", help="tumblr: the app's OAuth consumer key")
    a.add_argument("--consumer-secret", help="tumblr: the app's OAuth consumer secret")
    a.add_argument("--redirect", default="https://localhost/",
                   help="threads / tumblr: the callback URL registered with the app (default https://localhost/)")

    args = ap.parse_args(argv)
    profile = load_profile(args.profile)          # also reads .env
    if args.command == "auth":
        if args.service == "meta":
            # Flags win; otherwise these .env names are picked up, so secrets needn't be typed on a command line.
            for attr, names in (("app_id", ("FB_APP_ID", "META_APP_ID")),
                                ("app_secret", ("APP_SECRET", "FB_APP_SECRET", "META_APP_SECRET")),
                                ("user_token", ("FB_ACCESS_TOKEN", "FB_USER_TOKEN", "META_USER_TOKEN"))):
                if not getattr(args, attr):
                    setattr(args, attr, next((os.environ[n].strip() for n in names if os.environ.get(n, "").strip()), None))
        need = {"meta": ("app_id", "app_secret", "user_token"),
                "threads": ("app_secret",) + (() if args.token else ("app_id",)),
                "tumblr": ("consumer_key", "consumer_secret")}
        gaps = [f"--{k.replace('_', '-')}" for k in need.get(args.service, ()) if not getattr(args, k)]
        if gaps:
            ap.error(f"auth {args.service} needs {' '.join(gaps)}")

    handler = {"check": cmd_check, "post": cmd_post, "retry": cmd_retry, "status": cmd_status,
               "hub": cmd_hub, "auth": cmd_auth}[args.command]
    try:
        return handler(args, profile)
    except http.PlatformError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
