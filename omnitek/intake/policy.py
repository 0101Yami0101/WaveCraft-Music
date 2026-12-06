"""
What the intake accepts: which sites may give us files, what kinds of file,
and how big. Changing any of this widens what reaches the pipeline, so it
lives in one small file that's easy to review.
"""
import ipaddress
import socket
from urllib.parse import urlsplit

# Sites allowed to give us FILES (images, video, audio). Exact hosts only:
# a subdomain isn't trusted just because its parent is.
MEDIA_HOSTS = {
    "images.pexels.com",
    "videos.pexels.com",
    "cdn.pixabay.com",
    "pixabay.com",
    "upload.wikimedia.org",
}

# Every other public https site may give us TEXT only (pages, feeds, JSON).
TEXT_TYPES = {
    "text/html", "text/plain", "application/xhtml+xml",
    "application/xml", "text/xml", "application/atom+xml", "application/rss+xml",
    "application/json",
}

# kind -> (max download bytes, accepted signatures). Checked against the
# file's first bytes, never against its name or the server's say-so.
MEDIA_LIMITS = {
    "image": 25 * 1024 * 1024,
    "video": 300 * 1024 * 1024,
    "audio": 60 * 1024 * 1024,
}
TEXT_LIMIT = 3 * 1024 * 1024

MAX_PIXELS = 50_000_000            # an image bigger than this is a decompression bomb, not a photo
MAX_VIDEO_SECONDS = 120
MAX_AUDIO_SECONDS = 15 * 60
MAX_VIDEO_SIDE = 3840
MAX_REDIRECTS = 5
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 60
USER_AGENT = "OmniteK-intake/0.1"  # generic on purpose: no personal details go to other sites


class Refused(Exception):
    """A download the policy doesn't allow. The message says why."""


def check_url(url: str, want_file: bool) -> str:
    """The host, if this URL may be fetched; raises Refused otherwise."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise Refused(f"only https is allowed, not '{parts.scheme or 'none'}'")
    if parts.username or parts.password:
        raise Refused("URLs with embedded credentials are refused")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise Refused("no host in URL")
    if want_file and host not in MEDIA_HOSTS:
        raise Refused(f"'{host}' isn't on the media allowlist; files only come from: "
                      + ", ".join(sorted(MEDIA_HOSTS)))
    check_public(host)
    return host


def check_public(host: str) -> None:
    """
    Refuse hosts that resolve to private, local or otherwise special
    addresses, so a link can't point the fetcher at a network it shouldn't
    see (a cloud metadata service, a router, localhost).
    """
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise Refused(f"can't resolve '{host}': {exc}") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise Refused(f"'{host}' resolves to a non-public address ({ip})")
