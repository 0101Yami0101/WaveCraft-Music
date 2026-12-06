"""
What goes on the thumbnail: a short subject line and a background prompt.

From the first real thumbnail (2026-12-01):
  - prompting the image model with the topic's name made it draw that name,
    misspelled ("Speciuative Decoding"), so the background prompt reuses one
    of the script's own visual prompts, which describe a scene, not words;
  - the subject line was the whole video title (7 words, repeating the
    "EXPLAINED" tag); it has to read at phone size, so it's 2-4 words.
"""
import re

KICKERS = {"what is": "EXPLAINED", "how does": "HOW IT WORKS", "how do": "HOW IT WORKS", "why": "WHY IT MATTERS"}
FALLBACK_SCENE = "an abstract glowing circuit landscape with soft light and depth"


def subject(topic_title: str, max_words: int = 4) -> str:
    """'What is speculative decoding?' -> 'SPECULATIVE DECODING'."""
    from research.gather import search_query

    text = search_query(topic_title) or topic_title
    text = re.split(r"\s+(?:vs\.?|versus|and why|:|-|–)\s+", text, maxsplit=1, flags=re.I)[0]
    words = [w for w in re.findall(r"[\w'+.#-]+", text) if w.lower() not in ("explained", "explainer")]
    return " ".join(words[:max_words]).upper()


def kicker(topic_title: str) -> str:
    low = topic_title.strip().lower()
    return next((k for start, k in KICKERS.items() if low.startswith(start)), "EXPLAINED")


def background_prompt(script: dict) -> str:
    """A scene for the background: the script's first illustration prompt (never the topic's words)."""
    for s in script.get("scenes", []):
        v = s.get("visual", {})
        if v.get("type") in ("ai_image", "ai_clip") and v.get("prompt"):
            return v["prompt"]
    return FALLBACK_SCENE


def props(topic_title: str, image_name: str) -> dict:
    return {"image": image_name, "text": subject(topic_title), "kicker": kicker(topic_title)}
