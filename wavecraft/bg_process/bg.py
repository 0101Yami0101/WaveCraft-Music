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
        "tagline": {"type": "STRING"},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "description": {"type": "STRING"},
    },
    "required": ["name", "genre", "tagline", "tags", "description"],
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
    """
    Return a single character-focused scene description that fits the song mood.

    The look (hair, outfit, palette, setting, prop, framing, lighting) is
    rolled by services/variety.py and passed in as fixed requirements. Left
    to itself the model converges on the same silver-haired woman in the
    same black dress every run — the variety has to come from outside it.
    """
    from services import variety

    look = variety.roll()
    prompt = f"""You are a music video cover-art director. Based on the user's request and the song lyrics, produce ONE cover-art scene description. The image will be the static background for the entire video and a second thumbnail variation will be generated from it later.

USER REQUEST: {request_prompt}

{variety.describe(look)}

Return ONLY valid JSON with this exact structure and no other text:
{{
  "scene": "Detailed character + symbol scene description here"
}}

REQUIRED COMPOSITION:
- A SINGLE prominent FEMALE CHARACTER ONLY (a stylized anime woman or girl). Never use a male character.
- The character must be explicitly described as female by using words like "woman", "girl", "female", "lady", "heroine", "queen", or "princess".
- She is an adult woman, as the age above says.
- Use EVERY item of the look above: face, hair, outfit, pose, camera, setting, object, palette, lighting, expression and art flavour. They are the point of the image — describe them concretely rather than generically.
- Her face is the one described above, not a default pretty anime face: state its shape, the eyes, the skin and the mark.
- Her pose and the camera are exactly as given. Say where the camera is and what her body is doing.
- If the outfit is modern, keep it modern (real everyday or stage clothes) with the gothic touch on top, and let the dark gothic setting carry the fantasy. Don't turn it into a gown or armour.
- The object above should be tied to the song's own theme in how it is held, worn, played, broken or used.
- A backdrop with atmospheric depth that supports the theme. The title will be drawn as its own layer behind her later, so the backdrop should have depth but not fight a headline.
- End with one short sentence on how it is rendered, from the art flavour above.

REQUIREMENTS:
- ONE scene only, no list, 3-5 sentences
- Vivid, concrete, visual: camera, pose, face, attire, the object, the light and the backdrop
- Forbidden words for the main character: "man", "boy", "male", "he", "him", "his", "gentleman", "prince", "king"
- Do NOT include the words "anime", "cinematic" or "style": the art style is added separately. Describing how the light falls IS wanted.
- Do NOT mention text, letters, words, titles, or typography in the scene: those are added in a separate compositing pass
- RETURN ONLY VALID JSON

EXAMPLES (note how different these are from each other — yours should differ just as much):
{{"scene": "A full-body shot from a worm's-eye view: a tall, athletic woman in her mid twenties sits on a battered amp in an abandoned subway station with gothic arches, an electric guitar across her bare knees. She wears frayed denim shorts and an oversized band tee knotted at the waist, with a silver crucifix choker and black lace fingerless gloves; her chestnut wolf cut falls over a narrow fox-like face with sharp upturned emerald eyes, olive skin and a row of ear piercings. Red emergency light floods the tiled arches in sunset coral and deep purple as she laughs open-mouthed, mid-strum. Rendered with bold flat colours and thick outlines."}}
{{"scene": "From directly above, a slight, petite woman in her early twenties lies on her back across the floor of a ruined ballroom, pale rose pink twin tails fanned out among scattered tarot cards. Her soft round face, wide doe-like brown eyes, light tan freckled skin and small vampire fangs are turned up to the camera with a shy half-smile, and her victorian mourning dress spills around her like ink. Moonlight diffused through mist falls in ice blue and silver over the broken parquet. Rendered in soft painterly brushwork."}}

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
            variety.remember(look)
            return scene

        print("Scene was not female-only. Retrying...")

    raise ValueError("Failed to generate a female-only main-character scene after retries")


def generate_details(lrc_text, request_prompt):
    """Return the song's title, genre, tags and description."""
    from services import titles

    # The title is chosen first, from several considered candidates; the rest
    # of the details are written around it.
    title = titles.pick_title(lrc_text, request_prompt)
    name_rule = (f'name: exactly "{title}" (already chosen; copy it as written)' if title
                 else "name: 1-3 word song title that sounds cool, is specific to these lyrics, "
                      "and avoids generic words like Echoes, Shadows or Rise")
    prompt = f"""You are a music producer creating song metadata. Based on the user's request and the generated lyrics, create a JSON object with ONLY these fields:

USER REQUEST: {request_prompt}

Return ONLY valid JSON with this exact structure and no other text:
{{
  "name": "Song Title Here",
  "genre": "Genre",
  "tagline": "A Short Catchy Line",
  "tags": ["Tag1", "Tag2"],
  "description": "Song description here."
}}

Requirements:
- {name_rule}
- genre: One music genre, specific rather than broad (e.g. "Fusion Metal", "Dark Alt-Pop")
- tagline: the hook of the video title. It goes after the name and genre, like this:
      Veil of Devotion - Fusion Metal - Absolute Loyalty Becomes Absolute Ruin
      Shattered Pact - Heavy Metal Fusion - The Cost Of Betrayal
  Write it In Title Case, 3-8 words, no ending punctuation, no quotes.
  Say what the song is ABOUT in a way that makes someone want to click — the turn,
  the cost, the choice at its centre. Not a description of the music, not a
  restatement of the name, and no "a song about ...".
- tags: 2-4 descriptive words in array
- description: 1-2 sentences about the song.
- RETURN ONLY VALID JSON

SONG LYRICS:
{lrc_text}"""

    details = llm.chat_json(prompt, temperature=0.85, schema=_DETAILS_SCHEMA)
    for field in ("name", "genre", "tagline", "tags", "description"):
        if field not in details:
            raise ValueError(f"Missing required field: {field}")
    if title:
        details["name"] = title
    details["name"] = titles.tidy(details["name"])
    titles.remember(details["name"])

    print("\nGenerated song details:")
    print(f"   Name: {details['name']}")
    print(f"   Genre: {details['genre']}")
    print(f"   Tagline: {details['tagline']}")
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
        "tagline": details["tagline"],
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
