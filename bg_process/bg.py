import subprocess
import time
import requests
import ollama
import json
import re
import os

# Root of the YTAuto project (one level up from bg_process/)
_BG_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(_BG_DIR)


# ============================================================
# OLLAMA LIFECYCLE
# ============================================================

def is_ollama_running():
    try:
        requests.get("http://localhost:11434")
        return True
    except:
        return False


def start_ollama_server():
    print("ðŸš€ Starting Ollama server...")
    proc = subprocess.Popen(
        ["ollama", "serve"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    for _ in range(15):
        if is_ollama_running():
            print("âœ… Ollama ready")
            return proc
        time.sleep(1)

    raise RuntimeError("âŒ Failed to start Ollama")


def stop_ollama_server(force=True, timeout=5):
    print("ðŸ›‘ Stopping Ollama server...")

    try:
        requests.post("http://localhost:11434/api/stop", timeout=2)
    except:
        pass

    for _ in range(timeout):
        try:
            requests.get("http://localhost:11434", timeout=1)
            time.sleep(1)
        except:
            print("âœ… Ollama stopped gracefully")
            return

    if force:
        print("ðŸ’€ Force killing Ollama processes...")
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "ollama.exe", "/T"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print("âœ… Ollama force killed")
        except Exception as e:
            print("âŒ Failed to kill Ollama:", e)

    try:
        requests.get("http://localhost:11434", timeout=1)
        print("âš ï¸ Ollama still running (unexpected)")
    except:
        print("âœ… Ollama fully stopped")


# ============================================================
# JSON EXTRACTOR
# ============================================================

def extract_json(text):
    try:
        return json.loads(text)
    except:
        pass

    candidates = re.findall(r"\{.*?\}|\[.*?\]", text, re.DOTALL)
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except:
            continue

    cleaned = re.sub(r"```.*?```", "", text.strip(), flags=re.DOTALL)
    try:
        return json.loads(cleaned)
    except Exception as e:
        print("âŒ JSON parse error:", e)

    raise ValueError("âŒ Could not extract valid JSON from LLM output")


# ============================================================
# OLLAMA PROMPTS
# ============================================================

def _scene_is_female_character(scene: str) -> bool:
    """True when scene explicitly describes a female character and not a male one."""
    s = scene.lower()
    has_female = re.search(r"\b(woman|girl|female|lady|heroine|queen|princess)\b", s) is not None
    has_male = re.search(r"\b(man|boy|male|gentleman|prince|king|he|him|his)\b", s) is not None
    return has_female and not has_male


def generate_bg_prompt(lrc_text, request_prompt, model="mistral:7b-instruct"):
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
        response = ollama.chat(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            keep_alive=0,
        )

        raw = response["message"]["content"].strip()
        print(f"\nRAW SCENE OUTPUT (attempt {attempt}/{max_attempts}):\n{raw[:500]}\n")

        parsed = extract_json(raw)
        if "scene" not in parsed:
            raise ValueError("LLM response missing 'scene' field")

        scene = str(parsed["scene"]).strip()
        if _scene_is_female_character(scene):
            return scene

        print("Scene was not female-only. Retrying...")

    raise ValueError("Failed to generate a female-only main-character scene after retries")


def generate_details(lrc_text, request_prompt, model="mistral:7b-instruct"):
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

    response = ollama.chat(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        keep_alive=0,
    )

    raw = response["message"]["content"].strip()
    print(f"\nðŸ§  RAW DETAILS OUTPUT:\n{raw[:800]}\n")

    details = extract_json(raw)
    for field in ["name", "genre", "tags", "description"]:
        if field not in details:
            raise ValueError(f"Missing required field: {field}")

    print(f"\nðŸŽµ Generated song details:")
    print(f"   Name: {details['name']}")
    print(f"   Genre: {details['genre']}")
    print(f"   Tags: {', '.join(details['tags'])}")
    print(f"   Description: {details['description'][:100]}...")

    return details


# ============================================================
# MAIN ENTRY
# ============================================================

def generate_bg_image_and_details(id, lrc_text, request_prompt):
    """
    Generate the single background image and the song metadata.

    Returns dict with:
        - 'bg_image_path': Path to the 1920x1080 PNG bg image
        - 'thumbnail_path': Path to the generated thumbnail PNG
        - 'song_name', 'description', 'genre', 'tags'
    """

    # ----- Ollama: scene + details -----
    proc = None
    if not is_ollama_running():
        proc = start_ollama_server()
    else:
        print("âš¡ Ollama already running")

    try:
        print("\nðŸ“‹ Generating bg scene prompt and song details with Ollama...\n")
        scene = generate_bg_prompt(lrc_text, request_prompt)
        details = generate_details(lrc_text, request_prompt)
    finally:
        stop_ollama_server()

    print(f"\nðŸŽ¬ Scene: {scene}")

    # ----- ChatGPT / DALL-E 3: generate background + thumbnail -----
    shared_dir = os.path.join(BASE_DIR, "data", "shared")
    os.makedirs(shared_dir, exist_ok=True)

    bg_image_path = os.path.join(shared_dir, f"{id}_bg.png")
    thumbnail_path = os.path.join(shared_dir, f"{id}_thumbnail.png")

    print("\nðŸŽ¨ Generating background + thumbnail via ChatGPT (DALL-E 3)...\n")
    from chatgpt.crawler import generate_bg_and_thumbnail_images as _chatgpt_gen_pair
    _chatgpt_gen_pair(scene, details["name"], bg_image_path, thumbnail_path)

    if not os.path.exists(bg_image_path):
        raise FileNotFoundError(f"ChatGPT did not produce {bg_image_path}")
    if not os.path.exists(thumbnail_path):
        raise FileNotFoundError(f"ChatGPT did not produce {thumbnail_path}")

    print(f"\nâœ… Background image created: {bg_image_path}")
    print(f"âœ… Thumbnail image created: {thumbnail_path}")

    return {
        "bg_image_path": bg_image_path,
        "thumbnail_path": thumbnail_path,
        "song_name":   details["name"],
        "description": details["description"],
        "genre":       details["genre"],
        "tags":        details["tags"],
    }

