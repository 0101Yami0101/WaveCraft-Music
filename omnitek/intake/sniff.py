"""
What a file really is, from its first bytes. A server's Content-Type and a
URL's extension are just claims; these signatures are what the bytes are.
Anything not on this list (archives, executables, PDFs, scripts, office
files) is refused by the caller.
"""


def sniff(data: bytes) -> str | None:
    """'image/png', 'video/mp4', ... or None if it isn't an accepted media type."""
    head = data[:64]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"M4A ", b"M4B "):
            return "audio/mp4"
        if brand in (b"avif", b"avis"):
            return None                      # AVIF: decoders are newer and less battle-tested; refused
        return "video/mp4"                   # mp4, mov, m4v share the ISO-BMFF box layout
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "audio/mpeg"
    return None


def kind_of(mime: str | None) -> str | None:
    return mime.split("/")[0] if mime else None
