"""
The one place that talks to the internet for the intake.

Redirects are followed by hand so every hop is checked against the policy
(a trusted link can't bounce us to an untrusted or private address), and
the size cap is enforced while streaming, not just from what the server
claims.

The DNS check and the actual connection resolve the name separately, so a
hostile DNS server could answer differently the second time. That gap is
accepted because this only ever runs in a throwaway container that holds no
secrets and has no storage (modal_app.py), so there is nothing behind it to
reach.
"""
from dataclasses import dataclass
from urllib.parse import urljoin

import requests

from intake import policy
from intake.policy import Refused


@dataclass
class Fetched:
    body: bytes
    final_url: str
    content_type: str          # lower-case, without parameters


def get(url: str, *, want_file: bool, limit: int, session: requests.Session | None = None) -> Fetched:
    """Download `url` within policy; raises Refused for anything it won't take."""
    http = session or requests.Session()
    current = url
    for _ in range(policy.MAX_REDIRECTS + 1):
        policy.check_url(current, want_file)
        resp = http.get(
            current,
            stream=True,
            allow_redirects=False,
            timeout=(policy.CONNECT_TIMEOUT, policy.READ_TIMEOUT),
            headers={"User-Agent": policy.USER_AGENT, "Accept-Encoding": "identity"},
        )
        try:
            if resp.is_redirect or resp.is_permanent_redirect:
                location = resp.headers.get("Location", "")
                if not location:
                    raise Refused("redirect without a Location")
                current = urljoin(current, location)
                continue
            if resp.status_code != 200:
                raise Refused(f"HTTP {resp.status_code}")
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > limit:
                raise Refused(f"too large ({int(declared):,} bytes; limit {limit:,})")
            body = bytearray()
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                body.extend(chunk)
                if len(body) > limit:
                    raise Refused(f"too large (over {limit:,} bytes)")
            ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            return Fetched(bytes(body), current, ctype)
        finally:
            resp.close()
    raise Refused(f"more than {policy.MAX_REDIRECTS} redirects")
