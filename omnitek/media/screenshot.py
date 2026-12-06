"""
Screenshots of source pages, for "screenshot" scenes.

Runs only inside the Browser container (modal_app.py): no secrets, no
storage. In there, a real browser runs the page's JavaScript, so it's
fenced in further:
  - the page URL must pass the intake's policy (public https only);
  - every request the page makes (images, scripts, frames) to a private or
    internal address is blocked, so a page can't reach into the cloud's
    own network;
  - downloads are disabled;
  - the output must really be a PNG and under the size cap.
Cookie and consent banners are hidden before the shot.

The shot is tall (1600x2000) so the renderer can scroll down it slowly.
"""
import ipaddress
from urllib.parse import urlsplit

from intake import policy
from intake.policy import Refused
from intake.sniff import sniff

WIDTH, HEIGHT = 1600, 2000
MAX_PNG = 15 * 1024 * 1024
HIDE_CSS = ("[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],[class*=gdpr i],"
            "[id*=gdpr i],[aria-label*=cookie i],[class*=banner i][class*=privacy i]"
            "{display:none!important;visibility:hidden!important}")


def blocked(url: str) -> bool:
    """True for requests a page must not make: non-web schemes, local and private addresses."""
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about"):
        return False                                   # in-page content, never the network
    if parts.scheme not in ("http", "https"):
        return True
    host = (parts.hostname or "").lower()
    if host in ("localhost", "metadata.google.internal") or host.endswith((".internal", ".local", ".localhost")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False                                   # a name: the page URL itself was checked by the policy
    return not ip.is_global


def shoot(urls: list[str]) -> list[dict]:
    from playwright.sync_api import sync_playwright

    out = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
        try:
            for url in urls:
                try:
                    policy.check_url(url, want_file=False)
                except Refused as exc:
                    out.append({"ok": False, "url": url, "reason": str(exc)})
                    continue
                ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, accept_downloads=False,
                                          user_agent=f"Mozilla/5.0 (compatible; {policy.USER_AGENT})")
                page = ctx.new_page()
                page.route("**/*", lambda route: route.abort() if blocked(route.request.url) else route.continue_())
                try:
                    page.goto(url, wait_until="load", timeout=30_000)
                    page.wait_for_timeout(1500)
                    page.add_style_tag(content=HIDE_CSS)
                    page.wait_for_timeout(300)
                    png = page.screenshot(full_page=False, type="png")
                    if sniff(png) != "image/png" or len(png) > MAX_PNG:
                        raise ValueError("unexpected screenshot output")
                    out.append({"ok": True, "url": url, "data": png})
                except Exception as exc:
                    out.append({"ok": False, "url": url, "reason": f"{type(exc).__name__}: {str(exc)[:150]}"})
                finally:
                    ctx.close()
        finally:
            browser.close()
    return out
