"""
fetch_text / fetch_media: the intake's two front doors. They never raise for
a bad download: they return IntakeResult(ok=False, reason=...) and log it.
"""
import hashlib
import json
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from intake import media, net, policy, scan, text
from intake.policy import Refused
from intake.sniff import kind_of, sniff


@dataclass
class IntakeResult:
    ok: bool
    url: str
    kind: str                         # "text", "image", "video" or "audio"
    reason: str = ""
    final_url: str = ""
    mime: str = ""
    text: str = ""                    # for kind "text": readable text, or raw JSON/XML
    data: bytes = b""                 # for media: the re-encoded file
    suffix: str = ""                  # ".png", ".mp4" or ".wav"
    sha256_in: str = ""
    sha256_out: str = ""
    bytes_in: int = 0
    duration: float = 0.0             # media length in seconds (video/audio), from ffprobe
    at: float = field(default_factory=time.time)

    def audit(self) -> dict:
        """One audit-log line: everything except the content itself."""
        record = asdict(self)
        record.pop("data")
        record["text_chars"] = len(record.pop("text"))
        return record


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_text(url: str, session=None) -> IntakeResult:
    """Readable text from any public https page or feed. Never a file."""
    result = IntakeResult(ok=False, url=url, kind="text")
    try:
        got = net.get(url, want_file=False, limit=policy.TEXT_LIMIT, session=session)
        result.final_url, result.mime, result.bytes_in = got.final_url, got.content_type, len(got.body)
        result.sha256_in = _sha(got.body)
        if got.content_type not in policy.TEXT_TYPES:
            raise Refused(f"'{got.content_type or 'unknown'}' isn't text; files only come through fetch_media")
        if sniff(got.body):
            raise Refused("claims to be text but is a media file")
        raw = got.body.decode("utf-8", errors="replace")
        if got.content_type in ("text/html", "application/xhtml+xml"):
            result.text = text.html_to_text(raw, got.final_url)
            if not result.text:
                raise Refused("no readable text on the page")
        else:
            result.text = text.clean(raw, limit=policy.TEXT_LIMIT)
        result.ok = True
    except Refused as exc:
        result.reason = str(exc)
    except Exception as exc:                                   # network errors etc.
        result.reason = f"fetch failed: {type(exc).__name__}: {exc}"
    return result


def fetch_media(url: str, kind: str, session=None, clamscan=None, sig_dir=None) -> IntakeResult:
    """
    An image, video or audio file from an allowlisted site, checked, scanned
    and re-encoded. result.data is the clean file; the original is discarded.
    """
    result = IntakeResult(ok=False, url=url, kind=kind)
    try:
        if kind not in policy.MEDIA_LIMITS:
            raise Refused(f"unknown media kind '{kind}'")
        got = net.get(url, want_file=True, limit=policy.MEDIA_LIMITS[kind], session=session)
        result.final_url, result.bytes_in = got.final_url, len(got.body)
        result.sha256_in = _sha(got.body)
        mime = sniff(got.body)
        result.mime = mime or ""
        if kind_of(mime) != kind:
            raise Refused(f"expected {kind}, but the file is {mime or 'not an accepted media type'}")

        with tempfile.TemporaryDirectory(prefix="intake_") as tmp:
            work = Path(tmp)
            original = work / "original.bin"
            original.write_bytes(got.body)

            verdict = scan.scan(original, clamscan, **({"sig_dir": sig_dir} if sig_dir else {}))
            if not verdict.clean:
                raise Refused(f"virus scan: {verdict.detail}")
            probed = media.probe(original)
            media.check(probed, kind)
            result.duration = probed.duration

            out = media.reencode(original, kind, work)
            verdict = scan.scan(out, clamscan, **({"sig_dir": sig_dir} if sig_dir else {}))
            if not verdict.clean:
                raise Refused(f"virus scan of re-encoded file: {verdict.detail}")
            result.data = out.read_bytes()
            result.suffix = out.suffix
            result.sha256_out = _sha(result.data)
        result.ok = True
    except Refused as exc:
        result.reason = str(exc)
    except Exception as exc:
        result.reason = f"fetch failed: {type(exc).__name__}: {exc}"
    return result


def audit_line(result: IntakeResult) -> str:
    return json.dumps(result.audit(), ensure_ascii=False)
