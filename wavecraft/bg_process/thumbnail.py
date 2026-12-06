"""
Thumbnail compositor — replaces asking DALL-E to render the title itself.

Typography is done locally rather than by the image model, which is both a
reliability and a quality win: the title is always spelled correctly, always
legible at 320x180, and always in the channel's font. The accent colour is
pulled from the background with the same dominant-colour routine the video's
glow uses, so the thumbnail and the video read as one piece.

Layout (bottom-left, over a gradient scrim):

    +--------------------------------------------------+
    |                                          [logo]  |
    |                   < artwork >                    |
    |                                                  |
    |  ==                                              |
    |  GENRE                                           |
    |  SONG TITLE                                      |
    +--------------------------------------------------+

Set THUMB_CUTOUT=true to instead layer the title *behind* a segmented
character, which is what the original ChatGPT prompt asked for. It looks
excellent when segmentation is clean and shows hair halos when it isn't, so
it is off by default for an unattended daily upload.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from config import ASSETS_DIR, env_bool, env_str
from visuals.seewav_standalone import _extract_dominant_color

WIDTH = 1920
HEIGHT = 1080

MARGIN = 96
SCRIM_START = 0.44          # fraction of the frame height where darkening begins
SCRIM_STRENGTH = 0.88       # peak darkening at the very bottom
TITLE_MAX_SIZE = 190
TITLE_MIN_SIZE = 72
TITLE_MAX_LINES = 2
GENRE_SIZE = 40
GENRE_TRACKING = 8          # extra px between genre letters
LOGO_WIDTH = 210

USE_CUTOUT = env_bool("THUMB_CUTOUT", False)

# Heavy display faces, best first. Impact is the workstation default; the
# DejaVu and Liberation entries are what Debian-based containers ship.
_FONT_CANDIDATES = (
    "Anton-Regular.ttf",
    "Impact.ttf",
    "impact.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/impact.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)


# ============================================================
# FONT DISCOVERY
# ============================================================

def _font_path() -> str:
    """Locate a heavy display font, preferring anything bundled in assets/fonts."""
    override = env_str("THUMB_FONT", "")
    if override and Path(override).exists():
        return override

    fonts_dir = ASSETS_DIR / "fonts"
    if fonts_dir.is_dir():
        for candidate in sorted(fonts_dir.glob("*.tt[fc]")):
            return str(candidate)

    for candidate in _FONT_CANDIDATES:
        p = Path(candidate)
        if p.is_absolute() and p.exists():
            return str(p)

    raise RuntimeError(
        "No display font found. Drop a .ttf into assets/fonts/, or set "
        "THUMB_FONT to a font file path."
    )


# ============================================================
# TEXT LAYOUT
# ============================================================

def _wrap_to_width(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """Greedy word wrap using real glyph metrics."""
    words = text.split()
    if not words:
        return [""]

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if font.getlength(trial) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _fit_title(text: str, font_file: str, max_width: int, max_height: int):
    """
    Shrink the title until it fits the box in both axes.

    Returns (font, lines, line_height).
    """
    for size in range(TITLE_MAX_SIZE, TITLE_MIN_SIZE - 1, -4):
        font = ImageFont.truetype(font_file, size)
        lines = _wrap_to_width(text, font, max_width)
        if len(lines) > TITLE_MAX_LINES:
            continue
        line_height = int(size * 1.06)
        if len(lines) * line_height <= max_height:
            return font, lines, line_height

    # Nothing fit — take the smallest size and let the wrap run long.
    font = ImageFont.truetype(font_file, TITLE_MIN_SIZE)
    lines = _wrap_to_width(text, font, max_width)[:TITLE_MAX_LINES]
    return font, lines, int(TITLE_MIN_SIZE * 1.06)


def _draw_tracked_text(draw: ImageDraw.ImageDraw, xy, text, font, fill, tracking: int):
    """Draw text with extra letter spacing — PIL has no tracking of its own."""
    x, y = xy
    for char in text:
        # Offset shadow first: the accent hue often sits on artwork of the
        # same hue, where colour alone gives almost no separation.
        draw.text((x + 2, y + 3), char, font=font, fill=(0, 0, 0), anchor="ls")
        draw.text((x, y), char, font=font, fill=fill, anchor="ls")
        x += font.getlength(char) + tracking
    return x - tracking


def _accent_for_text(accent: "np.ndarray") -> tuple[int, int, int]:
    """
    Lift the extracted colour to a value that stays readable on top of its
    own hue. Keeps the hue — that is what ties the thumbnail to the
    video's glow — but takes it to full brightness and eases the
    saturation back so it separates by luminance rather than by chroma.
    """
    import colorsys

    h, _, _ = colorsys.rgb_to_hsv(*(float(c) for c in accent))
    r, g, b = colorsys.hsv_to_rgb(h, 0.72, 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


# ============================================================
# LAYERS
# ============================================================

def _apply_scrim(img: Image.Image) -> Image.Image:
    """
    Darken the lower part of the frame with a smooth gradient so the title
    has something to sit on without flattening the artwork above it.
    """
    arr = np.asarray(img, dtype=np.float32) / 255.0

    start = int(HEIGHT * SCRIM_START)
    ramp = np.zeros(HEIGHT, dtype=np.float32)
    t = np.linspace(0.0, 1.0, HEIGHT - start, dtype=np.float32)
    ramp[start:] = (t * t * (3.0 - 2.0 * t)) * SCRIM_STRENGTH   # smoothstep

    arr *= (1.0 - ramp)[:, np.newaxis, np.newaxis]
    return Image.fromarray((arr * 255.0).round().astype(np.uint8))


def _draw_shadowed_lines(base: Image.Image, lines, font, line_height, baseline_y) -> None:
    """
    Render the title with a soft drop shadow, so it stays readable even over
    a bright patch of artwork.
    """
    shadow = Image.new("L", (WIDTH, HEIGHT), 0)
    shadow_draw = ImageDraw.Draw(shadow)
    for i, line in enumerate(lines):
        y = baseline_y - (len(lines) - 1 - i) * line_height
        shadow_draw.text((MARGIN + 6, y + 8), line, font=font, fill=255, anchor="ls")
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    base.paste(Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0)), (0, 0), shadow)

    draw = ImageDraw.Draw(base)
    for i, line in enumerate(lines):
        y = baseline_y - (len(lines) - 1 - i) * line_height
        draw.text((MARGIN, y), line, font=font, fill=(255, 255, 255), anchor="ls")


def _paste_logo(base: Image.Image, logo_path: Path) -> None:
    logo = Image.open(logo_path).convert("RGBA")
    scale = LOGO_WIDTH / logo.width
    logo = logo.resize((LOGO_WIDTH, max(1, int(logo.height * scale))), Image.Resampling.LANCZOS)
    base.paste(logo, (WIDTH - MARGIN - logo.width, MARGIN - 40), logo)


def _cutout_character(bg_image_path: Path) -> Image.Image | None:
    """
    Segment the character so the title can sit behind them.

    Returns an RGBA layer, or None when rembg is unavailable — the caller
    then keeps the flat scrim layout.
    """
    try:
        from rembg import remove
    except ImportError:
        print("  THUMB_CUTOUT is on but rembg is not installed — using flat layout")
        return None

    try:
        source = Image.open(bg_image_path).convert("RGBA")
        return remove(source)
    except Exception as exc:
        print(f"  Character segmentation failed ({exc}) — using flat layout")
        return None


# ============================================================
# PUBLIC API
# ============================================================

def create_thumbnail(
    bg_image_path: str,
    song_name: str,
    genre: str,
    output_path: str,
    logo_path: str | None = None,
) -> str:
    """
    Composite the YouTube thumbnail from the background artwork.

    Returns output_path.
    """
    bg_path = Path(bg_image_path)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    accent = _extract_dominant_color(bg_path)
    accent_rgb = _accent_for_text(accent)

    base = Image.open(bg_path).convert("RGB")
    if base.size != (WIDTH, HEIGHT):
        base = base.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)

    base = _apply_scrim(base)

    font_file = _font_path()
    title = song_name.strip().upper()
    text_box_width = WIDTH - 2 * MARGIN
    font, lines, line_height = _fit_title(title, font_file, text_box_width, 2 * TITLE_MAX_SIZE)

    title_baseline = HEIGHT - MARGIN
    _draw_shadowed_lines(base, lines, font, line_height, title_baseline)

    # Genre strap and accent bar, stacked above the title block.
    draw = ImageDraw.Draw(base)
    genre_baseline = title_baseline - len(lines) * line_height - 28
    genre_font = ImageFont.truetype(font_file, GENRE_SIZE)
    _draw_tracked_text(
        draw, (MARGIN, genre_baseline), genre.strip().upper(),
        genre_font, accent_rgb, GENRE_TRACKING,
    )

    bar_y = genre_baseline - GENRE_SIZE - 26
    draw.rectangle([MARGIN + 2, bar_y + 3, MARGIN + 152, bar_y + 12], fill=(0, 0, 0))
    draw.rectangle([MARGIN, bar_y, MARGIN + 150, bar_y + 9], fill=accent_rgb)

    if USE_CUTOUT:
        character = _cutout_character(bg_path)
        if character is not None:
            base.paste(character, (0, 0), character)

    logo = Path(logo_path) if logo_path else (ASSETS_DIR / "logo.png")
    if logo.exists():
        _paste_logo(base, logo)

    base.save(out, "PNG", optimize=True)
    print(f"  Thumbnail composited: {out.name}")
    return str(out)
