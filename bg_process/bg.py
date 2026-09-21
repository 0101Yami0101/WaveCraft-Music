"""
Background artwork and song metadata.

The prompts are the tuned originals; what changed underneath them is the
plumbing. The local Ollama server became a hosted free-tier LLM called with
a response schema, and the Selenium/ChatGPT DALL-E crawler became a real
image API. Nothing here starts or kills a subprocess any more, which is
what made the old version workstation-only.
"""
import os
import re

from config import SHARED_DIR, TEMP_DIR, ensure_dirs
from services import images, llm
from bg_process.thumbnail import create_thumbnail
from bg_process.video_gen import generate_loop_bg_video

# Re-exported so existing callers of bg.extract_json keep working.
extract_json = llm.extract_json


# ============================================================
# RESPONSE SCHEMAS
# ============================================================

_SCENE_SCHEMA = {
    "type": "OBJECT",
    "properties": {"scene": {"type": "STRING"}},
    "required": ["scene"],
}

_DETAILS_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "name": {"type": "STRING"},
        "genre": {"type": "STRING"},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "description": {"type": "STRING"},
    },
    "required": ["name", "genre", "tags", "description"],
}


# ============================================================
# PROMPTS
# ============================================================

def _scene_is_female_character(scene: str) -> bool:
    """True when scene explicitly describes a female character and not a male one."""
    s = scene.lower()
    has_female = re.search(r"\b(woman|girl|female|lady|heroine|queen|princess)\b", s) is not None
    has_male = re.search(r"\b(man|boy|male|gentleman|prince|king|he|him|his)\b", s) is not None
    return has_female and not has_male


def generate_bg_prompt(lrc_text, request_prompt):
    """Return a single character-focused scene description that fits the song mood."""
    prompt = f"""You are a music video cover-art director. Based on the user's request and the song lyrics, produce ONE cover-art scene description. The image will be the static background for the entire video and a second thumbnail variation will be generated from it later.

USER REQUEST: {request_prompt}

Return ONLY valid JSON with this exact structure and no other text:
{{
  "scene": "Detailed character + symbol scene description here"
}}

REQUIRED COMPOSITION:
- A SINGLE prominent FEMALE CHARACTER ONLY (a stylized anime woman or girl). Never use a male character.
- The character must be explicitly described as female by using words like "woman", "girl", "female", "lady", "heroine", "queen", or "princess".
- The character should fill a significant portion of the frame (upper body or three-quarter body framing, not a tiny figure in the distance).
- A SYMBOLIC OBJECT held by, worn by, or surrounding the character that represents the song's theme or title (e.g. a tarnished crown for a song about lost glory, a broken compass for a song about being lost, a glowing heart for a song about love, a cracked mask for a song about identity, chained wings for a song about restraint).
- A dark, moody backdrop with atmospheric depth that supports the theme but stays simple and non-busy (the title text will be composited behind the character later, so the negative space around the character should be relatively clean).
- Centered or center-right composition is ideal. The character's silhouette will be cut out and layered on top of the title text, so a clearly-defined character with strong outline reads best.

REQUIREMENTS:
- ONE scene only, no list, 1-3 sentences
- Vivid, concrete, visual: describe pose, attire, the symbolic object, and the backdrop
- Forbidden words for the main character: "man", "boy", "male", "he", "him", "his", "gentleman", "prince", "king"
- Do NOT include the words "anime", "cinematic", "lighting", "style", or any other style descriptors: those are added separately
- Do NOT mention text, letters, words, titles, or typography in the scene: those are added in a separate compositing pass
- RETURN ONLY VALID JSON

EXAMPLES:
{{"scene": "A dark-haired woman in a tattered black gown holds a shattered porcelain mask in her gloved hands, gazing forward with a melancholy expression, framed against a simple dim throne room with cold blue light bleeding through broken stained glass"}}
{{"scene": "A young woman with silver hair in a torn leather jacket cradles a dying neon heart between her palms, looking down at it with quiet sorrow, against a soft red haze of distant city lights"}}

SONG LYRICS:
{lrc_text}"""

    max_attempts = 4
    for attempt in range(1, max_attempts + 1):
        parsed = llm.chat_json(prompt, temperature=0.9, schema=_SCENE_SCHEMA)
        if "scene" not in parsed:
            raise ValueError("LLM response missing 'scene' field")

        scene = str(parsed["scene"]).strip()
        print(f"\nScene (attempt {attempt}/{max_attempts}): {scene[:300]}\n")

        if _scene_is_female_character(scene):
            return scene

        print("Scene was not female-only. Retrying...")

    raise ValueError("Failed to generate a female-only main-character scene after retries")


def generate_details(lrc_text, request_prompt):
    """Return the song's title, genre, tags and description."""
    prompt = f"""You are a music producer creating song metadata. Based on the user's request and the generated lyrics, create a JSON object with ONLY these fields:

USER REQUEST: {request_prompt}

Return ONLY valid JSON with this exact structure and no other text:
{{
  "name": "Song Title Here",
  "genre": "Genre",
  "tags": ["Tag1", "Tag2"],
  "description": "Song description here."
}}

Requirements:
- name: 1-3 word catchy song title
- genre: One music genre
- tags: 2-4 descriptive words in array
- description: 1-2 sentences about the song.
- RETURN ONLY VALID JSON

SONG LYRICS:
{lrc_text}"""

    details = llm.chat_json(prompt, temperature=0.85, schema=_DETAILS_SCHEMA)
    for field in ("name", "genre", "tags", "description"):
        if field not in details:
            raise ValueError(f"Missing required field: {field}")

    print("\nGenerated song details:")
    print(f"   Name: {details['name']}")
    print(f"   Genre: {details['genre']}")
    print(f"   Tags: {', '.join(details['tags'])}")
    print(f"   Description: {details['description'][:100]}...")

    return details


# ============================================================
# MAIN ENTRIES
# ============================================================

def generate_scene_and_details(lrc_text, request_prompt) -> dict:
    """
    The text-only half: the cover-art scene description plus song metadata.

    Split out from image generation so the hybrid pipeline can run this in
    the cloud (it needs the lyrics and an LLM) while the artwork itself is
    produced on the workstation, which is the only place the ChatGPT
    browser flow can run. Returns everything songstore.create_song needs.
    """
    scene = generate_bg_prompt(lrc_text, request_prompt)
    details = generate_details(lrc_text, request_prompt)
    return {
        "scene": scene,
        "song_name": details["name"],
        "genre": details["genre"],
        "tags": details["tags"],
        "description": details["description"],
    }


def generate_bg_image_and_details(id, lrc_text, request_prompt):
    """
    Generate the background image, the looping motion clip, the thumbnail
    and the song metadata.

    Returns dict with:
        - 'bg_image_path': Path to the 1920x1080 PNG bg image
        - 'bg_loop_video_path': Path to a short loop-friendly bg video
        - 'thumbnail_path': Path to the generated thumbnail PNG
        - 'song_name', 'description', 'genre', 'tags'
    """
    ensure_dirs()

    print("\nGenerating bg scene prompt and song details...\n")
    text = generate_scene_and_details(lrc_text, request_prompt)
    scene = text["scene"]
    details = {
        "name": text["song_name"],
        "genre": text["genre"],
        "tags": text["tags"],
        "description": text["description"],
    }

    bg_image_path = str(SHARED_DIR / f"{id}_bg.png")
    thumbnail_path = str(SHARED_DIR / f"{id}_thumbnail.png")

    print("\nGenerating background artwork...\n")
    images.generate_bg_image(scene, bg_image_path)
    if not os.path.exists(bg_image_path):
        raise FileNotFoundError(f"Image backend did not produce {bg_image_path}")
    print(f"Background image created: {bg_image_path}")

    print("\nCompositing thumbnail...\n")
    create_thumbnail(
        bg_image_path=bg_image_path,
        song_name=details["name"],
        genre=details["genre"],
        output_path=thumbnail_path,
    )

    print("\nGenerating background motion clip...\n")
    bg_loop_video_path = generate_loop_bg_video(
        image_path=bg_image_path,
        run_id=id,
        output_dir=str(TEMP_DIR),
        width=1920,
        height=1080,
        fps=30,
        clip_seconds=12.0,
    )
    print(f"Loop motion video created: {bg_loop_video_path}")

    return {
        "bg_image_path": bg_image_path,
        "bg_loop_video_path": bg_loop_video_path,
        "thumbnail_path": thumbnail_path,
        "song_name":   details["name"],
        "description": details["description"],
        "genre":       details["genre"],
        "tags":        details["tags"],
    }
