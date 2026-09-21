"""
Image generation — replaces the Selenium/ChatGPT DALL-E 3 crawler.

Backends (IMAGE_BACKEND):
    together    Together AI FLUX.1-schnell-Free. Free with no credit spend,
                10 req/min, and — unlike most free endpoints — it accepts
                explicit width/height, so we get native 16:9 instead of a
                cropped square. This is the default.
    cloudflare  Workers AI flux-1-schnell. 10k free neurons/day, but the
                endpoint takes no width/height, so its square output has to
                be centre-cropped to 16:9. Fallback only.

Two things here are upgrades on the DALL-E path rather than substitutes:
a real negative prompt (DALL-E has none), and a deterministic
lanczos+unsharp finish to exactly 1920x1080 instead of whatever size the
model felt like returning.
"""
import base64
import subprocess as sp
import time
from pathlib import Path
from typing import Optional

import requests

from config import FFMPEG_PATH, IMAGE_BACKEND, env_int, env_required, env_str

_TIMEOUT = env_int("IMAGE_TIMEOUT_SEC", 180)
_MAX_ATTEMPTS = env_int("IMAGE_MAX_ATTEMPTS", 3)

TOGETHER_MODEL = env_str("TOGETHER_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell-Free")
TOGETHER_STEPS = env_int("TOGETHER_IMAGE_STEPS", 4)
CLOUDFLARE_MODEL = env_str("CLOUDFLARE_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell")

_TOGETHER_URL = "https://api.together.xyz/v1/images/generations"
_CLOUDFLARE_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"

# Target output, and the 16:9 sizes to try in descending order of quality.
# FLUX renders best at dimensions that are multiples of 16; each rung is a
# smaller upscale to 1920x1080, so the first one that the endpoint accepts
# is the sharpest result available.
OUT_WIDTH = 1920
OUT_HEIGHT = 1080
_SIZE_LADDER = ((1792, 1008), (1408, 792), (1280, 720), (1024, 576))


# ============================================================
# PROMPT CONSTRUCTION
# ============================================================

_STYLE = (
    "dark fantasy anime key visual, 2D cel-shaded illustration, "
    "moody atmospheric color grading, deep shadows with dramatic rim lighting, "
    "detailed clean linework, gothic aesthetic, painterly background, "
    "ultra-detailed, professional anime production quality"
)

_NEGATIVE = (
    "text, letters, words, title, caption, watermark, signature, logo, "
    "portrait orientation, square crop, border, frame, letterboxing, "
    "multiple characters, crowd, male character, man, boy, "
    "deformed hands, extra limbs, extra fingers, malformed face, "
    "blurry, low quality, low resolution, jpeg artifacts, oversaturated, flat lighting"
)


def build_bg_prompt(scene: str) -> str:
    """
    Turn a scene description into a full FLUX prompt.

    Mirrors the composition contract the old ChatGPT prompt asked for —
    16:9, single close-framed female character, clean negative space for
    the title compositing pass — but states it as attributes rather than
    instructions, which is what a diffusion model actually responds to.
    """
    return (
        f"{scene}. "
        f"Wide 16:9 cinematic landscape composition filling the entire frame. "
        f"Single female character, upper-body to three-quarter framing, "
        f"filling a significant portion of the frame with a clearly defined silhouette. "
        f"Simple uncluttered backdrop with atmospheric depth and clean negative space "
        f"around the character. "
        f"{_STYLE}."
    )


# ============================================================
# BACKENDS
# ============================================================

def _post_together(prompt: str, width: int, height: int) -> bytes:
    resp = requests.post(
        _TOGETHER_URL,
        headers={"Authorization": f"Bearer {env_required('TOGETHER_API_KEY')}"},
        json={
            "model": TOGETHER_MODEL,
            "prompt": prompt,
            "negative_prompt": _NEGATIVE,
            "width": width,
            "height": height,
            "steps": TOGETHER_STEPS,
            "n": 1,
            "response_format": "base64",
        },
        timeout=_TIMEOUT,
    )
    resp.raise_for_status()
    entry = resp.json()["data"][0]

    if entry.get("b64_json"):
        return base64.b64decode(entry["b64_json"])
    # Some deployments ignore response_format and hand back a URL instead.
    return requests.get(entry["url"], timeout=_TIMEOUT).content


def _generate_together(prompt: str) -> bytes:
    """Walk the size ladder, keeping the largest 16:9 the endpoint allows."""
    last_error: Optional[Exception] = None
    for width, height in _SIZE_LADDER:
        try:
            data = _post_together(prompt, width, height)
            print(f"  Rendered at {width}x{height}")
            return data
        except requests.HTTPError as exc:
            # 4xx here almost always means "that size is not permitted";
            # anything else is a real outage and should not be retried down
            # the ladder.
            status = exc.response.status_code if exc.response is not None else 0
            if not 400 <= status < 500 or status == 429:
                raise
            print(f"  {width}x{height} rejected ({status}) — trying a smaller size")
            last_error = exc

    raise RuntimeError("Together AI rejected every size on the ladder") from last_error


def _generate_cloudflare(prompt: str) -> bytes:
    url = _CLOUDFLARE_URL.format(
        account=env_required("CLOUDFLARE_ACCOUNT_ID"),
        model=CLOUDFLARE_MODEL,
    )
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {env_required('CLOUDFLARE_API_TOKEN')}"},
        json={"prompt": prompt, "steps": 8},
        timeout=_TIMEOUT,
    )
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get("success", True):
        raise RuntimeError(f"Workers AI error: {payload.get('errors')}")
    return base64.b64decode(payload["result"]["image"])


_BACKENDS = {
    "together": _generate_together,
    "cloudflare": _generate_cloudflare,
}


# ============================================================
# FINISHING
# ============================================================

def _finish_to_1080p(raw: bytes, output_path: Path) -> None:
    """
    Centre-crop to exactly 16:9, scale to 1920x1080, and apply a light
    unsharp pass to recover the micro-contrast an upscale costs.

    Crop before scale is deliberate: a square input then loses its top and
    bottom rather than being stretched into the wrong aspect.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        FFMPEG_PATH, "-y", "-loglevel", "error",
        "-f", "image2pipe", "-i", "pipe:0",
        "-vf", (
            "crop='min(iw,ih*16/9)':'min(ih,iw*9/16)',"
            f"scale={OUT_WIDTH}:{OUT_HEIGHT}:flags=lanczos,"
            "unsharp=5:5:0.7:3:3:0.3"
        ),
        "-frames:v", "1",
        str(output_path),
    ]
    proc = sp.run(cmd, input=raw, capture_output=True)
    if proc.returncode != 0 or not output_path.exists():
        raise RuntimeError(f"Failed to finish image: {proc.stderr.decode(errors='replace')}")


# ============================================================
# PUBLIC API
# ============================================================

def generate_bg_image(scene: str, output_path: str) -> str:
    """
    Generate the 1920x1080 background image for `scene`.

    Returns output_path. Raises if every attempt fails — the pipeline's
    checkpoint will hold the audio so the next run resumes here.
    """
    backend = _BACKENDS.get(IMAGE_BACKEND)
    if backend is None:
        raise RuntimeError(
            f"Unknown IMAGE_BACKEND '{IMAGE_BACKEND}'. Use one of: {', '.join(_BACKENDS)}"
        )

    prompt = build_bg_prompt(scene)
    out = Path(output_path)

    last_error: Optional[Exception] = None
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        print(f"  Image attempt {attempt}/{_MAX_ATTEMPTS} via {IMAGE_BACKEND}...")
        try:
            raw = backend(prompt)
            _finish_to_1080p(raw, out)
            return str(out)
        except Exception as exc:
            last_error = exc
            print(f"  Attempt {attempt} failed: {exc}")
            if attempt < _MAX_ATTEMPTS:
                time.sleep(3 * attempt)

    raise RuntimeError(
        f"Image generation failed after {_MAX_ATTEMPTS} attempts"
    ) from last_error
