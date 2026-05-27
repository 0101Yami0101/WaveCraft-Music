from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
import os

from rembg import remove, new_session

_FG_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(_FG_DIR)

# Blood-red gradient: title text fades from white at top to deep crimson at bottom.
TITLE_COLOR = (180, 20, 30)

CANVAS_SIZE  = (1280, 720)
SIDE_MARGIN  = 55       # title text inset from the left / right edge
TEXT_OVERLAP = 300     # how far the title is allowed to run behind the character
BG_DARKEN    = 120      # 0-255 black overlay on the background so text reads

# birefnet-general is a state-of-the-art segmentation model (~970MB, downloads
# to ~/.u2net/ on first use). It cleanly cuts a character out of busy, dark
# scenes where the anime-specific isnet-anime model fails. Loaded lazily.
_REMBG_SESSION = None
_REMBG_MODEL = "birefnet-general"


def _get_rembg_session():
    global _REMBG_SESSION
    if _REMBG_SESSION is None:
        _REMBG_SESSION = new_session(_REMBG_MODEL)
    return _REMBG_SESSION


# ============================================================
# IMAGE HELPERS
# ============================================================

def resize_with_aspect_ratio(img, target_size=(1280, 720)):
    """Fit an image inside target_size, letterboxed on black (contain)."""
    target_w, target_h = target_size
    img_w, img_h = img.size
    scale = min(target_w / img_w, target_h / img_h)
    new_w = int(img_w * scale)
    new_h = int(img_h * scale)
    resized = img.resize((new_w, new_h), Image.LANCZOS)
    canvas = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 255))
    x = (target_w - new_w) // 2
    y = (target_h - new_h) // 2
    canvas.paste(resized, (x, y), resized)
    return canvas


def _cover_resize(img, target_size):
    """Scale an image to fully cover target_size, cropping the overflow.

    Unlike a letterbox fit this leaves no black bars — the artwork fills
    the whole thumbnail frame.
    """
    tw, th = target_size
    iw, ih = img.size
    scale = max(tw / iw, th / ih)
    nw, nh = int(iw * scale), int(ih * scale)
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - tw) // 2
    top  = (nh - th) // 2
    return img.crop((left, top, left + tw, top + th))


def create_local_gradient(text_w, text_h, target_color):
    buffer_h = int(text_h * 1.2)
    gradient = Image.new("RGBA", (text_w, buffer_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(gradient)
    tr, tg, tb = target_color

    for y in range(buffer_h):
        ratio = y / buffer_h
        r = int(255 * (1 - ratio) + tr * ratio)
        g = int(255 * (1 - ratio) + tg * ratio)
        b = int(255 * (1 - ratio) + tb * ratio)
        draw.line([(0, y), (text_w, y)], fill=(r, g, b, 255))
    return gradient


# ============================================================
# TITLE TEXT
# ============================================================

def _fit_font(words, max_width, font_path, start=170, min_size=70, step=5):
    """Return the largest font size at which every word fits within max_width.

    Words can't be broken mid-word, so the title is sized so the longest
    single word fits the space left of the character.
    """
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    size = start
    while size > min_size:
        font = ImageFont.truetype(font_path, size)
        widest = 0
        for w in words:
            bb = dummy.textbbox((0, 0), w, font=font, stroke_width=4)
            widest = max(widest, bb[2] - bb[0])
        if widest <= max_width:
            return font
        size -= step
    return ImageFont.truetype(font_path, min_size)


def _paint_title_layer(canvas_size, title_text, font, color, box, align="left"):
    """Render the styled title (shadow + glow + stroke + gradient fill) onto a
    transparent canvas-sized layer, laid out inside `box` (x0, y0, x1, y1).
    """
    layer = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    x0, y0, x1, y1 = box
    box_w, box_h = x1 - x0, y1 - y0

    draw = ImageDraw.Draw(layer)

    # --- Word-wrap to the box width ---
    words = title_text.split()
    lines, current = [], ""
    for word in words:
        test = current + " " + word if current else word
        bb = draw.textbbox((0, 0), test, font=font, anchor="lt")
        if (bb[2] - bb[0]) <= box_w or not current:
            current = test
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)

    line_spacing = max(18, int(font.size * 0.16))
    line_data, total_h = [], 0
    for line in lines:
        bb = draw.textbbox((0, 0), line, font=font, anchor="lt")
        lw, lh = bb[2] - bb[0], bb[3] - bb[1]
        line_data.append((line, lw, lh))
        total_h += lh
    total_h += line_spacing * (len(lines) - 1)

    current_y = y0 + (box_h - total_h) // 2

    for line, lw, lh in line_data:
        if align == "left":
            x = x0
        elif align == "right":
            x = x1 - lw
        else:  # center
            x = x0 + (box_w - lw) // 2

        # 1. Blurred shadow
        shadow = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).text((x + 6, current_y + 6), line, font=font,
                                    fill=(0, 0, 0, 220), anchor="lt")
        shadow = shadow.filter(ImageFilter.GaussianBlur(radius=10))
        layer = Image.alpha_composite(layer, shadow)

        # 2. Multi-radius glow
        for radius, alpha in [(10, 200), (25, 130), (50, 70)]:
            glow = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
            ImageDraw.Draw(glow).text((x, current_y), line, font=font,
                                      fill=(*color, alpha), anchor="lt")
            glow = glow.filter(ImageFilter.GaussianBlur(radius=radius))
            layer = Image.alpha_composite(layer, glow)

        # 3. Black stroke
        stroke_mask = Image.new("L", canvas_size, 0)
        ImageDraw.Draw(stroke_mask).text((x, current_y), line, font=font,
                                         fill=255, stroke_width=4, anchor="lt")
        black_stroke = Image.new("RGBA", canvas_size, (0, 0, 0, 255))
        black_stroke.putalpha(stroke_mask)
        layer = Image.alpha_composite(layer, black_stroke)

        # 4. Chrome gradient fill
        text_mask = Image.new("L", canvas_size, 0)
        ImageDraw.Draw(text_mask).text((x, current_y), line, font=font,
                                       fill=255, anchor="lt")
        grad = create_local_gradient(lw, lh, color)
        grad_canvas = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
        grad_canvas.paste(grad, (x, current_y))
        grad_canvas.putalpha(text_mask)
        layer = Image.alpha_composite(layer, grad_canvas)

        current_y += lh + line_spacing

    return layer


# ============================================================
# CHARACTER
# ============================================================

def _boost_character(char):
    """Mildly brighten / punch up the cut-out character so a dark figure
    doesn't disappear against the darkened background."""
    r, g, b, a = char.split()
    rgb = Image.merge("RGB", (r, g, b))
    rgb = ImageEnhance.Brightness(rgb).enhance(1.12)
    rgb = ImageEnhance.Contrast(rgb).enhance(1.08)
    rgb = ImageEnhance.Color(rgb).enhance(1.12)
    r, g, b = rgb.split()
    return Image.merge("RGBA", (r, g, b, a))


def _resolve_text_box(char_bbox, canvas_size):
    """Decide where the title goes based on where the character already is.

    The character is never moved. The title is laid out in whichever side
    has more open space and aligned toward that edge, so the majority of it
    stays visible — only the inner end tucks a few letters behind the figure.

    Returns (text_box, align).
    """
    canvas_w, canvas_h = canvas_size
    top, bottom = 30, canvas_h - 30

    if char_bbox is None:                  # no character — center the title
        return (SIDE_MARGIN, top, canvas_w - SIDE_MARGIN, bottom), "center"

    cl, ct, cr, cb = char_bbox
    open_left  = cl                        # empty space to the left of the figure
    open_right = canvas_w - cr             # empty space to the right

    if open_left >= open_right:
        # more room on the LEFT -> title left-aligned, end tucks behind figure
        box = (SIDE_MARGIN, top, cl + TEXT_OVERLAP, bottom)
        return box, "left"
    else:
        # more room on the RIGHT -> title right-aligned
        box = (cr - TEXT_OVERLAP, top, canvas_w - SIDE_MARGIN, bottom)
        return box, "right"


def _make_character_glow(character_layer, color=(220, 180, 190),
                         blur=26, strength=0.55):
    """Build a soft light halo from the character's silhouette.

    Sitting between the title text and the character, this rim of light
    separates the character from the text behind it so it reads as part of
    the artwork's lighting, not a sticker.
    """
    alpha = character_layer.split()[3]
    solid = Image.new("RGBA", character_layer.size, color + (255,))
    blank = Image.new("RGBA", character_layer.size, (0, 0, 0, 0))
    glow = Image.composite(solid, blank, alpha)
    glow = glow.filter(ImageFilter.GaussianBlur(blur))

    r, g, b, a = glow.split()
    a = a.point(lambda v: int(v * strength))
    return Image.merge("RGBA", (r, g, b, a))


# ============================================================
# THUMBNAIL
# ============================================================

def generate_thumbnail(
    id,
    bg_image_path=None,
    template_path=None,
    title_text="LOVE ROLLERCOASTER",
):
    if template_path is None:
        template_path = os.path.join(BASE_DIR, "assets", "logo_thumbnail.png")

    output_path = os.path.join(BASE_DIR, "data", f"{id}_thumbnail.png")

    source_path = bg_image_path if bg_image_path and os.path.exists(bg_image_path) else template_path
    original = Image.open(source_path).convert("RGBA")

    # ----------------------------------------------------------
    # Layer 1: background — fill the frame, then darken so text reads
    # ----------------------------------------------------------
    bg = _cover_resize(original, CANVAS_SIZE)
    darkened = Image.alpha_composite(
        bg, Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, BG_DARKEN))
    )

    # ----------------------------------------------------------
    # Character: segmented and kept in its NATURAL position — cover-mapped
    # onto the canvas exactly like the background, so it lines up with the
    # artwork it came from and is never moved.
    # ----------------------------------------------------------
    print(f"Segmenting character with {_REMBG_MODEL}...")
    raw_cutout = remove(original, session=_get_rembg_session())
    raw_cutout = _boost_character(raw_cutout)
    character = _cover_resize(raw_cutout, CANVAS_SIZE)

    # The character's bounds drive where the title is placed.
    char_bbox = character.split()[3].getbbox()

    # ----------------------------------------------------------
    # Layer 2: title text — placed in the open space beside the character.
    # Alignment (left / right) adapts to wherever the character is.
    # ----------------------------------------------------------
    text_box, align = _resolve_text_box(char_bbox, CANVAS_SIZE)
    print(f"Character bbox {char_bbox} -> title aligned {align}")

    font_path = os.path.join(BASE_DIR, "assets", "MedievalSharp.ttf")
    text_max_w = max(200, text_box[2] - text_box[0])
    font = _fit_font(title_text.split(), text_max_w, font_path)
    text_layer = _paint_title_layer(CANVAS_SIZE, title_text, font, TITLE_COLOR,
                                    text_box, align=align)

    # ----------------------------------------------------------
    # Layer 3: soft glow so the character lifts off the text behind it
    # ----------------------------------------------------------
    glow = _make_character_glow(character)

    # ----------------------------------------------------------
    # Composite: darkened bg -> title text -> glow -> character
    # ----------------------------------------------------------
    composed = Image.alpha_composite(darkened, text_layer)
    composed = Image.alpha_composite(composed, glow)
    composed = Image.alpha_composite(composed, character)

    composed.convert("RGB").save(output_path)
    print(f"Thumbnail saved: {output_path}")
    return output_path


if __name__ == "__main__":
    import sys
    bg  = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE_DIR, "data", "test_bg.png")
    txt = sys.argv[2] if len(sys.argv) > 2 else "CORRUPT CROWN"
    out = generate_thumbnail("test", bg_image_path=bg, title_text=txt)
    print(f"Output: {out}")
